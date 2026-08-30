# Prompt triển khai sửa autonomous graph và vòng lặp candidate

**Trạng thái:** READY
**Ngày cập nhật:** 2026-08-30
**Mục tiêu:** Cung cấp prompt độc lập để một phiên chat khác sửa các lỗi control-flow làm một candidate lỗi kết thúc toàn bộ research run.
**Nguồn tham chiếu:** `src/brain_research/graph/autonomous.py`, `src/brain_research/graph/state.py`, tests acceptance/unit liên quan và kết quả re-audit ngày 2026-08-30.
**Assumption:** Candidate-level rejection phải cho phép hệ thống tiếp tục candidate/hypothesis kế tiếp; các trạng thái an toàn vận hành như auth, quota, pause và unknown external result vẫn phải fail-closed.
**Câu hỏi mở:** Không; nếu implementation phát hiện contract mâu thuẫn, phải dừng và báo bằng chứng cụ thể.
**Người/agent tạo:** DeepSeek Harness
**Phạm vi:** LangGraph routing, candidate queue lifecycle, decision routing, dedupe persistence và regression tests.
**Ngoài phạm vi:** Thay đổi thuật toán generation, catalog, evaluation thresholds, submission contract hoặc benchmark methodology.
**Change log:** 2026-08-30 — tạo prompt từ kết quả re-audit sau code change.

## Prompt để gửi cho chat triển khai

Bạn đang làm việc trong repository WorldQuant tại root hiện hành. Hãy đọc `CLAUDE.md`, các instruction theo thư mục và code hiện tại trước khi sửa. Đây là nhiệm vụ **implementation**, không phải chỉ phân tích.

### Mục tiêu bắt buộc

Sửa autonomous research graph để:

1. Một candidate bị static-invalid, duplicate, simulation-failed hoặc evaluation-rejected **không tự động kết thúc toàn bộ run** khi vẫn còn candidate queue, mutation hợp lệ, hypothesis khác hoặc research budget.
2. Các trạng thái vận hành thật sự phải dừng vẫn giữ fail-closed:
   - `PAUSED`;
   - `AUTH_REQUIRED`;
   - `RATE_LIMITED`;
   - `UNKNOWN_EXTERNAL_RESULT`;
   - emergency stop;
   - contract/identity ambiguity;
   - exhausted duration/quota/budget.
3. Routing phải dựa trực tiếp trên `ExperimentDecision` và queue state, không suy đoán từ việc `current.candidate.expression` còn tồn tại.
4. Không được revalidate/dedupe lại candidate cũ trừ khi state biểu thị rõ có candidate mới hoặc một retry/reconciliation hợp lệ.
5. Dedupe phải sống qua graph rebuild/restart bằng durable state/repository semantics phù hợp, và phải xác định rõ dedupe scope:
   - within run;
   - cross-run/global research history;
   - submission idempotency.

### Bằng chứng lỗi hiện tại phải đọc và tái hiện

- `src/brain_research/graph/autonomous.py:584-600`: static validation failure đặt run thành `BLOCKED`.
- `src/brain_research/graph/autonomous.py:612-636`: duplicate đặt run thành `BLOCKED`; `seen` là closure in-memory.
- `src/brain_research/graph/autonomous.py:774-783`: mọi simulation status khác `SUCCEEDED` có thể thành `FAILED`.
- `src/brain_research/graph/autonomous.py:1742-1756`: non-promotion decision đều route qua `persist_memory`.
- `src/brain_research/graph/autonomous.py:1759-1814`: `BLOCKED/FAILED` là terminal và điều kiện `current.candidate.expression` đưa candidate cũ về `static_validate`.
- Runtime history trong `.local/brain-research.db`: 60 runs gồm 32 `BLOCKED`, 19 `RATE_LIMITED`, 3 `FAILED`; đây là historical evidence, không được sửa DB để làm test pass.

### Yêu cầu thiết kế

