# Báo cáo snapshot live `run-81a6f50-live`

Ngày chạy: 2026-09-14 local; đọc bằng CLI từ `.local/brain-research.db`, adapter `direct_api`, không dùng browser.

## Kết quả terminal

- Trạng thái: `NEEDS_REVIEW` tại `persist_memory`.
- Nguyên nhân: mutation simulation cuối bị `UNKNOWN_EXTERNAL_RESULT` sau bounded poll timeout.
- Submission: không attempt, không có `SUBMITTED`/reconcile submission.
- Không có row `PENDING` còn lại; reservation timeout đã được reconcile.

## Bằng chứng flow

Sau fallback expansion, run đã đi qua `CANDIDATES_GENERATED`, `CANDIDATE_UNIQUE`, `STATIC_VALIDATION_PASSED`, direct simulation, evaluation, analyze và mutation decision. DB có 8 simulation records: 7 `SUCCEEDED`, 1 `UNKNOWN_EXTERNAL_RESULT`.

Metrics thật của các candidate thành công đều không đạt: các giá trị chính nằm khoảng `Sharpe=-0.10, Fitness=-0.02` đến `Sharpe=-1.49, Fitness=-2.12`; không có near-pass để optimizer/submission preflight. Timeout candidate cuối được reconcile fail-closed, không retry mù.

## Chẩn đoán

Các remediation trước đã loại được ba bottleneck generation:

1. historical expressions được forward bounded để giảm duplicate;
2. authoritative field binding không còn bị lexical alignment gate phủ định;
3. fallback có bounded multi-field novelty nên không rỗng khi history lớn.

Run hiện đã chứng minh hệ thống có thể tạo và simulate candidate mới end-to-end, nhưng hypothesis/field mix hiện tại không tạo signal có chất lượng: toàn bộ metric âm. Khi external result cuối không xác định, terminal `NEEDS_REVIEW` là đúng và ngăn submit.

## Kết luận

Chưa có alpha đạt chuẩn hoặc submission thật. Bottleneck hiện chuyển từ plumbing/generation sang research/hypothesis/data-field quality và tín hiệu yếu; cần audit tiếp cơ chế chọn field/hypothesis hoặc chạy theme/field slice khác, không hạ evaluation thresholds.
