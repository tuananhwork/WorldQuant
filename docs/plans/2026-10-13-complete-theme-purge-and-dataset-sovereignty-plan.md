# Kế Hoạch Triển Khai: Purge Hoàn Toàn Hệ Thống Theme & Thống Nhất Cơ Chế Dataset-Driven Exploration

**Ngày tạo:** 2026-10-13  
**Trạng thái:** DRAFT / IN IMPLEMENTATION  
**Tác giả:** Lead Quantitative Architect & AI Agent  
**Tham chiếu:**  
- `docs/decisions/215-complete-eradication-of-thematic-framework-and-unification-of-dataset-driven-exploration.md`  
- `docs/decisions/213-complete-purge-of-factortheme-and-full-catalog-liberation.md`  
- `docs/decisions/201-complete-purge-of-factor-theme-and-hardcoded-thematic-residue.md`  

---

## 1. Bối cảnh & Mục Tiêu Kỹ Thuật (Context & Objective)

Kiểm toán hệ thống chỉ ra sự bất tương xứng lớn giữa các Architecture Decision Records trước đây (ADR-187, ADR-200, ADR-201, ADR-213) và mã nguồn thực tế:
- **Tài liệu ADR**: Tuyên bố "Eliminate / Purge 100% FactorTheme" và chuyển sang "Pure Data-Driven Exploration".
- **Thực tế mã nguồn**: Vẫn duy trì một "mạng lưới theme ngầm" (Shadow Theme Mesh) gồm 2 Enum cứng (`FactorTheme`, `InvestmentThemeEnum`), thuật toán `ThemeBanditEngine` trong vòng lặp pivot, các bảng ánh xạ tĩnh `THEME_ARXIV_QUERIES`, và đặc biệt là file `theme_diversification.py`.
- **Mục tiêu**: Xóa bỏ hoàn toàn khái niệm "Theme", xóa file `theme_diversification.py`, di dời `check_in_memory_decorrelation` sang `domain/decorrelation.py`, chuyển đổi LangGraph Pivot và Opportunity Engine sang 100% Dataset-Driven / Category-Driven Exploration.

---

## 2. Các Bước Triển Khai Chi Tiết (Phased Execution)

### Bước 1: Di Dời Chốt Chặn Decorrelation (`check_in_memory_decorrelation`)
- Tạo `src/brain_research/domain/decorrelation.py`.
- Chuyển `check_in_memory_decorrelation` từ `theme_diversification.py` sang `domain/decorrelation.py`.
- Cập nhật import trong `src/brain_research/graph/nodes/decision_promotion.py:26`.
- Viết test `tests/unit/test_in_memory_decorrelation.py`.

### Bước 2: Tái Cấu Trúc Domain Models & Cartography
- Xóa `InvestmentThemeEnum` trong `domain/models.py`.
- Xóa `FactorTheme` trong `domain/cartography.py`. Cập nhật `FactorCartography` sang dùng chuỗi `category: str`.
- Cập nhật `ResearchOpportunity.category: str` trong `domain/manager.py`.
- Xóa bỏ các phương thức liên quan đến `FactorTheme` trong `domain/memory.py` và `domain/portfolio.py`.

### Bước 3: Tái Cấu Trúc Application & Service Layer
- Xóa hoàn toàn `src/brain_research/application/theme_diversification.py`.
- Xóa bỏ các dictionary tĩnh `THEME_ARXIV_QUERIES`, `THEME_FRED_SERIES` trong `thematic_research.py`.
- Xóa `cat_to_theme` và `ThemeSelector` trong `application/manager.py`.
- Dọn dẹp `application/service.py` và `agents/research_agent.py`.

### Bước 4: Tái Cấu Trúc LangGraph Nodes
- Cập nhật `hypothesis_nodes.py`: Loại bỏ `ThemeBanditEngine`, chuyển cơ chế pivot sang lấy mẫu category/dataset novelty từ `DatasetReservoirSampler`.
- Cập nhật `hypothesis_contract.py`: Bỏ validation phụ thuộc theme.
- Cập nhật `persistence_nodes.py` và `autonomous.py`.

### Bước 5: Cập Nhật Toàn Bộ Test Suite & Forensic Zero-Residue Gate
- Cập nhật 32 test files đang import enum/engine theme cũ.
- Viết test `tests/unit/test_zero_theme_residue_adr215.py` quét regex toàn codebase.
- Kiểm tra `uv run ruff check` và `uv run python -m compileall`.
