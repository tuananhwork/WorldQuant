# Kế hoạch giới hạn external timeout cho autonomous alpha loop

## Metadata

- **Trạng thái:** PROPOSED
- **Ngày cập nhật:** 2026-09-13
- **Mục tiêu:** Bảo đảm một external simulation request trong optimizer không
  giữ autonomous graph vô thời hạn và luôn tạo được terminal evidence hợp lệ.
- **Nguồn tham chiếu:** `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`,
  `docs/reports/autonomous-loop-run-4b63a236-live-snapshot.md`,
  `src/brain_research/adapters/direct_api.py`,
  `src/brain_research/application/optimizer.py`.
- **Assumption:** Direct API có thể trả `UNKNOWN_EXTERNAL_RESULT` khi request
  đã submit nhưng không thể xác nhận kết quả trong poll budget; không được biến
  tình huống này thành alpha pass hay submission.
- **Câu hỏi mở:** WQ API có cung cấp trạng thái reconcile đủ nhanh cho mọi
  timeout variant hay không; phải kiểm chứng bằng run thật.
- **Người/agent tạo:** Codex
- **Change log:** 2026-09-13 — tạo sau khi SQLite chứng minh optimizer bị giữ
  ở request `PENDING` trong live run.

## Phạm vi

- Chỉ sửa Direct API timeout/retry boundary và test contract liên quan.
- Giữ nguyên semantics fail-closed của `UNKNOWN_EXTERNAL_RESULT`.
- Không thay đổi threshold WQ, candidate topology, prompt, catalog hoặc
  submission authorization.

## Acceptance criteria

1. Mỗi HTTP request trong simulation polling có timeout hữu hạn và không vượt
   poll budget còn lại.
2. Retry không thể kéo dài một operation vượt quá poll deadline.
3. Timeout khi đã có external simulation ID phải lưu evidence và trả trạng thái
   không xác định/reconcile được, không trả `SUCCEEDED`.
4. Unit tests bao phủ request timeout và retry deadline; focused lint/test pass.
5. Một live run mới tạo được report SQLite terminal; sau đó tiếp tục loop để
   kiểm tra optimizer variant qua evaluate/robustness/submission gate.

## Rủi ro và rollback

- **Rủi ro:** Timeout quá ngắn có thể tăng `UNKNOWN_EXTERNAL_RESULT` dù WQ
  hoàn tất muộn; reconcile phải giữ operation key để truy hồi an toàn.
- **Rollback:** Revert riêng commit implementation nếu focused tests hoặc live
  probe cho thấy request thành công bị đánh dấu unknown trước deadline thực tế.
- **Stop condition:** Không submit bất kỳ candidate nào nếu không có đầy đủ
  external ID, evaluation pass, robustness và preflight evidence.
