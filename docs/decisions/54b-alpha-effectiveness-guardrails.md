# Quyết định Kiến trúc 54b: Guardrail Hiệu quả Alpha và Tính Toàn vẹn Vòng lặp

**Trạng thái:** PROPOSED
**Ngày cập nhật:** 2026-09-11
**Mục tiêu:** Ngăn candidate không khả thi, remediation no-op và holdout không độc lập làm sai lệch việc đánh giá hiệu quả alpha; bảo đảm run kết thúc với trạng thái quan sát được và có thể kiểm chứng.
**Nguồn tham chiếu:** Trace Langfuse `32800b835b2c1545c36eb68bf5e6c37b`, `docs/plans/live-alpha-submission-loop-20260911.md`, `docs/dev_rules/CLAUDE.md`, `docs/dev_rules/LLM_PROMPT_RULES.md`.
**Assumption:** Catalog và metric từ WQ Direct API là authoritative khi request hoàn tất; thay đổi này không hạ evaluation policy và không bật autonomous submission.
**Câu hỏi mở:** Cần một live rerun có quota hợp lệ để xác nhận candidate đạt policy; không dùng unit test thay cho bằng chứng đó.
**Người/agent tạo:** Codex
**Change log:** 2026-09-11 — ghi nhận quyết định từ trace run và chuẩn hóa phạm vi sửa.

## 1. Bối cảnh và bằng chứng

Trace có 19 mô phỏng authoritative, không candidate nào pass. Tám batch sinh
expression đều có mismatch giữa intent/field của hypothesis card và expression
được tạo. Runtime đang resolve `pipeline_v2_mode=shadow`, nên candidate bị
semantic gate cảnh báo vẫn đi tiếp.

Một remediation thêm root wrapper có cùng window với simulation setting. Sau
sanitize, expression và settings hash không đổi, khiến external request/cache
không đổi.

Metric holdout được normalize/synthesize từ dữ liệu hiện có và được đánh dấu
`holdout_is_derived`, nhưng evaluator vẫn cho phép dùng như test evidence.
Decision cuối `ABANDON` đi tới `__end__` trong khi run vẫn là `RUNNING`.

## 2. Quyết định chốt

1. Live/enforced pipeline phải fail-closed khi semantic coverage không đủ;
   `shadow` chỉ dành cho quan sát hoặc dry-run rõ ràng, không được dùng cho
   external simulation của candidate không hợp đồng.
2. Trước enqueue/cache, canonicalize expression và settings rồi loại mutation
   nếu external request không thay đổi. Không đổi policy threshold để cứu
   candidate.
3. `holdout_is_derived` không được coi là holdout độc lập cho promotion hoặc
   terminal success; yêu cầu metric holdout có provenance và dataset tách biệt.
4. `ABANDON`, `BLOCKED`, `COMPLETED` và `FAILED` phải được ghi thành trạng thái
   terminal tương ứng, kèm terminal summary trước route `END`.
5. Feedback cho LLM chỉ truyền metric, reason code, trade-off và contract
   diagnostics; không truyền recipe operator/công thức sửa lỗi.

## 3. Phạm vi và contract

- `src/brain_research/graph/state.py`: resolve mode và terminal state.
- `src/brain_research/graph/autonomous.py`: admission, remediation identity,
  terminal persistence.
- `src/brain_research/domain/transformations.py`: canonical request identity.
- `src/brain_research/domain/evaluation.py` và application evaluator:
  holdout provenance gate.
- `src/brain_research/application/dynamic_diagnostic.py` và prompt assembly:
  objective feedback only.
- `tests/unit/` và nếu có seam phù hợp, `tests/acceptance/`:
  regression coverage.

## 4. Acceptance criteria

- Candidate blocked by unsupported/missing semantic contract cannot call the
  external simulator in enforced/live mode.
- Sanitized mutations with identical expression/settings are rejected as no-op;
  meaningful setting changes remain simulatable.
- Derived holdout cannot satisfy independent holdout promotion criteria.
- Final abandon produces terminal status and non-null terminal summary.
- Existing prompt compliance tests remain green and no prompt contains a sample
  alpha or prescriptive remediation recipe.
- Targeted tests, full tests, ruff, mypy and compileall pass.

## 5. Rủi ro, rollback và stop condition

- Fail-closed có thể giảm số candidate được mô phỏng; nếu catalog mapping sai,
  sửa mapping/catalog trước, không nới gate.
- Canonical identity có thể làm giảm số request nhưng phải giữ các mutation
  khác biệt thực sự.
- Nếu WQ auth/quota/consent/CAPTCHA hoặc response sau write không rõ ràng,
  dừng trước submit và yêu cầu human review.
- Rollback bằng revert các commit của lượt sửa; không reset branch, xóa DB,
  cache hoặc credential.
