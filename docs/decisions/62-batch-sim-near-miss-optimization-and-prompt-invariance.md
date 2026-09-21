# Quyết định Kiến trúc 62: Kích hoạt Batch Simulation, Tối ưu Hóa Alpha Near-Miss, Đồng bộ Allowlist và Ràng buộc Bất biến Phân bổ Danh mục

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-21  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Kích hoạt mô phỏng đa luồng (batch simulation), bổ sung cơ chế quét tham số tự động (deterministic parameter sweep) cho các alpha "near-miss" (Sharpe cao nhưng trượt Turnover/Fitness), đồng bộ danh sách allowlist nghiên cứu trong `.env` và bổ sung các nguyên lý toán học bất biến về độ đo/chuẩn hóa (scale-invariance) trong prompt theo đúng `LLM_PROMPT_RULES.md`.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `CLAUDE.md`
- `docs/decisions/README.md`
**Phạm vi tác động:**
- `.env`
- `src/brain_research/config.py`
- `src/brain_research/application/thematic_research.py`
- `src/brain_research/application/generation.py`
- `src/brain_research/application/context_compiler.py`
- `src/brain_research/domain/transformations.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/graph/nodes/expression_nodes.py`
- `src/brain_research/graph/nodes/simulation_nodes.py`
- `src/brain_research/graph/nodes/evaluation_nodes.py`
- `tests/unit/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Dựa trên kết quả phân tích 3 trace gần nhất trên Langfuse (`run-gemini-01`, `run-gemini-02`, `run-gemini-03`), hệ thống bộc lộ các điểm nghẽn nghiêm trọng:
1. **Thời gian mô phỏng đơn luồng tuần tự chiếm >85% runtime:** Mỗi run mất 38–44 phút chỉ để chạy 18–20 candidate do `expression_agent` chỉ nạp 1 candidate mỗi step lặp, dù `DirectApiBrowserAdapter` đã có sẵn cơ chế `simulate_batch` hỗ trợ 5 worker đồng thời.
2. **Bỏ lỡ Alpha Near-Miss tiềm năng cao:** Ở trace 2, hệ thống sinh được Candidate #2 với `Sharpe = 1.80` nhưng `Fitness = 0.98` (thiếu 0.02 điểm) vì `Turnover = 37.6%`. Thay vì tinh chỉnh làm mượt (decay 4 -> 8) để giảm turnover xuống 20% và đưa Fitness > 1.20, Mutation Agent lại nhảy cấu trúc toán học làm mất hoàn toàn tín hiệu.
3. **Lỗi SourcePolicyError do bất nhất allowlist giữa `.env` và `thematic_research`:** File `.env` thiếu các host RSS như `quantpedia.com`, `bankofengland.co.uk`, `eia.gov`, `federalreserve.gov`, `ecb.europa.eu`.
4. **Biểu thức bị Concentrated Weight & Low Sub-Universe Sharpe:** Nhiều biểu thức chia tỷ lệ trực tiếp không qua chuẩn hóa nhóm hoặc rank, vi phạm tính đồng nhất về độ đo phân bổ danh mục.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### Phần 1: Kích hoạt Batch Simulation Concurrency trong LangGraph
- Chuyển `expression_nodes.py` sang hỗ trợ truyền toàn bộ `candidate_batch` (3–5 candidates) qua các node `static_validate` -> `dedupe` -> `browser_simulate`.
- `_browser_simulate` sử dụng `browser.simulate_batch(requests)` để gửi đồng thời các request mô phỏng qua thread pool, giảm thời gian simulation từ 35 phút xuống ~8-10 phút.

### Phần 2: Cơ chế Tinh chỉnh Tham số (Deterministic Parameter Grid Sweep) cho Alpha Near-Miss
- Khi candidate có `Sharpe >= 1.25` hoặc PnL cao nhưng trượt `LOW_FITNESS` / `HIGH_TURNOVER` hoặc `CONCENTRATED_WEIGHT`:
- Parser AST tự động nhận diện các toán tử làm mượt (`ts_decay_linear`, `ts_mean`, `ts_zscore`) và sinh lưới tham số làm mượt tăng dần ($N \in [6, 8, 10, 15]$) kết hợp chuẩn hóa ngành/phân ngành.
- Đưa lưới này vào `candidate_batch` để mô phỏng song song mà không tiêu tốn thêm token LLM.

### Phần 4: Đồng bộ Allowlist Nghiên cứu trong Toàn bộ Hệ thống
- Cập nhật biến `RESEARCH_ALLOWED_HOSTS` trong file `.env` và fallback config để bao phủ 100% các host RSS hợp lệ được gọi bởi `thematic_research.py`.

### Phần 5: Ràng buộc Bất biến Phân bổ Danh mục trong Prompt (Ý tưởng 1 theo LLM_PROMPT_RULES)
- Bổ sung hướng dẫn toán học trừu tượng (100% tiếng Anh chuẩn, 0 hardcoded sample alpha) vào system prompt:
  - *Scale-Invariance & Bounded Weights:* Mọi tín hiệu đầu ra phải được chuẩn hóa qua `rank`, `group_rank`, hoặc `group_zscore` để tránh outlier kurtosis.
  - *Sub-Universe Stationarity:* Tín hiệu phải được trung hòa theo nhóm ngành (`group_neutralize(..., subindustry/industry)`) để bảo toàn hiệu năng khi test sub-universe.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Tăng tốc độ nghiên cứu lên 3x–5x.
  - Tăng tỷ lệ chuyển đổi alpha near-miss thành alpha nộp thành công.
  - Loại bỏ hoàn toàn ngoại lệ allowlist và lỗi dừng luồng bất ngờ.
- **Rủi ro & Giảm thiểu:**
  - *Rủi ro API Rate Limit (HTTP 429):* Đã được bảo vệ bởi `_PoolRateLimiter` với staggered delay (0.5s) và exponential backoff trong `DirectApiBrowserAdapter`.
  - *Rủi ro Prompt Bias:* Giữ nguyên tắc 100% Generic & Pure English, chỉ đưa nguyên lý giải tích/thống kê định lượng, tuyệt đối không đưa công thức mẫu.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. `tests/unit/` chạy pass 100% không có regression (`uv run pytest tests/unit -m "not slow" -q`).
2. Type check và linter pass hoàn toàn (`uv run ruff check src tests main.py` và `uv run mypy src/brain_research main.py`).
3. Unit test riêng cho:
   - Parameter grid sweep trên near-miss candidate.
   - Allowlist validation với đầy đủ các host.
   - Prompt context compiler tuân thủ `LLM_PROMPT_RULES.md`.
