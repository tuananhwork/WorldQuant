# Kế hoạch Làm sạch Ngữ cảnh Input Prompt và Đồng bộ Luồng Datafields Xuyên suốt Các Node LLM (Trace a8f4b433e65f5bf939204b71615b0eaf)

- **Trạng thái:** IN_PROGRESS
- **Ngày cập nhật:** 2026-09-29
- **Tác giả / Agent:** Principal Quantitative Architect & Research Engineer
- **Mục tiêu:** Khắc phục triệt để 6 lỗ hổng làm nhiễu ngữ cảnh (context pollution) và lệch lạc trường dữ liệu (datafield incoherence) truyền vào các LLM nodes (`research_agent` -> `research_manager` -> `hypothesis_agent` -> `expression_agent`) được phát hiện qua kiểm toán trace `a8f4b433e65f5bf939204b71615b0eaf`, đảm bảo tuân thủ 100% `docs/dev_rules/LLM_PROMPT_RULES.md`.
- **Nguồn tham chiếu:**
  - Audit trace `a8f4b433e65f5bf939204b71615b0eaf` (`logs/20260929T152020.534327Z_a8f4b433e65f5bf939204b71615b0eaf.log`)
  - `docs/dev_rules/LLM_PROMPT_RULES.md`
  - Quyết định kiến trúc 137 (`docs/decisions/137-llm-prompt-context-purification-and-cross-node-datafield-coherence.md`)
  - `src/brain_research/domain/alpha.py`
  - `src/brain_research/application/generation.py`
  - `src/brain_research/application/context_compiler.py`
  - `src/brain_research/application/research_synthesis.py`
  - `src/brain_research/application/manager.py`
  - `src/brain_research/graph/nodes/hypothesis_contract.py`
  - `src/brain_research/domain/catalog_data.py`
- **Phạm vi tác động:**
  1. **Loại bỏ rác `pv13_*` và biến ma trận đếm khỏi `grouping_fields` (`domain/alpha.py`, `generation.py`, `context_compiler.py`):**
     - Sửa `BrainCatalog.grouping_fields` không bắt nhầm các biến `matrix` chỉ vì tên chứa chuỗi `"sector"` (`primary_sector_focused_company_count`, `single_sector_pureplay_company_count`).
     - Lọc danh sách `Allowed Grouping Fields` trong `generation.py` chỉ giữ các trường phân nhóm chuẩn (`subindustry`, `industry`, `sector`, `market`, `exchange`, `country`, `currency`), loại bỏ hoàn toàn hơn 130 biến `pv13_*` khỏi prompt và khỏi mục `Explored fields so far`.
  2. **Chặn nhiễm chéo Category trong `research_synthesis.py` và giữ nguyên Theme của Packet mới trong `manager.py`:**
     - Trong `assemble_research_packet_from_llm_idea`, kiểm tra trường tìm thấy qua vector search phải thuộc `idea.target_categories`, loại bỏ biến cờ (`_flag`, `_ft`), biến `pv13_*`, `fnd6_new*`, và khử trùng lặp theo metric stem (ngăn 5 biến `forward_price_*` của `OPTION` nhảy vào đề tài `QUALITY_PROFITABILITY`).
     - Trong `ResearchManager.allocate`, khi `is_fresh_packet_exploration=True` và chưa chạy thí nghiệm nào trong run hiện tại (`not experiments`), bảo toàn `packet.theme` thay vì ghi đè sang `MACRO_CROSS_ASSET`.
  3. **Sửa lỗi phân giải từ khóa có khoảng trắng và loại bỏ biến cờ phân loại (`anl4_cfo_flag`):**
     - Trong `_resolve_catalog_fields` (`generation.py`) và `retrieve_semantic_fields` (`context_compiler.py`), chuẩn hóa từ khóa có khoảng trắng sang snake_case (`"cash flow from operations"` -> `"cash_flow_from_operations"`, `"invested capital"` -> `"invested_capital"`) trước khi tìm kiếm mô tả, đồng thời bổ sung `"cash_flow_from_operations"` vào `CANONICAL_FUNDAMENTAL_FIELDS` và loại bỏ các biến cờ định danh (`*_flag`, `*_ft`, `"forecast type"`).
  4. **Đồng bộ `Allocation Contract` và bảo toàn `target_intents` của LLM (`hypothesis_contract.py`, `generation.py`):**
     - Trong `_align_hypothesis_to_allocation`, giữ lại các `target_intents` hợp lệ do LLM hoạch định thay vì ghi đè toàn bộ bằng 1 intent tĩnh của theme.
     - Trong `generation.py`, đồng bộ `Candidate fields` hiển thị trong `IMMUTABLE OPPORTUNITY ALLOCATION CONTRACT` để chỉ liệt kê các trường thực sự nằm trong phạm vi cho phép của prompt.
  5. **Làm sạch Prompt theo chuẩn `LLM_PROMPT_RULES.md` (`generation.py`, `context_compiler.py`, `catalog_data.py`):**
     - Xóa khối `SEMANTIC INTENT CONTRACT` bị in lặp 2 lần (chỉ giữ 1 lần duy nhất).
     - Nâng giới hạn cắt câu trong `compress_research_evidence` để không cắt cụt mệnh đề (`"...relative to."`).
     - Loại bỏ công thức mẫu hardcode `max(abs(denom), 1000)` / `max(abs(x), 1e-4)` gây cảnh báo `UNITS: WARNING` trên WorldQuant Brain.
     - Sửa lỗi mở rộng từ đồng nghĩa `"debt"` -> `"short term debt"` làm sai lệch kiểm tra tương thích ngữ nghĩa (`compute_semantic_compatibility`).
- **Giả định:**
  - Tuân thủ TDD (Red - Green - Refactor) và không phá vỡ các unit tests hiện hành.
- **Tiêu chí nghiệm thu (Acceptance Criteria):**
  1. Prompt của `expression_agent` không còn chứa bất kỳ biến `pv13_*` hay `*_company_count` nào trong `Allowed Grouping Fields` hoặc `Explored fields so far`.
  2. Từ khóa `"cash flow from operations"` và `"invested capital"` phân giải chính xác về `"cash_flow_from_operations"` / `"cashflow_op"` và `"invested_capital"`, không còn chọn `anl4_cfo_flag` và không còn gây lỗi `ALLOCATION_CONTRACT_ALLOCATION_FIELDS_MISSING` tại `browser_simulate`.
  3. Đề tài `QUALITY_PROFITABILITY` từ `research_agent` không bị `research_synthesis` nhồi `forward_price_*` (category `Option`) và không bị `research_manager` ghi đè sang `MACRO_CROSS_ASSET`.
  4. `SEMANTIC INTENT CONTRACT` chỉ xuất hiện 1 lần trong prompt; `STRUCTURED RESEARCH INSIGHT` không cắt cụt câu; `lint_prompt_compliance` đạt 0 vi phạm.
  5. Toàn bộ unit tests mới và bộ test hiện có đều pass; `ruff check` và `compileall` sạch lỗi.
- **Rủi ro & Điều kiện Rollback:**
  - Nếu bất kỳ thay đổi nào làm giảm độ phủ test hoặc gây lỗi định tuyến, rollback về commit ổn định trước đó.
