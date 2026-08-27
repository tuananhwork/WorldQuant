# PRD — WorldQuant Brain Autonomous Alpha Factory

**Trạng thái:** IMPLEMENTED MVP — local/Docker runtime và LLM smoke đã xác minh; live Submit vẫn phụ thuộc account/UI quality gate

**Ngôn ngữ tài liệu:** Tiếng Việt

**Tài liệu liên quan:** `docs/plans/worldquant-brain-alpha.md`,
`docs/research/worldquant-brain-alpha-sources.md`

**Ngày cập nhật:** 2026-08-27
**Mục tiêu:** Định nghĩa sản phẩm alpha factory autonomous end-to-end và các
điều kiện để research, simulation, evaluation và submit có thể kiểm soát.
**Nguồn tham chiếu:** tài liệu quan sát UI BRAIN và yêu cầu người dùng trong
workspace.
**Assumption:** tài khoản có quyền automation; contract UI/write vẫn cần probe
trước khi bật submit.
**Câu hỏi mở:** browser/CDP profile và điều kiện account cho live simulation;
ngưỡng performance dài hạn cần baseline 72 giờ; Submit Alpha của account hiện
tại bị UI disable khi alpha ở trạng thái `Needs Improvement`.
**Người/agent tạo:** Codex
**Change log:** 2026-08-25 — chuyển từ project-specific path sang `docs/prds/`; bổ sung implementation MVP và controlled live probe.
2026-08-27 — đồng bộ runtime config với implementation, Docker migration và local CLIProxyAPI smoke.

## 1. Bối cảnh và vấn đề

Người dùng là cá nhân nghiên cứu alpha trên WorldQuant BRAIN. Quy trình hiện
tốn nhiều công sức ở việc đọc paper/tài liệu, tìm ý tưởng, chuyển ý tưởng thành
expression, thử nhiều cấu hình, chạy simulation, phân tích kết quả và submit.
Mục tiêu là xây dựng một “alpha factory” có thể tự nghiên cứu, tự thử nghiệm,
tự cải tiến và tự submit liên tục trên máy cá nhân.

Đây là hệ thống nghiên cứu tự động có tác động thật lên tài khoản WorldQuant;
mọi thao tác trên browser phải được giới hạn bởi policy, quota, audit và cơ chế
dừng khẩn cấp.

## 2. Quyết định sản phẩm đã chốt

- Chế độ đích: autonomous end-to-end — research, generate, simulate,
  evaluate, improve và submit.
- Phạm vi nghiên cứu: hỗ trợ toàn bộ region, universe, delay, instrument type,
  data category, field và operator mà tài khoản hiện tại được phép dùng.
  “Tất cả” được thực hiện qua catalog/matrix có giới hạn; không chạy tích Descartes
  vô hạn.
- Có một **Research Agent** riêng chuyên đọc nguồn, trích xuất ý tưởng, kiểm tra
  leakage/look-ahead và tạo research packet có citation.
- Orchestrator dùng **LangGraph**, có checkpoint bền vững và state machine rõ ràng.
- LLM phase đầu dùng OpenAI-compatible API qua `cli-proxy-api` đang chạy local,
  model mặc định `gpt-5.6-luna`.
- Mọi `base_url`, model, auth mode, credential và API key lấy từ `.env`/secret
  runtime; không ghi vào source, prompt log, database hay artifact.
- Chạy trên máy cá nhân, ưu tiên toàn bộ service qua Docker Compose.
- WorldQuant interaction dùng browser automation trên phiên Chrome/CDP đã được
  người dùng cấp quyền; agent không được vượt CAPTCHA, MFA, consent, rate limit
  hoặc anti-bot control.
- Agent được phép tự submit khi `AUTONOMOUS_SUBMIT_ENABLED=true` và tất cả gate
  đều đạt. Giá trị mặc định vẫn là `false` để tránh submit ngoài ý muốn khi mới
  cài đặt.

## 3. Mục tiêu và tiêu chí thành công

### Mục tiêu MVP

1. Research Agent tạo research packet từ các nguồn được allowlist.
2. Alpha Agent chuyển packet thành nhiều hypothesis và BRAIN expression hợp lệ.
3. Hệ thống tự duyệt field/operator/settings, loại candidate trùng và chạy
   simulation qua browser.
