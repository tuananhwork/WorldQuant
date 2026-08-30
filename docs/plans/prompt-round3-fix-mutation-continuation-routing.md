# Prompt vòng 3 sửa mutation và continuation routing

**Trạng thái:** READY
**Ngày cập nhật:** 2026-08-30
**Mục tiêu:** Hoàn thiện state machine sau khi candidate queue đã được sửa, bảo đảm mutation/continuation decision không đưa candidate cũ quay lại static validation.
**Nguồn tham chiếu:** `docs/plans/prompt-round2-fix-graph-queue-and-durable-dedupe.md`, current working tree và audit vòng 2.
**Assumption:** Queue draining, typed `AuditEvent` dedupe và operational fail-closed hiện đã đúng và phải được bảo toàn.
**Câu hỏi mở:** Khi mutation/planner không sinh candidate mới, policy đúng là new hypothesis, abandon hay complete; phải derive từ existing `ExperimentDecision`, budget và PRD, không tự chọn im lặng.
**Người/agent tạo:** DeepSeek Harness
**Phạm vi:** LangGraph decision routing, mutation/planner handoff và control-flow regression tests.
**Ngoài phạm vi:** Candidate generation algorithms, memory persistence và benchmark.
**Change log:** 2026-08-30 — tạo prompt vòng 3 từ audit implementation vòng 2.

## Prompt để gửi cho chat triển khai

Bạn đang làm việc trên WorldQuant working tree có nhiều thay đổi chưa commit từ vòng 1–2. Đọc `CLAUDE.md`, current diff, các prompt graph trước và tests hiện tại. Không reset, checkout hoặc overwrite thay đổi của agent khác.

Thực hiện implementation test-first. Chỉ sửa graph/state/planner seam và tests cần thiết.

## Lỗi còn lại phải sửa

Probe current code:

```text
MUTATE_CANDIDATE    -> static_validate
CONTINUE_HYPOTHESIS -> static_validate
MODIFY_HYPOTHESIS   -> static_validate
NEW_HYPOTHESIS      -> hypothesis_agent
```

Tại `src/brain_research/graph/autonomous.py:1879-1885`, các decision mutation/continuation unconditionally route tới `static_validate`, kể cả khi:

- `next_candidate_queued=False`;
- queue rỗng;
- candidate hiện tại đã `EVALUATED`, `REJECTED`, `DUPLICATE` hoặc hoàn tất;
- mutation/planner chưa tạo candidate mới.

Hậu quả là candidate cũ đi lại:

```text
static_validate -> dedupe -> persist_memory
```

và có thể bị duplicate hoặc chạy lại thay vì tạo continuation mới.

## Yêu cầu thiết kế

1. Routing phải dựa trên explicit action/output, không chỉ `research_decision` và không suy ra candidate mới từ việc candidate object tồn tại.
2. Phân biệt tối thiểu:
   - candidate mới đã queue/ready để validate;
   - mutation được yêu cầu nhưng chưa chạy;
   - mutation đã chạy nhưng không sinh candidate;
   - continue hypothesis cần generate expression mới;
   - modify hypothesis cần planner/hypothesis path;
   - new hypothesis;
   - no valid continuation/budget exhausted.
3. `static_validate` chỉ được route tới khi state chứng minh có candidate mới chưa validate.
4. `MUTATE_CANDIDATE` phải đi qua mutation/planning node. Nếu mutation sinh candidates, queue chúng rồi validate đúng một lần.
5. Nếu mutation trả empty:
   - không revalidate old candidate;
   - route theo bounded fallback có lý do rõ, ví dụ modify/new hypothesis hoặc abandon theo existing policy;
   - ghi audit event cụ thể.
6. `CONTINUE_HYPOTHESIS` phải gọi expression generation/planner path, không validate old candidate.
7. `MODIFY_HYPOTHESIS` phải tới hypothesis/planner path phù hợp.
8. Queue/dedupe fixes vòng 2 phải giữ nguyên.
9. Operational statuses tiếp tục fail-closed.
10. Không tăng iteration/recursion limits để che loop.

## Tests bắt buộc

1. Old evaluated candidate + `MUTATE_CANDIDATE` + mutation sinh candidate mới:
   - candidate mới khác fingerprint;
   - candidate cũ không được static-validate/simulate lại;
   - candidate mới được thử đúng một lần.
2. Mutation trả empty:
   - không route `static_validate` với old candidate;
   - có deterministic fallback/terminal reason;
   - không loop.
3. `CONTINUE_HYPOTHESIS` tạo generation invocation mới và không re-run old candidate.
4. `MODIFY_HYPOTHESIS` tạo/đổi hypothesis state trước expression generation.
5. `NEW_HYPOTHESIS` vẫn route đúng.
6. Queue candidate mới có precedence rõ so với decision action.
7. Candidate queue invalid/duplicate/failed chains vòng 2 vẫn pass.
8. Safety statuses không gọi mutation/generation/simulation tiếp.
9. Audit events chứng minh action path: requested, produced/empty, fallback.
10. Mọi scenario hoàn tất dưới recursion/iteration bound mặc định.

Loại bỏ assertion yếu hiện có như:

```python
assert status in (RUNNING, COMPLETED, BLOCKED)
assert candidate_changed or simulation_count >= 2
```

Thay bằng exact assertions cho candidate ID/fingerprint, node events và simulation call count.

## Acceptance criteria

- Probe old candidate với ba decision trên không còn trả `static_validate` nếu chưa có candidate mới.
- Candidate cũ không bị simulation lại.
- Empty mutation không tạo duplicate loop.
- Exact regression tests chứng minh đúng action path.
- Queue draining và durable dedupe tests vòng 2 vẫn green.
- Không nới safety gates.

## Verification

```bash
uv run pytest -q tests/acceptance/test_autonomous_control_flow_regression.py
uv run pytest -q tests/acceptance/test_autonomous_research_scenarios.py
uv run pytest -q tests/acceptance/test_closed_loop_cross_run.py
uv run pytest -q tests/acceptance/test_graph_restart.py
uv run ruff check src tests main.py
uv run mypy src/brain_research
uv run python -m compileall -q src tests main.py
```

Sau focused tests, chạy full suite hoặc xác định chính xác test group gây timeout.

## Không được làm

- Không revert queue/dedupe fixes.
- Không coi duplicate old candidate là mutation fallback hợp lệ.
- Không sửa benchmark hoặc memory hydration.
- Không dùng broad status assertions.
- Không tăng recursion limit.

## Báo cáo cuối

Nêu state/action contract trước và sau, routing table, empty-mutation behavior, file sửa, exact tests và rủi ro còn lại.
