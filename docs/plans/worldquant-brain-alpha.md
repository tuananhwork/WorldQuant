# Kế hoạch triển khai — WorldQuant Brain Autonomous Alpha Factory

**PRD:** [`worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md)
**Trạng thái:** IMPLEMENTED MVP — còn live quality/submit gate theo account
**Ngôn ngữ:** Tiếng Việt
**Ngày cập nhật:** 2026-08-27
**Mục tiêu:** Chuyển PRD thành các bước triển khai có gate, acceptance và
rollback/stop condition cho autonomous research và submit.
**Nguồn tham chiếu:** [`worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md),
[`AI_DOCUMENT_RULES.md`](../dev_rules/AI_DOCUMENT_RULES.md),
[`worldquant-brain-ui-api.md`](../worldquant_api/worldquant-brain-ui-api.md)
**Assumption:** LangGraph, Docker/PostgreSQL, cli-proxy-api và browser/CDP là
những integration target được phép chọn sau contract validation.
**Câu hỏi mở:** performance threshold dài hạn và điều kiện account cho Submit.
**Người/agent tạo:** Codex
**Change log:** 2026-08-25 — chuyển sang `docs/plans/` và đồng bộ rule tài liệu; triển khai runtime/graph/browser adapter.
2026-08-27 — cập nhật implementation status, runtime verification, CLIProxyAPI và Docker migration; tách capability agents, worker circuit breaker và built-in CDP runner.
**Thứ tự thực thi:** tuần tự theo gate; chỉ song song các task không chạm cùng state/schema

## Nguyên tắc triển khai

- LangGraph là graph orchestration; domain policy, persistence và browser adapter
  không được trộn vào prompt.
- Research Agent không có quyền submit. Brain Browser Agent không tự phát minh
  research claim.
- `SIMULATED`, `REAL`, `UNKNOWN_EXTERNAL_RESULT` là ba trạng thái khác nhau;
  fixture không được giả làm kết quả thật.
- Tự submit là mục tiêu sản phẩm nhưng phải opt-in bằng cấu hình và chạy qua
  gate. Không có gate nào được LLM tự sửa.
- Mọi PRD/plan/report/runbook do AI sinh viết tiếng Việt và lưu trong thư mục
  loại tài liệu tương ứng dưới `docs/`.

## Tình trạng implementation hiện tại

- Step 1–9 đã có vertical slice trong `src/brain_research/`: source collector,
  Research/Alpha/Evaluation/Browser capability agents, structured LLM
  generation, catalog/compiler, evaluation, browser-use/CDP
  simulation/reconciliation, persistence, API/CLI và bounded worker loop.
- Step 10 đã đạt local unit/acceptance quality checks: 68 tests pass, Ruff,
  mypy và compileall pass; local CLIProxyAPI structured smoke đã pass với
  `gpt-5.6-luna`.
- Docker runtime đã được xác minh với PostgreSQL 17, Alembic head, API
  `/healthz` và `/readyz`. Built-in CDP runner và explicit policy-approval gate
  đã có; browser/CDP live simulation và Submit vẫn gated, chưa có pilot 72 giờ
  hoặc Submit write contract.

## Kiến trúc repo mục tiêu

```text
docs/prds/worldquant-brain-alpha.md
docs/plans/worldquant-brain-alpha.md
docs/research/worldquant-brain-alpha-sources.md
docs/decisions/
docs/runbooks/

src/brain_research/
  config.py
  main.py
  domain/
  application/
  graph/
  agents/
    research_agent.py
    alpha_agent.py
    evaluation_agent.py
    browser_agent.py
  adapters/
    llm_openai_compatible/
    sources/
    worldquant_browser/
  persistence/
  workers/
  api/
tests/
  unit/
  integration/
  contract/
  e2e/
scripts/contracts/
```

## Luồng LangGraph mục tiêu

