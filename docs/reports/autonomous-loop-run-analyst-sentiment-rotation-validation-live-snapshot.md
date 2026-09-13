# Báo cáo snapshot live `run-analyst-sentiment-rotation-validation-live`

- **Trạng thái:** `BLOCKED`
- **Ngày chạy:** 2026-09-14 local
- **Adapter:** `direct_api`
- **Validation mode:** `validation_only=True`
- **Nguồn evidence:** stdout CLI và SQLite `.local/brain-research.db`; không dùng browser.
- **Mục tiêu:** Kiểm chứng runtime sau các commit field rotation, checkpoint
  lineage và validation-only safety.
- **Nguồn tham chiếu:** `docs/plans/field-feedback-aware-intent-rotation.md`,
  `docs/plans/direct-api-lease-and-validation-safety.md`, HEAD `d864d67`.
- **Assumption:** Alpha ID từ simulation là external simulation ID, không phải
  submitted alpha ID.
- **Câu hỏi mở:** Cần xử lý catalog-scope generation để không sinh event input
  cho operator không hỗ trợ và không dùng fallback ngoài active scope.
- **Người/agent tạo:** Codex
- **Change log:** 2026-09-14 — post-HEAD validation run đã chứng minh rotation,
  lineage checkpoint và submit suppression bằng DB.

## Runtime result

SQLite ghi nhận:

- `runs.status=BLOCKED`, `graph_status=BLOCKED`;
- `policy.autonomous_submit_enabled=0`;
- terminal reason `NO_VALID_GENERATION_CANDIDATE` ở `expression_agent`;
- `field_gate_status=SUPPORTED`, `submission_attempted=false`,
  `submission_status=NOT_SUBMITTED`;
- `submission_operations` cho toàn bộ candidate của run: `0`;
- audit events: `38`, từ `2026-09-13 21:55:49` đến `22:01:42` local DB time.

## Real simulation evidence

Ba simulation authoritative đã chạy trước khi hypothesis bị đổi:

| Candidate | Simulation alpha ID | Field | Sharpe | Fitness |
|---|---|---|---:|---:|
| `candidate-bdfb0d7f...df63f2` | `d5O6ZmPE` | `...eps_mean` | 0.42 | 0.24 |
| `candidate-bdfb0d7f...1b000b` | `78ZrzJqx` | `...eps_low` | 0.36 | 0.19 |
| `candidate-bdfb0d7f...5e4297` | `E5vMGeJ0` | `...eps_number` | 0.58 | 0.20 |

Các candidate đều bị evaluation reject. Không có candidate nào đủ điều kiện
optimizer/submission.

## Rotation và forwarding evidence

- `excluded_field_names` cuối state chứa `...eps_mean`, `...eps_low`,
  `...eps_number` và `subindustry`.
- Field map cuối state chọn `...eps_median`, chứng minh mapper không tái sử dụng
  ba field đã bị diagnostic exclusion.
- Các audit event giữ `card_hash`, `hypothesis_id`, `field_gate_status=SUPPORTED`
  xuyên qua hypothesis → planner → expression → simulation → evaluate/analyze.

## Root cause mới

Lượt generation cuối sinh 12 candidate nhưng không có candidate hợp lệ:

- 3 candidate dùng `vec_avg` trên event fields, bị static validation chặn;
- 1 candidate vi phạm hygiene do quá nhiều rank transform;
- 8 candidate tham chiếu catalog fallback ngoài active scope;
- `historical_exclusion_count=239`.

Đây là bottleneck mới ở generation/catalog-scope filtering: prompt field list vẫn
chứa event fields và fallback generator vẫn có thể chọn field ngoài scope. Flow đã
fail-closed đúng, nhưng không tạo được candidate để tiếp tục simulation.

## Kết luận

Field rotation, state forwarding/checkpoint lineage và validation-only submission
safety đã được chứng minh bằng live DB. Chưa có alpha đạt chuẩn và chưa có
submission; bước kế tiếp là remediation docs-first cho regular-field/operator
compatibility và active-scope fallback, sau đó chạy lại real validation.
