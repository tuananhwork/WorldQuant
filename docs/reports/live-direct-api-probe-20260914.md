# Báo cáo live Direct API probe ngày 2026-09-14

- **Cách chạy:** CLI `WQB_ADAPTER_MODE=direct_api WQB_REQUEST_TIMEOUT_SECONDS=10 WQB_SIMULATION_POLL_TIMEOUT_SECONDS=20 uv run python main.py probe --live`
- **Nguồn:** stdout CLI; không dùng browser.
- **Exit code:** `1` vì simulation probe timeout.

## Kết quả

- Auth: `PASS`; credentials hợp lệ, session validation thành công, user id `AC34482`, permissions `TUTORIAL`.
- Catalog: `PASS`; `4367` fields và `66` operators.
- Timeout/reconciliation contract: `PASS`.
- Rate-limit contract: `PASS`; daily simulation `500`, daily submission `10`.
- Submit preflight: `PASS`; `READY_FOR_SUBMISSION`, autonomous submit và submit contract đều enabled.
- Simulation probe: `FAIL` do `rank(close)` chưa trả external result trong poll timeout `20s`; đây là timeout của probe, không phải bằng chứng auth fail.

## Chẩn đoán

Runtime đủ điều kiện để tiếp tục live simulation/submission. Các lượt live trước với timeout dài hơn đã nhận external simulation results; lượt probe này cố ý dùng timeout thấp để không treo CLI. Alpha chỉ được coi là submitted sau khi có external alpha ID và reconciliation thành công.

## Bước tiếp theo

Chạy autonomous live với `WQB_SIMULATION_POLL_TIMEOUT_SECONDS` phù hợp với latency thực tế, giữ nguyên evaluation/WQ gates và truy vấn SQLite sau mỗi terminal state.
