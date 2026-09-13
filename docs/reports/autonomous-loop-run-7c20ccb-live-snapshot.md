# Báo cáo snapshot live `run-7c20ccb-live`

Ngày chạy: 2026-09-14 local; đọc bằng CLI từ `.local/brain-research.db`, adapter `direct_api`, không dùng browser.

## Kết quả terminal

- Trạng thái: `COMPLETED_WITHOUT_SUBMISSION` tại `persist_memory`.
- Terminal reason: `COMPLETED_WITHOUT_SUBMISSION` do chạm `max_total_experiments=20`.
- Simulation records: `20`, tất cả `SUCCEEDED`, không còn `PENDING` hoặc `UNKNOWN_EXTERNAL_RESULT`.
- Submission: `submission_attempted=false`, `submission_status=NOT_SUBMITTED`.

## Field diversity và metric

Field mapper không còn lặp duy nhất cặp cũ. Trong cùng run, required fields đã xoay giữa các proxy authoritative như:

- `operating_profit_before_depr_amort_max_guidance_qtr` + `fscore_profitability`;
- `operating_profit_before_depr_amort_max_guidance_qtr` + `cashflow_efficiency_rank_derivative`;
- biến thể guidance min và các profitability score khác.

Tất cả candidate vẫn đi qua dedupe, static validation, direct simulation, evaluate, analyze và decision. Best metric trong 20 simulations là khoảng `Sharpe=0.50`, `Fitness=0.11`, thấp hơn policy `0.70/0.70`; không được promote hay submit.

## Chẩn đoán

Field diversity đã cải thiện research coverage và nâng best Sharpe so với run `81a6f50` (best khoảng `0.49` nhưng Fitness `0.11`), nhưng chưa đủ để chứng minh cơ chế alpha. Evaluation/WQ checks tiếp tục fail, nên terminal budget là an toàn. Đây là bottleneck research/hypothesis/data-field quality thực sự, không còn là lỗi forward state, duplicate, fallback rỗng hoặc semantic gate mâu thuẫn.

## Kết luận

End-to-end plumbing hiện đã hoạt động: research → hypothesis → field binding đa dạng → expression/fallback → dedupe → 20 live simulations → evaluate/analyze → terminal routing. Tuy nhiên chưa tạo được alpha đạt chuẩn và chưa có submission thật. Bước tiếp theo phải cải thiện research/hypothesis quality hoặc thử theme/data slice khác; không hạ thresholds và không coi near-pass là submission.
