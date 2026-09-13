# Kế hoạch sửa lease Direct API và tách validation khỏi submission

- **Trạng thái:** PROPOSED
- **Ngày cập nhật:** 2026-09-14
- **Mục tiêu:** Bảo toàn lease-loss signal trong Direct API và bảo đảm live
  validation không tự gửi submission trước khi runtime evidence đạt contract.
- **Nguồn tham chiếu:**
  `src/brain_research/adapters/direct_api.py`,
  `src/brain_research/config.py`,
  `tests/unit/test_direct_api.py`,
  `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`,
  independent audit commit `37fd49c`.
- **Assumption:** `BrowserContractError` hiện vừa đại diện lease loss vừa đại
  diện contract failure; lease loss phải được re-raise để service dừng an toàn.
- **Câu hỏi mở:** Submission sẽ chỉ bật trong lượt cuối sau khi validation run có
  pass, robustness và preflight evidence; không dùng validation run để claim
  submitted.
- **Người/agent tạo:** Codex
- **Change log:** 2026-09-14 — audit phát hiện lease-loss test fail vì adapter
  chuyển exception thành `FAILED`; audit yêu cầu validation tách khỏi submit.
  - 2026-09-14 — follow-up audit xác nhận behavior đúng nhưng yêu cầu test batch
    thật qua `ThreadPoolExecutor`, test default `validation_only=False`, và live
    DB evidence không có submission operation.

## Phạm vi

1. Re-raise `BrowserContractError` nếu message xác nhận run lease bị mất trong cả
   single và batch simulation; giữ mapping `FAILED` cho contract error thông
   thường.
2. Thêm regression test chứng minh single/batch không poll thêm sau lease loss.
3. Thêm `validation_only` override ở `AutonomousRunService.run_once`, forward vào
   policy snapshot để live validation tắt submit một cách tường minh; chỉ
   lượt đủ điều kiện cuối mới được bật submit theo submit gate và external
   reconcile.

Không thay đổi evaluation thresholds, WQ checks, prompt, field catalog hoặc
submission API contract.

## Acceptance criteria

- Lease-loss test xanh và `get_calls == 1`.
- Contract-error regression vẫn trả `FAILED` với evidence.
- Batch lease-loss test cũng propagate exception, không biến thành `FAILED`.
- Batch test phải chạy với ít nhất hai request và concurrency lớn hơn một để đi
  qua `ThreadPoolExecutor`.
- Ruff, compileall và focused adapter/flow tests pass.
- `run_once(validation_only=True)` tạo policy snapshot với
  `autonomous_submit_enabled=false`; validation live run không tạo
  `submission_operations`/POST submit.
- Test `validation_only=False` chứng minh policy snapshot giữ nguyên submit gate
  theo settings/approval hiện hành.
- Chỉ khi có evaluation pass + robustness/preflight pass mới chạy submit-enabled
  real run; kết quả phải có external alpha ID và reconcile evidence.

## Rủi ro, rollback và stop condition

- Dừng ngay trước external action nếu lease, auth, quota hoặc submit safety flag
  không rõ ràng.
- Nếu lease loss xảy ra, không retry mù; để service persist/reconcile theo run
  policy.
- Rollback bằng revert commit adapter/test; giữ nguyên DB/audit evidence.
