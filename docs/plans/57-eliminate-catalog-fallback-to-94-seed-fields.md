# Kế hoạch 57: Loại bỏ Hoàn toàn Cơ chế Fallback về Catalog 94 Fields

**Trạng thái:** IN_PROGRESS  
**Ngày cập nhật:** 2026-09-13  
**Mục tiêu:** Cập nhật hạ tầng nạp catalog để loại bỏ triệt để fallback về 94 seed fields. Đảm bảo toàn bộ hệ thống (Graph, Service, Context Compiler, Vector Store) luôn chạy trên toàn bộ 4.367 fields của WorldQuant Brain.  

**Tác giả / Agent:** Prime Agent  

---

## Các Bước Triển khai (TDD Cycle)

### Bước 1: Red (Viết Unit Tests Trước)
- Tạo file test `tests/unit/test_eliminate_catalog_fallback.py`.
- Kiểm tra xem `default_catalog()` và `_load_default_catalog()` có trả về 4.367 fields từ snapshot hay không.

### Bước 2: Green (Cập nhật Implementation trong `src/brain_research/`)
1. **`src/brain_research/domain/alpha.py`**:
   - Cập nhật `default_catalog()` để nạp từ `catalog_snapshot.json` / `BrainDirectApiAdapter.read_catalog()` khi tồn tại.
   - Thêm cache bộ nhớ để không bị đọc lại disk nhiều lần.
2. **`src/brain_research/adapters/vector_store.py`**:
   - Cập nhật `_load_default_catalog()` ưu tiên đọc `catalog_snapshot.json` để trả về đủ 4.367 fields cho Qdrant index.
3. **`src/brain_research/application/service.py` & `src/brain_research/graph/autonomous.py`**:
   - Đảm bảo `read_catalog()` luôn nạp 4.367 fields vào `state.catalog`.

### Bước 3: Refactor & Validation
- Chạy toàn bộ pytest suite để đảm bảo không bị lỗi regression.
- Kiểm tra số lượng fields trong `Qdrant Vector Store`.

---
