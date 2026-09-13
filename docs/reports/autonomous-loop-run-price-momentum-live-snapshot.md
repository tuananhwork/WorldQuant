# Báo cáo snapshot live `run-price-momentum-live`

Ngày chạy: 2026-09-14 local; đọc bằng CLI từ `.local/brain-research.db`, adapter `direct_api`, không dùng browser.

## Kết quả quan sát được

- Research allocation chọn theme `PRICE_MOMENTUM_REVERSAL`, target categories `Price Volume` và `Technical`, với hypothesis về multi-horizon trend exhaustion/contrarian reversal.
- Luồng forward đầy đủ tới `research_manager` → `hypothesis_agent` → `expression_agent` → `static_validate` → `dedupe` → `browser_simulate` → `evaluate` → `analyze` → `research_decision` → `optimize_agent` → `robustness_agent`.
- Expression agent sinh 4 candidate và loại 4 candidate; rejection có cấu trúc: `invalid_syntax=1`, `semantic_rejection=3`. Required intents là `volume` và `returns`; historical exclusion count là `236`.
- Hai candidate đầu được simulate thật và đều `SUCCEEDED`. Cả hai có cùng metrics: `Sharpe=1.04`, `Fitness=0.72`, `Turnover=0.1869`.
- Candidate tốt nhất là `add(rank(volume),reverse(rank(returns)))`; biến thể neutralize theo `subindustry` không cải thiện.
- Optimizer chạy 5 simulation nhưng `improved=false`, score giữ ở `0.80705`, Sharpe giữ `1.04`.
- Robustness trả `INCONCLUSIVE`, `pass_rate=0.0`, `early_stopped=true`; không có submission attempt.

## Evaluation và nguyên nhân alpha chưa đạt chuẩn

Evaluator reject với `THRESHOLD_FAILED:sharpe`, `WQ_CHECK_FAILED:LOW_FITNESS`, `WQ_CHECK_FAILED:LOW_SHARPE`. Analyze chỉ ra culprit là `rank(volume)`: volume rank đang tạo nhiễu, còn phần reversal từ `returns` chưa đủ nâng Fitness. Đây là lỗi chất lượng cơ chế/field-expression, không phải lỗi mất state giữa node.

Điểm cần chú ý: research decision vẫn ghi `PROMOTE` với reason `NEAR_PASS_HIGH_SHARPE_OPTIMIZE_PRIORITY`, nhưng đây chỉ là route sang optimizer; nó không tương đương evaluation pass và không được phép route sang submit khi WQ checks còn fail.

## Trạng thái terminal

Process live được dừng sau khi đã ghi đủ evidence vì bị treo ở pha finalization/telemetry sau các event pipeline; DB ghi `RUN_FAILED/RUN_BOUNDARY_INTERRUPTED`. Đây là lỗi lifecycle/observability cần tách khỏi kết quả nghiên cứu. Kết quả kinh tế đã quan sát được vẫn là candidate near-pass bị reject, `NOT_SUBMITTED`.

## Kết luận

Plumbing end-to-end hiện đã chứng minh được khả năng truyền opportunity/allocation/hypothesis/card hash/required intents qua toàn bộ pipeline và chạy simulation thật. Bottleneck còn lại là research-to-expression quality: field `volume` được chọn làm thành phần chính nhưng bị analyze xác định là nguồn nhiễu; optimizer không có operator/field mutation đủ hữu hiệu để thay thế nó. Bước tiếp theo nên tập trung vào feedback loop từ `fault_culprit` sang hypothesis/field selection và xử lý timeout/finalization, không hạ threshold.
