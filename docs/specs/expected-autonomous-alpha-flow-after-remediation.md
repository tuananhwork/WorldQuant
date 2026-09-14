# Luồng chạy kỳ vọng sau remediation của Autonomous Alpha Research

- **Trạng thái:** IN_PROGRESS — contract kiểm chứng sau implement
- **Ngày cập nhật:** 2026-09-13
- **Mục tiêu:** Mô tả luồng runtime kỳ vọng sau khi hoàn tất remediation cho research lineage, semantic field coverage, diagnostic feedback, candidate queue và terminal routing.
- **Nguồn tham chiếu:** src/brain_research/graph/autonomous.py; src/brain_research/graph/state.py; src/brain_research/application/pipeline_contracts.py; src/brain_research/application/context_compiler.py; src/brain_research/application/generation.py; docs/ops/worldquant-brain-runtime.md; các simulation/diagnostic/observability specs liên quan.
- **Assumption:** direct_api là adapter mặc định cho simulation; node tên browser_simulate là tên lịch sử của graph và không đồng nghĩa với việc phải điều khiển browser UI.
- **Assumption:** local runtime có thể dùng SQLite; Docker runtime dùng PostgreSQL 17, proxy LLM ở host và tự chạy Alembic migration trước khi API khởi động.
- **Câu hỏi mở:** Có tách riêng trạng thái PROMISING_FOR_OPTIMIZATION khỏi PROMOTE trong domain enum hay giữ compatibility bằng một field readiness mới?
- **Câu hỏi mở:** Ngưỡng semantic coverage tối thiểu sẽ nằm trong EvaluationPolicy, PipelineContract hay một policy snapshot riêng?
- **Người/agent tạo:** Codex
- **Lịch sử thay đổi:**
  - 2026-09-14: Cập nhật luồng Phễu Đa Giả Thuyết (Multi-Hypothesis Funnel) với hypothesis_queue (N hypotheses/packet), sinh M candidates/hypothesis, lọc CPU local gate và kích hoạt luồng Tiến hóa (Mutation/Crossover) khi alpha đạt threshold theo Decision 58 và Spec 58.
  - 2026-09-14: ghi nhận remediation plan cho lỗi near-pass phát `PROMOTE` khi evaluation chưa pass, external-unknown thiếu terminal summary, optimizer thiếu deadline cấp node và lifecycle finalization cần bounded timeout; live rerun `run-price-momentum-routing-fixed-live` xác nhận queue còn lại phải được lưu cùng `NEEDS_REVIEW`.
  - 2026-09-13: Khởi tạo contract flow sau audit hai autonomous run 64df2f5e... và e814c24d....
  - 2026-09-14: Bổ sung bounded historical-expression exclusion trước generation sau live run `run-db94203-live`.
  - 2026-09-13: Bổ sung handoff contract, invariant forward dữ liệu và tiêu chí xác nhận live run.
  - 2026-09-14: Bổ sung bounded authoritative intent-field rotation sau live runs `run-0847a59-live` và `run-81a6f50-live`.

## 1. Phạm vi và nguyên tắc

Tài liệu này mô tả hành vi cần quan sát sau implement. Nó không tự xác nhận rằng các remediation đã hoàn tất và không thay thế test hoặc live run.

Phạm vi gồm:

- research packet và provenance xuyên suốt graph;
- hypothesis card và intent-to-field binding;
- expression semantic coverage trước simulation;
- truyền failure context từ evaluate/analyze về planner và expression;
- candidate queue, dedupe, mutation, circuit breaker và terminal routing;
- policy, quota, lease, idempotency, persistence và audit logging;
- điều kiện trước optimization, robustness, preflight và submission.

Không thuộc phạm vi:

- thiết kế alpha cụ thể hoặc đảm bảo một hypothesis sẽ có Sharpe cao;
- nới lỏng EVALUATION_MIN_SHARPE, EVALUATION_MIN_FITNESS hoặc WQ checks để biến near-pass thành pass;
- tự động bật autonomous submit;
- thay thế xác nhận submission thật trên WorldQuant BRAIN.

## 2. Runtime preflight

Trước khi graph xử lý candidate, runtime phải xác nhận:

