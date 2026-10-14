# Quyết định Kiến trúc 218: Thanh Trừng Triệt Để & Vĩnh Viễn Toàn Bộ Kiến Trúc Theme (Complete and Irreversible Eradication of Theme Architecture)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-14  
**Tác giả / Agent:** Lead Quantitative Systems Architect & AI Agent  
**Mục tiêu:** Xóa bỏ vĩnh viễn 100% mọi tàn dư của khái niệm "Theme", các file rác, các Enum, các bẫy fallback ngầm, và các câu lệnh trói buộc trong Prompt:
1. Xóa bỏ vĩnh viễn 2 file rác: `src/brain_research/application/theme_diversification.py` và `src/brain_research/application/thematic_research.py`.
2. Khai tử hoàn toàn 2 Enums và 2 Classes: `FactorTheme`, `InvestmentThemeEnum`, `ThemeBanditEngine`, `ThemeSelector`.
3. Xóa sổ vĩnh viễn hàm mớm bài fallback `discover_theme_catalog_anchors()` và chuỗi dán nhãn giả tạo `"AUTONOMOUS-DATA-DRIVEN-EXPLORATION"`.
4. Giải phóng hoàn toàn LLM Prompts (`llm_contracts/synthesis/prompts.py`) khỏi từ khóa `theme`, trả lại 100% chủ quyền sáng tạo tự do cho LLM trên toàn bộ 4,367 trường của Brain Catalog.
5. Chuyển đổi cơ chế chống trùng lặp sang 100% **Semantic Embedding Cosine Similarity** (giới hạn 0.78) và **Field Jaccard Overlap** (từ `domain/decorrelation.py`), không dùng bất kỳ nhãn Theme nào.

**Nguồn tham chiếu:**
- `docs/plans/fancy-petting-blanket.md`
- `docs/decisions/215-complete-eradication-of-thematic-framework-and-unification-of-dataset-driven-exploration.md`
- `docs/decisions/213-complete-purge-of-factortheme-and-full-catalog-liberation.md`
- `docs/decisions/212-pure-llm-sovereignty-fail-closed-and-diagnostic-reprompt.md`
- `docs/decisions/187-eliminate-rigid-factor-theme-rotation-and-enforce-pure-data-driven-exploration.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CODEBASE_DESIGN_RULES.md`

**Phạm vi tác động:**
- `src/brain_research/application/theme_diversification.py` (XÓA BỎ)
- `src/brain_research/application/thematic_research.py` (XÓA BỎ)
- `src/brain_research/domain/cartography.py`
- `src/brain_research/domain/models.py`
- `src/brain_research/domain/manager.py`
- `src/brain_research/application/manager.py`
- `src/brain_research/application/context_compiler.py`
- `src/brain_research/application/service.py`
- `src/brain_research/application/research_synthesis.py`
- `src/brain_research/application/research.py`
- `src/brain_research/llm_contracts/synthesis/prompts.py`
- `src/brain_research/agents/research_agent.py`
- `src/brain_research/agents/alpha/modeler.py`
- `src/brain_research/graph/nodes/research_nodes.py`
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `src/brain_research/graph/nodes/hypothesis_contract.py`
- `main.py`
- `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Dù đã qua 4 bản ADR (187, 201, 213, 215), khái niệm "Theme" vẫn chưa bao giờ chết hẳn trong codebase mà tồn tại dưới dạng **Zombie Architecture**:
1. **Sự tồn tại của các file rác và compatibility stubs:** `theme_diversification.py` và `thematic_research.py` vẫn nằm trên đĩa cứng; các lớp `FactorTheme`, `InvestmentThemeEnum`, `ThemeBanditEngine`, `ThemeSelector` được giữ lại làm "stubs cho legacy tests".
2. **Cái bẫy Fallback ngầm (`context_compiler.py:1406`):** Khi người dùng không truyền theme, hệ thống dán nhãn tĩnh `"AUTONOMOUS-DATA-DRIVEN-EXPLORATION"`. Hàm `discover_theme_catalog_anchors()` không match từ khóa nào nên fallback cứng về `{"FUNDAMENTAL", "ANALYST", "PRICE VOLUME"}` $\implies$ LLM bị cưỡng ép dùng đi dùng lại đúng một nhóm trường dữ liệu qua 23 iterations.
3. **Prompt bị trói buộc:** Prompt sinh ý tưởng vẫn gửi câu lệnh: `"Formulate a novel thesis under theme: {theme}"`.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### A. Tiêu Diệt Hoàn Toàn File Rác và Compatibility Stubs
- Xóa vĩnh viễn `src/brain_research/application/theme_diversification.py` và `src/brain_research/application/thematic_research.py`.
- Chuyển toàn bộ logic trích xuất bài báo khoa học và RSS parsing vào `src/brain_research/application/research.py`.
- Xóa bỏ hoàn toàn `FactorTheme` khỏi `domain/cartography.py` và `InvestmentThemeEnum` khỏi `domain/models.py`.
- Xóa bỏ hoàn toàn `ThemeSelector` khỏi `application/manager.py` và `domain/manager.py`.

### B. Xóa Sổ Toàn Bộ Cơ Chế Fallback Theme
- Xóa bỏ hoàn toàn hàm `discover_theme_catalog_anchors()` trong `context_compiler.py`.
- Bàn giao 100% việc định vị trường dữ liệu cho ReAct Agent tự hành của `DataCartographer` sử dụng các tools (Vector/BM25/Catalog Explorer) dựa trên văn bản giả thuyết kinh tế tự do của LLM.
- Xóa bỏ `_resolve_theme_cross_run()` và chuỗi dán nhãn giả tạo `"AUTONOMOUS-DATA-DRIVEN-EXPLORATION"` trong `service.py`.

### C. Giải Phóng Hoàn Toàn LLM Prompt
- Sửa `llm_contracts/synthesis/prompts.py`: Xóa bỏ câu lệnh ép khuôn `under theme: ...`. Thay bằng chỉ thị thuần túy kinh tế lượng và cấu trúc vi mô thị trường.
- Sửa `research_synthesis.py`: Loại bỏ nhãn `Target Factor Theme: ...`.
- Sửa `modeler.py`: Loại bỏ trường `factor_theme` trong payload.

### D. Chuẩn Hóa CLI & Cấu Trúc Trạng Thái
- Trong `main.py`: Xóa bỏ cờ `--theme`, thay thế bằng `--topic` (chuỗi định tính tự do tùy chọn).
- Loại bỏ các trường `theme`, `selected_theme`, `contract_theme` khỏi Graph State và các model DTO.

### E. Chống Trùng Lặp Thuần Toán Học & Ngữ Nghĩa (Pure Semantic & Decorrelation)
- Đảm bảo tính độc lập và trực giao của ý tưởng bằng:
  1. **Semantic Cosine Similarity** ($\le 0.78$) trên vector embedding của ý tưởng kinh tế.
  2. **Field Jaccard Overlap** ($\le 0.60$) từ `domain/decorrelation.py` đối soát với các alpha đã nộp.
