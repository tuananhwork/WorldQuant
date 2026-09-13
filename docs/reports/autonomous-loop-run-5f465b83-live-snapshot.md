# Báo cáo live run `run-5f465b83-3efa-43b7-a01c-a57753b64b50`

## Metadata

- **Trạng thái:** NEEDS_REVIEW
- **Ngày cập nhật:** 2026-09-13
- **Mục tiêu:** Kiểm chứng live behavior sau commit giới hạn external timeout.
- **Nguồn tham chiếu:** `.local/brain-research.db`, `.local/checkpoints.sqlite`,
  `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`, commit
  `b77b174`.
- **Assumption:** Các simulation có `execution_mode=REAL` và external alpha ID
  là kết quả Direct API; không coi chúng là submission.
- **Câu hỏi mở:** Reservation `PENDING` sau timeout phải được reconcile durable
  thành `UNKNOWN_EXTERNAL_RESULT` trước khi cho phép retry operation key.
- **Người/agent tạo:** Codex
- **Change log:** 2026-09-13 — ghi nhận live run sau timeout-boundary fix và
  phát hiện pending-reservation handoff gap.

## Forwarding evidence

- Allocation chọn `PRICE_MOMENTUM_REVERSAL`.
- Candidate contract giữ `field_intents=["volume", "returns"]`.
- Expression agent sinh 4 candidate, `rejected_count=0`; một duplicate bị
  loại ở dedupe trước simulation.
- Evaluation feedback được chuyển tới decision router; router chọn
  `CONTINUE_HYPOTHESIS` rồi `EXPLORATION_JUMP` khi candidate stagnate.
- Không có mất state giữa research → hypothesis → expression → simulation →
  evaluate → decision.

## Real simulation results

| Candidate group | Status | Sharpe | Fitness | Alpha ID |
|---|---:|---:|---:|---|
| Initial candidate | SUCCEEDED | -1.59 | -0.81 | `vRkobAdA` |
| Queue candidate | SUCCEEDED | -0.30 | -0.04 | `e79WPZlO` |
| Rank mutation | SUCCEEDED | 0.63 | 0.30 | `Vk6Rb1vV` |
| Reversion mutations | SUCCEEDED | 0.63 / -0.30 / -1.79 / -0.43 | 0.30 / -0.04 / -0.71 / -0.17 | multiple |

Không candidate nào đạt evaluator gate; không có `submission_operations` mới
được tạo cho run này.

## Timeout and terminal evidence

- External simulation `candidate04-jump-c9c15873` timed out at the configured
  120-second poll budget.
- Process output ghi `Simulation timed out ... browser operation timed out`.
- `runs.status=NEEDS_REVIEW`, `current_node=persist_memory`.
- Audit chain ghi `EXTERNAL_RESULT_RECONCILED` với
  `status=UNKNOWN_EXTERNAL_RESULT`, tiếp theo `STATE_RECONCILED` và
  `MEMORY_PERSISTED`.
- Runtime không bị treo vô hạn; timeout fix `b77b174` có hiệu lực.

## Handoff gap cần sửa tiếp

SQLite vẫn có simulation reservation tương ứng với status `PENDING`, trong khi
graph state đã chuyển operation sang `UNKNOWN_EXTERNAL_RESULT`. Đây là sai lệch
giữa durable operation store và graph state; nếu để nguyên, retry cùng
operation key có thể bị chặn bởi `SIMULATION_RESERVATION_REQUIRES_RECONCILIATION`
thay vì tiếp tục theo reconcile flow.

Run này chưa submit alpha và chưa đạt goal cuối. Bằng chứng cho thấy timeout
boundary đã được sửa, còn durable external-result reconciliation là blocker
tiếp theo.
