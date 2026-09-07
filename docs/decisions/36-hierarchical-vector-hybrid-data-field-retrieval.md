# Quyết định 36: Kiến Trúc Phễu Lọc Phân Cấp và Truy Xuất Lai Ghép (Vector + BM25) cho Data Fields

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-08  
**Tác giả:** WorldQuant Brain Alpha Engineering Agent  
**Tham chiếu:**
- Probe thực tế live API WorldQuant: `/data-fields`, `/data-sets`, `/data-categories`
- Quyết định 02: `docs/decisions/worldquant-brain-hybrid-data-catalog.md`
- Quyết định 33: `docs/decisions/worldquant-brain-dual-band-research-and-memory-sanitization.md`
- Quyết định 35: `docs/decisions/35-fix-pipeline-feedback-contract-and-hypothesis-propagation.md`

---

## 1. Bối cảnh & Bằng chứng Thực tế (Grounded Facts)

Qua thực nghiệm probe trực tiếp trên WorldQuant BRAIN API (`https://api.worldquantbrain.com`), hệ thống ghi nhận các sự thật sau:
1. **Cấu trúc phân cấp dữ liệu thực tế của WorldQuant Brain:**
   - `/data-categories`: Cung cấp cấu trúc 2 tầng `Category` -> `children (Subcategories)`. Ví dụ: `analyst` -> `analyst-analyst-estimates`; `fundamental` -> `fundamental-fundamental-data`, `fundamental-footnotes`; `model` -> `model-risk-models`, `model-valuation-models`.
   - `/data-sets`: Trả về 84 datasets (trong phân vùng USA / Delay 1 / Equity), mỗi dataset chứa `id`, `name`, `description` chi tiết, `category`, `subcategory`, `coverage`, `fieldCount`, v.v.
   - `/data-fields`: Yêu cầu bắt buộc 4 tham số: `region`, `delay`, `universe`, `instrumentType`. Mỗi field trả về có schema đầy đủ gồm:
     `id`, `description`, `dataset: {id, name}`, `category: {id, name}`, `subcategory: {id, name}`, `region`, `delay`, `universe`, `type` (`MATRIX` / `VECTOR` / `GROUP`), `coverage`.
2. **Hạn chế của cơ chế chọn trường phẳng (Flat scan) hiện tại:**
   - Quét phẳng duyệt tuyến tính toàn bộ trường trong RAM; khi mở rộng lên Consultant (>100.000 trường trên toàn cầu), việc tokenize và tính BM25 tốn 1–3s mỗi lần gọi LLM.
   - Rủi ro chọn nhầm Region, Delay hoặc Universe khác biệt (dẫn tới lỗi mô phỏng hoặc look-ahead bias).
   - Bỏ sót các alternative data field có ý nghĩa kinh tế phù hợp nhưng đặt tên theo mã viết tắt của vendor mà BM25 từ khóa không khớp được.

---

## 2. Quyết định Kiến trúc (Architectural Decisions)

### 2.1. Phân vùng Metadata & Lọc Cứng (Partitioned Hard Metadata Gate)
- Lưu trữ đầy đủ metadata phân cấp của trường: `dataset_id`, `category`, `subcategory`, `region`, `delay`, `universe`, `coverage`, `type`.
- Khi nghiên cứu cho một môi trường (ví dụ: `region=USA`, `delay=1`, `universe=TOP3000`), **Tầng 1 (Hard Gate)** tự động lọc chỉ giữ lại các trường có:
  - `region in (settings.region, "GLO")`
  - `delay == settings.delay`
  - `coverage >= settings.min_field_coverage` (mặc định `0.30`)
  - `is_licensed == True` (không bị đánh dấu chặn 403)

### 2.2. Sinh Keywords Có Cấu Trúc từ Giả Thuyết (Structured Hypothesis Keywords)
- Nâng cấp schema của `_hypothesis_agent` (`ActiveHypothesisModel`):
  - Bổ sung `target_categories: list[str]`: 2–3 nhóm danh mục dữ liệu mục tiêu.
  - Bổ sung `target_field_keywords: list[str]`: 5–8 từ khóa/proxy tài chính định lượng phục vụ tìm kiếm.

### 2.3. Truy Xuất Lai Ghép Vector + BM25 (Hybrid Semantic Retrieval)
- Sử dụng mô hình embedding cục bộ gọn nhẹ hoặc TF-IDF / Hashed Semantic Projection kết hợp BM25 (hoặc cosine similarity trên pre-computed field embeddings).
- Tính điểm lai ghép theo công thức Reciprocal Rank Fusion (RRF):
  $$\text{RRF}(f) = \frac{1}{60 + \text{Rank}_{\text{Vector}}(f)} + \frac{1}{60 + \text{Rank}_{\text{BM25}}(f)}$$
- Áp dụng khử trùng lặp họ chỉ số (`_metric_stem`) để ngăn chặn metric crowding.
- Luôn bảo tồn quota tối thiểu: 2 trường phân nhóm (`subindustry`, `sector`), 2-3 trường Price/Volume cốt lõi, và 10-15 trường từ semantic hybrid ranking.

### 2.4. Vòng Phản Hồi Mô Phỏng Đóng (Closed-Loop Simulation Feedback)
- Nếu simulation trả về lỗi trường không tồn tại, sai delay hoặc không có quyền (403), hệ thống tự động lưu vào blacklist cục bộ để loại bỏ trường này ở các vòng lặp tiếp theo.

---

## 3. Tiêu chí Chấp nhận (Acceptance Criteria)
1. Schema `CatalogField` chứa đầy đủ `dataset_id`, `category`, `subcategory`, `region`, `delay`, `universe`, `coverage`.
2. Hàm lọc `retrieve_semantic_fields` hỗ trợ lọc cứng `region`, `delay`, `universe`, `min_coverage`.
3. `_hypothesis_agent` trả về `target_field_keywords` và truyền thành công tới bộ lọc trường.
4. Bộ kiểm thử đơn vị đạt 100% PASS cho toàn bộ logic lọc phân cấp và truy xuất lai ghép.
5. Chạy thử nghiệm luồng nghiên cứu tạo được alpha hợp lệ, gọi LLM, truy xuất đúng data fields, chạy mô phỏng thành công trên WorldQuant BRAIN.
