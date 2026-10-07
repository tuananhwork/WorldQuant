# Quyết định Kiến trúc 178: Bãi bỏ Hoàn toàn So khớp Từ khóa Thô, Triệt tiêu Đệm Rác Bảng Chữ Cái và Áp Dụng Hạn Ngạch Đa Dạng Cấp Dataset (Eliminate Keyword Priority, Zero Alphabet Remainder & Enforce Scalable Dataset-Level Quota)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Giải quyết triệt để vấn đề "nhiễm độc context" và spam trường dữ liệu một vendor (điển hình: 31/50 trường bắt đầu bằng `anl4_` chiếm 62% context trong Observation `d4785765b4fa0ea9`): (1) Bãi bỏ hoàn toàn cơ chế so khớp từ khóa thô (`Keyword Priority`) và logic duyệt vét tuần tự bảng chữ cái A-Z (`Alphabetical Regular Remainder`); (2) Triệt tiêu hoàn toàn việc nạp thêm trường "đại diện" đại trà khi tập tìm kiếm ngữ nghĩa cạn kiệt (Truncate at Empty / Quality over Quantity); (3) Thiết lập Hạn ngạch Đa dạng Cấp Dataset chuẩn mực và mở rộng vô hạn (`Dataset-Level Diversity Quota`, tối đa 4 trường/dataset dựa trên `field.dataset_id`).  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/173-decoupled-research-manager-dataset-sampler-and-planner-pass-through.md`
- `docs/decisions/175-eliminate-legacy-field-truncation-and-enforce-vfr-primacy.md`
- Trace audit `cf1ecd273b4d94390c4cbabe97dd4d09` / Observation `d4785765b4fa0ea9`
**Phạm vi tác động:**
- `src/brain_research/agents/alpha/fields.py`
- `tests/unit/test_dataset_quota_and_thematic_fields_adr178.py`

---

## 1. Bối cảnh & Vấn đề Thực Tế (Context & Empirical Evidence)

### 1.1. Hiện tượng "Nhiễm độc Context" phát hiện qua Observation `d4785765b4fa0ea9`
Tại span `llm:AlphaRefinementResponse` trong trace `cf1ecd273b4d94390c4cbabe97dd4d09`, danh sách `thematic_fields` gồm 50 trường gửi cho LLM chứa tới **31 trường bắt đầu bằng `anl4_`** (tương đương 62% dung lượng context).

### 1.2. Cơ chế Điểm Gãy trong `src/brain_research/agents/alpha/fields.py`
1. **Bẫy so khớp từ khóa chuỗi thô (`target_kws` Substring Match)**:
   - Khi giả thuyết chứa các từ thông dụng như `"analyst"`, `"earnings"`, code thực hiện quét `any(kw in name.lower() for kw in target_kws)`.
   - Kết quả: Hàng loạt biến thể phụ trợ (high, low, number, median, spe, ptp...) của cùng một dataset `analyst4` đều bị coi là "khớp".
2. **Cơ chế xả rác theo bảng chữ cái A-Z (`regular` Alphabetical Dumping)**:
   - Khi các trường ngữ nghĩa ưu tiên chỉ có 13–19 trường, code cố nhồi nhét cho đủ `max_fields = 50` bằng cách duyệt danh mục 4,367 trường từ đầu bảng chữ cái A-Z (`actual_...`, `adj_...`, `adv20`, rồi đến hàng trăm trường `anl4_...`).
   - Việc "nạp thêm cho đủ số lượng" đã biến context thành bãi rác chứa các trường không liên quan đến giả thuyết.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Bãi bỏ Hoàn toàn Cơ chế Keyword Priority và Alphabetical Remainder
- **Xóa bỏ 100%** logic quét substring `target_kws` trong `_resolve_thematic_fields()`.
- **Xóa bỏ 100%** danh sách `regular` (không còn duyệt A-Z để bù cho đủ 50 trường).
- **Nguyên tắc "Truncate at Empty"**: Nếu Vector RAG và Hợp đồng Cấp phát chỉ tìm được 12 hoặc 18 trường thực sự có liên quan ngữ nghĩa tới bài toán, hệ thống trả về đúng 12 hoặc 18 trường. Tuyệt đối không nạp thêm bất kỳ trường đại trà nào.

### 2.2. Áp dụng Hạn Ngạch Đa Dạng Cấp Dataset Mở Rộng Vô Hạn (Dataset-Level Diversity Quota)
- Sử dụng trực tiếp thuộc tính chuẩn `field.dataset_id` từ `CatalogField` (hoặc fallback về category/vendor namespace nếu `dataset_id` chưa được gắn).
- **Hạn ngạch trần cứng**: Mỗi `dataset_id` được phép đóng góp **tối đa `MAX_FIELDS_PER_DATASET = 4` trường**.
- Khi một dataset đã đạt đủ 4 trường, toàn bộ các trường tiếp theo thuộc dataset đó sẽ bị bỏ qua, nhường chỗ cho các dataset độc bản khác.
- **Tính Scalable**: Cơ chế này hoàn toàn độc lập với tên tiền tố (không hardcode `anl4_`), tự động tương thích và mở rộng trơn tru khi tài khoản bổ sung hàng trăm dataset mới với 100,000+ trường trong tương lai.

---

## 3. Tác động Hệ thống & Lợi ích (Impact & Benefits)

1. **Thanh lọc 100% Context**: LLM không còn bị ảo giác bởi hàng chục trường trùng lặp của cùng một vendor.
2. **Đa dạng hóa Khai phá (True Cross-Dataset Exploration)**: Ép các slot trường phân bổ đều qua các dataset khác nhau (Footnotes, Fundamentals, Options, Price-Volume, Systematic Risk).
3. **Tiết kiệm Token & Tập trung Chú ý (Attention Efficiency)**: Context ngắn gọn, chất lượng cao, đúng trọng tâm giả thuyết kinh tế.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

- [ ] **No Alphabet Dumping**: `_resolve_thematic_fields()` không còn chứa logic duyệt `regular` theo thứ tự A-Z.
- [ ] **No Substring Keyword Matching**: Xóa bỏ `target_kws` substring scanning.
- [ ] **Dataset Quota Enforced**: Không một dataset ID nào có nhiều hơn 4 trường trong `thematic_fields`.
- [ ] **Truncate at Empty**: Khi tập vector/semantic fields có $N < 50$ trường, trả về đúng $N$ trường, không cố đệm rác cho đủ 50.
- [ ] **Test Coverage**: Viết bộ kiểm thử toàn diện `tests/unit/test_dataset_quota_and_thematic_fields_adr178.py` xác nhận hạn ngạch và tính mở rộng.