- Phân biệt rõ:
  - **candidate outcome**: invalid, duplicate, simulation failed, evaluation rejected;
  - **run outcome**: running, paused, externally ambiguous, exhausted, completed;
  - **external operation outcome**: pending, succeeded, failed, unknown.
- Ưu tiên state transition rõ ràng và tối thiểu; không thêm framework mới.
- Có thể thêm một candidate disposition/continuation action nếu thật sự cần, nhưng không tạo abstraction dư thừa.
- Candidate queue phải được pop/advance chính xác một lần; không mất candidate và không chạy lại candidate đã hoàn tất.
- Khi queue hết:
  - `MUTATE_CANDIDATE` phải route tới mutation/planning path;
  - `NEW_HYPOTHESIS` tới hypothesis agent;
  - `MODIFY_HYPOTHESIS` và `CONTINUE_HYPOTHESIS` tới planner/generation phù hợp;
  - nếu không còn continuation hợp lệ thì kết thúc có lý do rõ ràng.
- Không bypass CAPTCHA, MFA, quota, auth, submission gates hoặc unknown external result.

### Test-first bắt buộc

Viết regression tests tái hiện ít nhất các case sau trước khi sửa implementation:

1. Candidate đầu static-invalid, candidate thứ hai valid: graph phải tiếp tục candidate thứ hai.
2. Candidate đầu duplicate, candidate thứ hai unique: run không được `END` tại duplicate.
3. Simulation candidate đầu trả deterministic candidate-level failure: queue vẫn được drain.
4. `AUTH_REQUIRED`, `RATE_LIMITED`, `UNKNOWN_EXTERNAL_RESULT` và pause vẫn dừng đúng.
5. Sau một evaluation fail với `MUTATE_CANDIDATE`, graph không đưa candidate cũ về dedupe.
6. `NEW_HYPOTHESIS` route trực tiếp tới hypothesis path.
7. Graph/checkpointer restart không cho fingerprint đã persist đi qua như candidate unique.
8. Không có infinite loop; invocation kết thúc trong iteration/budget bound.

### Acceptance criteria

- Không còn nhánh dùng `current.candidate and current.candidate.expression` như tín hiệu rằng có candidate mới.
- Candidate-level failure không đặt run terminal nếu còn continuation hợp lệ.
- Operational safety statuses vẫn terminal/fail-closed.
- Test mới chứng minh queue không bị bỏ và candidate cũ không bị dedupe lại.
- Các test hiện có không bị xóa hoặc nới assertion để che lỗi.
- Chạy và báo đầy đủ:

```bash
uv run pytest -q <các test mới>
uv run pytest -q tests/acceptance/test_autonomous_research_scenarios.py
uv run pytest -q tests/acceptance/test_closed_loop_cross_run.py
uv run pytest -q tests/acceptance/test_graph_restart.py
uv run ruff check src tests main.py
uv run mypy src/brain_research
uv run python -m compileall -q src tests main.py
```

Nếu full suite chạy được trong giới hạn hợp lý, chạy `uv run pytest -q`; nếu timeout, báo test cuối cùng/nhóm test gây treo, không được tuyên bố full pass.

### Quy tắc thay đổi

- Chỉ sửa file cần thiết cho graph/state/persistence và tests tương ứng.
- Không sửa benchmark/report, generation prompt, evaluation threshold hoặc submission API trong nhiệm vụ này.
- Không sửa/xóa historical DB, logs hoặc artifacts.
- Không overwrite hai thay đổi working-tree không liên quan nếu chúng vẫn tồn tại.
- Cuối lượt phải báo:
  - root cause;
  - state transition trước/sau;
  - file đã sửa;
  - tests đã chạy và kết quả;
  - rủi ro còn lại.

### Stop conditions

Dừng và báo blocker nếu:

- contract hiện hành yêu cầu candidate-level failure phải terminal và không thể thay đổi nếu chưa cập nhật PRD;
- không thể phân biệt deterministic candidate failure với ambiguous external failure từ adapter contract;
- test yêu cầu live WorldQuant write hoặc credentials.
