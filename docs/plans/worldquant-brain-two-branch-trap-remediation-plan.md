# Kế hoạch Triển khai Chi tiết — Xóa bỏ "Bẫy Khuôn đúc 2 Nhánh" và Hoàn thiện Cơ chế Giảm Turnover / Reflection Loop

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-06  
**Mục tiêu:** Xóa bỏ triệt để việc bọc chuỗi tĩnh `group_neutralize(ts_decay_linear(...))` trong `alpha_agent.py:mutate_expression`, thay thế bằng cơ chế đột biến AST có kiểm chứng từ catalog kết hợp LLM Reflection Loop tại `autonomous.py`, đồng thời chuẩn hóa định lượng các toán tử giảm turnover (`trade_when`, `ts_mean`, `quantile`).  
**Nguồn tham chiếu:**
- `docs/specs/worldquant-brain-two-branch-trap-and-turnover-remediation.md`
- `docs/decisions/worldquant-brain-mutation-debiasing-and-turnover-mechanisms.md`
- `docs/specs/worldquant-brain-orthogonal-portfolio-selection.md`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/graph/autonomous.py`
- `src/brain_research/application/generation.py`
- `src/brain_research/domain/transformations.py`  
**Assumption:**
- Bộ test suite `tests/unit/` chạy nhanh và kiểm chứng đầy đủ các ràng buộc cú pháp.
- Active catalog (`default_catalog()`) chứa đầy đủ các toán tử `trade_when`, `ts_mean`, `quantile`, `clip`, `winsorize`, `ts_decay_linear`.  
**Câu hỏi mở:** Tỷ lệ phân bổ giữa LLM Reflection và AST Genetic Mutation khi xử lý candidate fail nên là bao nhiêu (ví dụ: 70% Reflection, 30% AST Genetic)?  
**Người/agent tạo:** DeepSeek Harness Supervisor  
**Change log:** 2026-09-06 — Khởi tạo kế hoạch triển khai chi tiết theo quy chuẩn Dev Rules.

---

## 1. Nguyên tắc Kỹ thuật & Ranh giới Phạm vi (Scope & Principles)

### 1.1. Nguyên tắc cốt lõi
1. **Test-Driven Development (TDD)**: Viết test kiểm tra tính trung lập và loại bỏ khuôn mẫu trước khi chỉnh sửa mã nguồn nghiệp vụ.
2. **Không nối chuỗi tĩnh (No Template Concatenation)**: Cấm tuyệt đối việc dùng `f"{g_op}({s_op}({expression}...))"` trong mutation logic.
3. **Rõ ràng về mặt định lượng (Quantitative Correctness)**:
   - Khắc phục `HIGH_TURNOVER`: Dùng toán tử thời gian (`ts_mean`, `ts_decay_linear`), thay đổi lookback window, hoặc toán tử duy trì trạng thái (`trade_when`).
   - Tuyệt đối KHÔNG coi `clip` hoặc `winsorize` là giải pháp sửa lỗi turnover (chúng chỉ xử lý ngoại lai mặt cắt ngang).
4. **Surgical Changes**: Chỉ chạm vào các điểm nghẽn đã xác định, không gây xáo trộn các module đã hoạt động ổn định.

### 1.2. Ranh giới Trong / Ngoài phạm vi
* **In-scope**:
  - Refactor `alpha_agent.py:mutate_expression`: Loại bỏ hardcoded string wrapping, ưu tiên `MCTSMutationEngine` hoặc fail-closed cho explicit candidates.
  - Nâng cấp `autonomous.py`: Khi candidate fail evaluation (đặc biệt `HIGH_TURNOVER`), xây dựng Reflection Payload có cấu trúc gửi sang LLM thay vì rơi vào mutation mù quáng.
  - Bổ sung regression tests và neutrality tests.
* **Out-of-scope**:
  - Không thay đổi chính sách an toàn submission gate (`WQB_AUTONOMOUS_SUBMIT_ENABLED=false`).
  - Không thay đổi API contract giao tiếp với WorldQuant BRAIN.

---

## 2. Các Giai đoạn Thực thi (Implementation Phases)

```text
┌─────────────────────────────────────────────────────────────────────────────┐
│ Phase 1: TDD Regression Tests & Neutrality Baseline                         │
│ • Viết test xác nhận không còn mẫu chuỗi cố định group_neutralize(ts_decay) │
│ • Viết test kiểm chứng hành vi fail-closed khi thiếu explicit candidates    │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                       │
┌──────────────────────────────────────▼──────────────────────────────────────┐
│ Phase 2: Refactor alpha_agent.py:mutate_expression                          │
│ • Xóa bỏ các khối if/elif nối chuỗi f"{g_op}({s_op}...)"                    │
│ • Thay thế bằng MCTS / AST Genetic Perturbation hoặc catalog validation     │
│ • Tách biệt xử lý turnover và outlier bounding (clip, winsorize)            │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                       │
┌──────────────────────────────────────▼──────────────────────────────────────┐
│ Phase 3: Tích hợp Closed-Loop Reflection trong autonomous.py                │
│ • Thêm hàm build_evaluation_reflection_feedback                             │
│ • Chuyển trạng thái fail sang turn sinh mới với reflection prompt có định   │
│   lượng (hướng dẫn dùng ts_mean, trade_when)                                │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                       │
┌──────────────────────────────────────▼──────────────────────────────────────┐
│ Phase 4: Kiểm chứng Tích hợp Toàn diện (Full Suite Verification)            │
│ • Chạy toàn bộ test suite tests/unit/                                       │
│ • Kiểm tra linting ruff và mypy strict                                      │
│ • Đánh giá phân phối đa dạng cấu trúc biểu thức AST                         │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

### Chi tiết Từng Giai đoạn

