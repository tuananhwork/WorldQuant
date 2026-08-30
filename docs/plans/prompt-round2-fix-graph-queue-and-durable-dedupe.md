# Prompt vòng 2 sửa candidate queue và durable dedupe

**Trạng thái:** READY
**Ngày cập nhật:** 2026-08-30
**Mục tiêu:** Giao cho một chat khác sửa các lỗi còn lại sau implementation vòng 1 trong autonomous graph, đặc biệt là vòng lặp queue và dedupe qua restart.
**Nguồn tham chiếu:** `docs/plans/prompt-fix-autonomous-graph-control-flow.md`, current working tree và audit implementation ngày 2026-08-30.
**Assumption:** Toàn bộ thay đổi vòng 1 trong working tree là thay đổi cần được bảo toàn và sửa nối tiếp, không được reset hoặc overwrite.
**Câu hỏi mở:** Dedupe cross-run có phải policy mặc định hay chỉ within-run; trước khi thay contract phải đọc PRD/tests và ghi rõ quyết định.
**Người/agent tạo:** DeepSeek Harness
**Phạm vi:** `graph/autonomous.py`, graph state/workflow, persistence dedupe seam và regression tests.
**Ngoài phạm vi:** Generation/refinement, research memory hydration và benchmark.
**Change log:** 2026-08-30 — tạo remediation prompt sau audit implementation vòng 1.

## Prompt để gửi cho chat triển khai

Bạn đang làm việc trong repository WorldQuant với nhiều thay đổi **chưa commit** từ implementation vòng 1. Đọc `CLAUDE.md`, instruction theo thư mục, `docs/plans/prompt-fix-autonomous-graph-control-flow.md`, current diff và tests trước khi sửa. Không reset, checkout hoặc overwrite mù working tree.

Đây là nhiệm vụ implementation test-first. Chỉ sửa graph/state/persistence seam và tests cần thiết.

## Hai blocker phải sửa

### 1. GraphRecursionError khi queued candidate tiếp tục fail

Current implementation dùng `next_candidate_queued=True` khi pop candidate từ queue nhưng không consume/reset flag đúng lúc. Nếu queued candidate static-invalid, duplicate hoặc simulation-failed:

1. candidate đi tới `persist_memory`;
2. `next_candidate_queued` vẫn true;
3. persist không pop candidate kế tiếp;
4. route quay lại `static_validate` với candidate lỗi;
5. graph lặp tới `GraphRecursionError`.

Audit đã tái hiện độc lập:

```text
candidate 1 invalid
candidate 2 invalid
candidate 3 valid
→ GraphRecursionError: Recursion limit of 25 reached
```

Đọc các vùng current code:

- `src/brain_research/graph/autonomous.py:595-658`;
- `src/brain_research/graph/autonomous.py:1827-1856`;
- `src/brain_research/graph/autonomous.py:1936-1963`.

### 2. Audit-event dedupe đang kiểm tra sai type

Current code dùng `isinstance(e, dict)` trên `current.audit_events`. Sau `GraphStateModel.from_state()`, phần tử là Pydantic `AuditEvent`, nên check này luôn false.

Closure `seen` mất khi graph/process rebuild. Test restart hiện dùng test-local Python closure, không chứng minh durable dedupe.

## Yêu cầu thiết kế bắt buộc

1. Định nghĩa lifecycle rõ cho flag/action candidate:
   - candidate vừa được pop khỏi queue;
   - candidate đang xử lý;
   - candidate đã terminal ở candidate scope;
   - queue cần advance.
2. Nếu giữ `next_candidate_queued`, flag phải được consume/reset đúng một lần trước hoặc ngay khi candidate bắt đầu validation. Không dùng flag sticky qua toàn candidate lifecycle.
3. Có thể thay boolean bằng explicit continuation/candidate action nếu đơn giản và ít lỗi hơn, nhưng không over-engineer.
4. Static-invalid, duplicate, deterministic simulation failure và evaluation rejection phải:
   - persist candidate outcome;
   - advance queue nếu còn;
   - không re-run candidate cũ;
   - không làm run terminal nếu còn continuation hợp lệ.
