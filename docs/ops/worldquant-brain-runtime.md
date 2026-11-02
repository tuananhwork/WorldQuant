# Vận hành runtime WorldQuant Brain

**Trạng thái:** ACTIVE — research loop tự trị chạy qua CLI; live Submit vẫn gated
**Ngày cập nhật:** 2026-10-28
**Mục tiêu:** Hướng dẫn cấu hình, khởi động, giám sát và dừng research loop; ghi các giá trị mặc định đang có hiệu lực trong `src/brain_research/config.py`.
**Nguồn tham chiếu:** `src/brain_research/config.py`, `src/brain_research/cli/`, `src/brain_research/adapters/auth.py`, ADR-01, ADR-220, ADR-221.
**Change log:**
- 2026-08-27 — Khởi tạo (bounded local runtime).
- 2026-10-28 — Bỏ hướng dẫn CDP runner/Chrome profile cá nhân và model mặc định lỗi thời; thêm thứ tự nguồn xác thực, các núm điều khiển research loop (lane song song, gate simulation, ngân sách giả thuyết, checkpoint, token LLM) và quy trình giám sát.

## Thành phần

- `main.py` → `brain_research.cli` (một module cho mỗi nhóm lệnh). `brain_research.api:app` (FastAPI) cung cấp health/readiness, trạng thái run và emergency stop.
- `AutonomousRunService` (`application/service*.py`) dựng graph 23 node (`graph/autonomous.py`) và chạy `run_once` / `run_loop` với checkpoint SQLite.
- Local dùng SQLite `data/brain-research.db` (domain projection) và `data/checkpoints.sqlite` (LangGraph checkpoint, nén zlib). Production dùng PostgreSQL; chạy `uv run alembic upgrade head` trước khi khởi động.
- Giao tiếp nền tảng qua `BrainDirectApiAdapter` (`adapters/direct_api/`, `httpx`). Browser-use/CDP runner đã bị loại bỏ; CDP chỉ còn là một nguồn lấy cookie (xem dưới).

## Cấu hình

### Xác thực WorldQuant Brain (`BrainAuthSession`)

Cookie header được lấy theo thứ tự, dừng ở nguồn đầu tiên có giá trị:
1. `WQB_COOKIE_STRING`
2. `WQB_COOKIE_FILE`
3. `WQB_COOKIE_CACHE_PATH` (mặc định `.local/wqb_cookie_cache.txt`)
4. Đăng nhập bằng `WQB_EMAIL` + `WQB_PASSWORD` (cũng dùng để làm mới khi session hết hạn)
5. Trích cookie từ Chrome đang mở cổng debug (`WQB_CDP_URL`), người vận hành tự đăng nhập/MFA

Cookie không bao giờ được ghi vào graph state, database, artifact hay log.

### LLM gateway

| Biến | Mặc định | Ghi chú |
| :--- | :--- | :--- |
| `LLM_BASE_URL` | `http://127.0.0.1:8317/v1` | Gateway OpenAI-compatible; Compose gọi qua `host.docker.internal:8317` |
| `LLM_MODEL_NAME` | `gemini-3.8-flash-high` | Model khác cần ngân sách token ≥ 8192 cho tác vụ sinh alpha |
| `LLM_API_KEY` / `LLM_API_KEY_FILE` | — | File nằm ngoài repository |
| `LLM_TIMEOUT_SECONDS` | 300 | Trần mỗi request; task có thể đặt timeout riêng thấp hơn |
| `LLM_DEFAULT_MAX_TOKENS` / `LLM_MAX_COMPLETION_TOKENS` | 8192 / 16384 | Client tự tăng ngân sách tới trần khi phản hồi bị cắt hoặc rỗng |
| `LLM_TASK_MODELS` | `{"SyntaxRepairResponse": "claude-haiku-4-5-20251001", "AlphaRefinementResponse": "gemini-3-flash"}` | Model riêng theo tên output schema của task. Syntax repair trên model chính xếp hàng sau các lệnh refinement dài và treo ~40% lượt; model nhẹ sửa đúng cùng bộ ca trong ~1.5s. Refinement trên model chính mất median 67–78s và hay bị gateway ngắt kết nối; replay 12 request + A/B live (run46 vs run47): model nhanh trả lời median 2s, 44/44 biểu thức hợp lệ, con refinement đạt pass-grade 4/31 so với 1/46 |