1. Cấu hình được nạp từ file .env với prefix WQB_* và các biến LLM hiện hành.
2. Local proxy LLM khả dụng tại LLM_BASE_URL; trong Docker, API/worker gọi proxy qua host.docker.internal:8317.
3. Database đã sẵn sàng:
   - local: DATABASE_URL=sqlite:///./.local/brain-research.db;
   - Docker: PostgreSQL 17 với postgresql+psycopg://...;
   - container API chạy alembic upgrade head trước Uvicorn;
   - runtime initialization vẫn kiểm tra schema và bổ sung missing columns/indexes an toàn.
4. WQB_ADAPTER_MODE=direct_api được dùng cho simulation mặc định.
5. WQB_AUTONOMOUS_SUBMIT_ENABLED=false và WQB_SUBMIT_CONTRACT_VERIFIED=false vẫn là mặc định an toàn.
6. Lease run, quota simulation/submission, emergency stop và pause state đều được kiểm tra trước external action.

Nếu preflight fail, graph không gọi external simulation/submission. State phải chứa status, blocked_gate, reason, run_id và terminal summary đủ để resume hoặc operator xử lý.

## 3. Luồng graph kỳ vọng

~~~mermaid
flowchart TD
    A[START] --> B[load_policy]
    B -->|policy ok| C[load_catalog]
    C --> D[research_agent]
    D --> E[research_manager]
    E --> F[hypothesis_agent]
    F --> G[planner_agent]
    G --> H[expression_agent]
    H --> I[static_validate]
    I --> J[dedupe]
    J -->|unique| K[browser_simulate adapter]
    J -->|duplicate/rejected early| Q[persist_memory]
    K --> L[evaluate]
    L --> M[analyze]
    M --> N[research_decision]
    N -->|next candidate| I
    N -->|modify hypothesis| F
    N -->|new research| D
    N -->|validated promising candidate| O[optimize/robustness]
    O --> P[submit_preflight]
    P -->|submit gates pass| R[browser_submit adapter]
    P -->|not authorized/eligible| Q
    R --> S[reconcile]
    S --> Q
    Q -->|queue or next decision remains| I
    Q -->|terminal| T[END]
~~~

browser_simulate và browser_submit là tên node tương thích ngược trong graph. Với direct_api, chúng gọi adapter HTTP; không được dùng tên node để suy ra rằng UI browser đã được điều khiển.

## 4. Contract dữ liệu giữa các node

### 4.1 Research packet

research_agent tạo packet bất biến cho một research turn. Packet phải giữ:

- packet_id, lineage_id, context_snapshot_hash;
- source URI, source hash, publication/as-of date và locator;
- claim-level evidence, không gộp nhiều paper thành một claim mơ hồ;
- target_categories, target_field_keywords, target_intents;
- transferability/evidence quality và lý do đủ hoặc không đủ để promotion.

research_manager chỉ được phân bổ theme, budget và opportunity. Allocation contract không được thay thế claim, mechanism hoặc target intent của packet.

### 4.2 Hypothesis card và Hypothesis Queue

hypothesis_agent khi nhận được Research Packet sẽ thực hiện phân tích và sinh ra $N \in [3, 6]$ giả thuyết độc lập kinh tế (đại diện cho các góc nhìn khác nhau như Value, Momentum, Quality, Sentiment, Volatility).

1. Giả thuyết chính được chọn làm Active Hypothesis và đóng gói thành canonical card có:
   - hypothesis_id, packet_id, lineage_id, card_hash;
   - statement, mechanism, expected direction và horizon;
   - supporting claim IDs;
   - required intents và allowed proxy intents;
   - falsification criteria;
   - catalog grounding summary.
2. Các giả thuyết rảnh rỗi $(N-1)$ còn lại được lưu vào `hypothesis_queue` thuộc `GraphStateModel`.
3. Trong các vòng lặp tiếp theo, `hypothesis_agent` ưu tiên rút giả thuyết rảnh rỗi từ `hypothesis_queue` ra xử lý trước khi cần re-ingest hoặc re-crawl bài báo/tài liệu mới.

hypothesis_agent phải tạo canonical card có:

