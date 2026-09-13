# Báo cáo snapshot live `run-0847a59-live`

Ngày chạy: 2026-09-14 local; đọc bằng CLI từ `.local/brain-research.db`, adapter `direct_api`, không dùng browser.

## Kết quả

- Terminal: `BLOCKED` tại `persist_memory`.
- Reason: `NO_VALID_GENERATION_CANDIDATE` tại `expression_agent`.
- Simulation/evaluation/submission: chưa gọi; `submission_attempted=false`.
- `field_gate_status=SUPPORTED`; `historical_exclusion_count=236`.

## Diagnostics từ DB

Expression agent ghi nhận:

- `semantic_rejection=3` cho LLM expressions ngoài intent/field contract;
- `out_of_context=8` cho catalog fallback fields ngoài active scope;
- `fallback_unavailable=1`;
- required intent fields: `actual_eps_value_quarterly`, `cashflow_efficiency_rank_derivative`;
- allocation fields đã resolve: `sales`, `working_capital`, `ebitda`;
- unresolved allocation hints vẫn được giữ riêng.

Live catalog thực sự có hai required fields với metadata authoritative. Do đó đây không phải lỗi catalog thiếu field. Fallback generator chỉ có một tập topology hữu hạn; sau khi loại expressions đã persisted trong 236-history, không còn topology nào vừa mới vừa qua context/semantic gate. Run bị block fail-closed trước simulation.

## Chẩn đoán

Patch `0847a59` đã sửa mâu thuẫn lexical-vs-authoritative intent binding, nhưng chưa đủ để mở flow vì fallback novelty space quá hẹp. Historical exclusion đúng khi dùng để tránh tái tạo motif, nhưng không được làm candidate space rỗng. Hệ thống cần thêm một số topology fallback khác nhau từ chính required fields và operator metadata hiện hành; mọi topology vẫn phải qua compiler, semantic gate, duplicate gate và evaluation.

## Kết luận

Chưa có alpha đạt chuẩn hoặc submission. Bottleneck hiện tại là bounded fallback diversity sau historical exclusion; không được giải bằng cách bỏ duplicate gate hay giảm evaluation thresholds.