Đã thử và loại bỏ (run47 vs run48): directive yêu cầu bước sinh ban đầu dựng biểu thức quanh 1–2 field lõi. Seed dùng ít field hơn (median 6 → 4) nhưng yếu hơn: median |Sharpe| 0.52 → 0.34, tỷ lệ |Sharpe| ≥ 1.0 4% → 3%, pass-grade toàn run 6/67 → 2/85 simulation. Seed nhiều field không phải nguyên nhân yield thấp; đừng thử lại hướng này nếu không có bằng chứng mới.

Đã thử và loại bỏ (run62 tắt, run63 bật): ghi chú trong prompt refinement nói rằng dưới sàn turnover 0.125 làm mượt thêm hay chồng thêm lớp chuẩn hoá không tăng được Fitness. Với con refinement có alpha cha Sharpe ≥ 1, Fitness < 1, turnover ≤ 0.125: tỷ lệ con có Fitness tăng 5% (19 con) so với khoảng 34% (88 con, gộp run58–62); con đạt pass-grade 0 so với 17%. Tương quan 'thêm làm mượt thì Fitness kém' không chuyển thành hướng dẫn có ích cho LLM.

### Research loop

| Biến | Mặc định | Ý nghĩa |
| :--- | :--- | :--- |
| `RESEARCH_LOOP_ENABLED` | `true` | Tắt thì `run --loop`/`worker` từ chối chạy |
| `RESEARCH_MAX_ITERATIONS` | 100 | Trần số chu kỳ mỗi lane |
| `RESEARCH_PARALLEL_LANES` | 3 | Số vòng nghiên cứu chạy song song (thread), mỗi lane có run id `<run>-lane<N>` (ADR-221). Lane thứ 3 lấp thời gian slot đứng không khi các lane khác đang gọi LLM; trần simulate đồng thời vẫn do gate quyết định |
| `RESEARCH_MIN_REFINE_PARENT_ABS_SHARPE` | 0.5 | Giả thuyết đã refine ít nhất một vòng mà alpha cha sắp refine và đỉnh |Sharpe| của giả thuyết vẫn dưới ngưỡng này thì chuyển sang giả thuyết mới (`[POLICY:WEAK_PARENT_PIVOT]`); nếu giả thuyết có candidate trên ngưỡng thì refine candidate đó thay cho alpha cha yếu. Phải cho một vòng refine: 5/20 alpha đạt đi lên từ gốc |Sharpe| < 0.5 qua đúng một lần refine (vd. 0.08 → 1.09, `d5WqPO6w`), và bản chuyển hướng ngay từ lô đầu làm tỷ lệ ra alpha đạt giảm từ khoảng 0.41/giờ xuống khoảng 0.08/giờ (run61–64). 0 = tắt |
| `WQB_PLATFORM_CONCURRENT_SIMULATIONS` | 2 | Gate dùng chung toàn tiến trình cho simulation đang chạy trên WQ. Giá trị 3 từng làm cạn retry slot (`CONCURRENT_SIMULATION_LIMIT_EXCEEDED`) và gây 429 |
| `WQB_TIMEOUT_SLOT_HOLD_SECONDS` | 300 | Khi simulate timeout ở local, slot gate được giữ thêm bấy nhiêu giây vì simulation có thể vẫn chạy trên platform (tránh `CONCURRENT_SIMULATION_LIMIT_EXCEEDED`/429) |
| `WQB_MAX_CONCURRENT_SIMULATIONS` / `WQB_SIMULATION_BATCH_SIZE` | 2 / 4 | Song song trong một batch / số alpha mỗi batch |
| `RESEARCH_HYPOTHESIS_MAX_EXPERIMENTS` | 8 | Sau số thử nghiệm này mà chưa pass, giả thuyết nhường chỗ cho giả thuyết mới (0 = tắt); giả thuyết đang near-pass hoặc vừa lập Sharpe cao nhất được thêm tối đa N/2 thử nghiệm |
| `NEAR_PASS_SHARPE_RATIO` / `NEAR_PASS_FITNESS_RATIO` | 0.80 / 0.50 | Candidate có Sharpe ≥ tỷ lệ × `min_sharpe` và fitness ≥ tỷ lệ × `min_fitness` của policy được đưa vào optimizer (run31–run45: biến thể optimizer đạt chuẩn 18% mỗi lần simulate, tinh chỉnh LLM cùng cha 5.6%). Bản LLM refine từ output của optimizer chỉ được optimize lại khi Sharpe vượt mọi tổ tiên đã optimize (run45–66: 10/50 bản như vậy vượt cha, 8 bản đạt \|Sharpe\| ≥ 1.25 nhưng trước đây bị chặn hẳn) |
| `OPTIMIZER_MAX_STEPS` | 5 | Số bước optimizer tối đa; dừng sớm ngay khi một bước không cải thiện |
| `RESEARCH_CYCLE_MAX_EXPERIMENTS` | 40 | Kết thúc một chu kỳ graph để loop định tuyến lại universe (0 = tắt) |
| `RESEARCH_CHECKPOINT_KEEP_LAST_N` | 5 | Checkpoint giữ lại cho mỗi run cũ khi loop khởi động |
| `RESEARCH_MAX_DURATION_SECONDS` | 604800 | Trần thời gian của một run |
| `WQB_DAILY_SIMULATION_LIMIT` / `WQB_DAILY_SUBMISSION_LIMIT` | 2000 / 50 | QuotaGuard theo ngày |
| `WQB_AUTONOMOUS_SUBMIT_ENABLED` | `false` | Submit thật; chỉ chủ dự án được bật |
| `LANGFUSE_ENABLED` | `true` | Nếu host Langfuse không kết nối được lúc khởi tạo, tracing tự tắt kèm một cảnh báo; đặt `false` để bỏ qua cả bước kiểm tra |

