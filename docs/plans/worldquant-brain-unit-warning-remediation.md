# Kế hoạch khắc phục warning đơn vị trước simulation và submission

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-05  
**Mục tiêu:** Giảm và tiến tới loại bỏ các warning UNITS đã quan sát trên WorldQuant bằng cách phát hiện expression không tương thích trước khi gọi simulation, đồng thời không làm thay đổi âm thầm hypothesis.  
**Nguồn tham chiếu:** docs/research/worldquant-brain-unit-warning-audit.md; WorldQuant Direct API; src/brain_research/domain/alpha.py; src/brain_research/application/generation.py; src/brain_research/adapters/direct_api.py.  
**Assumption:** Local validation phải fail-closed khi unit metadata thiếu hoặc không chắc chắn; không tự động đổi công thức nếu chưa có equivalence evidence.  
**Câu hỏi mở:** Field/operator unit metadata nào được live catalog trả về và operator output scope (CS/TS) có cần map riêng hay không.  
**Người/agent tạo:** Codex  
**Change log:** 2026-09-05 — tạo execution plan sau audit 31 OS alphas / 15 unit warnings.
2026-09-05 — cập nhật sau independent review: bổ sung unit propagation, path inventory và baseline tách biệt trước merge.

## Review gate hiện tại

Independent review tại docs/reports/worldquant-brain-unit-warning-remediation-review.md kết luận **NO-MERGE / REQUEST CHANGES**. Implementation hiện bắt được numeric subtree nhưng chưa fail-closed cho hai operand đều là expression khi unit metadata thiếu, chưa chứng minh mọi candidate path đi qua gate, và các focused/fast-unit suite còn đỏ. Không được submit hoặc tuyên bố 0 warning trước khi các finding này có disposition.

## Scope

- Unit-aware static validation cho FASTEXPR.
- Prompt/generation, fallback, mutation và robustness phải dùng cùng compiler contract.
- Parse và lưu feedback UNITS từ WQ.
- Regression tests cho các pattern đã quan sát.
- Không submit thật trong scope triển khai này.

## Non-goals

- Không thay đổi WorldQuant API.
- Không tắt unitHandling=VERIFY để che warning.
- Không rewrite hàng loạt alpha OS cũ khi chưa kiểm chứng performance/equivalence.
- Không hardcode toàn bộ unit catalog nếu live metadata chưa đủ.

## Phases và delegations

### Phase 1 — Regression fixtures và local unit contract

**Owner:** Implementation sub-agent  
**Files chính:** src/brain_research/domain/alpha.py, tests compiler liên quan.  
**Dependency:** Không.  
**Acceptance:** Compiler nhận diện tối thiểu hai pattern: numeric literal trong add/subtract với expression unit-bearing hoặc unit unknown; đi xuyên nested AST; không reject expression dimensionless hợp lệ.  
**Rollback/stop:** Nếu catalog custom hiện hữu bị phá hoặc test safety/compiler fail, dừng và chỉ giữ audit docs.

### Phase 2 — Generation và transformation gate

**Owner:** Implementation sub-agent  
**Files chính:** src/brain_research/application/generation.py, src/brain_research/domain/transformations.py, có thể src/brain_research/domain/robustness.py.  
**Dependency:** Phase 1 contract.  
**Acceptance:** Candidate có known unit warning pattern bị loại trước simulation; prompt/fallback không chủ động sinh add(field, 0.001) và subtract(1, price-expression) nếu không có contract; không thay đổi candidate đã hợp lệ ngoài scope.  
**Rollback/stop:** Nếu tỷ lệ reject tăng do false positive trên custom catalog, rollback gate và giữ diagnostics-only.

### Phase 3 — WQ feedback và observability

**Owner:** Implementation sub-agent  
**Files chính:** src/brain_research/adapters/direct_api.py, model/persistence nếu cần, tests direct API.  
**Dependency:** Phase 1.  
**Acceptance:** UNITS check được chuẩn hóa thành feedback có code/pattern; không làm mất raw check authoritative; feedback có thể đưa vào generation memory mà không chứa secret.  
**Rollback/stop:** Nếu response schema khác fixture hoặc persistence migration cần mở rộng ngoài scope, chỉ lưu raw check hiện có và báo blocker.

### Phase 4 — Verification

**Owner:** Maintainer  
**Dependency:** Phase 1–3.  
**Checks:** focused tests, unit tests, ruff, compileall; sau đó audit lại qua API với quota được phê duyệt.  
**Acceptance:** 100% candidate mới qua local unit gate; mục tiêu batch probe mới có 0 UNITS warning; mọi rewrite có evidence performance riêng.  
**Stop condition:** Không được submit nếu còn UNITS warning hoặc local validator trả unknown mà chưa có human-approved exception.

## Contract đề xuất

- add/subtract: chỉ cho phép operands cùng unit.
- Numeric literal mặc định là Unit[].
- rank, group_rank, z-score và ratio chỉ được coi là dimensionless khi operator/catalog contract xác nhận.
- Thiếu metadata: trả structured UNIT_UNKNOWN, không âm thầm coi là compatible.
- Rewrite subtract(1, x) thành operator khác không tự động mặc định; phải giữ nguyên hypothesis hoặc yêu cầu remediation explicit.

## Verification commands

    uv run pytest tests/unit/test_alpha_pipeline.py tests/unit/test_direct_api.py -q
    uv run pytest tests/unit -m "not slow" -q
    uv run ruff check src tests main.py
    uv run python -m compileall -q src tests main.py

## Deliverables

1. Unit warning audit report.
2. Local compiler regression tests và implementation tối thiểu.
3. Generation/mutation gate không tái sinh known warning patterns.
4. Structured WQ feedback nếu response contract cho phép.
5. API re-audit report trước mọi quyết định submit.
