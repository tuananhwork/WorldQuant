# Kế hoạch Triển khai: Phễu Lọc Phân Cấp và Truy Xuất Lai Ghép Data Fields

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-08  
**Tác giả:** WorldQuant Brain Alpha Engineering Agent  
**Tham chiếu:** `docs/specs/worldquant-brain-hierarchical-data-field-retrieval.md`

---

## Các Giai đoạn Thực hiện (Phases)

### Giai đoạn 1: Mở rộng Data Models & Catalog Parser
- Cập nhật `CatalogField` trong `src/brain_research/domain/alpha.py` để hỗ trợ metadata phân cấp (`dataset_id`, `subcategory`, `region`, `universe`, `delay`, `coverage`, `is_licensed`).
- Cập nhật parser trong `src/brain_research/adapters/direct_api.py` và `src/brain_research/adapters/catalog_sync.py` để trích xuất các trường phân cấp từ API payload.

### Giai đoạn 2: Nâng cấp `retrieve_semantic_fields` với Lọc Phân Cấp & Hybrid Ranking
- Cập nhật `src/brain_research/application/context_compiler.py`:
  - Thêm bộ lọc phân cấp (Hard Gate: `region`, `delay`, `universe`, `min_coverage`).
  - Hỗ trợ `target_keywords` và `target_categories`.
  - Tích hợp Hybrid Semantic + BM25 ranking.

### Giai đoạn 3: Tích hợp vào `_hypothesis_agent` & `_expression_agent`
- Mở rộng `ActiveHypothesisModel` trong `src/brain_research/graph/autonomous.py` để LLM sinh `target_categories` và `target_field_keywords`.
- Truyền `target_categories` và `target_field_keywords` từ `current_hypothesis` vào `generator.generate()` -> `_select_prompt_fields()`.

### Giai đoạn 4: Viết Unit Tests Toàn Diện & Kiểm Tra Hệ Thống
- Viết test suite mới `tests/unit/test_hierarchical_field_retrieval.py` kiểm tra:
  - Lọc cứng Region, Delay, Universe, Coverage.
  - Xếp hạng theo Target Keywords do LLM sinh.
  - Khử trùng lặp họ chỉ số và bảo tồn trường Group.
- Chạy toàn bộ unit test suite (`pytest`, `mypy`, `ruff`).

### Giai đoạn 5: Chạy Thử Nghiệm Luồng Thực Tế (Live Pipeline Run & Simulation)
- Chạy quy trình nghiên cứu tự động thực tế, sinh biểu thức từ hybrid field retrieval, gọi LLM, thực hiện mô phỏng trên WorldQuant Brain và nộp alpha chuẩn.