5. Operational statuses vẫn fail-closed:
   - `PAUSED`;
   - `AUTH_REQUIRED`;
   - `RATE_LIMITED`;
   - `UNKNOWN_EXTERNAL_RESULT`;
   - emergency stop;
   - contract/identity mismatch;
   - exhausted budget.
6. Dedupe phải đọc đúng typed `AuditEvent` hoặc durable fingerprint state/repository. Không phụ thuộc duy nhất vào process-local closure.
7. Phân biệt và document:
   - within-run candidate dedupe;
   - cross-run research dedupe;
   - submission idempotency.
8. `MUTATE_CANDIDATE`, `CONTINUE_HYPOTHESIS`, `MODIFY_HYPOTHESIS` không được route candidate cũ về static validation nếu chưa có candidate mới. Nếu mutation không sinh output, route phải có fallback/stop reason rõ.

## Tests phải viết trước

1. Queue ba phần tử: invalid → invalid → valid; candidate thứ ba phải được simulate, không recursion.
2. Queue: duplicate → duplicate → unique; unique phải được simulate đúng một lần.
3. Queue: simulation FAILED → simulation FAILED → SUCCEEDED; cả ba được thử đúng một lần.
4. Mixed: invalid → duplicate → simulation FAILED → valid.
5. Sau khi pop candidate, `next_candidate_queued` hoặc action tương đương được consume; assert state transition trực tiếp.
6. Restart bằng checkpointer/graph rebuild không dùng test-local closure: fingerprint trong persisted audit/state/repository bị nhận là duplicate.
7. Typed `AuditEvent` fingerprint lookup được test trực tiếp.
8. Mutation decision khi không tạo candidate mới không revalidate candidate cũ.
9. `PAUSED`, `AUTH_REQUIRED`, `RATE_LIMITED`, `UNKNOWN_EXTERNAL_RESULT` dừng trước simulation tiếp theo.
10. Invocation hoàn tất dưới recursion limit mặc định cho mọi case trên.

Không chấp nhận assertion yếu như:

```python
assert status in (RUNNING, COMPLETED, BLOCKED)
```

Test phải assert candidate IDs/expressions đã được xử lý, số lần simulation, final disposition và không có duplicate execution.

## Acceptance criteria

- Probe invalid → invalid → valid không còn `GraphRecursionError`.
- Mỗi queued candidate được xử lý tối đa một lần.
- Candidate queue được drain theo thứ tự.
- Candidate-level failure không làm mất candidate sau nó.
- Durable dedupe hoạt động sau graph rebuild mà không dùng process-local closure trong test.
- Operational safety statuses vẫn terminal.
- Không tăng recursion limit để che infinite loop.
- Không xóa/nới tests cũ.

## Verification

```bash
uv run pytest -q tests/acceptance/test_autonomous_control_flow_regression.py
uv run pytest -q tests/acceptance/test_graph_restart.py
uv run pytest -q tests/acceptance/test_closed_loop_cross_run.py
uv run pytest -q tests/acceptance/test_autonomous_research_scenarios.py
uv run ruff check src tests main.py
uv run mypy src/brain_research
uv run python -m compileall -q src tests main.py
```

Sau focused tests, chạy full suite. Nếu timeout, dùng test grouping để xác định file/test treo; không tuyên bố full pass khi chưa hoàn tất.

## Không được làm

- Không sửa generation/refinement hoặc benchmark.
- Không tăng recursion limit như một fix.
- Không chuyển candidate failure trở lại whole-run `BLOCKED` chỉ để tránh loop.
- Không dùng test-only global set/closure làm bằng chứng durable dedupe.
- Không sửa/xóa DB và historical artifacts.

## Báo cáo cuối

Nêu rõ state machine trước/sau, cách consume queue flag/action, dedupe scope, file sửa, tests và kết quả, full-suite status và rủi ro còn lại.
