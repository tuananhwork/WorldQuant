# Báo cáo live run `run-4b63a236-c30c-424a-96c2-2b94516e2b8b`

## Metadata

- **Trạng thái:** INTERRUPTED_AFTER_EVIDENCE
- **Ngày cập nhật:** 2026-09-13
- **Mục tiêu:** Ghi nhận bằng chứng SQLite của run thật sau khi theme routing và
  evidence-backed reversion motif được sửa.
- **Nguồn tham chiếu:** `.local/brain-research.db`,
  `.local/checkpoints.sqlite`, `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`,
  `src/brain_research/adapters/direct_api.py`.
- **Assumption:** Các metrics và external alpha ID trong SQLite là evidence từ
  Direct API vì simulation có `execution_mode=REAL`; chưa xem đó là submission.
- **Câu hỏi mở:** Variant optimizer tốt nhất có pass đầy đủ WQ checks và
  robustness hay không; cần một run mới sau khi sửa external timeout boundary.
- **Người/agent tạo:** Codex
- **Change log:** 2026-09-13 — ghi nhận run thật, optimizer variants và điểm
  treo tại external simulation polling.

## Contract forwarding đã xác nhận

- `RESEARCH_ALLOCATED.selected_theme=PRICE_MOMENTUM_REVERSAL`.
- `field_intents=["volume", "returns"]` được giữ từ allocation tới candidate.
- Initial expression được simulate thật và có alpha ID `1Yx2xOlM`.
- `EVALUATION_COMPLETED` chuyển feedback `LOW_FITNESS` và
  `LOW_SUB_UNIVERSE_SHARPE` vào `research_decision`.
- `research_decision` chọn `PROMOTE` với lý do
  `NEAR_PASS_HIGH_SHARPE_OPTIMIZE_PRIORITY`, sau đó route sang `optimize_agent`.

## Kết quả định lượng

Initial candidate:

- Expression: `group_neutralize(ts_decay_linear(multiply(subtract(ts_mean(returns,20),returns),ts_rank(volume,20)),10),subindustry)`.
- External alpha ID: `1Yx2xOlM`.
- Sharpe `1.32`, Fitness `0.82`, Turnover `0.5092`.
- Evaluator: `passed=false`.
- Rejections: `WQ_CHECK_FAILED:LOW_FITNESS`,
  `WQ_CHECK_FAILED:LOW_SUB_UNIVERSE_SHARPE`, `LOW_SUB_UNIVERSE_SHARPE`.

Optimizer evidence trong `simulations`:

- 11 variant optimizer đã hoàn tất ở `execution_mode=REAL`.
- Hai variant có Sharpe `1.11`, Fitness `1.06`, nhưng chưa có evidence rằng
  chúng đã qua toàn bộ evaluation/robustness/submission preflight.
- Variant tiếp theo còn `status=PENDING` với operation key kết thúc bằng
  `candidate-ab5da30a-074d-4576-b3b5--1-554db5-decay-3`.
- `ALPHA_OPTIMIZED` ghi `initial_score=best_score=0.952742577900637`,
  `iterations_run=1`, `simulations_run=12`, `improved=false`.

## Terminal evidence và vấn đề

Run được dừng bằng `Ctrl-C` sau khi process hoạt động hơn 23 phút. SQLite ghi:

- `runs.status=FAILED`, `current_node=run_boundary`.
- `RUN_FAILED.reason=RUN_BOUNDARY_INTERRUPTED` và `error_type=KeyboardInterrupt`.
- `submission_status=NOT_SUBMITTED`.

Code hiện tại tạo `httpx.Client(timeout=300)`; `_api_get` retry tối đa ba lần.
Khi external polling không trả lời, một optimizer variant có thể giữ graph ở
`optimize_agent` trong khoảng nhiều phút và không đạt handoff terminal theo
expect flow. Đây là vấn đề bounded execution/observability, không phải mất
forward dữ liệu giữa research, hypothesis, expression và evaluate.

## Kết luận

Run này chưa submit alpha. Nó đã chứng minh pipeline có thể tạo near-pass
thật và forward feedback tới optimizer, nhưng cần giới hạn thời gian external
request/polling để optimizer hoặc graph trả về trạng thái terminal có giải
thích, sau đó mới có thể tiếp tục kiểm tra robustness và submission gate.
