# Quyết định Kiến trúc 74: Khắc Phục Xung Đột Định Danh Ứng Viên, Trì Trệ Khóa Vận Hành và Bẫy Vòng Lặp Trong Pipeline Nghiên Cứu

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-22  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Loại bỏ hoàn toàn lỗi trùng lặp `candidate_id` trong quá trình tinh chỉnh alpha, tăng tiến `iteration_id` theo chu kỳ để đảm bảo tính độc nhất của `operation_key`, phá vỡ bẫy dao động rollback vô tận của Strategist, và bảo toàn hàng đợi giả thuyết khi gặp sự cố mạng/hạ tầng.  
**Nguồn tham chiếu:**
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/graph/nodes/simulation_nodes.py`
- `src/brain_research/graph/nodes/expression_nodes.py`
- `src/brain_research/graph/workflow.py`
- `docs/decisions/README.md`
**Phạm vi tác động:** `agents/`, `graph/nodes/`, `domain/`, `persistence/`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua kiểm tra vết thực thi (audit trace `7928631dfd811e818105d866921f2ce3` / run `run-38fde4e7-fb81-4dbd-893d-0297d5e99ac2`), hệ thống bộc lộ 5 khiếm khuyết logic cốt lõi:

1. **Xung đột Candidate ID (`Deterministic Candidate ID Collision`)**:
   Hàm `_safe_candidate_id` trong `alpha_agent.py` sinh ID cho các candidate tinh chỉnh chỉ dựa trên `base_id + "_refine_" + "v" + index`. Khi tinh chỉnh lặp lại cùng một parent candidate, các công thức toán học hoàn toàn mới luôn nhận lại đúng 4 ID cũ (`candidatepk-refine-99bac5eb`, `034ec67b`, `0b6c6bf5`, `48cf5b7c`).
2. **Trì trệ `iteration_id` & Trùng `operation_key`**:
   `iteration_id` bị giữ cố định là `"iteration-1"` qua toàn bộ vòng đời của run (hơn 20 thí nghiệm), khiến `_simulation_operation_key` bị trùng, gây xung đột với ràng buộc `UNIQUE(operation_key)` trong bảng `simulations`.
3. **Hiệu ứng bóng ma & Gán sai chỉ số (`Metrics Misattribution`)**:
   Do ID và operation key bị trùng, các candidate mới ở các vòng tinh chỉnh sau không được mô phỏng độc lập mà bị gán đè kết quả mô phỏng của lượt đầu (Sharpe -1.27, PnL -$5.8M), làm sai lệch hoàn toàn sổ cái (`experiment_ledger`) và phản hồi chẩn đoán cho LLM.
4. **Bẫy dao động Rollback vô tận (`Strategist Rollback Trap`)**:
   Khi các candidate con bị gán nhầm điểm âm, logic fallback trong `decision_nodes.py` liên tục rollback về parent candidate ban đầu có Sharpe cao (+1.68), kích hoạt lại việc sinh đúng 4 ID cũ và rơi vào vòng lặp vô tận.
5. **Nuốt chửng hàng đợi giả thuyết khi gặp lỗi hạ tầng (`Queue Draining on Infrastructure Errors`)**:
   Khi gặp lỗi mạng/proxy (HTTP 302) hoặc LLM provider tạm thời không khả dụng (HTTP 503), node `expression_nodes` pop liên tiếp và hủy toàn bộ các giả thuyết còn lại trong queue thay vì soft-pause hoặc retry.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Định danh Ứng viên dựa trên Hash Nội dung Biểu thức (Content-Hashed Candidate ID)**:
   - Cập nhật `_safe_candidate_id` và phương thức `compile` / `refine_with_strategic_directive` để luôn tích hợp hash của biểu thức chuẩn hóa (`normalized_expression`) vào entropy seed.
   - Đảm bảo 2 biểu thức khác nhau **luôn có candidate_id khác nhau**, triệt tiêu 100% khả năng xung đột ID.
2. **Tăng tiến Chu kỳ Vòng lặp (`Iteration Progression`)**:
   - Cập nhật graph workflow để tăng `iteration_counter` và cập nhật `iteration_id` (`iteration-1`, `iteration-2`, ...) mỗi khi bắt đầu một chu kỳ nghiên cứu/tinh chỉnh mới.
   - Đảm bảo `_simulation_operation_key` luôn là duy nhất trên toàn hệ thống persistence.
3. **Làm sạch Trạng thái Trung gian giữa các Batch**:
   - Khi chuyển sang candidate batch mới, xóa trắng `current.simulation` và `current.evaluation` trong state để ngăn chặn việc tái sử dụng kết quả cũ.
4. **Kiểm soát Giới hạn Rollback Cục bộ (Bounded Rollback Circuit Breaker)**:
   - Bổ sung bộ đếm số lần rollback liên tiếp trên cùng một candidate đỉnh cao (`peak_candidate_rollback_attempts`). Nếu vượt quá ngưỡng ($\ge 3$ lần), hệ thống bắt buộc chuyển hướng khám phá (`EXPLORATION_JUMP` hoặc chuyển sang giả thuyết mới) thay vì lặp lại cục bộ.
5. **Bảo vệ Hàng đợi Giả thuyết trước Lỗi Hạ tầng (Infrastructure Resilience & Soft Pause)**:
   - Phân biệt rõ rệt giữa:
     - **Lỗi Định lượng / Semantics (Quantitative/AST Rejection)**: Tiếp tục xử lý hoặc pop candidate tiếp theo.
     - **Lỗi Hạ tầng / Mạng / Xác thực (Infrastructure/HTTP 302/503/Timeout Error)**: Kích hoạt `RunStatus.PAUSED` hoặc `RunStatus.RATE_LIMITED` có backoff, giữ nguyên hàng đợi `hypothesis_queue` để sẵn sàng tiếp tục khi hạ tầng phục hồi.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tích cực**:
  - Dữ liệu trong `experiment_ledger` và `simulations` phản ánh 100% trung thực kết quả mô phỏng của từng công thức riêng biệt.
  - Phản hồi chẩn đoán (`diagnostic_feedback`) gửi cho LLM chính xác tuyệt đối, giúp việc tiến hóa alpha có ý nghĩa thực tế.
  - Không bao giờ bị mất hàng đợi giả thuyết khi gặp sự cố mạng thoáng qua.
- **Rủi ro & Biện pháp giảm thiểu**:
  - *Rủi ro*: Một số unit test mock cứng `candidate_id` theo định dạng cũ có thể cần cập nhật assertion.
  - *Giảm thiểu*: Giữ nguyên tiền tố (`clean_root-action-`) và chỉ thay đổi phần entropy hash.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Unit Test Candidate ID**:
   - `test_safe_candidate_id_unique_for_different_expressions`: Hai biểu thức khác nhau từ cùng một parent candidate phải sinh ra 2 `candidate_id` khác nhau.
2. **Unit Test Iteration Progression**:
   - Khi graph chuyển qua nhiều vòng lặp tinh chỉnh, `iteration_id` phải tăng dần và `operation_key` không bị trùng lặp.
3. **Unit Test Infrastructure Error Isolation**:
   - Khi gặp HTTP 302 hoặc HTTP 503, graph phải dừng ở `PAUSED` hoặc `RATE_LIMITED`, không làm rỗng `hypothesis_queue`.
4. **Regression & Coverage**:
   - Toàn bộ test suite vượt qua: `uv run pytest tests/unit -m "not slow" -q`.
   - Độ phủ kiểm thử $\ge 80\%$.
   - Linting & Type check sạch sẽ: `uv run ruff check src tests main.py` và `uv run mypy src/brain_research main.py`.