- hypothesis_id, packet_id, lineage_id, card_hash;
- statement, mechanism, expected direction và horizon;
- supporting claim IDs;
- required intents và allowed proxy intents;
- falsification criteria;
- catalog grounding summary.

Nếu structured LLM completion lỗi hoặc evidence không đủ, card không được silently biến abstract của paper thành một active trading hypothesis. Hệ thống phải chọn một trong hai đường:

- retry/research với contract đầy đủ;
- lưu EXPLORATION_ONLY và không cho chạy live simulation.

### 4.3 Planner và field binding

planner_agent nhận toàn bộ card contract, không chỉ nhận statement rút gọn. Plan phải mang:

- plan_id, hypothesis_id, card_hash;
- simulation settings;
- required intents;
- failure context và reflection directives hiện hành;
- expected information gain và parent experiment nếu là refinement.

field_intent_map phải lưu từng binding với intent, field, mapping kind, score, unit, delay, coverage, supported horizons và rationale. SUPPORTED chỉ có nghĩa mapping vượt qua metadata gate; không được coi đó là bằng chứng alpha.

Khi một intent có nhiều proxy authoritative hợp lệ, mapper được phép xoay trong bounded pool bằng seed deterministic từ `card_hash` và `hypothesis_id`. Cùng card phải replay ra cùng field; card lineage khác có thể khám phá proxy khác. Rotation không được chọn event/unknown metadata và không thay thế semantic, unit, operator, duplicate hoặc evaluation gates.

### 4.4 Candidate và expression coverage

Mỗi candidate phải mang đủ:

- bounded candidate_id và parent_candidate_id;
- hypothesis_id, plan_id, packet_id, card_hash;
- field intents thực sự được dùng;
- normalized expression, AST/semantic signature và lineage;
- source failure context nếu candidate là mutation/jump/crossover.

Trước simulation, expression gate phải kiểm tra:

1. FASTEXPR syntax, arity, operator và lookback;
2. field/operator catalog compatibility;
3. denominator, unit, horizon và event-field constraints;
4. semantic coverage theo thesis slice;
5. AST/field/operator novelty so với candidate đã thử.

expression_coverage=PARTIAL hoặc UNSUPPORTED không được đi qua browser_simulate. Candidate phải bị quarantine/reject sớm với reason có cấu trúc.

## 5. Candidate lifecycle

### 5.1 Generation, Local CPU Gate và Evolutionary Refinement

expression_agent tạo batch $M \in [4, 6]$ candidate alphas cho mỗi giả thuyết (điều khiển bởi `research_max_candidates`).

Tất cả candidate alphas phải trải qua **Bộ Lọc Local CPU (Fast Local Gate)** trước khi gửi đi Simulation:
1. `StrictAstPreflightValidator`: Kiểm tra cú pháp AST, số lượng đối số operator, lookback positive constraint, giới hạn lồng ghép.
2. `ExpressionFeasibilityGate`: Kiểm tra đơn vị và tương thích catalog.
3. `semantic_signature`: Kiểm tra deduplication ngữ nghĩa (intra-run & cross-run).

Chỉ những candidate $K$ đạt chuẩn local CPU mới được gửi đi WorldQuant Simulation API.

**Luồng Tiến Hóa Đột Phá (Evolutionary Refinement Loop)**:
Khi một candidate alpha qua mô phỏng đạt kết quả `PASSED` (Sharpe $\ge 1.25$, Fitness $\ge 1.0$), candidate đó trở thành `Parent Alpha`. `_analyze_node` và `ExperimentPlanner` sẽ tự động chuyển `workflow_mode` sang `exploitation`, kích hoạt luồng đột phá:
- `MUTATION`: Biến đổi operator, cửa sổ time-series, smoothing.
- `CROSSOVER`: Lai tạo cây AST giữa 2 parent candidates thành công.
- `NEUTRALIZATION` & `SMOOTHING`: Tối ưu turnover và trung hòa rủi ro.

expression_agent tạo batch bounded. Mỗi batch phải ghi audit:

- số candidate được sinh;
- số candidate bị reject và lý do;
- field map/card hash/prompt hash;
- coverage từng candidate;
- novelty score và candidate lineage.

