# Quyết định 57: Loại bỏ Hoàn toàn Cơ chế Fallback về Catalog 94 Fields và Nạp Toàn bộ 4.367 Fields từ Snapshot/API

**Trạng thái:** DECIDED  
**Ngày cập nhật:** 2026-09-13  
**Mục tiêu:** Loại bỏ hoàn toàn bẫy thu hẹp catalog (94 seed fields) trên toàn bộ hệ thống. Đảm bảo `default_catalog()`, `BrainDirectApiAdapter.read_catalog()`, và `_load_default_catalog()` của Qdrant Vector Store luôn ưu tiên nạp đầy đủ **4.367 fields** từ `.local/artifacts/catalog_snapshot.json` hoặc Live API.  

**Nguồn tham chiếu:**
- `docs/decisions/worldquant-brain-hybrid-data-catalog.md`
- `docs/decisions/44-catalog-field-expansion-and-formula-debiasing.md`
- `docs/decisions/README.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`

**Assumptions:**
- Tệp snapshot `.local/artifacts/catalog_snapshot.json` chứa 4.367 fields luôn có sẵn trên môi trường thực thi hoặc được tự động tạo bởi `catalog sync`.
- Việc đưa 4.367 fields vào `BrainCatalog` mở rộng không gian tìm kiếm RAG Vector Store, loại bỏ triệt để bẫy lặp 94 trường seed.

**Phạm vi thay đổi:**
- `src/brain_research/domain/alpha.py`: Cập nhật `default_catalog()` tự động nạp từ `catalog_snapshot.json` / Live API nếu có sẵn.
- `src/brain_research/adapters/vector_store.py`: Cập nhật `_load_default_catalog()` nạp toàn bộ 4.367 fields vào Qdrant Vector Index.
- `src/brain_research/application/service.py` & `src/brain_research/graph/autonomous.py`: Đảm bảo `state.catalog` luôn giữ bản thể đầy đủ 4.367 fields khi khởi tạo run.

**Tiêu chí nghiệm thu (Acceptance Criteria):**
1. `default_catalog()` trả về `BrainCatalog` chứa đủ **4.367 fields** khi tệp `.local/artifacts/catalog_snapshot.json` tồn tại.
2. `vector_store.index_catalog_datafields()` lập chỉ mục cho đủ **4.367 fields** vào Qdrant.
3. Không có bất kỳ node nào trong graph bị fallback vô điều kiện về 94 seed fields.
4. Tất cả các unit tests liên quan đến catalog đều vượt qua (100% pass rate).

---
