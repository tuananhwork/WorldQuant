# Quyết định Kiến trúc 113: Loại Bỏ Hoàn Toàn Can Thiệp Biểu Thức Rank Tĩnh, Động Hóa Template Optimizer và Tái Nhắc LLM Thuần Túy (Eliminate Static Rank Injection, Dynamicize Optimizer Templates, and Enforce LLM Re-Prompting)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-26  
**Tác giả / Agent:** Lead Quantitative Architect & LLM Sovereignty Specialist  
**Mục tiêu:** Thực hiện chuẩn hóa triệt để 3 nguyên tắc bảo vệ quyền tự chủ biểu thức của LLM (100% LLM Formula Sovereignty):
1. **Loại bỏ `_rank_candidate_variant`:** Chấm dứt việc tự ý bọc `rank(...)` lên ứng viên LLM để chèn vào hàng đợi `candidate_queue`.
2. **Động hóa toàn diện Template trong Optimizer (`optimizer.py`):** Xóa bỏ các f-string cố định `subindustry` và `decay 4`, chuyển sang nhận diện động nhóm ngành (`sector`, `industry`, `subindustry`) và chu kỳ suy giảm (`decay`) thực tế của biểu thức.
3. **Thay thế Fallback Quy tắc bằng Re-prompting (`generation.py`):** Khi biểu thức LLM bị lỗi cú pháp hoặc trùng lặp cấu trúc, hệ thống tự động tái nhắc (Re-prompting) kèm phản hồi chẩn đoán (Diagnostic Feedback) thay vì tự chế công thức thô từ `_catalog_fallback_expressions`.

**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/98-ast-integrity-adaptive-rollback-and-topic-scaffolded-findings.md`
- `docs/decisions/111-robustness-candidate-immutability-and-dynamic-correlation-threshold.md`

**Phạm vi tác động:**
- `src/brain_research/graph/nodes/expression_nodes.py`
- `src/brain_research/application/optimizer.py`
- `src/brain_research/application/generation.py`
- `tests/unit/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua rà soát toàn diện mã nguồn theo các quy chuẩn của dự án, phát hiện 3 điểm can thiệp còn tồn đọng vi phạm nguyên tắc quyền tự chủ công thức của LLM:

1. **Can thiệp chèn biến thể Rank cơ học (`_rank_candidate_variant`):**
   Trong `expression_nodes.py`, mỗi khi LLM sinh ra ứng viên, hệ thống tự động chèn thêm một candidate `candidatepk-rank-...` bằng cách bọc `rank(candidate.expression)`. Điều này làm ô nhiễm hàng đợi ứng viên và lãng phí hạn ngạch mô phỏng cho các biến thể bọc chuỗi quy tắc.

2. **Cố định cứng Template trong Optimizer (`optimizer.py`):**
   Trong `generate_optimization_variants`, các biến thể tối ưu tỷ lệ tài chính và trung hòa bị ép cứng nhóm `subindustry` và chu kỳ `decay 4` (`f"ts_decay_linear(group_neutralize(group_rank({core_expr}, subindustry), subindustry), 4)"`). Điều này vô tình triệt tiêu chiều phân tích theo `sector` hoặc `industry` mà LLM đã dày công thiết kế trong biểu thức gốc.

3. **Fallback Quy tắc cơ học khi LLM bị lỗi (`_catalog_fallback_expressions`):**
   Khi toàn bộ biểu thức của batch LLM bị từ chối do trùng cấu trúc hoặc sai trường, `AlphaGenerator.generate` tự động gọi hàm quy tắc sinh ra các candidate `-fb-` (chia/nhân 2 trường thô) thay vì gửi phản hồi chẩn đoán để LLM tự khắc phục và sinh biểu thức mới có tính kinh tế lượng.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Loại bỏ Hoàn toàn việc Tự Chèn `_rank_candidate_variant`
- Xóa bỏ việc tự động gọi `_rank_candidate_variant` trong `_expression_agent` (`expression_nodes.py`).
- 100% các candidate đi vào `candidate_batch` và `candidate_queue` phải là sản phẩm trực tiếp từ LLM Provider, không chèn thêm bất kỳ wrapper phái sinh cơ học nào.

### 2.2. Động hóa Toàn diện Không Gian Biến Thể của Optimizer
- Nhận diện động nhóm ngành hiện có trong biểu thức (`_detect_group_call`) và chu kỳ suy giảm (`_find_smoothing_call`).
- Sinh các biến thể tối ưu tỷ lệ và trung hòa đa chiều theo các cấp độ phân nhóm (`sector`, `industry`, `subindustry`) và chu kỳ decay thích ứng với biểu thức ban đầu.

### 2.3. Chuyển Đổi Fallback Quy Tắc sang Cơ Chế Tái Nhắc LLM (LLM Re-prompting)
- Trong `AlphaGenerator.generate`, nếu toàn bộ biểu thức do LLM sinh ra bị loại bởi bộ lọc cú pháp, trùng lặp cấu trúc hoặc ngoài ngữ cảnh:
  - Hệ thống tự động kích hoạt vòng Re-prompting (tối đa 2 lần thử) với prompt bổ sung thông tin chẩn đoán: danh sách các biểu thức bị từ chối và lý do (Negative Constraints).
  - Loại bỏ việc tự động nạp các biểu thức thô từ `_catalog_fallback_expressions` vào luồng ứng viên chính.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Bảo đảm 100% tính nguyên bản và chủ quyền toán học của LLM.
  - Loại bỏ hoàn toàn các alpha rác mang tiền tố `-fb-` và `candidatepk-rank-`.
  - Tối ưu hóa triệt để ngân sách API và tăng tính đa dạng của không gian tìm kiếm.
- **Rủi ro & Biện pháp kiểm soát:**
  - Nếu LLM không thể sinh biểu thức hợp lệ sau khi re-prompting: Hệ thống sẽ fail-closed an toàn và chuyển sang giả thuyết tiếp theo trong hàng đợi mà không làm sập tiến trình run.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **No Rank Variant Injection:** `_expression_agent` không còn sinh ra các candidate có lineage `rank_variant` hay tiền tố `candidatepk-rank-`.
2. **Dynamic Optimizer Variants:** `generate_optimization_variants` bảo tồn nhóm ngành gốc (`sector`, `industry`, `subindustry`) của biểu thức đưa vào.
3. **Pure LLM Re-prompting:** Khi biểu thức ban đầu bị từ chối, `AlphaGenerator` thực hiện re-prompting LLM với negative constraints thay vì fallback sang rule-based.
4. **Unit Test Pass Rate:** 100% unit tests trong toàn bộ test suite tiếp tục chạy thành công.