#### Giai đoạn 1: TDD Test Baseline (`tests/unit/test_mutate_expression_debiasing.py`)
- **Mục tiêu**: Tạo bài kiểm thử cô lập kiểm tra:
  1. `mutate_expression` không tạo ra bất kỳ biểu thức nào có dạng `group_neutralize(ts_decay_linear(...))` một cách tự động khi gặp `HIGH_TURNOVER`.
  2. `explicit_candidates` được lọc và xác thực nghiêm ngặt qua catalog.
  3. Biến thể sinh ra (nếu có) phải bảo đảm tính đa dạng cấu trúc.
- **Files**: `tests/unit/test_mutate_expression_debiasing.py`.
- **Exit Criteria**: Test viết xong, chạy `uv run pytest tests/unit/test_mutate_expression_debiasing.py` (Red phase nếu logic cũ chưa sửa).

#### Giai đoạn 2: Refactor `alpha_agent.py:mutate_expression`
- **Mục tiêu**: Xóa bỏ hoàn toàn mã ghép chuỗi tĩnh ở dòng 556–732 trong `src/brain_research/agents/alpha_agent.py`.
- **Hành động cụ thể**:
  1. Loại bỏ các nhánh `if has_turnover and has_fitness:`, `elif has_turnover:` ghép chuỗi thô.
  2. Nếu có `explicit_candidates`: Sử dụng `ExpressionCompiler` để chỉ giữ lại các ứng viên hợp lệ.
  3. Nếu không có `explicit_candidates` và có `rejection_reasons`:
     - Đối với `SELF_CORRELATION`: Gọi `self.mutate_decorrelate(expression)` (đổi biến/toán tử).
     - Đối với các lỗi khác: Sử dụng `MCTSMutationEngine` hoặc `ASTGeneticEngine.ast_operator_perturbation` để hoán vị toán tử có kiểm soát từ catalog mà không tạo vỏ bọc cố định.
  4. Cập nhật các test cũ trong `tests/unit/test_alpha_pipeline.py` và `tests/unit/test_debiasing_generation.py` để phù hợp với hợp đồng mới (không còn phụ thuộc vào chuỗi tĩnh).
- **Exit Criteria**: Green phase: Toàn bộ tests của `alpha_agent` và `mutation` pass.

#### Giai đoạn 3: Tích hợp Closed-Loop Reflection trong `autonomous.py`
- **Mục tiêu**: Thay vì rơi vào `alpha_agent.mutate` sinh vỏ bọc tĩnh, `autonomous.py` xây dựng Reflection Context đưa vào vòng lặp sinh kế tiếp của `AlphaGenerator`.
- **Hành động cụ thể**:
  1. Bổ sung helper `build_evaluation_reflection_feedback(candidate, evaluation)`.
  2. Khi `rejection_reasons` có `HIGH_TURNOVER`:
     - Prompt bổ sung: *"Alpha trước có turnover = {val} (> 0.70). Hãy tái cấu trúc tín hiệu: áp dụng toán tử thời gian như ts_mean(x, d), ts_decay_linear(x, d) với cửa sổ phù hợp, hoặc trade_when(condition, alpha, exit) để giữ vị thế. Lưu ý: clip và winsorize không thể giảm turnover của tín hiệu đảo chiều daily."*
  3. Đưa feedback này vào `current.research_decision` và nạp vào lượt sinh kế tiếp.
- **Exit Criteria**: Kiểm thử integration phản hồi reflection pass.

#### Giai đoạn 4: Kiểm chứng Toàn diện & Báo cáo Bằng chứng
- **Mục tiêu**: Đảm bảo toàn bộ hệ thống hoạt động đồng bộ, không suy giảm độ bao phủ và không có lỗi kiểu dữ liệu.
- **Lệnh kiểm tra**:
  ```bash
  uv run pytest tests/unit -m "not slow" -q
  uv run ruff check src tests main.py
  uv run mypy src/brain_research main.py
  uv run python -m compileall -q src tests main.py
  ```

---

## 3. Quản trị Rủi ro, Điều kiện Dừng & Rollback (Risks & Rollback)

| Rủi ro tiềm ẩn | Mức độ | Biện pháp ngăn chặn / Xử lý |
| :--- | :---: | :--- |
| **Giảm tỷ lệ vượt qua In-Sample (IS pass rate)** | Trung bình | Khi bỏ bọc `ts_decay_linear` + `group_neutralize`, Sharpe ban đầu có thể thấp hơn. Tuy nhiên, điều này phản ánh đúng chất lượng thực chất của alpha và bảo vệ tài khoản khỏi tự tương quan. |
| **LLM sinh sai cú pháp `trade_when`** | Trung bình | `trade_when` có arity 3-4 tham số. Compiler static validation sẽ chặn nếu cú pháp sai, buộc generator phải retry hoặc dùng `ts_mean`. |
| **Phá vỡ các unit tests phụ thuộc mẫu cũ** | Cao | Cập nhật assertion trong `test_alpha_pipeline.py` để kiểm tra tính hợp lệ về mặt ngữ nghĩa thay vì so khớp chuỗi cứng. |

**Điều kiện Dừng (Stop Conditions)**:
- Nếu bất kỳ test nào liên quan đến Safety Gate (`WQB_AUTONOMOUS_SUBMIT_ENABLED`), Quota Guard hoặc Compiler core validation bị fail.
- Nếu `mypy strict` báo lỗi kiểu dữ liệu không thể giải quyết mà không sửa contract cốt lõi.

**Kế hoạch Rollback**:
- Mọi commit được phân tách theo từng phase độc lập.
- Nếu Phase 2 gặp vấn đề, `git checkout` revert các thay đổi trong `src/brain_research/agents/alpha_agent.py` về baseline commit gần nhất.
