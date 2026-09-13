# Snapshot live run `run-eb719416-4d61-4cb3-b371-468cd3a2208f`

- **Trạng thái:** IN_PROGRESS — snapshot lấy từ SQLite, chưa phải terminal report
- **Ngày cập nhật:** 2026-09-13
- **Mục tiêu:** Ghi nhận bằng chứng runtime của lượt chạy sau các remediation về allocation, semantic coverage, queue và feedback.
- **Nguồn tham chiếu:** `.local/brain-research.db`; `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`; `src/brain_research/application/manager.py`; `src/brain_research/graph/autonomous.py`.
- **Assumption:** Đây là live/direct-api run; tên node `browser_simulate` trong audit event là tên tương thích ngược, không phải bằng chứng đã điều khiển browser UI.
- **Câu hỏi mở:** Sau khi run kết thúc, cần xác nhận patch `ad2f43c` có loại bỏ hoàn toàn intent `spread` khỏi opportunity price-reversal ở một run mới hay không.
- **Người/agent tạo:** Codex
- **Lịch sử thay đổi:**
  - 2026-09-13: Ghi snapshot tại thời điểm run còn `RUNNING`.

## 1. Trạng thái DB tại snapshot

| Chỉ số | Giá trị quan sát được |
|---|---:|
| Run status | `RUNNING` |
| Simulation count | 12 |
| Evaluated candidates | 12 |
| Static-valid candidate còn lại | 1 |
| Passed evaluation | 0 |
| Submission operation của run | 0 |
| Best observed Sharpe | 0.17 |
| Best observed Fitness | 0.04 |

Run vẫn có process thật đang giữ kết nối LLM proxy và DB. Không restart hoặc xoá
checkpoint khi trạng thái này chưa terminal.

## 2. Luồng đã xác nhận

DB đã ghi đủ các đoạn chính:

```text
POLICY_LOADED
→ CATALOG_LOADED
→ RESEARCH_PACKET_ACCEPTED
→ RESEARCH_ALLOCATED
→ HYPOTHESIS_ACCEPTED
→ EXPERIMENT_PLANNED
→ CANDIDATES_GENERATED
→ STATIC_VALIDATION_PASSED
→ CANDIDATE_UNIQUE
→ EXTERNAL_RESULT_RECONCILED
→ EVALUATION_COMPLETED
→ EXPERIMENT_ANALYZED
→ DECISION_MADE
→ MEMORY_PERSISTED
```

Tại snapshot có 3 lần `CANDIDATES_GENERATED`, 12 lần static validation, 12
external reconciliation, 12 evaluation, 12 analysis và 12 decision. Điều này
cho thấy queue/decision loop đang tiến triển, không bị kẹt ở candidate đầu tiên.

## 3. Vấn đề còn lại

### 3.1 Allocation price-reversal vẫn kéo nhầm fundamental proxy

Allocation của run có:

- theme `PRICE_MOMENTUM_REVERSAL`;
- candidate fields `split, close, open, high, low, vwap, returns`;
- nhưng target keyword vẫn chứa `spread`;
- hypothesis card map `spread` vào `debt_basis_spread_variable_rate`.

Các candidate được simulate vì semantic gate vẫn đánh giá mapping là `SUPPORTED`,
nhưng toàn bộ batch thực tế đều chứa debt-basis field. Đây là semantic mismatch
giữa opportunity price/volume và field được chọn, không phải lỗi syntax.

Patch `ad2f43c` đã bỏ keyword `spread` khỏi seed opportunity price-reversal. Patch
này chưa thể hiện trong run hiện tại vì process đã được khởi động trước commit.

### 3.2 Feedback không forward đủ vào mutation path

Có ít nhất hai event:

```text
MUTATION_EMPTY(reason=MUTATION_PRODUCED_NO_CANDIDATE,
              reflection_feedback=null)
```

Sau đó hệ thống tạo `NEW_HYPOTHESIS` hoặc tiếp tục một mutation giữ lại cùng noisy
subtree. Vì vậy `analyze` có diagnostic text, nhưng mutation decision chưa nhận
được feedback có cấu trúc đủ để bắt buộc thay đổi subtree/field/operator.

### 3.3 Quality signal chưa đạt gate

Các candidate tốt nhất vẫn ở vùng Sharpe `0.15–0.17`, Fitness `0.04`; tất cả
đều bị reject bởi threshold/WQ checks. Không có bằng chứng để route sang
optimization/robustness/submission.

## 4. Hành động kế tiếp

1. Chờ run hiện tại terminal và ghi bổ sung terminal status/queue/submission vào
   report này, không restart process.
2. Chạy một run mới sau `ad2f43c`, xác nhận allocation price-reversal không còn
   map `spread` sang debt fundamental.
3. Đã sửa contract để mutation bắt buộc giữ `reflection_feedback`; run mới phải
   kiểm chứng candidate mutation có AST/field/operator diff thay vì chỉ đổi
   wrapper trên cùng subtree.
4. Chỉ kết thúc goal khi có `submission_operations.status` thành công, external
   alpha ID và reconcile evidence thật.

## 5. Acceptance/stop condition

- Snapshot này không được dùng để claim alpha submitted.
- Nếu process bị lỗi, phải ghi terminal `FAILED` cùng event/error cuối vào report.
- Nếu run pass evaluation nhưng chưa có external alpha ID, trạng thái vẫn là
  `IN_PROGRESS` hoặc `COMPLETED_WITHOUT_SUBMISSION`.

## 6. Remediation sau snapshot

Commit `b612105` đã sửa đúng failure mode trên:

- evaluation ghi `reflection_feedback` vào `GraphState`;
- expression generation nhận feedback cùng với reflection directives;
- `MUTATION_EMPTY` forward feedback cho mọi rejection code, không chỉ
  `TURNOVER`;
- test regression cho low-Sharpe rejection: `10 passed` ở suite lifecycle liên
  quan, ruff pass.

Process của run này đã load code trước commit nên không restart giữa chừng. Fix sẽ
được kiểm chứng ở run mới sau khi run hiện tại đạt terminal state.

## 7. Terminal snapshot

Run đã terminal ở `2026-09-13 12:34:32` với trạng thái `BLOCKED` vì tổng ngân
sách experiment đã cạn (`RESEARCH_ALLOCATED.action=TERMINATE`, objective là
`total experiment budget exhausted`). Không có process còn giữ run này.

SQLite final counts:

- 21 candidates: 20 `EVALUATED`, 1 `STATIC_VALID`;
- 20 `EXTERNAL_RESULT_RECONCILED`, 20 `EVALUATION_COMPLETED`, 20
  `EXPERIMENT_ANALYZED`, 20 `DECISION_MADE`;
- 3 `MUTATION_EMPTY`, 4 `CANDIDATES_GENERATED`, 20 `CANDIDATE_UNIQUE`;
- 0 submission operation gắn với các candidate của run và 0 passing candidate.

Kết luận của snapshot: luồng persistence, reconciliation và decision vẫn chạy
đến terminal; failure nằm ở chất lượng/semantic của candidate và allocation
contract cũ, không phải process bị treo. Run này không đủ bằng chứng để claim
alpha submitted. Các fix `ad2f43c` và `b612105` chỉ được kiểm chứng ở run mới.
