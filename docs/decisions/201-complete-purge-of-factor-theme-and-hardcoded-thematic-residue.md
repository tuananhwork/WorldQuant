# Quyết định Kiến trúc 201: Thanh Lọc Toàn Diện Di Sản FactorTheme và Xóa Bỏ Toàn Bộ Bảng Ánh Xạ Tĩnh Trong Hệ Thống (Complete Purge of FactorTheme Legacy and Static Thematic Mappings)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-08  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Xóa bỏ triệt để và dứt điểm 100% tàn dư của `FactorTheme` và các bảng từ điển ánh xạ cứng (`TOPIC_CLUSTERS`, `THEME_CATEGORY_MAPPING`, `theme_category_map`, `target_cats_map`, `THEME_ARXIV_QUERIES`, `THEME_FRED_SERIES`, `THEME_DIVERSE_SOURCES`, `DEFAULT_THEME_CYCLE`) xuyên suốt 17 files trong codebase: (1) Chuyển đổi `ResearchOpportunityEngine` sang cơ chế 100% Dataset-Driven trực tiếp từ 14 datasets thực tế và catalog 4,367 datafields; (2) Dỡ bỏ hoàn toàn logic thanh trừng trường Fundamental (`is_pure_liquidity_topic` / `is_quarterly_or_fundamental_field`) trong `context_compiler.py`; (3) Giải phóng hoàn toàn `DataCartographerAgent` và `ExpressionAgent` để khám phá tự do 100% không gian dữ liệu không bị kìm kẹp bởi bất kỳ chiếc hộp 7 theme cổ điển nào; (4) Cung cấp bằng chứng kiểm toán regex trên toàn bộ codebase chứng minh không còn bất kỳ điểm nghẽn hay fallback cứng nào tồn tại.  

**Nguồn tham chiếu:**  
- docs/dev_rules/AI_DOCUMENT_RULES.md  
- docs/dev_rules/CLAUDE.md  
- docs/decisions/187-eliminate-rigid-factor-theme-rotation-and-enforce-pure-data-driven-exploration.md  
- docs/decisions/200-eliminate-rigid-theme-legacy-and-enforce-multi-domain-data-exploration.md  
- Báo cáo kiểm toán 17 files tồn đọng di sản theme.  

**Phạm vi tác động:**  
- `src/brain_research/domain/catalog_data.py`  
- `src/brain_research/application/manager.py`  
- `src/brain_research/application/context_compiler.py`  
- `src/brain_research/application/planner.py`  
- `src/brain_research/application/thematic_research.py`  
- `src/brain_research/agents/research_agent.py`  
- `src/brain_research/graph/nodes/persistence_nodes.py`  
- `src/brain_research/domain/memory.py`  
- `src/brain_research/domain/cartography.py`  
- `tests/`  

---

## 1. Bối cảnh & Lý do Cần Thanh Lọc Toàn Diện (Context & Root Cause)

Kiểm toán hệ thống phát hiện mặc dù các ADR trước đây (ADR-173, ADR-187, ADR-200) đã chủ trương loại bỏ theme cứng, nhưng mới chỉ can thiệp ở tầng ngọn (`service.py`). Bên dưới vẫn tồn tại một mạng lưới **17 files** cắm rễ chằng chịt các bảng tra cứu tĩnh:
1. **`TOPIC_CLUSTERS` & `THEME_CATEGORY_MAPPING` trong `catalog_data.py`:** Nhồi nhét các trường `close`, `volume`, `adv20` vào mọi đề tài.
2. **`theme_category_map` trong `manager.py`:** Chỉ lặp qua 6 theme và chỉ định hướng về 4 nhóm dữ liệu (`pv`, `fundamental`, `analyst`, `option`), bỏ quên hoàn toàn các dataset thay thế (Alternative Data).
3. **`target_cats_map` trong `planner.py`:** Ép buộc mọi cơ hội không có category về `PRICE_VOLUME`.
4. **`THEME_ARXIV_QUERIES` trong `thematic_research.py`:** Ép toàn bộ bài báo khoa học về 7 truy vấn cứng.
5. **Cơ chế thanh trừng trường Fundamental trong `context_compiler.py`:** Tự ý xóa bỏ các trường báo cáo tài chính khi chủ đề dính chữ "liquidity" hoặc "price".