4. Hệ thống chấm điểm cả train và holdout/test, lưu toàn bộ bằng chứng, chọn
   candidate và tự submit theo policy tài khoản.
5. LangGraph loop chạy dài hạn, pause/resume/restart được và không lặp lại
   external action khi process bị crash.

### Metrics ban đầu cần đo

| Metric | Cách đo |
|---|---|
| Research packets/ngày | số packet có citation và hash nguồn |
| Candidate hợp lệ | số candidate qua static validation / tổng candidate |
| Simulation success rate | số simulation có kết quả hợp lệ / số lần gọi |
| Submission success rate | số submit được reconcile thành công / số attempt |
| Tỷ lệ candidate trùng | fingerprint trùng / tổng candidate |
| Crash recovery | run tiếp tục đúng checkpoint sau restart |
| Chi phí LLM và quota Brain | ghi theo run, ngày và graph node |

Target cụ thể phải được chốt sau baseline 72 giờ; không hard-code ngưỡng hiệu
năng khi chưa đo account policy và giới hạn thực tế.

## 4. Kiến trúc agent

```text
Supervisor (LangGraph)
├── Research Agent
│   ├── Source Collector
│   ├── Paper/News/Filings Extractor
│   ├── Hypothesis Synthesizer
│   └── Leakage & Citation Checker
├── Alpha Agent
│   ├── Expression Generator
│   ├── Field/Operator Resolver
│   ├── Static Validator
│   └── Mutation/Deduplication Worker
├── Brain Browser Agent
│   ├── Catalog/Settings Reader
│   ├── Simulation Runner
│   ├── Result Extractor
│   └── Submitter
├── Evaluation Agent
│   ├── Robustness Scorer
│   ├── Correlation/Exposure Checker
│   └── Submission Gate Evaluator
└── Memory & Evidence Service
    ├── PostgreSQL Checkpointer
    ├── Experiment History
    ├── Artifact Store
    └── Append-only Audit Log
```

Research Agent, Alpha Agent và Evaluation Agent chỉ trả về typed state; không
được tự gọi browser hay submit. Chỉ Brain Browser Agent được cấp tool browser,
và tool submit chỉ được expose sau khi Supervisor đã đạt submission gate.

## 5. LangGraph state và vòng lặp

```text
load_policy
  -> load_catalog
  -> research_agent
  -> hypothesis_agent
  -> expression_agent
  -> static_validate
  -> dedupe
  -> browser_simulate
  -> evaluate
  -> improve_or_queue
  -> submit_preflight
  -> browser_submit
  -> reconcile
  -> persist_memory
  -> next_iteration / pause / stop
```

Mỗi state phải có `run_id`, `iteration_id`, `candidate_id`, policy version,
`started_at` và simulation settings hiện tại cũng phải được checkpoint để áp
dụng duration budget và tái lập đúng profile matrix.
Graph bắt buộc có conditional edge cho `BLOCKED`, `NEEDS_REVIEW`,
`UNKNOWN_EXTERNAL_RESULT`, `RATE_LIMITED`, `AUTH_REQUIRED` và `FAILED`.

Không được dùng loop vô hạn không có giới hạn. Mỗi run có max duration, max
iterations, max LLM cost/tokens, max simulations/day, max submissions/day,
concurrency limit và circuit breaker.

## 6. Cấu hình runtime

Tên biến chỉ là contract ban đầu; implementation phải validate type, range và
secret handling.

```dotenv
LLM_BASE_URL=http://127.0.0.1:8317/v1  # Compose overrides with host.docker.internal
LLM_MODEL_NAME=gpt-5.6-luna
LLM_API_KEY_FILE=/absolute/path/to/cli-proxy-api/config.yaml

WQB_AUTH_MODE=browser_session
WQB_CDP_URL=
WQB_BROWSER_AUTOMATION_ENABLED=false
WQB_AUTONOMOUS_SUBMIT_ENABLED=false
WQB_SUBMIT_CONTRACT_VERIFIED=false
WQB_DAILY_SIMULATION_LIMIT=10
WQB_DAILY_SUBMISSION_LIMIT=0
WQB_SIMULATION_MATRIX=<bounded-json-array-of-settings>

DATABASE_URL=sqlite:///./.local/brain-research.db
ARTIFACT_ROOT=.local/artifacts
POSTGRES_PASSWORD=<local-only-secret-for-compose>

RESEARCH_LOOP_ENABLED=false
RESEARCH_MAX_ITERATIONS=<bounded-integer>
RESEARCH_MAX_COST=<bounded-number>
RESEARCH_MAX_TOKENS=<bounded-integer>
```