## Khởi động và giám sát loop

```bash
uv run python main.py doctor
(setsid nohup uv run python main.py run --loop --max-iterations 10 > .local/runNN.log 2>&1 < /dev/null &)
```

- Luôn chạy loop bằng `setsid` khi khởi động từ shell của agent: không có nó, tiến trình nằm chung process group với shell và bị giết khi shell đó bị dọn (run32 chết im lặng sau 30 phút vì lý do này).

- Log tiến trình là một dòng mỗi event node: `HH:MM:SS [run-id] node EVENT +Ns key=value`. Alpha vượt IS hiện `passed=True`, `alpha_id`, `self_correlation_status` và `sibling_support` (số thử nghiệm cùng giả thuyết có Sharpe gần ngưỡng; 0 nghĩa là khả năng cao là nhiễu chọn lọc).
- Các tín hiệu cần theo dõi trong log: `CONCURRENT_SIMULATION_LIMIT_EXCEEDED`, `Rate limited (429)`, `RemoteProtocolError` (gateway LLM rớt kết nối), `HYPOTHESIS_EXPERIMENT_BUDGET_EXHAUSTED`, `Traceback`.
- Mỗi lần tinh chỉnh ghi `Refinement funnel: N proposed, A accepted, R repaired, I invalid, D duplicate, L off-lineage[; first invalid: ...]`; mỗi bước optimizer ghi `Optimizer step k/n: V variants proposed, G rejected by the contract gate, S simulated`. `observe_run.py log` cộng dồn cả hai để biết đề xuất của model rơi ở bộ lọc nào.
- Langfuse (khi bật): mỗi run là một session (`session_id` = run id gốc, mọi lane chung một session, tag `lane:N`); mỗi harvest cycle là một trace `worldquant.iteration` có dòng `summary`/KPI ở đầu output, run kết thúc bằng trace `worldquant.run_summary`. Xem nhanh: `uv run python scripts/observe_trace.py <run_id> --session` (ADR-222). Tạo Score Config một lần: `uv run python scripts/langfuse_score_configs.py --apply`. Bật Langfuse local (kể cả trong container cloud có Docker): `scripts/langfuse_local.sh up`; các key `LANGFUSE_PUBLIC_KEY`/`LANGFUSE_SECRET_KEY` lúc khởi tạo lần đầu phải trùng với key mà tiến trình nghiên cứu dùng.
- Dừng loop: gửi `SIGTERM` tới đúng PID của tiến trình python (không dùng `pkill -f`). Kết quả đã simulate nằm trong DB; `scripts/export_research_snapshot.py` xuất bản chụp JSON di động.

