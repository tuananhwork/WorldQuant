# Báo cáo live run `run-ac5d9e84-2451-4609-a3b7-21c6094ee394`

## Metadata

- **Trạng thái:** NEEDS_REVIEW
- **Ngày cập nhật:** 2026-09-13
- **Mục tiêu:** Kiểm chứng candidate diversity sau commit `7901ede` và xác nhận
  timeout của external simulation được reconcile xuống SQLite.
- **Nguồn bằng chứng:** `.local/brain-research.db`, `.local/checkpoints.sqlite`,
  `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`.
- **Assumption:** Alpha ID từ simulation là evidence của external simulation,
  không phải bằng chứng submission.
- **Người/agent tạo:** Codex

## Evidence từ DB

- Allocation giữ đúng theme `PRICE_MOMENTUM_REVERSAL` và intents
  `volume/returns`.
- Expression agent sinh ba cấu trúc khác nhau:
  - `group_neutralize(multiply(returns, ts_zscore(volume, 20)), industry)`;
  - `group_neutralize(multiply(ts_av_diff(returns, 20), ts_rank(volume, 20)), sector)`;
  - `add(ts_decay_linear(group_neutralize(returns,industry),20),group_rank(ts_corr(returns,volume,20),industry))`.
- Hai simulation REAL hoàn tất nhưng đều fail quality gate:
  - `mLglG1pE`: Sharpe `-0.88`, Fitness `-0.58`, Turnover `0.3326`;
  - `P0ZARVrw`: Sharpe `-1.01`, Fitness `-0.56`, Turnover `0.5169`.
- Candidate thứ ba nhận external ID `4bz6N26FI54Vc5ZhRh2nlu2` nhưng poll
  vượt deadline. SQLite ghi trạng thái `UNKNOWN_EXTERNAL_RESULT`, không còn
  reservation `PENDING`.
- Audit chain ghi lần lượt `EXTERNAL_RESULT_RECONCILED` với
  `UNKNOWN_EXTERNAL_RESULT`, `STATE_RECONCILED`, rồi `MEMORY_PERSISTED`.
- Run kết thúc `NEEDS_REVIEW` tại `persist_memory`; không có optimizer,
  robustness, preflight hoặc submission operation nào được mở.

## Finding

Hai remediation gần nhất đã có bằng chứng runtime:

1. Historical exclusion đã tạo batch có ba topology khác nhau, không còn lặp
   một deterministic price-volume motif trong cùng queue.
2. Timeout reconciliation đã đóng reservation xuống
   `UNKNOWN_EXTERNAL_RESULT`, tránh trạng thái SQLite `PENDING` mồ côi.

Nút thắt còn lại là chất lượng signal/hypothesis: hai candidate REAL đều có
   Sharpe âm mạnh và Fitness âm, nên graph đúng khi dừng trước optimizer và
   submission. Đây không phải lỗi forwarding terminal-state của run này.

## Submission status

Chưa có alpha nào được submit trong run này. Không được tính các submission
operation thành công lịch sử trong DB là kết quả của run hiện tại.

## Next investigation

Audit tiếp theo cần tập trung vào research/hypothesis quality: vì sao cùng
  intent `volume/returns` được route ổn định nhưng hypothesis vẫn dẫn tới
  signal ngược chiều; đồng thời kiểm tra failure feedback có đủ làm thay đổi
  mechanism trước khi tạo batch kế tiếp hay không.
