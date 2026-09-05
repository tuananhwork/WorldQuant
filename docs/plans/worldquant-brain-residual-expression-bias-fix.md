# Kế hoạch Implement — Loại bỏ Residual Expression Bias

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-04  
**Mục tiêu:** Triển khai các acceptance criteria trong báo cáo audit residual bias mà không thay đổi API WorldQuant hoặc nới lỏng validation.  
**Nguồn tham chiếu:** Báo cáo audit residual expression bias; Decision debias hiện hành; các file source/test nêu trong audit.  
**Assumption:** Nhiều agent cùng làm việc trên shared workspace; mỗi agent chỉ sửa file thuộc scope được phân công.  
**Câu hỏi mở:** Cần benchmark production để chọn quota exploration/exploitation; plan này chưa chốt quota đó.  
**Người/agent tạo:** Codex  
**Change log:** 2026-09-04 — tạo execution plan cho ba vertical fix độc lập.

## Scope và nguyên tắc

- Ưu tiên TDD: test regression/adversarial trước, implementation tối thiểu sau.
- Không thay fallback named family bằng một danh sách named family khác.
- Catalog là allowlist/contract, không phải recommendation.
- Explicit input và observed evidence được phép điều hướng; thiếu chúng thì fail closed hoặc giữ nguyên expression.
- Mỗi agent phải chạy test scope và báo cáo files, tests, residual risks.

## Phases / delegations

### Phase 1 — Prompt và catalog neutrality
**Owner:** Agent Prompt  
**Files chính:** src/brain_research/application/generation.py, test generation/debias.  
**Acceptance:** Không serialize recommended_operators thành recommendation; loại fixed archetype examples khỏi prompt; category sampling không tạo thứ tự ưu tiên ngoài input explicit; giữ allowed operator/field validation.  
**Dependency:** Không.  
**Rollback:** Revert commit của agent nếu prompt contract hoặc generation tests fail.

### Phase 2 — Fallback, planner và remediation neutrality
**Owner:** Agent Remediation  
**Files chính:** generation.py fallback section, planner.py, alpha_agent.py; test planner/remediation.  
**Acceptance:** Không để candidate đầu tiên bị quyết định bởi named operator order; fixed fields/windows chỉ được dùng khi explicit contract yêu cầu; thiếu explicit remediation thì fail closed; catalog custom vẫn hoạt động.  
**Dependency:** Có thể chạy song song Phase 1 nếu agent tránh chỉnh prompt section.  
**Rollback:** Revert các file scope của agent, giữ prompt changes độc lập.

### Phase 3 — Diagnostics, selection và mutation/evaluation
**Owner:** Agent Exploration  
**Files chính:** exploration.py, transformations.py, evaluation direction remediation nếu test chứng minh bias; test exploration/mutation/evaluation.  
**Acceptance:** Unknown không fallback về close/rank; active catalog được truyền xuyên suốt selection; mutation không ưu tiên family bằng hidden score; auto-inversion chỉ chạy khi explicit evidence/policy cho phép.  
**Dependency:** Không.  
**Rollback:** Revert riêng scope exploration/mutation/evaluation.

### Phase 4 — Integration review
**Owner:** Maintainer  
**Checks:** focused tests, full unit tests, ruff, mypy nếu cần.  
**Acceptance:** Không conflict, không regression safety/validation, docs khớp implementation.  
**Stop condition:** bất kỳ test safety hoặc compiler contract nào fail.

## Verification commands

    uv run pytest tests/unit/test_debiasing_generation.py tests/unit/test_planner_debiasing.py tests/unit/test_genetic_mcts_mutation.py -q
    uv run pytest tests/unit -m "not slow" -q
    uv run ruff check src tests main.py
    uv run python -m compileall -q src tests main.py