Toàn bộ mạng lưới này đã tạo ra một cái bẫy tự khóa khiến LLM liên tục lặp lại các công thức Price Reversal và gây trùng tương quan tự thân (> 0.70) với các alpha cũ.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### A. Xóa Bỏ Hoàn Toàn Các Bảng Ánh Xạ Tĩnh
1. **Xóa `TOPIC_CLUSTERS` và `THEME_CATEGORY_MAPPING`:**
   - Trong `src/brain_research/domain/catalog_data.py`: Khai tử hoàn toàn hai từ điển này.
   - Các hàm tìm trường theo danh mục chuyển sang đọc trực tiếp từ danh mục thực tế của `BrainCatalog` (4,367 trường).
2. **Xóa `theme_category_map` và Tái Cấu Trúc `ResearchOpportunityEngine`:**
   - Trong `src/brain_research/application/manager.py`: Thay vì lặp qua `theme_category_map`, `discover_and_rank()` lặp trực tiếp qua danh sách tất cả các datasets độc bản (`datasets = self._sampler.load_datasets()`) và danh mục thực tế của catalog.
   - Mỗi cơ hội nghiên cứu được tạo ra trực tiếp từ dataset ID và danh mục của catalog đó, không thông qua giỏ trung gian nào.
3. **Xóa `target_cats_map` trong `planner.py`:**
   - `opp_cats` được lấy trực tiếp từ `opportunity.target_categories` hoặc đọc từ danh mục dữ liệu của dataset phân bổ.
4. **Xóa `THEME_ARXIV_QUERIES` & Từ Điển Tĩnh trong `thematic_research.py`:**
   - Xây dựng truy vấn arXiv và FRED động 100% dựa trên từ khóa thực tế của giả thuyết kinh tế và tên trường dữ liệu (`target_field_keywords`), chấm dứt việc đọc từ các bảng hardcode.

### B. Dỡ Bỏ Logic Thanh Trừng Dữ Liệu Trong `context_compiler.py`
- Xóa bỏ việc kiểm tra `is_pure_liquidity_topic` chặn trường Fundamental. Cho phép kết hợp tự do giữa dữ liệu biến động giá ngắn hạn và dữ liệu kế toán/ước tính dài hạn.

### C. Khử Toàn Bộ Điểm Fallback `FactorTheme.PRICE_MOMENTUM_REVERSAL`
- Trong `thematic_research.py`, `research_agent.py`, `persistence_nodes.py`, `memory.py`:
  - Thay thế mọi dòng fallback về `PRICE_MOMENTUM_REVERSAL` bằng cơ chế giải quyết động: lấy theo danh mục đầu tiên của catalog hoặc chọn ngẫu nhiên có trọng số theo mức độ chưa khai phá (Novelty).

---

## 3. Tiêu chí Nghiệm thu & Kiểm chứng Tuyệt đối (Acceptance Criteria & Evidence)

1. **Bằng chứng Kiểm tra Toàn Diện (Zero Legacy Residue):**
   - Chạy lệnh quét regex trên toàn bộ thư mục `src/brain_research/`:
     - `TOPIC_CLUSTERS`: 0 matches.
     - `THEME_CATEGORY_MAPPING`: 0 matches.
     - `theme_category_map`: 0 matches.
     - `target_cats_map`: 0 matches.
     - `THEME_ARXIV_QUERIES`: 0 matches.
     - `THEME_FRED_SERIES`: 0 matches.
     - `THEME_DIVERSE_SOURCES`: 0 matches.
2. **Kiểm tra Chất lượng Code:**
   - `uv run pytest tests/unit/ -q` vượt qua toàn bộ test suite.
   - `uv run ruff check src tests main.py` đạt 0 lỗi.
   - `uv run python -m compileall -q src tests main.py` đạt exit code 0.
