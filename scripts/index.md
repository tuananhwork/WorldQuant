# Scripts Catalog

Thư mục `scripts/` chứa các CLI scripts / tiện ích tự động hóa dùng chung được thiết kế để **tái sử dụng nhiều lần** trong quá trình vận hành, bảo trì và nghiên cứu Alpha.

---

## Danh mục Scripts

| Script | Tham số / Cách dùng | Mô tả ngắn |
| :--- | :--- | :--- |
| [`fetch_alphas.py`](./fetch_alphas.py) | `uv run python scripts/fetch_alphas.py <count> <type> [--json] [--output <path>]`<br>• `count`: Số lượng alpha cần lấy (nguyên dương)<br>• `type`: `submitted` (OS) hoặc `unsubmitted` (IS) | Lấy danh sách Alpha đã submit (`OS`) hoặc chưa submit (`IS`) trực tiếp từ WorldQuant BRAIN API, hỗ trợ phân trang, hiển thị chi tiết chỉ số (Sharpe, Fitness, Turnover, Return, Drawdown, Margin, PnL, Self-Correlation), biểu thức và xuất JSON. |
| [`prune_checkpoints.py`](./prune_checkpoints.py) | `uv run python scripts/prune_checkpoints.py [--db-path <path>] [--older-than-days <N>] [--include-workers] [--dry-run]` | Dọn dẹp các checkpoint cũ / worker checkpoint trong `data/checkpoints.sqlite` và thực thi lệnh `VACUUM` để giải phóng dung lượng ổ đĩa. |
| [`alpha_status.py`](./alpha_status.py) | `uv run python scripts/alpha_status.py [--status <STATUS>] [--run-id <RUN_ID>] [--limit <N>] [--json]` | Truy vấn và kiểm tra trạng thái Alpha candidate, kết quả mô phỏng (simulation), đánh giá (evaluation) và thao tác submit trong SQLite/PostgreSQL local database. |
| [`alpha_diagnostics.py`](./alpha_diagnostics.py) | `uv run python scripts/alpha_diagnostics.py [--run-id <RUN_ID>] [--recent-days <N>] [--top-reasons <N>] [--json]` | Phân tích các nguyên nhân từ chối (rejection reasons), chế độ thất bại (failure modes) và thống kê phân phối định lượng các chỉ số Alpha (Sharpe, Fitness, Turnover, Return, Drawdown, Margin). |
| [`system_health.py`](./system_health.py) | `uv run python scripts/system_health.py [--json]` | Kiểm tra trạng thái các công tắc an toàn (emergency stop, pause control, policy approval), các safety gates cấu hình, quota đếm theo ngày, active worker leases và tổng quan run status trong DB. |
| [`validate_expression.py`](./validate_expression.py) | `uv run python scripts/validate_expression.py "<expression>" [--no-db-check] [--json]` | Kiểm tra cú pháp biểu thức FASTEXPR, đối chiếu catalog toán tử/trường dữ liệu, độ sâu cây AST, giới hạn lồng rank, băm fingerprint và kiểm tra trùng lặp candidate/simulation/submission trong DB. |
| [`sim_quick.py`](./sim_quick.py) | `uv run python scripts/sim_quick.py "<expression>" [--region <R>] [--universe <U>] [--delay <D>] [--submit-check] [--json]` | Thực thi mô phỏng trực tiếp công thức Alpha qua WorldQuant BRAIN Direct API, hiển thị Sharpe, Fitness, Turnover, Return, Drawdown, PnL length, Checks và hỗ trợ kiểm tra tiền điều kiện nộp bài (`--submit-check`). |
| [`alpha_correlation.py`](./alpha_correlation.py) | `uv run python scripts/alpha_correlation.py "<expr1>" ["<expr2>"] [--candidate-id <ID>] [--target-alpha-id <ID>] [--local-only] [--threshold <N>] [--json]` | Kiểm tra tương quan tự thân (self-correlation) và tương quan chéo (cross-correlation) của biểu thức/PnL với danh sách Alpha đã nộp (OS/IS) hoặc candidates trong local DB. |
| [`purge_test_data.py`](./purge_test_data.py) | `uv run python scripts/purge_test_data.py [--db-path <path>] [--checkpoint-path <path>] [--confirm]` | Dọn dẹp sạch sẽ toàn bộ các bản ghi và thử nghiệm test rác (`run_id LIKE 'test%'`) khỏi SQLite chính và checkpoints, thực hiện `VACUUM` để giải phóng dung lượng ổ đĩa. |
| [`run_10_real_llm_hypothesis_field_selection.py`](./run_10_real_llm_hypothesis_field_selection.py) | `uv run python scripts/run_10_real_llm_hypothesis_field_selection.py` | Kiểm thử thực thi 10 lượt LLM thật qua luồng Research Claim -> Hypothesis Formulation -> Dense Vector RAG + BM25 RRF Datafield Selection và xuất raw log ra file. |
| [`audit_breakthrough_alpha.py`](./audit_breakthrough_alpha.py) | `uv run python scripts/audit_breakthrough_alpha.py [--min-sharpe <N>] [--min-fitness <N>] [--min-margin-bps <N>] [--json] [--restart-if-idle] [--kill-if-found]` | Giám sát tiến trình nghiên cứu tự trị, quét cơ sở dữ liệu để phát hiện các Alpha đột phá (Sharpe $\ge 2.0$, Fitness $\ge 1.2$, Margin $\ge 8\text{ bps}$, Pass 100%), hỗ trợ tự động dừng tiến trình khi đạt đỉnh hoặc tự khởi động lại vòng lặp 100 iters khi rảnh. |
| [`probe_data_cartographer_pipeline.py`](./probe_data_cartographer_pipeline.py) | `uv run python scripts/probe_data_cartographer_pipeline.py [--rounds <N>] [--output <path>]` | Kiểm thử thực thi N lượt LLM thật qua luồng Research -> Hypothesis -> DataCartographer ReAct Tool Harness (ADR-181) và kiểm toán độ khớp giữa giả thuyết kinh tế và danh sách trường dữ liệu được chọn. |
| [`sync_decisions.py`](./sync_decisions.py) | `uv run python scripts/sync_decisions.py [--next-id] [--add <path>] [--reindex] [--check]` | Tự động hóa quản lý chỉ mục ADR: Lấy số ID tiếp theo (`--next-id`), parse và thêm ADR mới vào bảng (`--add`), sắp xếp và tái đồng bộ bảng theo ID tăng dần (`--reindex`), và kiểm tra tính toàn vẹn chỉ mục (`--check`). |
| [`observe_trace.py`](./observe_trace.py) | `uv run python scripts/observe_trace.py <ID> [--summary] [--tree] [--depth <N>] [--candidate <CID>] [--errors] [--obs <OID>] [--ancestors] [--children] [--full] [--json]` \| `<run_id> --session` | Quan sát, kiểm toán và gỡ lỗi Langfuse Trace ID / Observation ID: Tóm tắt KPI định lượng, vẽ cây phân cấp thực thi LangGraph dạng ASCII (kèm `statusMessage`), theo dõi trọn vòng đời Alpha candidate, và truy vết chuỗi nhân quả mà không gây tràn context token. `--session` liệt kê mọi trace chu kỳ của một run (mọi lane) và trace run summary (ADR-222). |
| [`langfuse_score_configs.py`](./langfuse_score_configs.py) | `uv run python scripts/langfuse_score_configs.py [--apply]` | Tạo Score Config trên Langfuse (kiểu dữ liệu, khoảng giá trị, category PASSED/REJECTED) cho mọi score mà tracer ghi (ADR-222). Idempotent; không có `--apply` thì chỉ in kế hoạch. |
| [`observe_run.py`](./observe_run.py) | `uv run python scripts/observe_run.py [--db <path>] [--json] runs [--limit N] \| summary <run> [--top N] \| candidate <id> \| hypothesis <id> \| log <path> [--tail N]` | Kiểm tra research run không cần Langfuse: liệt kê run (gộp lane song song), KPI và phân phối Sharpe/lý do loại của một run, vòng đời một candidate, chuỗi thử nghiệm của một giả thuyết (đếm mỗi candidate một lần), và đếm tín hiệu vận hành trong log (IS pass, slot limit, 429, LLM disconnect, hypothesis budget, traceback). Output có giới hạn, không in cookie hay raw payload. |
| [`autosave_push.sh`](./autosave_push.sh) | `scripts/autosave_push.sh [--once] [interval_seconds]` (mặc định 600s) | Định kỳ commit các thay đổi mã nguồn (`src`, `tests`, `docs`, `scripts`, `migrations`, `main.py`, `pyproject.toml`, `uv.lock`) và push nhánh hiện tại lên remote để không mất code khi phiên cloud bị thu hồi. Bỏ qua commit nếu `compileall` lỗi cú pháp hoặc đang rebase/merge; push có retry backoff. |
| [`export_research_snapshot.py`](./export_research_snapshot.py) | `uv run python scripts/export_research_snapshot.py [--output <path>]` (mặc định `docs/research_snapshots/latest.json`) | Xuất bản chụp JSON di động của kết quả nghiên cứu (mọi candidate/biến thể tối ưu kèm biểu thức, cài đặt, chỉ số, kết luận đánh giá, và các alpha đã harvest cùng check của nền tảng) vì DB nằm trong `.gitignore`. Không xuất raw payload, PnL, state hay thông tin xác thực. Được `autosave_push.sh` gọi mỗi chu kỳ. |

---

## Quy tắc quản lý Scripts

1. **Scripts tái sử dụng (Reusable Scripts):**
   - Đặt trong thư mục `scripts/`.
   - Có cấu trúc module chuẩn: `#!/usr/bin/env python3`, `argparse`, type hints, xử lý lỗi rõ ràng.
   - Bắt buộc cập nhật mục tương ứng trong file `scripts/index.md` kèm mô tả ngắn và cách dùng.
2. **Scripts tạm thời / Ad-hoc (Single-use Scripts):**
   - Đặt trong thư mục `.local/` (ví dụ: probe nhanh, migration tạm thời, check dữ liệu 1 lần).
   - Xóa / dọn dẹp ngay sau khi hoàn thành lượt tương tác để tránh gây rác repository.
