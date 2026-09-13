# Kế hoạch sửa semantic field scope và lineage trong autonomous alpha loop

## Metadata

- **Trạng thái:** PROPOSED
- **Ngày cập nhật:** 2026-09-13
- **Mục tiêu:** Bảo đảm field scope được truyền từ allocation/intent-map tới expression agent một cách có thẩm quyền, telemetry phân biệt đúng nguồn field, và candidate có đủ provenance để trace ngược về opportunity.
- **Nguồn tham chiếu:** `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`; báo cáo audit bốn nhánh của trace `64df2f5e...` và `e814c24d...`; `src/brain_research/application/generation.py`; `src/brain_research/graph/autonomous.py`; `.local/brain-research.db`.
- **Assumption:** `FieldIntentMap` là nguồn semantic binding authoritative khi trạng thái `SUPPORTED`; group/classification fields chỉ là primitive cấu trúc được phép dùng khi catalog xác nhận.
- **Câu hỏi mở:** Allocation `candidate_fields` có thể chứa keyword khái niệm thay vì tên field catalog; các giá trị không resolve được phải được ghi là unresolved, không được coi là field hợp lệ.
- **Người/agent tạo:** Codex
- **Change log:** 2026-09-13 — tạo sau live audit cho thấy telemetry field union và lineage opportunity bị mất qua các node.
  - 2026-09-14: Live run `run-3f035f3-live` cho thấy raw allocation keyword chưa resolve bị reconciliation coi là field bắt buộc.

## Phạm vi

Trong phạm vi:

- tách các nguồn field: `selected_prompt_fields`, `required_intent_fields`, `allocation_candidate_fields`, `unresolved_allocation_fields`;
- dùng tập field đã resolve để kiểm soát context và validation, không mở rộng scope ngầm bằng toàn catalog;
- forward `opportunity_id`/`allocation_id`/`packet_id`/`hypothesis_id`/`card_hash`/`plan_id` trong candidate và audit telemetry;
- kiểm thử regression cho prompt scope, candidate contract và provenance.

Ngoài phạm vi:

- thay đổi threshold Sharpe/Fitness/Turnover;
- tự động nới WQ checks hoặc biến `PARTIAL` thành `SUPPORTED`;
- thiết kế công thức alpha cụ thể hay thêm sample expression vào prompt;
- thay đổi quyền autonomous submission.

## Acceptance criteria

1. `selected_prompt_fields` giữ đúng danh sách fields do semantic retrieval chọn; các fields được chèn qua intent contract hoặc allocation contract không bị trộn vào key này. Toàn bộ prompt scope phải tái dựng được từ các key nguồn riêng.
2. `required_intent_fields` chỉ chứa field names tồn tại trong catalog và có binding authoritative.
3. `allocation_candidate_fields` được resolve theo catalog; giá trị không resolve được xuất hiện ở `unresolved_allocation_fields` và không được dùng để authorize expression.
4. `authoritative_scope_fields` là hợp của các field đã resolve từ intent-map và allocation contract; candidate expression tham chiếu field ngoài active scope bị reject trước external simulation, ngoại trừ group/classification primitive hợp lệ.
5. Candidate/audit event giữ được opportunity/allocation/packet/hypothesis/card/plan lineage nếu các giá trị tồn tại.
6. Unit tests và Ruff pass cho phần thay đổi; không làm suy yếu fail-closed behavior.
7. Một live run mới có report `.md` gồm field-scope telemetry, candidate expressions, metrics, terminal status và submission status.
8. Reconciliation phân biệt allocation hints đã resolve và chưa resolve; unresolved hints không được tự động biến thành `ALLOCATION_CONTRACT_ALLOCATION_FIELDS_MISSING` khi intent-map/card/plan vẫn nhất quán.

## Kế hoạch kiểm chứng

1. Tạo test regression từ bug telemetry union và out-of-scope field.
2. Implement thay đổi ở generation/context assembly và graph telemetry/provenance.
3. Chạy focused tests, Ruff và probe SQLite read-only.
4. Chạy autonomous loop bằng direct API, đọc `.local/brain-research.db` và `.local/checkpoints.sqlite`, ghi report.
5. Nếu live run vẫn không qua evaluation, dùng failure context mới để chọn remediation tiếp theo; không coi simulation là submission.

## Rủi ro và rollback

- **Rủi ro:** Scope quá hẹp làm giảm candidate diversity hoặc khiến generation bị block khi allocation chỉ có keyword khái niệm. Mitigation: giữ các fields đã resolve bởi intent-map và ghi unresolved riêng để phân biệt catalog mismatch với thiếu ý tưởng.
- **Rủi ro:** Provenance field thiếu ở legacy state. Mitigation: dùng giá trị `null` có chủ đích, không tự bịa lineage.
- **Rollback:** Revert commit implementation riêng nếu focused tests hoặc live run chứng minh field scope hợp lệ bị loại; giữ report và evidence để điều chỉnh tiếp.
- **Stop condition:** Không gọi submission nếu candidate chưa có evaluation pass, robustness/preflight evidence và external submission confirmation.
