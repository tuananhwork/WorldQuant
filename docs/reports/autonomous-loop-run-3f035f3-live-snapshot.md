# Báo cáo live run `run-3f035f3-live`

## Metadata

- **Trạng thái:** BLOCKED — contract mismatch trước simulation
- **Ngày cập nhật:** 2026-09-14
- **Mục tiêu:** Kiểm chứng field-scope/provenance remediation sau commits `48d7bf4` và `3f035f3` bằng direct API runtime.
- **Nguồn bằng chứng:** `.local/brain-research.db`, `.local/checkpoints.sqlite`, `docs/plans/semantic-field-scope-and-lineage.md`.
- **Assumption:** Allocation candidate fields có thể là keyword khái niệm không tồn tại nguyên văn trong catalog; các giá trị này phải được giữ ở `unresolved_allocation_fields`, còn intent-map proxy mới là binding dùng cho expression.
- **Người/agent tạo:** Codex
- **Change log:** 2026-09-14 — ghi nhận lần chạy live đầu tiên sau semantic scope/lineage remediation.

## Evidence từ DB

- Run dùng `FUNDAMENTAL_QUALITY`, catalog `live-rich-2026-09-10` với 4.367 fields và 66 operators.
- Research allocation giữ provenance đầy đủ:
  - opportunity `opp-quality_-244847`;
  - allocation `alloc-ee45ce81`;
  - packet `47537163-46cb-4282-bda4-54b26ab54059`.
- Hypothesis/card/planner đều forward đủ `hypothesis_id`, `card_hash`, `plan_id`; `field_gate_status=SUPPORTED`.
- Expression agent sinh candidate có scope telemetry tách riêng:
  - `required_intent_fields`: `actual_eps_value_quarterly`, `cashflow_efficiency_rank_derivative`;
  - `allocation_candidate_fields` đã resolve: `sales`, `working_capital`, `ebitda`;
  - `unresolved_allocation_fields`: 9 keyword khái niệm như `roic`, `net_income`, `asset_turnover`;
  - candidate expression chỉ dùng hai field intent đã resolve.
- Không có external simulation (`simulation_count=0`) và không có submission attempt.
- Run kết thúc `BLOCKED` tại `browser_simulate` với:
  `ALLOCATION_CONTRACT_ALLOCATION_FIELDS_MISSING:asset_turnover,fnd_roa,fnd_roe,gross_margin,net_income,net_margin,operating_margin,roe,roic`.

## Finding

Remediation đã sửa được provenance và tách scope telemetry, nhưng `_allocation_contract_mismatches` vẫn so sánh raw allocation `candidate_fields` với danh sách field đã resolve. Vì vậy các keyword không lexical-match catalog bị coi là thiếu contract, dù chúng đã được ghi nhận minh bạch là unresolved và hypothesis đã có proxy binding `SUPPORTED`.

Đây là lỗi ở allocation-contract reconciliation, không phải lý do để cho expression ngoài scope chạy. Fix tiếp theo phải coi field đã resolve và field unresolved là hai trạng thái hợp lệ của cùng allocation hint; chỉ chặn khi một field exact đã được đánh dấu resolved nhưng bị mất khỏi active scope, hoặc khi intent/card/plan contract không nhất quán.

## Submission status

Chưa có simulation và chưa có submission trong run này. Không được tính đây là near-pass alpha.

## Next investigation

Sửa mismatch reconciliation theo contract phân loại `resolved/unresolved`, chạy lại live direct API và kiểm tra candidate có tới evaluation với cùng provenance hay không. Nếu qua được gate nhưng metrics thấp, chuyển sang feedback/mutation remediation; không nới WQ threshold.
