# Báo cáo snapshot live `run-b738a57-live`

Ngày chạy: 2026-09-14 local; đọc bằng CLI từ `.local/brain-research.db`, adapter `direct_api`, không dùng browser.

## Kết quả terminal

- Trạng thái: `BLOCKED` tại `persist_memory`.
- Terminal reason: `GENERATION_BLOCKED` tại `expression_agent` với lỗi `no valid candidate generated`.
- `submission_attempted=false`, `submission_status=NOT_SUBMITTED`.
- Terminal summary ghi `field_gate_status=SUPPORTED`, `candidate_disposition=BLOCKED`, `history_count=11`, `decision=NEW_HYPOTHESIS`.

## Luồng đã được mở sau patch dedupe

Khác với `run-db94203-live`, run này không dừng ở duplicate circuit breaker:

- `dedupe`: 3 lần `CANDIDATE_UNIQUE`;
- `browser_simulate`: 3 event `EXTERNAL_RESULT_RECONCILED` cho candidate chính;
- `evaluate`: 3 lần;
- `analyze`: 3 lần;
- `research_decision`: 3 lần;
- `optimize_agent`: 1 `ALPHA_OPTIMIZED`;
- `robustness_agent`: 1 `ROBUSTNESS_EVALUATED`.

DB ghi nhận 19 simulation records của run, gồm 17 `SUCCEEDED` và 2 `FAILED`; các optimizer variants cũng được lưu với operation key `sim-opt-*`. Initial near-pass tốt nhất có khoảng `Sharpe=0.72, Fitness=0.62`; optimizer đạt biến thể khoảng `Sharpe=0.73, Fitness=0.65`, vẫn dưới Fitness policy `0.70`, nên không được coi là pass/submission-ready.

## Bằng chứng feedback và terminal block

Evaluation đã phát forward failure reasons như `THRESHOLD_FAILED:fitness`, `THRESHOLD_FAILED:sharpe`, `LOW_SUB_UNIVERSE_SHARPE`. Analyze xác định candidate âm có culprit `actual_eps_value_quarterly`; decision đổi sang `NEW_HYPOTHESIS` với evidence IDs đầy đủ. Hypothesis mới được accepted, nhưng expression agent sinh 2 expression đều bị reject và không còn candidate hợp lệ để tiếp tục. Hệ thống kết thúc fail-closed, không tự hạ threshold và không submit candidate chưa đạt chuẩn.

## Chẩn đoán hiệu suất

Patch historical exclusions đã sửa đúng bottleneck duplicate-generation và mở được đường simulation/evaluate. Bottleneck kế tiếp là generation sau pivot: exclusions + active semantic contract khiến batch mới không có candidate usable, nhưng telemetry của `GENERATION_BLOCKED` chưa ghi rõ từng rejection reason/historical exclusion count. Cần làm cho generation diagnostics đầy đủ và kiểm tra xem candidate rejection là do lịch sử, semantic scope, hay catalog coverage; không nới gate mù.

`simulation_count` và `research_budget.experiments_consumed` là hai counter khác semantics: terminal lần lượt là `19` và `14`, nên report không coi đây tự động là quota overrun. Tuy vậy optimizer tạo nhiều variant trong một experiment; cần giữ bounded cost và telemetry rõ ràng trước khi coi flow đạt chuẩn production.

## Kết luận

Luồng end-to-end hiện đã chạy được research → hypothesis → plan → expression → static validate → dedupe → direct simulation → evaluate → analyze → optimize → robustness → decision. Nhưng chưa tạo được alpha đạt chuẩn và chưa có submission thật. Việc tiếp theo là sửa generation-block diagnostics/coverage sau `NEW_HYPOTHESIS`, rồi chạy live lại.
