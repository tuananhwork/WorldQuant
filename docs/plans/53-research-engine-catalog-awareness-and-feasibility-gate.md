# Kế hoạch Kỹ thuật: Khắc Phục Kiến Trúc Research Engine, Catalog-Aware Hypothesis Prompting và Data Feasibility Gate

**Trạng thái:** DRAFT -> IN_PROGRESS  
**Ngày cập nhật:** 2026-09-09  
**Mục tiêu:** Triển khai sửa lỗi triệt để cho tầng Research Engine và Hypothesis Generation: (1) Lọc bỏ các bài báo phân bổ tài sản vĩ mô đa lớp (Stock/Bond/Gold), tinh chỉnh query arXiv cho single-stock equity anomalies, (2) Tiêm danh mục dữ liệu thực tế từ `state.catalog` vào prompt của `_hypothesis_agent` theo chuẩn 100% tiếng Anh không mẫu biểu thức (`LLM_PROMPT_RULES.md`), (3) Thiết lập Data Feasibility Gate kiểm tra sự tương thích giữa hypothesis và catalog trước khi chuyển sang expression generator, và (4) Khắc phục hoàn toàn lỗi cắt cụt chuỗi (`c.text[:500]`, `h[:300]`).  
**Nguồn tham chiếu:**
- Quyết định: `docs/decisions/53-research-engine-catalog-awareness-and-feasibility-gate.md`
- Quy tắc Prompt: `docs/dev_rules/LLM_PROMPT_RULES.md`
- Trace Langfuse: `2900e53f1e36e240d7fe4db01e291578`
**Phạm vi (Scope):**
- `src/brain_research/application/thematic_research.py` (Relevance filter, arXiv query refinement, regex yield fix)
- `src/brain_research/graph/autonomous.py` (`_hypothesis_agent` catalog awareness, feasibility check, sentence boundary truncation)
- Unit tests mới & cập nhật tại `tests/unit/`
**Phụ thuộc (Dependencies):**
- `BrainCatalog` / `CatalogSnapshot` trong `state.catalog`
- `ThemeBanditEngine`
**Rủi ro & Biện pháp phòng ngừa (Risks & Mitigations):**
- *Rủi ro:* Cắt bỏ bài báo vĩ mô làm rỗng kết quả arXiv trả về.  
  *Biện pháp:* Cung cấp fallback equity anomaly paper hoặc cấu trúc giả thuyết dự phòng nếu tất cả bài báo trong kết quả đều thuộc về vĩ mô/đa tài sản.
- *Rủi ro:* Vi phạm `LLM_PROMPT_RULES.md` khi thêm catalog context vào prompt.  
  *Biện pháp:* Context catalog chỉ chứa tên Category và các trường mẫu tiêu biểu theo dạng generic metadata, tuyệt đối không chứa mẫu biểu thức hay sample alpha.
**Tiêu chí dừng/Rollback (Stop/Rollback Conditions):**
- Nếu bất kỳ unit test nào trong bộ kiểm thử hồi quy thất bại mà không thể khắc phục trong phạm vi mô-đun.

---

## 1. Các Pha Triển Khai (Phases)

### Pha 1: Tinh Chỉnh arXiv Queries & Single-Stock Relevance Filter (`thematic_research.py`)
1. **Tinh chỉnh `THEME_ARXIV_QUERIES`:**
   - Theme `ANALYST_SENTIMENT`: Đổi từ `cat:q-fin.PM AND (sentiment OR "analyst recommendation" OR forecast)` thành `cat:q-fin.PM AND (sentiment OR "analyst recommendation" OR "target price" OR "earnings surprise")`.
   - Theme `PRICE_MOMENTUM_REVERSAL`, `FUNDAMENTAL_VALUATION`, `QUALITY_PROFITABILITY`: Bổ sung điều kiện ưu tiên liên quan đến cổ phiếu doanh nghiệp, tránh kéo bài phân bổ tài sản vĩ mô.
2. **Bộ lọc phù hợp cổ phiếu riêng lẻ (`is_equity_relevant`):**
   - Kiểm tra tiêu đề và tóm tắt: Nếu chứa các từ khóa đặc thù phân bổ tài sản vĩ mô (`"stock/bond/gold"`, `"60/40"`, `"asset allocation"`, `"multi-asset"`, `"sovereign bond"`, `"bond portfolio"`), tự động bỏ qua và chuyển sang bài tiếp theo trong Atom feed.
3. **Sửa regex bóc tách proxy:**
   - Chỉ map sang `macro_yield_curve` nếu gặp cụm từ tài chính thực sự (*"yield curve"*, *"treasury yield"*, *"bond yield"*), không bắt động từ *"yield"* thông thường. Với *"dividend yield"*, map sang `dividend_yield`.

### Pha 2: Catalog-Aware Prompting & Feasibility Gate Tại `_hypothesis_agent` (`autonomous.py`)
1. **Tiêm danh mục khả dụng (`catalog_summary`):**
   - Đọc `state.catalog` (hoặc fallback default). Trích xuất danh sách categories thực tế (ví dụ: `ANALYST_ESTIMATES`, `FINANCIAL_RATIOS`, `FUNDAMENTAL_BASIC`, `PRICE_VOLUME`, `CLASSIFICATION`).
   - Đưa vào prompt:
     ```text
     AVAILABLE PLATFORM DATASET CATEGORIES (SELECT 2-3 ONLY FROM THIS LIST):
     [list of actual categories]
     ```
   - Hướng dẫn rõ ràng: Không chọn các category vĩ mô hoặc ngoài danh mục (như `MACROECONOMIC`).
2. **Data Feasibility Gate:**
   - Sau khi LLM trả về `HypothesisFormulation`:
     * Lọc bỏ mọi `target_categories` không có trong catalog thực tế.
     * Nếu sau khi lọc danh mục bị rỗng, tự động bổ sung danh mục hợp lệ theo `active_theme`.
     * Tương tự, chuẩn hóa `target_field_keywords` để đảm bảo tồn tại trong catalog.
3. **Sửa lỗi Truncation:**
   - Thay `c.text[:500]` bằng `clean_boundary_truncate(c.text, 1200)`.
   - Thay `h[:300]` bằng `clean_boundary_truncate(h, 400)`.

### Pha 3: Viết Unit Test (TDD) & Nghiệm Thu Toàn Bộ
- Tạo `tests/unit/test_research_catalog_feasibility.py` kiểm tra các ca:
  * Tránh bài báo Stock/Bond/Gold khi parse arXiv Atom XML.
  * Không bắt nhầm động từ "yield" thành "macro_yield_curve".
  * `_hypothesis_agent` tiêm catalog categories vào prompt và không xuất ra category `MACROECONOMIC`.
  * Không bị cắt cụt từ giữa chừng trong prompt context.
- Chạy `uv run pytest`, `uv run ruff check`, syntax check.
