# Kế hoạch nâng cao hiệu quả suy luận và sinh alpha

**Trạng thái:** PROPOSED — chuẩn bị triển khai có kiểm chứng
**Ngày cập nhật:** 2026-09-03
**Mục tiêu:** Xử lý các bottleneck làm giảm chất lượng suy luận, học lịch sử và tỷ lệ alpha authoritative đạt chuẩn.
**Nguồn tham chiếu:** ../prds/worldquant-brain-alpha.md; ../plans/worldquant-brain-alpha.md; ../dev_rules/AI_DOCUMENT_RULES.md; ../decisions/README.md
**Assumption:** Simulation authoritative và dữ liệu train/test có thể được cung cấp theo contract hiện tại; nếu chưa có thì hệ thống phải fail-closed thay vì dùng proxy cho promotion.
**Câu hỏi mở:** Calibration model cần tối thiểu bao nhiêu experiment; regime labels nào account thực tế cung cấp; semantic catalog contract nào đủ cho từng dataset.
**Người/agent tạo:** Codex
**Change log:** 2026-09-03 — tạo kế hoạch trước implementation theo yêu cầu audit.

## Phạm vi

Năm nhóm cải thiện độc lập:
1. Chuẩn hóa research packet/hypothesis thành contract có mechanism, direction, horizon và falsification.
2. Tách empirical fitness khỏi structural proxy; bắt buộc authoritative holdout cho promotion.
3. Bổ sung semantic expression validation và contextual memory retrieval.
4. Nâng cấp selection thành cost-aware, Pareto/diversity và regime-aware khi có dữ liệu.
5. Tăng observability/calibration/durable memory compaction và kiểm toán graph decision paths.

Không mở khóa live Submit hoặc nới threshold để làm candidate pass.

## Nguyên tắc contract

- heuristic/proxy chỉ dùng exploration; không được tạo evidence giả.
- SIMULATED, REAL, UNKNOWN_EXTERNAL_RESULT và synthetic evidence không trộn.
- Learned score phải ghi feature snapshot, as-of, source/history IDs và loại dữ liệu.
- Lịch sử tương lai hoặc không có timestamp bị loại khỏi predictive/policy decision.
- Promotion cần test/holdout distinct, authoritative, robustness và portfolio/decorrelation evidence.
- Semantic validator fail-closed cho field/operator/horizon/delay không tương thích.
- Mọi thay đổi có test hồi quy, audit event và rollback path.

## Luồng mục tiêu

source snapshots -> structured research packet -> hypothesis contract -> factor-role/compiler validation -> candidate batch -> static + semantic gates -> cheap screening -> authoritative simulation -> train/test evaluation -> robustness/regime/portfolio tests -> empirical/Pareto selection -> readiness certification -> memory update.

## Gate và acceptance

### G0 — Tài liệu và contract
- Sub-agent phải đọc tài liệu này trước khi sửa code.
- Mỗi task nêu file, schema, test và rollback.

### G1 — Hypothesis/evidence
- Hypothesis có mechanism, expected direction, horizon, conditioning và falsification criteria.
- Research fallback không thể trở thành authoritative evidence.

### G2 — Empirical evaluation
- Proxy metric không được ghi vào authoritative simulation/evaluation.
- Promotion fail nếu thiếu distinct authoritative test/holdout.

### G3 — Semantic correctness
- Candidate chỉ qua simulation khi catalog-valid và semantic-valid.
- Rule có diagnostic reason.

### G4 — Selection/memory
- Selection có cost, uncertainty, diversity và contextual scope.
- Durable history compaction giữ aggregate/lineage quan trọng.

### G5 — Audit/verification
- Unit/integration/acceptance tests cho từng contract.
- uv run ruff check src tests main.py
- uv run mypy src/brain_research main.py
- uv run pytest -q
- uv run python -m compileall -q src tests main.py
- git diff --check

## Phân công

- A: Structured hypothesis/research contract.
- B: Empirical-vs-proxy fitness và authoritative holdout.
- C: Semantic validation và contextual retrieval.
- D: Pareto/cost/regime-aware selection.
- E: Durable memory compaction, calibration metrics và graph audit.

## Rollback

- Tắt feature bằng compatibility/default flag nếu contract mới làm fixture legacy fail.
- Không xóa dữ liệu lịch sử; migration phải additive.
- Revert theo commit nhóm A–E sau khi xác định regression.

## Báo cáo bắt buộc

Files changed; contract/schema; tests trước/sau; evidence không giả lập; limitations và rollback.