## Lệnh CLI

```bash
# Catalog (local-first, TTL 7 ngày, backoff chống 429)
uv run python main.py catalog check [--check-operators]
uv run python main.py catalog sync --delay 2.1
uv run python main.py catalog sync --operators-only | --force-operators

# Nghiên cứu
uv run python main.py run [--topic "<seed>"] [--loop --max-iterations N]
uv run python main.py research-lab
RESEARCH_LOOP_ENABLED=true uv run python main.py worker

# Điều khiển khẩn cấp
uv run python main.py emergency-stop | clear-emergency-stop | pause | resume

# Kết quả và nộp bài (thủ công)
uv run python main.py harvested [--min-sharpe 1.25] [--limit 20] [--refresh-self-correlation]
uv run python main.py check-submit <alpha-id>
uv run python main.py approve-policy --confirm
uv run python main.py approve-submit <alpha-id>
uv run python main.py sync-os-pnl

# Báo cáo và trạng thái
uv run python main.py status
uv run python main.py queue --run-id <run-id>
uv run python main.py report --run-id <run-id>
uv run python main.py export-report --run-id <run-id> --output <path>

# Bảo trì
uv run python main.py prune-checkpoints --older-than-days 7
uv run python main.py prune-orphaned-experiments --dry-run | --confirm
```

- `.local/emergency_stop` chặn external action mới; không rollback action đã gửi.
- `.local/research_pause` tạo pause mềm; graph persist trạng thái `PAUSED`.
- Trạng thái terminal/needs-review/auth/quota được ghi JSONL không chứa secret vào `NOTIFICATION_PATH`.

## Platform adapter contract

- Operation key được reserve trước mọi external action (idempotency).
- `POST /simulations` + polling; metrics, checks và quality grade đọc lại từ `/alphas/{id}` là nguồn authoritative.
- `SELF_CORRELATION` lấy từ `/alphas/{id}/check` (bất đồng bộ). Khi check chưa có giá trị, hệ thống tính cục bộ: Pearson của daily PnL (`/recordsets/daily-pnl`) với các alpha OS lưu trong `known_os_daily_pnl`, trên 4 năm cuối của dữ liệu chung — khớp `/check` trong 0.0011 trên 3 alpha thật. Nguồn được ghi là `self_correlation_source=PLATFORM|LOCAL`; vượt ngưỡng (policy `max_self_correlation`, mặc định `EVALUATION_MAX_CORRELATION=0.70`) thì loại candidate. Không có cả hai thì báo `UNAVAILABLE`, không coi là pass.
- Bảng `known_os_daily_pnl` được đồng bộ ở chu kỳ đầu của lane 0 (`sync-os-pnl`); alpha mới submit cần sync lại để phép tính cục bộ thấy chúng.
- Slot simulation đầy (`CONCURRENT_SIMULATION_LIMIT_EXCEEDED`): retry 15s × 6; 429: backoff 15s × 5.
- CAPTCHA/MFA/consent hoặc timeout sau submit dừng ở trạng thái an toàn, không retry tự động.

## Kiểm tra trước khi bật submit

- Đúng account, session hợp lệ (`doctor`).
- Simulation có alpha id, metrics finite, mọi check của nền tảng (gồm `SELF_CORRELATION`) đã đọc.
- Evaluation policy không bị nới để "lách" candidate.
- `WQB_AUTONOMOUS_SUBMIT_ENABLED=true`, `WQB_SUBMIT_CONTRACT_VERIFIED=true`, quota submission dương, policy approval marker đã tạo (`approve-policy --confirm`).
- Emergency stop đã clear, migration đã chạy, worker lease độc quyền.
- Chỉ chủ dự án quyết định bật submit; một submission chỉ hoàn tất khi có alpha ID trên nền tảng và hiển thị trong OS.
