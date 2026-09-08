# Vận hành runtime WorldQuant Brain

**Trạng thái:** IMPLEMENTED — bounded local runtime; live Submit vẫn gated
**Ngày cập nhật:** 2026-08-27

## Thành phần

`brain_research.api:create_app` cung cấp health/readiness, trạng thái run và
emergency stop cục bộ. `main.py` cung cấp CLI tương đương. Worker wiring nằm ở
`AutonomousRunService`: đọc source allowlist, dựng research packet, đọc catalog
browser khi automation bật, gọi structured LLM, rồi invoke LangGraph với SQLite
checkpoint và SQLAlchemy projection.

Production dùng PostgreSQL cho domain projection/submission idempotency và
Postgres checkpointer; local dùng SQLite. `migrations/versions/0001_initial_runtime.py`
là migration nền đầu tiên. Dockerfile chạy `alembic upgrade head` trước khi
khởi động Uvicorn; local SQLite được khởi tạo bằng `Base.metadata.create_all`.

## Khởi động local/Docker

```bash
uv sync --frozen --extra dev
docker compose up --build -d
docker compose ps
curl -fsS http://127.0.0.1:8000/healthz
curl -fsS http://127.0.0.1:8000/readyz
```

`.env` phải đặt `LLM_BASE_URL` tới CLIProxyAPI local và
`LLM_API_KEY_FILE` tới config proxy bên ngoài repository. Host gọi
`127.0.0.1:8317`; Compose mount file này read-only và gọi proxy qua
`host.docker.internal:8317`. Model runtime mặc định là `gpt-5.6-luna`.

## Cấp quyền phiên Chrome/CDP

Chrome đang chạy bình thường không tự có CDP. Người vận hành phải đóng Chrome
đang mở, khởi động lại bằng `--remote-debugging-port=9222`, rồi tự xử lý đăng
nhập, MFA, CAPTCHA hoặc consent nếu xuất hiện:

```bash
/opt/google/chrome/chrome \
  --remote-debugging-port=9222 \
  --user-data-dir=/home/anhcbt/.config/google-chrome \
  https://platform.worldquantbrain.com
curl -fsS http://127.0.0.1:9222/json/version
```

Sau khi kiểm tra account thủ công, đặt `WQB_CDP_URL` và bật
`WQB_BROWSER_AUTOMATION_ENABLED=true`; giữ autonomous submit tắt trong lần
simulation đầu. Built-in CDP runner không tự nhập credential và không vượt
qua security gate.

## Chạy và dừng

```bash
# Kiểm tra môi trường và trạng thái Catalog snapshot
uv run python main.py doctor

# Kiểm tra dữ liệu mới từ sàn (fields siêu nhẹ 1 request, thêm --check-operators để kiểm tra delta toán tử)
uv run python main.py catalog check
uv run python main.py catalog check --check-operators

# Đồng bộ thủ công dữ liệu trường và toán tử (local-first, TTL 7 ngày, có backoff chống 429)
uv run python main.py catalog sync --delay 0.6
# Chỉ cập nhật riêng snapshot 66 toán tử không cần phân trang data-fields
uv run python main.py catalog sync --operators-only
# Ép buộc tải lại toán tử từ /operators bất kể cache local còn hiệu lực
uv run python main.py catalog sync --force-operators

# Chạy nghiên cứu alpha tự động (mặc định nạp catalog từ local snapshot <50ms)
uv run python main.py run --source https://worldquantbrain.com/alpha-examples
RESEARCH_LOOP_ENABLED=true uv run python main.py run --loop --max-iterations 10

# Các lệnh kiểm soát khẩn cấp
uv run python main.py emergency-stop
uv run python main.py clear-emergency-stop
uv run python main.py pause
uv run python main.py resume

# Quản lý phê duyệt & tiền kiểm tra nộp bài
uv run python main.py approve-policy --confirm
uv run python main.py check-submit <alpha-id>
uv run python main.py approve-submit <alpha-id>

# Báo cáo, trạng thái & hàng đợi
uv run python main.py status
uv run python main.py queue --run-id <run-id>
uv run python main.py report --run-id <run-id>
uv run python main.py export-report --run-id <run-id> --output <path>

# Bảo trì cơ sở dữ liệu & dọn dẹp
uv run python main.py prune-checkpoints --older-than-days 7
uv run python main.py prune-orphaned-experiments --dry-run
uv run python main.py prune-orphaned-experiments --confirm
```

`run` luôn bounded bởi `RESEARCH_MAX_ITERATIONS`, quota simulation/submission,
LLM cost policy và lease. File `.local/emergency_stop` chặn external action mới;
nó không cố đoán hay rollback action đã click.
File `.local/research_pause` tạo pause mềm/resume được; graph persist trạng thái
`PAUSED` và không bắt đầu external action mới khi pause đang bật.
Terminal/needs-review/auth/quota states được append vào
`NOTIFICATION_PATH` dưới dạng JSONL secret-free để operator theo dõi cục bộ.

## Platform adapter contract

Hệ thống giao tiếp trực tiếp với WorldQuant BRAIN qua `BrainDirectApiAdapter` (`direct_api`)
bằng HTTP client an toàn (`httpx`). Quản lý xác thực qua session/cookie (`BrainAuthSession`).
Thành phần browser-use/CDP runner trước đây đã được loại bỏ để tối ưu hiệu năng và độ ổn định.
Cookie/session được lưu bảo mật trong session resolver; không đưa vào graph state,
database, artifact hay audit log.

`POST /simulations` và polling đã được probe có kiểm soát trong phiên tài khoản
hiện tại; response simulation có id, settings, status và alpha reference. Adapter
còn reserve operation key trước external action, đọc lại `/users/self/alphas` bằng
GET trong cùng browser session để lưu train/test metrics, quality grade và checks
làm nguồn authoritative; UI percentages chỉ là fallback không đủ điều kiện cho
live evaluation policy. Các alpha đã probe trong
vòng hiện tại đều `INFERIOR`/fail quality checks nên nút Submit bị disabled và
không phát sinh submit write. CAPTCHA/MFA/consent hoặc timeout sau click đều
dừng ở trạng thái an toàn, không retry tự động.

## Kiểm tra trước khi bật submit

- xác nhận đúng account/profile và browser session;
- catalog/operator/field đã đọc được trong phiên hiện tại;
- simulation có alpha id, metrics finite và evidence artifact;
- evaluation policy pass không bị sửa để “lách” candidate;
- `WQB_BROWSER_AUTOMATION_ENABLED=true`, `WQB_AUTONOMOUS_SUBMIT_ENABLED=true`
  `WQB_SUBMIT_CONTRACT_VERIFIED=true` và submission quota dương;
- policy approval marker đã được tạo bằng `approve-policy --confirm` hoặc API;
- emergency stop clear, database migration đã chạy, worker lease độc quyền;
- theo dõi audit event và reconcile trước khi chạy vòng tiếp theo.