Provider-batch diversity phải được kiểm tra trước khi một survivor được expose
cho static validation. Nếu một batch có expression hợp lệ về syntax nhưng các
expression được semantic-admit đều trùng structural fingerprint với lịch sử,
expression agent phải thử bounded catalog fallback đã seed theo card/hypothesis,
scope và exclusion context. Fallback chỉ được dùng nếu compiler và semantic
gate vẫn admit candidate; nếu không có candidate mới hợp lệ, hệ thống giữ
candidate semantic-admitted như last-resort compatibility và ghi rõ
`structural_repeat`/diagnostic telemetry. Không được biến novelty thành
evaluation pass hoặc bỏ qua semantic, duplicate, WQ và submission gates.

Candidate hợp lệ đi qua static_validate, sau đó dedupe. Dedupe phải phân biệt:

- exact duplicate;
- semantic/AST duplicate;
- external duplicate đã từng simulate;
- candidate mới nhưng bị policy gate chặn.

Duplicate không được quay lại validation vô hạn. Nếu queue còn candidate khác, consume queue; nếu queue hết, chuyển sang decision hoặc kết thúc theo budget/circuit breaker.

Trước khi tạo batch, service phải đọc lịch sử expression từ `CandidateRecord` qua một query read-only, cross-run và có giới hạn. Danh sách này được forward vào `excluded_expressions` để giảm tái tạo motif cũ. Đây chỉ là tín hiệu chống lặp ở generation-time: duplicate check sau static validation vẫn là authority cuối, không được bỏ qua candidate đã tồn tại chỉ vì query lịch sử bị thiếu hoặc bị truncate. Telemetry phải cho phép kiểm tra giới hạn và số expression đã forward mà không làm phình prompt/state vô hạn.

Audit phải phân biệt provider survivor với catalog fallback bằng candidate
lineage/ID và bounded telemetry. `fallback_telemetry={}` chỉ có nghĩa fallback
không được gọi; không được diễn giải là telemetry bị mất nếu candidate là
provider output. Khi fallback được gọi, audit phải giữ pool size, selected
count, seed fingerprint và required-field preservation.

### 5.2 Simulation adapter

Trước POST /simulations, adapter phải:

- kiểm tra emergency stop, pause, lease và quota;
- tạo deterministic operation_key cho idempotency;
- lưu settings hash và candidate fingerprint;
- không retry mù khi external result không rõ;
- reconcile kết quả qua Direct API.

Simulation thành công chỉ có nghĩa là có external result. Nó không có nghĩa candidate đạt chuẩn hoặc đã submit.

### 5.3 Evaluation

evaluate tạo EvaluationDecision gồm:

- passed;
- policy version và active thresholds;
- authoritative metrics/provenance;
- train/test metric sets nếu có;
- WQ checks và rejection reasons;
- failure_context có candidate, observed metrics, threshold và signed delta.

Quality failure của một candidate là kết quả nghiên cứu bình thường. Nó phải giữ run ở RUNNING khi còn queue hoặc còn recovery path; chỉ lỗi hệ thống, auth, quota, pause, unknown external result hoặc contract violation mới có thể làm run BLOCKED/NEEDS_REVIEW.

### 5.4 Analyze và feedback

analyze phải sinh cả bản mô tả và feedback có cấu trúc:

~~~json
{
  "source_candidate_id": "...",
  "failure_code": "UNSMOOTHED_HIGH_NOISE_SIGNAL",
  "diagnostic_culprits": ["field_name"],
  "required_changes": ["..."],
  "forbidden_unchanged_subtrees": ["..."],
  "evidence_ids": ["experiment_id", "evaluation_id"]
}
~~~

Feedback phải được đưa vào state rồi forward nguyên vẹn đến planner và expression agent. Candidate mới phải chứng minh thay đổi AST/field/operator phù hợp; chỉ bọc thêm rank, add, group_neutralize quanh cùng subtree không được coi là remediation hợp lệ.

### 5.5 Research decision

Decision được phép chọn:

- CONTINUE_HYPOTHESIS: consume candidate queue;
- MUTATE_CANDIDATE, CROSSOVER, EXPLORATION_JUMP: tạo candidate mới với lineage và bounded ID;
- MODIFY_HYPOTHESIS: giữ packet/claim provenance nhưng thay hypothesis card có lý do;
- NEW_HYPOTHESIS: tạo card mới, không tái sử dụng packet metadata như thể cùng mechanism;
- ABANDON: kết thúc hypothesis khi evidence đã bác bỏ hoặc budget đã hết.

