# Quyết định Kiến trúc 110: Khắc phục Triệt để Khóa Trường Dữ liệu, Đứt gãy Ngữ cảnh và Bế tắc Luân chuyển Chủ đề (Remediate Datafield Lockout, Context Flow, and Thematic Rotation)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-26  
**Tác giả / Agent:** Lead Quantitative Architect & Remediation Specialist  
**Mục tiêu:** Khắc phục toàn diện 7 vấn đề cốt lõi được chỉ ra trong 2 Báo cáo Kiểm toán Run 3 (`audit-llm-context-run-d26e3f0b.md` và `audit-logic-flow-run-d26e3f0b.md`): mở khóa proxy trong `FieldIntentMapper`, nối thông tham số `catalog`, truyền thông suốt `memory`/`experiments` tới LLM Prompt, cưỡng chế luân chuyển chủ đề (Forced Thematic Rotation), tối ưu hóa catalog fallback và loại bỏ hoàn toàn magic numbers.  
**Nguồn tham chiếu:**
- `docs/reports/audit-llm-context-run-d26e3f0b.md`
- `docs/reports/audit-logic-flow-run-d26e3f0b.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
**Phạm vi tác động:**
- `src/brain_research/application/pipeline_contracts.py`
- `src/brain_research/application/manager.py`
- `src/brain_research/graph/nodes/research_nodes.py`
- `src/brain_research/agents/research_agent.py`
- `src/brain_research/application/research_synthesis.py`
- `src/brain_research/application/generation.py`
- `tests/unit/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong đợt chạy Run 3 (`run-d26e3f0b-7e23-4d46-8d5b-a6dd38e96215`), hệ thống thực hiện 39 iterations với 236 lượt mô phỏng nhưng 100% (254/254) candidates bị giam cầm trong 2 trường cố định (`earnings_per_share_minimum` và `cashflow_efficiency_rank_derivative`), khiến 4,352 trường dữ liệu khác của WorldQuant BRAIN bị bỏ quên hoàn toàn.

Kiểm toán chuyên sâu đã làm rõ 7 nguyên nhân kỹ thuật gốc rễ:
1. **Lỗi Khóa Proxy trong `FieldIntentMapper` (`pipeline_contracts.py`):** `_proxy_is_approved` trả về `False` khi `card.allowed_proxy_intents` rỗng $ightarrow$ `eligible` rỗng $ightarrow$ fallback cố định lấy `candidates[0]`. Khi tie-break theo thứ tự ASCII nghịch đảo, `earnings_per_share_minimum` luôn đứng đầu.
2. **Bỏ quên `catalog` trong `ResearchManager.allocate()`:** Gọi `discover_and_rank()` mà không truyền `catalog=current.catalog`, khiến việc xếp hạng chủ đề rơi vào `default_catalog()` (101 trường) và dùng blueprint từ khóa tĩnh.
3. **Đứt gãy Dòng Tham số `memory` và `experiments` (Context Pass-Through Gap):** `ResearchAgent` và `SemanticResearchDeduplicator` không truyền `memory` và `experiments` xuống `PureLLMResearchGenerator.generate_idea()` và `build_research_prompt()`, khiến prompt gửi cho LLM luôn bị mù thông tin quá khứ (`memory_section=""`).
4. **Bế tắc Luân chuyển Chủ đề (Thematic Stagnation):** Thiếu cơ chế phạt bão hòa chủ đề khi một theme liên tục thất bại qua nhiều iterations, dẫn đến 100% iterations chỉ luân chuyển giữa `institutional_flow` và `fundamental_quality`.
5. **Fallback Quy tắc Thô (`_catalog_fallback_expressions`):** Sinh các biểu thức chia/nhân trực tiếp không chuẩn hóa gây lỗi vi phạm kiểm tra WorldQuant.
6. **Active Field Quarantine & Phản hồi Thất bại:** Chưa tự động loại trừ các trường tĩnh gây đóng băng turnover khỏi không gian tìm kiếm của các iterations kế tiếp.
7. **Magic Numbers trong Prompt:** `threshold=1.25` bị hardcode trong `assemble_research_packet_from_llm_idea`.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Mở khóa `FieldIntentMapper` và Đa dạng hóa Bộ chọn Trường (Pipeline Contracts)
- Cập nhật logic `_proxy_is_approved`: Nếu `card.allowed_proxy_intents` không rỗng, kiểm tra theo danh sách cho phép. Nếu `card.allowed_proxy_intents` rỗng (sinh tự do từ LLM), mặc định cho phép các proxy hợp lệ đã được kiểm duyệt trong `_approved_proxy_names` hoặc proxy nhóm ngành tương ứng.
- Cập nhật `_select_candidate`: Áp dụng cơ chế băm xác định phân phối vòng (deterministic hash offset rotation) trên top candidates pool ngay cả khi fallback, ngăn chặn triệt để hiện tượng kẹt vĩnh viễn ở `candidates[0]`.