```text
START
 -> load_policy -> load_catalog -> research_agent -> alpha_agent
 -> static_validate -> dedupe -> browser_simulate -> evaluate
 -> improve_or_queue -> submit_preflight -> browser_submit
 -> reconcile -> persist_evidence -> next_iteration / STOP
```

Mỗi node nhận/trả typed state, ghi event và có timeout. Tool binding của node
được allowlist; chỉ `browser_simulate` và `browser_submit` được gọi browser.

## Step 1 — Chốt policy, contract và browser operating mode

**Mục tiêu:** Xác nhận giới hạn tài khoản, quyền automation, schema
`cli-proxy-api`, browser profile/CDP và các điều kiện submit trước khi viết
external adapter.

**Việc làm:**

- Tạo `docs/decisions/worldquant-brain-alpha-operating-policy.md` bằng tiếng Việt.
- Probe read-only Brain catalog/settings và ghi fixture; không click submit.
- Probe LLM `/models` và một structured completion fixture.
- Ghi rõ auth mode, credential source, quotas, DOM selectors/role và stop
  conditions; không ghi secret.

**Acceptance:** contract được phân loại `VERIFIED`, `NOT_PERMITTED`, `UNKNOWN`
hoặc `EXPIRED`; browser test có thể mở trang và đọc catalog; mọi write action
chưa được probe đều bị block.

**Ngoài phạm vi:** submit thật, bypass login/MFA/CAPTCHA/rate-limit và reverse
engineer private write endpoint.

## Step 2 — Tạo nền tảng Docker, config và tài liệu AI

**Mục tiêu:** Có runtime reproducible trên máy cá nhân và rule thống nhất cho
mọi tài liệu do agent sinh.

**Việc làm:**

- Chuẩn hóa Python version hiện tại, `pyproject.toml`, Dockerfile và Compose.
- Thêm API/worker/PostgreSQL, migration, secret validation, health/readiness.
- Áp dụng `docs/dev_rules/AI_DOCUMENT_RULES.md`: tài liệu tiếng Việt, đúng thư
  mục loại tài liệu, có status/source/assumptions/open questions/change log.
- Cấu hình OpenAI-compatible client từ `.env`, mặc định `gpt-5.6-luna`.

**Acceptance:** container khởi động được bằng Docker; startup chạy migration;
restart không mất config hoặc migration; thiếu secret/URL/model thì readiness
fail; tài liệu sinh thử được lưu đúng path và không chứa credential.

**Ngoài phạm vi:** deploy cloud, web UI quản trị đầy đủ và multi-user auth.

## Step 3 — Xây Research Agent và pipeline nguồn

**Mục tiêu:** Tách hẳn công việc đọc/nghiên cứu khỏi alpha generation và tạo
research packet có citation, timestamp và leakage metadata.

**Việc làm:**

- Implement source registry, allowlist, fetch/snapshot/hash và artifact manifest;
  packet phải giữ ref tới snapshot để replay được.
- Implement collector theo tier: WQ Learn/docs; paper q-fin/arXiv, NBER/SSRN;
  filings/dữ liệu công khai như SEC EDGAR, FRED và nguồn chính thức liên quan.
- Extract claim, feature idea, formula pattern, assumptions, publication date,
  `as_of` date và evidence links.
- Chạy citation checker, duplicate checker và look-ahead/leakage checker.

**Acceptance:** cùng một source revision tạo cùng snapshot hash; research packet
luôn có citation và `as_of`; redirect/private-network/oversized source bị chặn;
Research Agent không có tool browser submit.

**Ngoài phạm vi:** crawling vô hạn, bypass paywall/CAPTCHA và dùng tin chưa có
ngày công bố rõ ràng làm evidence chính.

## Step 4 — Xây LangGraph Supervisor và durable checkpoint

**Mục tiêu:** Chạy graph stateful, pause/resume/restart được và kiểm soát loop
24/7 bằng policy server-side.

**Việc làm:**