PROMOTE chỉ được dùng sau khi evaluation.passed=true, các robustness/portfolio gates bắt buộc đã đạt và không còn failure gate chưa xử lý. Near-pass chỉ được ghi là PROMISING_FOR_OPTIMIZATION hoặc readiness tương đương, không được coi là pass.

## 6. Persistence, queue và terminal routing

persist_memory phải là điểm đồng bộ cuối của mỗi candidate/experiment. Nó phải lưu:

- candidate, simulation, evaluation, analysis;
- research finding và failure context;
- updated hypothesis/card/field map;
- queue length và next candidate;
- decision đã consume;
- audit event hash chain;
- terminal summary nếu run kết thúc.

Routing kỳ vọng:

| Tình huống | Hành vi sau persist_memory |
|---|---|
| Candidate fail nhưng queue còn | Consume candidate kế tiếp, quay lại static_validate; không revalidate candidate cũ |
| Candidate duplicate | Ghi duplicate reason, consume queue hoặc tạo candidate mới có novelty; không simulate lại duplicate |
| Candidate bị contract block | Dừng candidate, chuyển sang recovery/hypothesis path; không biến thành run terminal nếu còn đường an toàn |
| Hypothesis hết budget | Tạo hypothesis mới hoặc COMPLETED_WITHOUT_SUBMISSION |
| Research budget hết | COMPLETED_WITHOUT_SUBMISSION với terminal summary đầy đủ |
| Auth/quota/pause/emergency stop | AUTH_REQUIRED, RATE_LIMITED, PAUSED hoặc BLOCKED; không external retry mù |
| External result không xác định | UNKNOWN_EXTERNAL_RESULT, reconcile trước khi quyết định candidate tiếp theo |
| Submit preflight fail | Persist lý do và giữ submit chưa thực hiện |

Terminal summary phải trả lời được:

- terminal gate/node nào;
- terminal reason;
- candidate disposition;
- simulation/evaluation status;
- metrics completeness/provenance;
- queue còn bao nhiêu candidate;
- submission attempted/status;
- run có thể resume hay cần operator review.

Không được kết thúc một run với queue chưa rỗng mà không ghi rõ lý do external/system bắt buộc phải dừng.

## 7. Audit log và invariant kiểm chứng

Các event chính cần xuất hiện trong audit_events:

~~~text
POLICY_LOADED
CATALOG_LOADED
RESEARCH_PACKET_ACCEPTED
RESEARCH_ALLOCATED
HYPOTHESIS_ACCEPTED
EXPERIMENT_PLANNED
CANDIDATES_GENERATED
STATIC_VALIDATION_PASSED / STATIC_VALIDATION_BLOCKED
CANDIDATE_UNIQUE / CANDIDATE_DUPLICATE
EXTERNAL_RESULT_RECONCILED
EVALUATION_COMPLETED
EXPERIMENT_ANALYZED
DECISION_MADE
ALPHA_OPTIMIZED
ROBUSTNESS_EVALUATED
MEMORY_PERSISTED
SUBMISSION_PREFLIGHTED / SUBMISSION_RECONCILED
~~~

Mỗi event phải truy vết được ít nhất run_id, candidate_id nếu có, hypothesis_id, packet_id, card_hash, plan_id nếu có, status, reason và previous/event hash.

Các invariant sau phải đúng trong DB:

1. Không có simulation cho candidate có expression_coverage.status != SUPPORTED.
2. Mọi evaluation có passed, policy version, authoritative/proxy provenance và rejection reasons rõ ràng.
3. Mọi EXPERIMENT_ANALYZED thất bại đều có failure code/culprit hoặc ghi rõ diagnostic_unavailable.
4. Mọi decision sau analyze tham chiếu đến experiment/evaluation/finding tương ứng.
5. PROMOTE không tồn tại nếu evaluation tương ứng passed=false.
6. Candidate ID luôn nằm trong giới hạn model và không tăng trưởng đệ quy qua mutation/jump.
7. Candidate queue không bị bỏ qua khi run còn recovery path.
8. Simulation thành công không tự tạo submission thành công.

