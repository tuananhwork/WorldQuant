# Kế hoạch Thực thi: Kích hoạt Batch Sim, Tối ưu Hóa Alpha Near-Miss, Đồng bộ Allowlist và Ràng buộc Scale-Invariance

**Trạng thái:** IN_PROGRESS  
**Ngày tạo:** 2026-09-21  
**Tác giả / Lead Agent:** Prime Quant Architect  
**Mục tiêu:** Thực hiện 4 phân hệ cải tiến cốt lõi dựa trên phân tích trace Langfuse nhằm nâng cao tốc độ thực thi, tỷ lệ pass alpha và độ ổn định của hệ thống.  
**Tham chiếu:** `docs/decisions/62-batch-sim-near-miss-optimization-and-prompt-invariance.md`

---

## Phân công Sub-Agents & Phạm vi (Delegation Plan)

### Sub-Agent 1: Allowlist & Configuration Synchronization (Phần 4)
- **Scope:** Đồng bộ danh sách `RESEARCH_ALLOWED_HOSTS` trong `.env` và `src/brain_research/config.py`.
- **Target Files:** `.env`, `src/brain_research/config.py`, `src/brain_research/application/thematic_research.py`.
- **Testing:** Kiểm tra `SourceCollector` nạp và cho phép tất cả các host hợp lệ.

### Sub-Agent 2: Scale-Invariance & Sub-Universe Stationarity Prompt Guidance (Phần 5 - Ý tưởng 1)
- **Scope:** Cập nhật prompt context compiler và generator với các nguyên tắc toán học định lượng trừu tượng (100% Pure English, 0 hardcoded sample alphas) theo đúng `LLM_PROMPT_RULES.md`.
- **Target Files:** `src/brain_research/application/generation.py`, `src/brain_research/application/context_compiler.py`.
- **Testing:** Kiểm tra unit test của context compiler, đảm bảo không có chuỗi tiếng Việt hoặc sample alpha nào bị hardcode.

### Sub-Agent 3: Deterministic Parameter Grid Sweep cho Alpha Near-Miss (Phần 2)
- **Scope:** Xây dựng cơ chế trích xuất và tối ưu hóa tham số làm mượt (`ts_decay_linear`, `ts_mean`, `ts_zscore`, `group_neutralize`) khi phát hiện alpha near-miss (Sharpe >= 1.25 hoặc PnL cao nhưng trượt Fitness do Turnover).
- **Target Files:** `src/brain_research/domain/transformations.py`, `src/brain_research/graph/nodes/decision_nodes.py`.
- **Testing:** Viết unit test cho hàm generate parameter grid sweep trên near-miss candidates.

### Sub-Agent 4: Batch Simulation Concurrency Enablement trong LangGraph (Phần 1)
- **Scope:** Cho phép truyền và xử lý `candidate_batch` từ `expression_nodes.py` qua `static_validate`, `dedupe` đến `simulation_nodes.py` để chạy song song qua `browser.simulate_batch(requests)`.
- **Target Files:** `src/brain_research/graph/nodes/expression_nodes.py`, `src/brain_research/graph/nodes/simulation_nodes.py`, `src/brain_research/graph/nodes/evaluation_nodes.py`.
- **Testing:** Kiểm tra unit test của graph workflow và simulation nodes.
