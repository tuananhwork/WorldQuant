# Báo cáo snapshot live `run-price-momentum-reconcile-fixed-live`

- **Trạng thái:** `NEEDS_REVIEW`
- **Ngày chạy:** 2026-09-14 local
- **Adapter:** `direct_api`
- **Nguồn evidence:** stdout CLI và SQLite `.local/brain-research.db`; không dùng browser.

## Kết quả

- Research, hypothesis, field binding, expression, static validation và dedupe đã chạy.
- Direct API gặp `HTTP 401` và thử session renewal; simulation cuối cùng kết thúc bounded bằng external request deadline, không treo process.
- Graph đi đúng tuyến `UNKNOWN_EXTERNAL_RESULT → reconcile → persist_memory`.
- CLI result trả:
  - `status=NEEDS_REVIEW`;
  - `terminal_gate=reconcile`;
  - `terminal_reason=SIMULATION_EXTERNAL_RESULT_UNKNOWN`;
  - `simulation_status=UNKNOWN_EXTERNAL_RESULT`;
  - `submission_attempted=false`, `submission_status=NOT_SUBMITTED`;
  - `queue_remaining=4`, `resumable=true`.

## DB invariant sau remediation

SQLite xác nhận đồng thời:

- `runs.status=NEEDS_REVIEW`;
- `state_json.graph_status=NEEDS_REVIEW`;
- `state_json.terminal_summary` không null và chứa queue/resume metadata;
- `candidate_queue` vẫn còn 4 candidate;
- audit event `reconcile.STATE_RECONCILED` ghi `reason=SIMULATION_EXTERNAL_RESULT_UNKNOWN`, `queue_remaining=4`, `resumable=1`.

## Kết luận

Routing fix và terminal reconciliation fix đã được kiểm chứng bằng live run. External auth/session expiry hiện là blocker của lượt simulation này, nhưng được phân loại đúng thành external-unknown/needs-review và không làm mất state. Chưa có simulation pass hoặc submission; bước kế tiếp là xử lý bounded optimizer/deadline và sau đó chạy lại khi Direct API session hợp lệ.