## 8. Acceptance criteria sau implement

### Static/unit

- Contract models reject missing lineage, invalid coverage và unbounded candidate IDs.
- Unit test chứng minh PARTIAL coverage không route đến simulation.
- Unit test chứng minh failure context được forward đến planner và expression agent.
- Unit test chứng minh duplicate/rejected candidate consume queue đúng một lần.
- Unit test chứng minh PROMOTE yêu cầu evaluation pass và downstream gates.
- Unit test chứng minh terminal routing không bỏ qua queue còn lại.

### Runtime/DB

Một autonomous run đại diện phải chứng minh bằng DB:

- source → packet → hypothesis → plan → candidate giữ nguyên lineage;
- packet claim không bị allocation overwrite;
- candidate fail tạo finding có failure context;
- candidate sau đó có AST/field/operator diff phù hợp với directive;
- không có candidate partial semantic coverage đi vào simulation;
- run kết thúc với một terminal summary nhất quán;
- nếu không pass, trạng thái là COMPLETED_WITHOUT_SUBMISSION, không phải claim submitted.

### External safety

- WQB_AUTONOMOUS_SUBMIT_ENABLED=false trong validation đầu tiên.
- Không có POST submit trong smoke validation.
- Chỉ xác nhận “submitted” khi có alpha ID thật và evidence reconcile từ WorldQuant BRAIN.

## 9. Stop condition và rollback

Dừng validation trước external action nếu xảy ra một trong các điều kiện:

- packet/hypothesis/card hash không khớp;
- field map chỉ còn proxy không được card cho phép;
- expression coverage partial/unsupported;
- metrics không authoritative hoặc không finite;
- operation_key đã tồn tại nhưng external status chưa reconcile;
- queue/terminal summary mâu thuẫn;
- database migration/lease/quota/emergency-stop không ở trạng thái an toàn.

Rollback vận hành:

1. tắt RESEARCH_LOOP_ENABLED và autonomous submit;
2. tạo pause/emergency stop theo runbook;
3. giữ nguyên audit/checkpoint để điều tra, không xoá log;
4. quay về adapter/pipeline mode ổn định trước đó;
5. chỉ resume sau khi invariant DB và migration đã được kiểm tra.

## 10. Tài liệu liên quan

- docs/ops/worldquant-brain-runtime.md: khởi động runtime, Docker proxy, migration, quota và submit gate.
- docs/specs/worldquant-brain-router-and-loop-resilience-spec.md: bounded candidate ID, circuit breaker và loop resilience.
- docs/specs/worldquant-brain-simulation-guardrails-and-coverage-gate.md: simulation preflight và coverage gate.
- docs/specs/worldquant-brain-diagnostic-attribution-spec.md: diagnostic attribution và feedback contract.
- docs/specs/worldquant-brain-observability-and-tracing-spec.md: node input/output, score và trace context.

## 11. Handoff contract sau implement

Phần này là contract quan sát được khi chạy thật. Mỗi node phải nhận đúng snapshot
của node trước, tạo output có cấu trúc, rồi persist output trước khi routing tiếp.
Không node nào được tự dựng lại context từ topic, tên field hoặc candidate cũ nếu
context đó đã có trong `GraphState`.

