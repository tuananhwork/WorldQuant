# Báo cáo snapshot live `run-db94203-live`

Ngày kiểm tra: 2026-09-13 17:xx UTC trong SQLite local; adapter chạy `direct_api`, không dùng browser.

## Kết quả terminal

- Trạng thái: `COMPLETED_WITHOUT_SUBMISSION`.
- Terminal reason: `DUPLICATE_CIRCUIT_BREAKER` tại `persist_memory`.
- Simulation: `0`; evaluation: `0`; submission attempt: `0`.
- Vì vậy run này chưa chứng minh được chất lượng alpha ngoài cổng static/dedup.

## Bằng chứng từ DB

`audit_events` của run có đủ lineage `opportunity_id`, `allocation_id`, `packet_id`, `hypothesis_id`, `card_hash`, `plan_id`, `candidate_id` trên các event chính. Scope semantic hiện được truyền đúng:

- intent fields: `actual_eps_value_quarterly`, `cashflow_efficiency_rank_derivative`;
- allocation fields đã resolve: `sales`, `working_capital`, `ebitda`;
- các allocation hint chưa resolve được giữ riêng ở `unresolved_allocation_fields`.

Tuy nhiên expression agent vẫn sinh lại các motif của các run trước. DB ghi nhận bốn batch expression, trong đó có các biến thể lặp như `group_neutralize(add(rank(...),reverse(rank(...))),subindustry)` và `add(zscore(...),reverse(zscore(...)))`. Năm candidate bị `CANDIDATE_DUPLICATE`; circuit breaker kết thúc run trước khi tạo simulation reservation.

## Chẩn đoán

Gate duplicate đang fail-closed đúng: không cho công thức đã tồn tại đi vào external simulation. Điểm kém hiệu quả nằm sớm hơn: `excluded_expressions` truyền vào generator chủ yếu là exclusions của state hiện tại và experiments đã hydrate, nhưng service chưa nạp bounded expression history từ `CandidateRecord` của các run trước. Vì vậy LLM/fallback tiếp tục tái tạo các cấu trúc cũ, rồi duplicate gate mới loại chúng ở cuối vòng.

## Hướng remediation kế tiếp

Thêm một read-only repository query có giới hạn để lấy expression history gần nhất từ candidate DB, hợp nhất vào generation exclusions trước khi expression agent chạy. Giữ nguyên duplicate gate và circuit breaker; không hạ tiêu chuẩn để cho candidate trùng qua. Acceptance của patch là history được forward vào prompt/generator, có telemetry về số exclusion lịch sử, và test xác nhận candidate cũ bị loại trước khi simulation.

## Kết luận

Patch `db94203` đã sửa đúng allocation reconciliation cho unresolved hints, nhưng live run cho thấy hệ thống vẫn chưa đạt điều kiện “đi tới evaluate/submission”. Alpha đạt chuẩn chưa được tạo hoặc submit.
