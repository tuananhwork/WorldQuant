# Kế Hoạch Triển Khai: Thanh Lọc Toàn Diện Di Sản FactorTheme và Bảng Ánh Xạ Tĩnh (ADR-201)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-08  
**Mục tiêu:** Kế hoạch hành động chi tiết từng file để xóa bỏ 100% các từ điển ánh xạ cứng và logic hạn chế theo theme còn tồn đọng trong codebase.  
**Nguồn tham chiếu:**  
- docs/dev_rules/AI_DOCUMENT_RULES.md  
- docs/dev_rules/CLAUDE.md  
- docs/decisions/201-complete-purge-of-factor-theme-and-hardcoded-thematic-residue.md  

**Phạm vi:** 17 files trong `src/brain_research/`  

---

## Các Bước Triển Khai Cụ Thể

### Bước 1: Xóa `TOPIC_CLUSTERS` và `THEME_CATEGORY_MAPPING` (`catalog_data.py`)
- Xóa hai dict tĩnh khỏi `src/brain_research/domain/catalog_data.py`.
- Cập nhật các hàm phụ thuộc trong `context_compiler.py`, `formatting.py`, `hypothesis_contract.py` để đọc category động từ `BrainCatalog`.

### Bước 2: Tái cấu trúc `ResearchOpportunityEngine` (`manager.py`)
- Xóa `theme_category_map`.
- Thay đổi vòng lặp: duyệt trực tiếp qua các `datasets` được tải từ `self._sampler.load_datasets()` và danh mục thực tế của catalog.
- Loại bỏ fallback `DEFAULT_THEME_CYCLE` và sửa `ThemeSelector`.

### Bước 3: Dỡ bỏ bộ lọc chặn Fundamental Fields (`context_compiler.py`)
- Xóa logic `is_pure_liquidity_topic` chặn các trường Fundamental trong `is_field_incompatible_with_short_horizon`.
- Cho phép mọi trường hợp lệ từ catalog tham gia vào việc xây dựng prompt.

### Bước 4: Chuyển đổi truy vấn arXiv / FRED động (`thematic_research.py`)
- Xóa các dict `THEME_ARXIV_QUERIES`, `THEME_FRED_SERIES`, `THEME_DIVERSE_SOURCES`.
- Thay thế bằng hàm sinh truy vấn động dựa trên từ khóa thực tế của giả thuyết kinh tế (`target_field_keywords`).

### Bước 5: Xóa `target_cats_map` (`planner.py`)
- Xóa từ điển `target_cats_map` ép về Price/Volume.

### Bước 6: Khử Fallback `FactorTheme.PRICE_MOMENTUM_REVERSAL`
- Rà soát và chuyển đổi trong `research_agent.py`, `persistence_nodes.py`, `memory.py`.

### Bước 7: Kiểm Thử Toàn Diện & Chứng Minh Bằng Chứng
- Chạy unit tests TDD.
- Quét regex xác nhận 0 residual matches của các bảng ánh xạ tĩnh.
- Chạy `ruff check` và `python -m compileall`.