| Handoff | Input bắt buộc | Output phải forward | Gate trước khi đi tiếp |
|---|---|---|---|
| `research_agent → research_manager` | packet, source manifest, claim IDs, target scope | allocation contract, opportunity ID, selected theme, budget | packet hash và source evidence còn nguyên |
| `research_manager → hypothesis_agent` | allocation contract + packet provenance | hypothesis, mechanism, direction, horizon, required intents | hypothesis có card/hash/lineage và evidence eligibility |
| `hypothesis_agent → planner_agent` | canonical card + field-intent map | plan, simulation settings, failure context hiện tại | card hash, intent map và settings cùng hypothesis |
| `planner_agent → expression_agent` | plan + card + packet + reflection directives | bounded expression batch, prompt hash, candidate lineage | không mất required intents hoặc failure directives |
| `expression_agent → static_validate` | candidate batch + card hash + intent map | normalized AST, semantic signature, expression coverage | chỉ `SUPPORTED` mới được route đến simulation |
| `static_validate → dedupe` | validated candidates | exact/semantic duplicate result, queue | duplicate không được gọi external action |
| `dedupe → simulation` | unique candidate + settings | operation key, fingerprint, settings hash | lease/quota/pause/emergency-stop/idempotency đều pass |
| `simulation → evaluate` | reconciled external result | metrics, provenance, WQ checks, operation status | result finite và status đã reconcile |
| `evaluate → analyze` | policy snapshot + scorecard + rejection reasons | passed, failure codes, diagnostic culprit, signed delta | thiếu metrics hoặc policy provenance là block |
| `analyze → research_decision` | finding + source candidate + evidence IDs | queue/mutation/pivot decision, next candidate lineage | decision tham chiếu experiment/evaluation/finding hiện tại |
| `research_decision → persist_memory` | decision + updated GraphState | checkpoint, queue, terminal summary, event hash | queue và terminal status không mâu thuẫn |
| `submit_preflight → reconcile` | only passed candidate + downstream gates | request hash, external alpha ID, reconcile evidence | không gọi submit nếu preflight chưa pass |

### 11.1 Invariant forward dữ liệu

Với mọi candidate được simulate, phép join sau phải trả đúng một dòng lineage:

```text
run_id
  → research_packets.packet_id
  → research_hypotheses.hypothesis_id
  → hypothesis_card.card_hash
  → candidates.candidate_id
  → simulations.operation_key
  → evaluations.policy_version
  → experiments.experiment_id
  → research decision evidence_ids
```

Các trường sau không được đổi ngầm giữa node:

- `packet_id`, `hypothesis_id`, `card_hash`, `plan_id`;
- `required_intents` và từng binding trong `field_intent_map`;
- `simulation_settings`, `operation_key` và fingerprint;
- `failure_context`, `diagnostic_culprits`, `reflection_directives`;
- `policy_version`, thresholds và metric provenance.

Nếu cần đổi hypothesis, hệ thống phải tạo `hypothesis_id/card_hash` mới và ghi
parent/evidence IDs; không được ghi đè card cũ rồi tiếp tục dùng candidate lineage
cũ như thể cùng một thesis.

### 11.2 Expected queue/terminal sequence

Khi một candidate bị reject về chất lượng nhưng còn queue, sequence kỳ vọng là:

```text
EVALUATION_COMPLETED(false)
→ EXPERIMENT_ANALYZED
→ DECISION_MADE(CONTINUE_HYPOTHESIS/NEXT_CANDIDATE_FROM_QUEUE)
→ MEMORY_PERSISTED
→ QUEUE_CANDIDATE_CONSUMED
→ STATIC_VALIDATION
→ DEDUPE
→ SIMULATION
```

Khi queue hết, sequence phải chọn một recovery path có bounded budget hoặc kết thúc
với `COMPLETED_WITHOUT_SUBMISSION`. Không chấp nhận trạng thái `RUNNING` vô hạn,
`GRAPH_RETURNED_NON_TERMINAL`, hoặc terminal summary ghi queue rỗng trong khi
checkpoint còn candidate chưa consume.

### 11.3 Live-run confirmation

Một run chỉ được đánh dấu đạt contract sau khi DB chứng minh đồng thời:

1. Có ít nhất một packet, hypothesis card, field map, plan, candidate và
   simulation nối được bằng lineage/hash.
2. Không có simulation nào có semantic coverage `PARTIAL` hoặc `UNSUPPORTED`.
3. Mỗi reject có evaluation policy, metric provenance và diagnostic/failure code.
4. Candidate kế tiếp có thay đổi cấu trúc phù hợp với feedback hoặc có pivot mới
   với hypothesis/card lineage mới.
5. Queue được consume đúng thứ tự hoặc terminal summary giải thích rõ stop reason.
6. Nếu có submission, `submission_operations` có status thành công, external alpha
   ID và reconcile evidence; simulation pass đơn lẻ không đủ.

Nếu chưa có external alpha ID, kết luận phải là `IN_PROGRESS` hoặc
`COMPLETED_WITHOUT_SUBMISSION`, không được ghi là thành công.
