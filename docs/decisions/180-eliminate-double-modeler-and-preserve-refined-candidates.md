# Quyết định Kiến trúc 180: Triệt tiêu Lặp Luồng Modeler và Bảo toàn Ứng viên Tinh chỉnh Đơn nguồn (Eliminate Double Modeler Invocation & Preserve Refined Candidates)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Khắc phục triệt để lỗi logic nghiêm trọng phát hiện qua kiểm toán Trace `5fbfbd123cef8e93e7131ba6c5962a9a` (nơi `research_decision` gọi LLM Modeler sinh ra 4 biểu thức tinh chỉnh sắc bén ở Bước 06, nhưng sau đó xóa trắng `candidate_batch = []` vứt bỏ toàn bộ kết quả, rồi đẩy sang `optimize_agent` ở Bước 07 để gọi LLM Modeler thêm một lần nữa từ đầu): (1) Thiết lập nguyên tắc "Single Source of Truth for Refinement" — bảo toàn 100% `refined_candidates` vào `candidate_batch` và `candidate_queue`; (2) Triệt tiêu việc gọi LLM Modeler lần thứ hai trong `optimize_agent` khi đã có sẵn ứng viên tinh chỉnh hợp lệ; (3) Cho phép `optimize_agent` kế thừa và đánh giá trực tiếp các ứng viên tinh chỉnh từ Modeler, bảo đảm mạch suy luận liên tục và không lãng phí token.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- Forensic trace audit `5fbfbd123cef8e93e7131ba6c5962a9a` / Run `run-393e53ac-6e52-4c02-bc50-c6019d2a7c5c`
**Phạm vi tác động:**
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/graph/nodes/decision_promotion.py`
- `src/brain_research/application/optimizer.py`
- `tests/unit/test_preserve_refined_candidates_adr180.py`

---

## 1. Bối cảnh & Vấn đề Thực Tế (Context & Empirical Evidence)

### 1.1. Hiện tượng kiểm toán từ Trace `5fbfbd123cef8e93e7131ba6c5962a9a`
Trong trace vừa chạy:
1. **Tại Generation Bước 06 (`llm:AlphaRefinementResponse` trong `research_decision`)**:
   - Sau khi ứng viên ban đầu đạt Sharpe 0.64 (Return 3.92%, Turnover 24%), node `research_decision` đã gọi Modeler sinh ra 4 biểu thức tinh chỉnh rất xuất sắc (kết hợp `adv20` và `earnings_per_share_standard_deviation` để bù đắp các chiều không gian bị thiếu).
   - Danh sách này được lưu vào biến `refined_candidates`.
2. **Tại Khâu Đóng Gói Trạng Thái (`decision_nodes.py` dòng 1524–1545)**:
   - Khi thỏa mãn điều kiện `is_candidate_viable_for_opt` (`cand_pnl > 1M` và `eval_sh >= 0.625`), mã nguồn gán:
     ```python
     output.update({
         "research_decision": ExperimentDecision.MUTATE_CANDIDATE.value,
         "candidate_batch": [],    # XÓA TRẮNG!
         "candidate_queue": [],    # XÓA TRẮNG!
     })
     ```
   - Hậu quả: Biến `refined_candidates` **hoàn toàn không được lưu vào state**. 4 biểu thức tinh chỉnh sắc bén của Bước 06 bị vứt bỏ vào hư vô!
3. **Tại Khâu Tối Ưu (`optimize_agent` dòng 90–115 trong `decision_promotion.py`)**:
   - `optimize_agent` nhận một state rỗng không có ứng viên tinh chỉnh, bèn gọi lại `AlphaOptimizerEngine` $ightarrow$ gọi tiếp LLM Modeler một lần nữa ở Bước 07!
   - Modeler ở Bước 07 bị gọi vội vàng, nhồi hằng số `max(cap, 1000000.0)` làm nổ lỗi cú pháp compiler, sau đó hệ thống tốn tiếp 4 lần gọi `SyntaxRepairResponse` để vá lỗi, sinh ra 2 biến thể kém cỏi làm tụt Sharpe từ 0.64 về 0.35 và 0.16.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Bảo toàn Tuyệt đối `refined_candidates` vào Graph State
Trong `src/brain_research/graph/nodes/decision_nodes.py`:
- Khi `refined_candidates` được sinh ra bởi Modeler:
  - Nếu chuyển tiếp sang lộ trình tối ưu (`is_candidate_viable_for_opt`):
    - **BẮT BUỘC** lưu `refined_candidates` vào `candidate_batch` và `candidate_queue`.
    - Gán `candidate` bằng ứng viên tinh chỉnh hàng đầu (`refined_candidates[0]`).
    - Gắn cờ `next_candidate_queued = True` nếu có nhiều hơn 1 ứng viên.
    - **TUYỆT ĐỐI KHÔNG gán `candidate_batch = []` hay `candidate_queue = []`**.

### 2.2. Kế Thừa Ứng Viên Tinh Chỉnh Trong `optimize_agent` (Zero Redundant Invocation)
Trong `src/brain_research/graph/nodes/decision_promotion.py` và `src/brain_research/application/optimizer.py`:
- Khi `optimize_agent` chạy:
  - Kiểm tra xem `current.candidate_batch` hoặc `current.candidate_queue` đã có sẵn các ứng viên tinh chỉnh từ Modeler hay chưa.
  - **Nếu đã có sẵn ứng viên tinh chỉnh**: `AlphaOptimizerEngine` sử dụng trực tiếp các ứng viên này làm các biến thể thử nghiệm (Variants), **TUYỆT ĐỐI KHÔNG gọi lại LLM Modeler lần thứ hai**.
  - **Nếu chưa có ứng viên tinh chỉnh**: Chỉ khi đó mới kích hoạt Modeler sinh biến thể.

---

## 3. Tác động Hệ thống & Lợi ích (Impact & Benefits)

1. **Bảo toàn 100% Ý Tưởng Tinh Chỉnh**: Mạch suy luận của LLM không bị đứt gãy, các biểu thức kết hợp đa chiều sáng tạo được đưa thẳng vào mô phỏng thực tế.
2. **Tiết Kiệm Token & Giảm Độ Trễ**: Cắt giảm 50% số lượt gọi LLM Modeler và triệt tiêu các vòng lặp sửa lỗi cú pháp (`SyntaxRepairResponse`) không cần thiết.
3. **Thống Nhất Nguồn Chân Lý (Coherent Cognitive Flow)**: Xóa bỏ hoàn toàn tình trạng "ông nói gà, bà nói vịt" giữa `research_decision` và `optimize_agent`.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

- [ ] **Preservation**: Khi `decision_nodes` sinh `refined_candidates`, `output["candidate_batch"]` và `output["candidate_queue"]` không bị rỗng.
- [ ] **Single Modeler Invocation**: Trong cùng một chu kỳ ra quyết định, LLM Modeler chỉ được gọi đúng 1 lần duy nhất.
- [ ] **Test Coverage**: Viết unit test trong `tests/unit/test_preserve_refined_candidates_adr180.py` kiểm chứng việc bảo toàn và kế thừa ứng viên.