Host runtime uses SQLite and `127.0.0.1:8317`; Docker Compose overrides the
database URL to PostgreSQL, mounts `LLM_API_KEY_FILE` read-only and routes LLM
traffic through `host.docker.internal:8317`. The Docker image runs
`alembic upgrade head` before starting Uvicorn.

`WQB_AUTONOMOUS_SUBMIT_ENABLED=true` chỉ có hiệu lực khi
`WQB_SUBMIT_CONTRACT_VERIFIED=true`, submission quota dương và operator đã tạo
local policy approval marker bằng CLI/API. Mặc định cả hai cờ đều tắt.

Credential phải được cấp cho worker bằng environment/secret mount; không đưa
credential vào prompt của LLM, graph state, log hoặc artifact. `profile` là mode
khuyến nghị. Với `credentials`, worker chỉ được dùng secret trong browser process
local và phải dừng khi gặp MFA, consent, CAPTCHA hoặc account ambiguity; không
được cố gắng vượt qua các bước đó.

## 7. Yêu cầu phi chức năng và an toàn

- Docker-first; PostgreSQL là source of truth, không dùng in-memory repository
  trong production.
- Checkpoint, lease và optimistic concurrency để nhiều tiến trình không submit
  cùng candidate.
- Mỗi source, prompt, expression, settings, simulation result, decision và
  submission có hash/version/audit event.
- Không retry mù một browser action có thể đã thành công; phải query/reconcile
  theo operation id hoặc evidence fingerprint.
- Dừng loop khi login hết hạn, DOM/schema thay đổi, quota gần cạn, rate limit,
  kết quả mơ hồ hoặc browser mất kết nối.
- Không lưu cookie/token/password trong log, screenshot artifact công khai,
  database hoặc tài liệu.
- Có emergency stop bằng file/CLI/API cục bộ; stop phải ngăn external action
  mới trong thời gian bounded.
- Không dùng knowledge sau thời điểm dữ liệu để tạo signal có look-ahead bias;
  mỗi research packet phải có `as_of`, publication date và leakage check.

## 8. Ngoài phạm vi

- Giao dịch vốn thật, quản lý portfolio hoặc lệnh mua bán.
- Multi-user SaaS, cloud deployment và public dashboard.
- Bypass CAPTCHA/MFA/rate-limit/anti-bot hoặc private endpoint không được phép.
- Fine-tune model riêng trong phase đầu.
- Tự thay đổi rule/threshold để làm candidate “đạt” sau khi fail.

## 9. Câu hỏi mở phải giải quyết trong Phase 0

- Browser/CDP profile nào được cấp quyền và account nào sẽ được dùng?
- WorldQuant account có giới hạn simulation/submission/ngày và rule đặc thù nào?
- Submission trên UI có bước confirmation, modal, CAPTCHA hoặc asynchronous
  status nào cần reconcile?
- Ngưỡng evaluation đầu tiên lấy từ account setting, challenge rule hay baseline?
- Máy cá nhân có thể chạy Docker worker 24/7 với resource budget bao nhiêu?

## 10. Definition of Done cấp sản phẩm

Một candidate chỉ được submit khi hệ thống có thể tái lập nguồn, prompt/model,
expression, settings, simulation result và evaluation policy; mọi external
action đã có preflight, idempotency, reconciliation và audit; worker restart
được; emergency stop hoạt động; và mọi tài liệu vận hành do AI sinh nằm trong
đúng thư mục loại tài liệu dưới `docs/`, viết bằng tiếng Việt, không chứa secret.

---

*Tài liệu này mô tả “what/why”. Chi tiết triển khai nằm trong
`docs/plans/worldquant-brain-alpha.md`.*
