# Quyết định Kiến trúc 185: Ưu Tiên Nộp Bài Ứng Viên Vượt Ngưỡng và Chuẩn Hóa Tỷ Lệ Đạt Độ Bền Vững (Passed Candidate Promotion Priority & Robustness Pass Rate Parity)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Khắc phục triệt để ba điểm gãy logic nghiêm trọng phát hiện qua kiểm toán Trace `106b690e1f9f85caf490dd93a046fc1c` (nơi hệ thống đã tạo ra ứng viên đột phá `candidatepk-refine-d20dbc0c` đạt Sharpe 1.76, Fitness 1.04, Return 9.3%, Turnover 26.7%, 0 lỗi trên WorldQuant Brain nhưng vẫn không được nộp bài): (1) Phân định rạch ròi trạng thái `PASSED` (Sharpe >= 1.25, Fitness >= 1.00): Ứng viên đạt chuẩn phải được ưu tiên tuyệt đối đi thẳng vào `PROMOTE` để nộp bài, không bị ép đi tối ưu/đột biến (`MUTATE_CANDIDATE`) hay bị thay thế bởi ứng viên kém hơn; (2) Vô hiệu hóa bẫy dừng sớm ngớ ngẩn `early_stop_on_first_failure` trong `robustness_agent`, cho phép kiểm tra đầy đủ bộ biến thể tham số (decay 3, 5, 10, 20) và đánh giá theo tỷ lệ đạt chuẩn (`pass_rate >= 50%`); (3) Sửa lỗi thấu kính thời gian trong `generator.py` (truyền đúng cờ `is_pure_liquidity_topic` thay vì mặc định True chặn oan các trường BCTC của đề tài Fundamental).  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/180-eliminate-double-modeler-and-preserve-refined-candidates.md`
- `docs/decisions/184-direction-polarity-parity-and-anti-multiplicative-rank-collapse.md`
- Forensic trace audit `106b690e1f9f85caf490dd93a046fc1c` / Run `run-86fed37e-6875-4cb9-b5e7-87fbfb5251c1`
**Phạm vi tác động:**
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/graph/nodes/decision_promotion.py`
- `src/brain_research/application/generation/generator.py`
- `src/brain_research/application/robustness.py`
- `tests/unit/test_passed_candidate_promotion_adr185.py`

---

## 1. Bối cảnh & Điểm Gãy Kiểm Toán Thực Nghiệm (Forensic Evidence)

### 1.1. Hiện tượng kiểm toán từ Trace `106b690e1f9f85caf490dd93a046fc1c`
Hệ thống đã đạt đỉnh cao định lượng với ứng viên `candidatepk-refine-d20dbc0c`:
- **Sharpe**: `1.76`
- **Fitness**: `1.04`
- **Annualized Return**: `9.30%`
- **Turnover**: `26.68%`
- **Sàn WorldQuant Brain**: `Failed checks (0): []` (100% Pass)
- **Đánh giá nội bộ**: `verdict: "PASSED", passed: True`

Tuy nhiên, ứng viên này **KHÔNG ĐƯỢC NỘP BÀI** vì 3 logic sai lệch trong code:

1. **Bẫy "Tối ưu hóa cả ứng viên đã Đỗ 100%" trong `decision_nodes.py`**:
   - Dòng 1515: `if current.evaluation.passed or eval_sh >= 1.20 ...`
   - Toàn bộ khối lệnh này ép ứng viên vào `ExperimentDecision.MUTATE_CANDIDATE` với lý do `NEAR_PASS_OR_PASSED_CANDIDATE_ROUTE_TO_OPTIMIZER`.
   - Nguy hiểm hơn: Dòng 1553 thay thế con alpha VIP bằng phần tử đầu tiên của mảng `refined_candidates[0]` (con yếu nhất, Sharpe 1.06)! Con alpha đạt chuẩn bị đẩy sang hàng đợi.
2. **Bẫy Dừng Sớm Tại Biến Thể Đầu Tiên trong `robustness_agent`**:
   - Khi chạy test độ bền vững trên các biến thể lookback (3, 5, 10, 20 ngày), biến thể đầu tiên là `decay-3` đạt Sharpe 1.57, nhưng vì lookback 3 ngày quá ngắn nên Fitness đạt 0.97 (thiếu 0.03 để chạm 1.00).
   - Vì cờ `early_stop_on_first_failure = True`, hệ thống lập tức dừng cuộc chơi sau đúng 1 biến thể đầu tiên! Pass rate tính ra 0/1 = 0%, và loại bỏ con alpha xuất sắc.
3. **Chặn Oan Trường BCTC trong `generator.py`**:
   - Hàm `is_field_incompatible_with_short_horizon` tại dòng 344 của `generator.py` không truyền cờ `is_pure_liquidity_topic`, khiến cờ này nhận giá trị mặc định `True`.
   - Kết quả: Đề tài Fundamental Valuation có horizon 30 ngày bị coi như đề tài thanh khoản cao tần, cấm tiệt trường `cash_flow_from_operations` và làm vứt bỏ cả 4 biểu thức ở Iteration 1.

---

## 2. Quyết định Kiến trúc & Sửa Đổi Kỹ Thuật (Architectural Decisions)

### 2.1. Ưu Tiên Tuyệt Đối Cho Ứng Viên `PASSED` (`PROMOTE` Priority)
- Khi `current.evaluation.passed is True` (Sharpe >= 1.25, Fitness >= 1.00, 0 failed checks):
  - Quyết định phải là **`ExperimentDecision.PROMOTE`**.
  - Giữ nguyên `current.candidate` là chính ứng viên đã pass này, không thay thế bằng bất kỳ ứng viên nào khác.
  - Định tuyến thẳng sang `robustness_agent` $ightarrow$ `promotion_agent` $ightarrow$ `submit_preflight` $ightarrow$ `browser_submit`.
- Chỉ các ứng viên `NEAR_PASS` (ví dụ: Sharpe >= 1.20 hoặc Fitness >= 0.70 nhưng `passed is False`) mới được định tuyến sang `MUTATE_CANDIDATE` để tối ưu.

### 2.2. Vô Hiệu Hóa `early_stop_on_first_failure` trong Kiểm Tra Độ Bền Vững
- Đặt mặc định `early_stop_on_first_failure = False` trong `_robustness_agent` và `RobustnessService`.
- Cho phép chạy toàn bộ bộ biến thể (tối thiểu 3–4 biến thể lookback).
- Một alpha được coi là bền vững khi đạt tỷ lệ vượt ngưỡng `pass_rate >= 0.50` (ít nhất 50% biến thể tham số duy trì Sharpe và Fitness khả thi).

### 2.3. Truyền Đúng Cờ `is_pure_liquidity_topic` trong `generator.py`
- Tại `generator.py`, truyền rõ ràng `is_pure_liquidity_topic = is_pure_liq` dựa trên topic và categories của hypothesis.
- Không cấm đoán các trường BCTC đối với đề tài Fundamental hay khi DataCartographer đã lựa chọn có chủ đích.

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

- [ ] Ứng viên đạt `evaluation.passed is True` được cấp quyết định `PROMOTE` và bảo toàn danh tính 100%.
- [ ] `robustness_agent` chạy đầy đủ các biến thể tham số mà không bị ngắt ngang ở biến thể đầu tiên.
- [ ] `generator.py` không loại bỏ các trường BCTC hợp lệ trong đề tài Fundamental.
- [ ] 100% unit tests liên quan đạt PASSED.
- [ ] Linter `ruff` đạt 0 lỗi, 0 cảnh báo.
