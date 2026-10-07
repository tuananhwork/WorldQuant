# Kế hoạch Triển khai: Bộ Nhớ Bão Hòa Nhân Tố Xuyên Vòng Lặp & Bản Đồ Khám Phá Thực Nghiệm (ADR-177)

**Trạng thái:** DRAFT  
**Ngày tạo:** 2026-10-07  
**Tác giả:** Lead Quantitative Systems Architect  
**Mục tiêu:** Khắc phục triệt để Nguyên nhân 3 (Ngữ cảnh bị cô lập / Zero-Memory Horizon Isolation): Triệt tiêu việc LLM liên tục xào xáo lại các biến thể nhỏ của các cụm trường đã thất bại; xây dựng cơ chế thống kê và phản hồi khách quan về các cụm nhân tố bão hòa (`Saturated Field Combinations`) và cụm nhân tố tinh hoa (`High-Performance Anchor Combinations`) vào prompt của LLM theo chuẩn 100% Pure LLM.  
**Tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/177-cross-iteration-factor-saturation-and-exhaustion-memory.md`
**Phạm vi thay đổi:**
- `src/brain_research/application/generation/feedback.py`
- `src/brain_research/application/generation/generator.py`
- `tests/unit/test_exhaustion_memory_adr177.py` (NEW)

---

## I. Phân tích Hiện trạng & Yêu cầu Kỹ thuật

### 1. Hiện trạng
- Trong `feedback.py` (`_build_prior_feedback`), lịch sử mô phỏng chỉ giữ lại đúng 2 lượt gần nhất (`len(formatted_lines) >= 2: break`).
- Biểu thức trong dòng phản hồi bị giấu kín tên trường: `"(Prior signal in this theme)"`.
- LLM không có góc nhìn vĩ mô về toàn bộ 10-30 lượt chạy trước đó: không biết cụm trường nào đã thử nghiệm 5-10 lần mà không hiệu quả. Do đó, LLM bị "mất trí nhớ", liên tục lặp lại các biến thể của cùng một cụm trường bế tắc (như `volume / adv20` trừ `parkinson_volatility`).

### 2. Yêu cầu Cải tiến theo Chuẩn 100% Pure LLM
- Tuyệt đối không can thiệp code Python vào công thức.
- Không đưa ra lời khuyên mớm bài hay cấm đoán cảm tính.
- Cung cấp **Bản đồ Thống kê Thực nghiệm Khách quan (Empirical Field-Pair Saturation Map)**:
  1. **Cụm trường Bão hòa (Saturated Field Combinations)**: Các bộ trường đã thử $ge 3$ lần với Sharpe cao nhất $< 0.40$.
  2. **Cụm trường Neo Tinh hoa (High-Performance Anchor Combinations)**: Các bộ trường đã đạt Sharpe $ge 1.00$ kèm theo lợi nhuận thực tế và margin.
  3. **Trường dữ liệu chưa khám phá (Under-Explored Mapped Fields)**: Các trường được phân bổ trong hợp đồng nhưng chưa từng xuất hiện trong biểu thức nào.
  4. **Hiển thị rõ các trường tham gia trong phản hồi thất bại**: Thay vì `"(Prior signal in this theme)"`, hiển thị `"(Prior signal using fields: [f1, f2, f3])"`.

---

## II. Kế hoạch Thực hiện Tuần tự (Phased Plan)

### Phase 1: Xây dựng Module Phân tích Cụm Trường Thực nghiệm (`feedback.py`)
1. Viết hàm trích xuất các trường dữ liệu thực tế được sử dụng trong mỗi biểu thức:
   `extract_expression_field_tokens(expression: str) -> list[str]`.
2. Viết hàm tổng hợp thống kê cụm trường qua toàn bộ `prior_experiments`:
   `analyze_field_cluster_exhaustion(prior_experiments: Sequence[Any], active_fields: Sequence[str]) -> FieldClusterAnalysis`:
   - Phân loại các cụm trường thành:
     * `saturated_clusters`: Đã thử $ge 3$ lần, Best Sharpe $< 0.40$.
     * `elite_anchors`: Best Sharpe $ge 1.00$.
     * `unexplored_fields`: Trường có trong danh mục được cấp nhưng chưa từng được đưa vào biểu thức nào.
3. Viết hàm định dạng khối thông tin khách quan cho prompt:
   `_build_field_exhaustion_feedback(analysis: FieldClusterAnalysis) -> str`.

### Phase 2: Nâng cấp Phản hồi Đơn Biểu thức (`_format_compact_experiment_feedback`)
- Trích xuất danh sách trường thực tế của biểu thức và hiển thị trong dòng phản hồi:
  `(Prior signal using fields: [field_a, field_b])` thay vì chuỗi chung chung `"(Prior signal in this theme)"`.

### Phase 3: Tích hợp vào Quy trình Sinh Alpha (`generator.py`)
- Trong `generate()`, gọi `_build_field_exhaustion_feedback` và ghép khối `EMPIRICAL FIELD-PAIR EXPLORATION & SATURATION MAP` vào prompt gửi cho LLM.

### Phase 4: Kiểm chứng & Đo lường (TDD & Full Verification)
- Viết bộ test `tests/unit/test_exhaustion_memory_adr177.py` kiểm chứng:
  * Trích xuất và phân loại cụm trường bão hòa chính xác.
  * Nhận diện đúng cụm anchor tinh hoa (Sharpe 1.10).
  * 100% tuân thủ `lint_prompt_compliance` (không chứa sample alpha, không chứa tiếng Việt).
- Chạy toàn bộ test suite để bảo đảm zero regression.

---

## III. Tiêu chí Hoàn thành (Success Criteria)

- [ ] Toàn bộ code viết bằng chuẩn mực cao, ngắn gọn, không speculative abstractions.
- [ ] 100% tiếng Anh trong prompt strings.
- [ ] Test `test_exhaustion_memory_adr177.py` đạt 100% GREEN.
- [ ] Không có bất kỳ regression nào trong test suite hiện tại.