- Khai báo typed state, node/edge, retry classification và terminal status.
- Dùng PostgreSQL checkpointer, run/iteration/lease, optimistic concurrency.
- Thêm budgets: thời gian, iterations, LLM cost/tokens, simulations/day,
  submissions/day, concurrency; thêm circuit breaker và emergency stop.
- Tạo audit event append-only cho mỗi node và external operation.

**Acceptance:** kill worker rồi restart tiếp đúng node/checkpoint; pause ngăn
external action mới; retry không lặp operation đã có idempotency record; vượt
token/cost/duration budget hoặc repeated error sẽ stop/circuit-break.

**Ngoài phạm vi:** cho graph tự sửa policy hoặc chạy không giới hạn.

## Step 5 — Xây Alpha Agent, expression compiler và deduplication

**Mục tiêu:** Sinh expression hợp lệ, có lineage, kiểm tra static trước khi tốn
simulation quota.

**Việc làm:**

- Sinh hypothesis/expression từ research packet bằng structured output.
- Catalog field/operator/settings theo account snapshot; simulation matrix lấy
  profile tuần tự từ cấu hình bounded, tối đa 64 profile.
- Parser/AST canonicalization, allowlist, type/arity/range/complexity checks.
- Fingerprint expression, phát hiện equivalent/near-duplicate và quản lý mutation
  lineage.

**Acceptance:** malformed LLM output là `BLOCKED_GENERATION`, không phải success;
expression tương đương có cùng fingerprint; candidate chưa qua static gates
không thể đi tới browser simulation.

**Ngoài phạm vi:** coi static validation là bằng chứng performance.

## Step 6 — Xây Brain Browser Agent cho catalog và simulation

**Mục tiêu:** Đọc settings/catalog và chạy simulation qua local Chrome/CDP theo
browser contract đã xác nhận.

**Việc làm:**

- Tách `BrowserSession`, `CatalogReader`, `SimulationRunner`, `ResultExtractor`.
- Ưu tiên accessibility tree/role/label và selector contract versioned; sau mỗi
  navigation/action phải verify trạng thái.
- Lưu screenshot/DOM evidence đã redact; không lưu cookie/token/password.
- Phân biệt request intent, in-flight, success, failure và unknown result.

**Acceptance:** default mode không làm write; simulation fixture và sandbox
chạy được; DOM/schema thay đổi làm agent dừng an toàn; timeout sau khi click
không tự click lại trước khi reconcile.

**Ngoài phạm vi:** nhập password/MFA/CAPTCHA tự động, anti-bot bypass và thao tác
ngoài allowlisted host/tab.

## Step 7 — Evaluation, memory và candidate selection

**Mục tiêu:** Chọn alpha dựa trên policy/version/evidence và lịch sử thực nghiệm,
không dựa trên một metric đơn lẻ.

**Việc làm:**

- Lưu simulation/evaluation đầy đủ: settings, metrics, period, execution mode,
  correlation/exposure/turnover/decay/stability nếu provider trả về.
- Chuẩn hóa split `is/os` của Brain thành `train/test`, so sánh time split khi
  dữ liệu cho phép và đánh dấu missing metric.
- Tạo scorecard, rejection reason, candidate queue và history-driven mutation.
- Không cho LLM tự đổi threshold sau khi candidate fail.

**Acceptance:** score truy ngược được về result/policy/source hash; REAL và
SIMULATED không trộn; queue item immutable sau approval; thiếu metric bắt buộc
sẽ fail hoặc needs-review; candidate live phải có train/test metrics, đạt ngưỡng
holdout và không vượt train–test Sharpe gap trong policy.

**Ngoài phạm vi:** portfolio management, trading và investment recommendation.

## Step 8 — Xây Submit Agent và reconciliation

**Mục tiêu:** Cho phép autonomous submit đúng mục tiêu người dùng, nhưng chỉ
sau preflight và qua browser tool riêng biệt.

**Việc làm:**

- Tạo `SubmissionRequest`, preflight report, candidate/evidence/policy hash,
  duplicate check, quota check và idempotency key.
