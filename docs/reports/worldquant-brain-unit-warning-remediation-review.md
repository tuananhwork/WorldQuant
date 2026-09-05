# Báo cáo review độc lập remediation warning đơn vị

**Trạng thái:** REQUEST CHANGES — chưa đủ điều kiện merge  
**Ngày cập nhật:** 2026-09-05  
**Mục tiêu:** Ghi nhận kết quả review độc lập sau khi sub-agent triển khai remediation warning UNITS.  
**Nguồn tham chiếu:** docs/research/worldquant-brain-unit-warning-audit.md; docs/plans/worldquant-brain-unit-warning-remediation.md; diff hiện tại; kết quả test/lint do reviewer độc lập chạy.  
**Assumption:** Worktree có nhiều thay đổi chưa commit ngoài scope remediation; không thể quy toàn bộ failure cho remediation nếu chưa có baseline sạch.  
**Câu hỏi mở:** Cần quyết định có mở rộng CatalogField/unit propagation hay trước mắt giữ gate diagnostics-only/conservative.  
**Người/agent tạo:** Codex — independent review context  
**Change log:** 2026-09-05 — ghi nhận disposition no-merge và các finding cần xử lý.

## Phạm vi review

Reviewer độc lập đã kiểm tra:

- src/brain_research/domain/alpha.py
- src/brain_research/application/generation.py
- tests/unit/test_alpha_pipeline.py
- tests/unit/test_debiasing_generation.py
- audit và remediation plan tương ứng

Reviewer không dùng browser, credential, Direct API hoặc submit và không sửa file.

## Evidence

- uv run pytest tests/unit/test_alpha_pipeline.py tests/unit/test_debiasing_generation.py -q: FAIL — 2 failed, 48 passed.
- uv run pytest tests/unit -m not slow -q: FAIL — 6 failed, 622 passed, 52 deselected.
- uv run ruff check trên bốn file scope: PASS — All checks passed.
- uv run python -m compileall -q src tests main.py: PASS.
- Secret hygiene review: không phát hiện credential thật, token, cookie hoặc bearer secret trong diff scope.

## Findings

### P1 — Chưa có unit propagation cho hai operand đều là expression

Tại src/brain_research/domain/alpha.py quanh logic gate add/subtract, implementation chỉ phân biệt numeric-expression và non-numeric-expression. Vì vậy custom catalog thiếu unit metadata vẫn chấp nhận add(close, open) và add(rank(close), rank(open)). Điều này chưa đáp ứng contract fail-closed của plan: unknown unit phải trả UNIT_UNKNOWN; output dimensionless chỉ được chấp nhận khi catalog xác nhận.

**Disposition:** Chưa đạt. Cần bổ sung unit contract/propagation hoặc thu hẹp contract tài liệu và test cho rõ ràng trước merge.

### P1 — Generation/mutation/planner coverage chưa được chứng minh đầy đủ

Generation và fallback trọng tâm có gọi compiler, nhưng chưa có acceptance test chứng minh mọi path tạo candidate — gồm agent, planner, mutation và robustness — đều chạy cùng unit gate trước simulation. Reviewer cũng ghi nhận các path khác còn xây expression trực tiếp.

**Disposition:** Chưa đạt. Cần inventory path và test boundary trước simulation; không chỉ dựa trên prompt.

### P1 — Regression suite còn đỏ

Hai test generation/debiasing fail vì fixture cũ chứa epsilon mix bị gate mới từ chối. Fast-unit suite có thêm failure; riêng src/brain_research/application/planner.py:778 là lỗi modulo-zero ngoài scope remediation nhưng vẫn là blocker verification trong dirty worktree.

**Disposition:** Chưa đạt. Cần tách baseline sạch, phân loại expected rejection tests, cập nhật fixture theo contract nếu thay đổi là chủ đích, và xử lý/revert lỗi ngoài scope bởi maintainer riêng.

### P2 — Positive dimensionless semantics chưa đủ rõ

rank(close) đơn lẻ vẫn hợp lệ và add(rank(close), 1) bị reject khi thiếu metadata, nhưng chưa có cách biểu diễn catalog xác nhận output dimensionless. Behavior conservative hiện phù hợp với unknown reject, nhưng chưa phải unit-aware compatibility implementation.

**Disposition:** Partial; chấp nhận như interim fail-closed behavior, không tuyên bố đã giải quyết toàn bộ unit warning.

## Điểm đạt

- Bắt được add(close, 0.001) trong nested AST.
- Bắt được numeric subtree 1+2 và signed literal -1.
- Không rewrite expression âm thầm.
- Prompt đã cảnh báo known patterns.
- Fallback tested không sinh 0.001 và dùng operator từ active catalog.
- Không tắt unitHandling=VERIFY.
- Không có hoạt động submit thật trong remediation.

## Quyết định

**NO-MERGE / REQUEST CHANGES.** Chưa được coi là hoàn tất remediation và chưa được dùng kết quả này làm cơ sở submit alpha.

## Điều kiện tiếp tục

1. Quyết định rõ contract: unit propagation tối thiểu, hoặc conservative reject mọi add/subtract khi unit chưa xác nhận.
2. Bổ sung test cho add(close, open), add(rank(close), rank(open)), nested unknown-unit và positive dimensionless có metadata xác nhận.
3. Chứng minh tất cả candidate paths qua compiler trước simulation.
4. Làm xanh focused suite và có baseline/full fast-unit evidence; không sửa test để né gate.
5. Chỉ chạy live re-audit sau khi implementation và verification pass; mục tiêu là 0 UNITS warning ở batch mới.
