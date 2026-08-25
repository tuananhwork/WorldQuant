# WorldQuant Brain Alpha Factory

Nền tảng Python/LangGraph cho research → generate → static validate → simulate
→ evaluate → submit có checkpoint, idempotency, quota, audit và emergency stop.

Các lớp chính:

- Research packet có citation, hash nguồn và leakage check.
- Catalog-bound FASTEXPR compiler, fingerprint và dedupe.
- Structured-output LLM adapter cho OpenAI-compatible `cli-proxy-api`.
- LangGraph fixture workflow và autonomous workflow đầy đủ.
- SQLAlchemy projection + Alembic migration, SQLite local/PostgreSQL Compose.
- Browser-use subprocess adapter trên phiên Chrome đã đăng nhập; timeout sau
  action luôn là `UNKNOWN_EXTERNAL_RESULT`, không retry mù.
- FastAPI control plane và CLI (`doctor`, `run`, `emergency-stop`).

## Chạy local

```bash
uv sync --extra dev
uv run pytest -q
uv run ruff check src tests main.py
uv run mypy src/brain_research main.py
uv run python main.py doctor
uv run python main.py run --loop --max-iterations 10
```

Copy `.env.example` thành `.env`. Mặc định browser automation và autonomous
submission đều tắt. Muốn chạy browser thật cần phiên Chrome/browser-use đang
đăng nhập; không lưu cookie, token, password hoặc API key vào repo.

```bash
uv run uvicorn brain_research.api:app --reload
```

## Docker/PostgreSQL

```bash
export POSTGRES_PASSWORD='local-only-secret'
docker compose up --build
```

Compose khởi động PostgreSQL và API với browser write tắt. Worker browser nên
chạy trên host có Chrome profile được cấp quyền; không bật submit chỉ bằng cách
đổi Docker default. Migration production:

```bash
uv run alembic upgrade head
```

## Live-operation gate

`WQB_AUTONOMOUS_SUBMIT_ENABLED=true` chỉ hợp lệ khi đồng thời bật browser
automation và quota submission dương. Trước external write, graph yêu cầu
simulation evidence, evaluation pass, alpha id đã reconcile, emergency stop
clear và durable idempotency key. Evaluation live yêu cầu metric source chính
thức, cả train/test (adapter tự chuẩn hóa `is/os`) và train–test Sharpe gap nằm
trong policy (`EVALUATION_MAX_TRAIN_TEST_SHARPE_GAP`). Nếu UI hiện CAPTCHA, MFA, consent, rate-limit,
login wall hoặc trạng thái không rõ, adapter dừng và giữ trạng thái cần review.

Loop dài hạn chỉ chạy khi `RESEARCH_LOOP_ENABLED=true`; `--max-iterations` vẫn
bị chặn bởi `RESEARCH_MAX_ITERATIONS`, quota và các trạng thái terminal của
graph. API local nhận cùng contract qua `POST /runs` với `{"loop": true}`.
Mỗi iteration lấy một profile tuần tự từ `WQB_SIMULATION_MATRIX`; matrix được
giới hạn tối đa 64 profile và token budget mỗi run nằm trong `RESEARCH_MAX_TOKENS`.

Dừng mềm/resume: `uv run python main.py pause` và `uv run python main.py resume`
hoặc `POST/DELETE /control/pause`. Pause chỉ chặn external action mới; emergency
stop vẫn là circuit breaker riêng.

Durable report: `uv run python main.py report --run-id <run-id>` hoặc
`GET /runs/<run-id>/report` để xem counts/rates/evaluations/submissions/audit từ
database projection.
`uv run python main.py status` và `queue --run-id <run-id>` dùng cho vận hành;
notification terminal được ghi ở `NOTIFICATION_PATH`.

Tài liệu PRD, plan, specs, policy và probe API nằm dưới `docs/`. Fixtures trong
`tests/fixtures/` chỉ kiểm tra contract, không đại diện cho kết quả thật của
WorldQuant.