- Chỉ expose `submit_alpha` khi `AUTONOMOUS_SUBMIT_ENABLED=true`, contract
  verified, session đúng account, candidate đạt policy và operation chưa chạy.
- Sau submit phải đọc trạng thái UI, lưu confirmation/evidence và reconcile
  unknown result; không retry mù.
- Gửi notification cục bộ cho success/failure/unknown/blocked.

**Acceptance:** dry-run tạo payload nhưng không click submit; mọi gate fail thì
không có write; submit thành công/unknown đều có audit và reconciliation;
candidate trùng không submit lần hai.

**Ngoài phạm vi:** tự xử lý CAPTCHA/MFA/consent, đổi policy để ép submit và
submit qua endpoint chưa được cho phép.

## Step 9 — Chạy autonomous worker 24/7 trên máy cá nhân

**Mục tiêu:** Chạy research factory liên tục, bounded và observable trong Docker
Compose.

**Việc làm:**

- Scheduler tạo iteration theo quota và catalog coverage strategy, không brute
  force toàn bộ matrix vô hạn.
- Worker lease/heartbeat, backoff, dead-letter, circuit breaker và recovery.
- CLI/API local: start, pause, resume, stop, status, queue, approve-policy,
  emergency-stop, export-report.
- Log structured, metrics cost/quota/latency/success và daily Vietnamese report.

**Acceptance:** máy restart không mất run; emergency stop ngăn submit tiếp theo;
rate-limit/auth/schema failure dừng loop; mỗi iteration có report/evidence;
resource budget máy cá nhân được tôn trọng.

**Ngoài phạm vi:** cloud failover và multi-host distributed execution.

## Step 10 — Test, pilot và mở khóa autonomous submit

**Mục tiêu:** Chứng minh hệ thống an toàn trước khi bật tự submit thật.

**Việc làm:**

- Unit: graph transitions, policy, AST, budgets, redaction, evidence.
- Integration: PostgreSQL checkpoint/lease, restart, idempotency và artifact.
- Contract: cli-proxy-api và browser fixture/sandbox.
- E2E: source -> research -> expression -> simulation -> evaluation -> fake
  submit -> reconciliation.
- Pilot local 72 giờ với submit off/dry-run; sau đó mở từng gate theo checklist.

**Acceptance:** test suite pass; không có secret leak; restart/pause/stop pass;
pilot không có external action ngoài policy; chỉ khi checklist được ký mới
set `AUTONOMOUS_SUBMIT_ENABLED=true`.

**Ngoài phạm vi:** coi pilot pass là bảo đảm alpha có lợi nhuận.

## Verification commands

```text
docker compose config --quiet
docker compose up --build -d
docker compose exec -T api uv run alembic current
docker compose exec -T api uv run python -m compileall -q src
curl -fsS http://127.0.0.1:8000/healthz
curl -fsS http://127.0.0.1:8000/readyz
uv run pytest -q
uv run ruff check src tests main.py
uv run mypy src/brain_research main.py
```

## Gate mở khóa theo thứ tự

```text
G0 config/secret valid
 -> G1 source/evidence valid
 -> G2 LLM structured output valid
 -> G3 expression/catalog valid
 -> G4 browser session/account valid
 -> G5 simulation result reconciled
 -> G6 evaluation policy pass
 -> G7 submit preflight + idempotency
 -> G8 autonomous submit enabled
```

Trạng thái hiện tại: G0 đã xác minh cho local/Docker và G2 đã xác minh bằng
structured smoke với CLIProxyAPI; G1/G3 đã có implementation và test coverage.
G4–G5 chờ browser/CDP và simulation thật; G6 chờ authoritative metrics live;
G7–G8 tiếp tục bị khóa cho tới khi Submit contract, preflight và pilot được
xác nhận.

---

*Mọi thay đổi phạm vi phải cập nhật PRD trước, sau đó cập nhật plan và decision
log theo `docs/dev_rules/AI_DOCUMENT_RULES.md`.*
