# Báo cáo snapshot live `run-price-momentum-routing-fixed-live`

- **Trạng thái:** `NEEDS_REVIEW`
- **Ngày chạy:** 2026-09-14 local
- **Adapter:** `direct_api`
- **Nguồn evidence:** SQLite `.local/brain-research.db` và stdout CLI; không dùng browser.
- **Mục đích lượt chạy:** xác minh sau commit `f65b4c6` rằng candidate bị evaluation reject không còn route sang optimizer.

## Kết quả đã xác minh

- Research/hypothesis/field binding/expression/static validation/dedupe đều chạy thành công.
- Candidate đầu tiên được submit simulation thật nhưng timeout ở `WQB_SIMULATION_POLL_TIMEOUT_SECONDS=60`.
- Graph đi theo `EXTERNAL_RESULT_UNKNOWN` → `reconcile` → `NEEDS_REVIEW`; không xuất hiện `DECISION_MADE(PROMOTE)`, `ALPHA_OPTIMIZED` hoặc submission.
- Candidate queue còn `4` candidate, đúng với việc external result chưa xác định nên không được tự ý consume candidate tiếp theo.

## Contract gap phát hiện

DB row cuối có:

- `status=NEEDS_REVIEW`;
- `graph_status=FAILED`;
- `terminal_summary=NULL`;
- `candidate_queue` còn 4 phần tử.

Như vậy routing safety đã đúng, nhưng reconciliation chưa ghi terminal summary nhất quán cho external-unknown. Run CLI trả `NEEDS_REVIEW` nhưng `terminal_summary` trong result vẫn rỗng. Đây là lỗi persistence/terminal contract, không phải lỗi mất lineage hay bypass optimizer.

## Kết luận và bước sửa tiếp theo

Commit routing đã loại bỏ nguyên nhân optimizer bị gọi sau evaluation fail. Bước tiếp theo là bổ sung `graph_status`, `terminal_summary`, `queue_remaining` và `resumable` cho nhánh `NEEDS_REVIEW`, sau đó chạy lại live để kiểm tra DB invariant trước khi tiếp tục tối ưu chất lượng alpha.