### 2.2. Nối thông Tham số `catalog` Xuyên suốt Tầng Quản lý (Research Manager)
- Mở rộng hàm `ResearchManager.allocate(..., catalog: Any | None = None)` để nhận `catalog` từ GraphState và truyền trực tiếp vào `opportunity_engine.discover_and_rank(..., catalog=catalog)`.
- Cập nhật `_research_manager` trong `research_nodes.py` để truyền `catalog=current.catalog`.

### 2.3. Hàn gắn Dòng Ngữ cảnh `memory` và `experiments` (Context Pass-Through)
- Mở rộng và truyền `memory` và `experiments` xuyên suốt 4 tầng:
  1. `ResearchAgent.synthesize_pure_llm_packet(..., memory=..., catalog=...)`
  2. `SemanticResearchDeduplicator.generate_orthogonal_idea(..., memory=..., experiments=...)`
  3. `PureLLMResearchGenerator.generate_idea(..., memory=..., experiments=...)`
  4. `PureLLMResearchGenerator.build_research_prompt(..., memory=..., experiments=...)`
- Đảm bảo LLM Research Generator luôn nhận được tóm tắt các giả thuyết trước đó (`PRIOR RESEARCH EXECUTIVE SUMMARY`) và tín hiệu định lượng từ các thí nghiệm trước (`PRIOR PERFORMANCE SIGNALS`).

### 2.4. Cưỡng chế Luân chuyển Chủ đề Đa dạng (Forced Thematic Rotation)
- Tăng mạnh `Thematic Satiation Penalty` trong `ResearchOpportunityEngine.discover_and_rank`:
  - Khi một theme có $\ge 2$ thí nghiệm với tỷ lệ thất bại $\ge 90\%$, áp dụng hệ số phạt tăng lũy tiến.
  - Tăng trọng số UCB exploration bonus cho các theme chưa từng được thử nghiệm (`exp_count == 0`), đảm bảo hệ thống tự động luân chuyển qua toàn bộ các nhóm chủ đề lớn (Momentum, Volatility, Options, Analyst Estimates, Short Interest, Earnings Quality, Value Contrarian).

### 2.5. Nâng cấp Biểu thức Fallback Chuẩn hóa An toàn
- Cập nhật `_catalog_fallback_expressions` trong `generation.py` để luôn áp dụng các toán tử chuẩn hóa nhóm (`group_rank`, `group_zscore`) và làm mượt theo thời gian (`ts_decay_linear`), tuân thủ chuẩn Anti-Concentration.

### 2.6. Khử Triệt để Magic Numbers trong Prompt
- Cập nhật `assemble_research_packet_from_llm_idea` để nhận tham số `min_sharpe: float` động từ policy, không hardcode `1.25`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Khai phóng toàn bộ 4,367 trường dữ liệu của WorldQuant BRAIN cho LLM khai thác.
  - LLM có đầy đủ nhận thức ngữ cảnh (contextual awareness) về lịch sử thất bại để tự điều chỉnh hướng đi.
  - Phân bổ đề tài nghiên cứu cân bằng trên nhiều chiều kinh tế lượng thay vì luẩn quẩn trong 2 theme.
- **Rủi ro & Biện pháp kiểm soát:**
  - Rủi ro mở rộng proxy có thể dẫn đến việc chọn trường không liên quan: Đã có bộ lọc ngữ nghĩa kết hợp (semantic & token overlap) và kiểm tra `_field_authoritative` bảo đảm an toàn.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Unit Test Pass Rate:** 100% unit tests trong `tests/unit/` chạy thành công.
2. **Field Selection Diversity:** `FieldIntentMapper.map()` với card không có `allowed_proxy_intents` trả về đa dạng các trường hợp lệ thay vì chỉ trả về `earnings_per_share_minimum`.
3. **Context Flow Verification:** `build_research_prompt` nhận đầy đủ `memory` và `experiments` khi được truyền từ `ResearchAgent`.
4. **Catalog Propagation:** `ResearchManager.allocate()` truyền thành công `catalog` vào `discover_and_rank()`.
5. **Zero Magic Numbers:** Không còn `threshold=1.25` hardcode trong `research_synthesis.py`.
6. **Code Quality:** Đạt chuẩn `ruff check`, `mypy`, và `compileall`.
