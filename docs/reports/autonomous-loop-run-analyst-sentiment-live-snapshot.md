# Báo cáo snapshot live `run-analyst-sentiment-live`

- **Trạng thái:** `NEEDS_REVIEW`
- **Ngày chạy:** 2026-09-14 local
- **Adapter:** `direct_api`
- **Nguồn evidence:** stdout CLI và SQLite `.local/brain-research.db`; không dùng browser.

## Kết quả

- Luồng đã chạy qua research, research allocation, hypothesis/card, field binding,
  expression generation, static validation, dedupe, real simulation, evaluate,
  analyze và research decision.
- Năm simulation đầu tiên trả kết quả authoritative nhưng đều bị loại; candidate
  cuối cùng bị external request deadline nên không có kết quả authoritative.
- Các quyết định trong run cho thấy flow không còn promote rejected candidate:
  `CONTINUE_HYPOTHESIS`, `MODIFY_HYPOTHESIS` và `EXPLORATION_JUMP` được chọn theo
  feedback, không có `PROMOTE` hoặc optimizer/submission.
- CLI result trả:
  - `status=NEEDS_REVIEW`;
  - `terminal_gate=reconcile`;
  - `terminal_reason=SIMULATION_EXTERNAL_RESULT_UNKNOWN`;
  - `simulation_status=UNKNOWN_EXTERNAL_RESULT`;
  - `evaluation_status=SKIPPED`;
  - `submission_attempted=false`, `submission_status=NOT_SUBMITTED`;
  - `queue_remaining=0`, `resumable=false`.

## Evidence metrics

SQLite ghi nhận 5 simulation `SUCCEEDED` ở `REAL` mode trước external timeout:

| Candidate | Alpha ID (simulation) | Sharpe | Fitness |
|---|---:|---:|---:|
| `candidate-0622ed19...` | `A105njOE` | 0.42 | 0.23 |
| `candidate06-rank-6d1bbe94` | `ZY09jeJj` | 0.42 | 0.23 |
| `cand-plan-274e8b47` | `MP1nbqXz` | 0.45 | 0.16 |
| `cand-jump-c3aa997d` | `XgWxk2eb` | 0.46 | 0.25 |
| `cand-jump-5382fe31` | `WjPRNVek` | 0.46 | 0.27 |

Candidate `cand-jump-d0f820c3` có status `UNKNOWN_EXTERNAL_RESULT`, không được
coi là pass và không được dùng để submit.

## DB invariant sau remediation

SQLite xác nhận đồng thời:

- `runs.status=NEEDS_REVIEW`;
- `state_json.graph_status=NEEDS_REVIEW`;
- `state_json.terminal_summary` có `simulation_status=UNKNOWN_EXTERNAL_RESULT`;
- audit event cuối `reconcile.STATE_RECONCILED` ghi
  `reason=SIMULATION_EXTERNAL_RESULT_UNKNOWN`;
- không có audit event `PROMOTE`, optimizer hoặc submission trong run.

## Kết luận

Remediation về routing rejected candidate và terminal reconciliation hoạt động
đúng trong live run. Bottleneck hiện tại chuyển sang chất lượng hypothesis/field
selection: cùng field analyst-estimate
`anl4_fs_detail_estimates_basic_af_v4_nd_eps_median` bị mutate nhiều vòng nhưng
chỉ đạt Sharpe `0.42–0.46`, Fitness `0.16–0.27`, thấp hơn gate; flow không tạo
alpha đạt chuẩn và chưa có submission. Lượt cuối còn bị external timeout nhưng
đã được phân loại fail-closed thành `NEEDS_REVIEW`, không treo vô hạn và không
được coi là thành công.
