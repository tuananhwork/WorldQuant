# Quyết định Kiến trúc 150: Phân rã God Module Transformations (3,666 dòng) thành Package domain/ast/ theo chuẩn ECC

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-01  
**Tác giả / Agent:** Principal Quantitative Architect & Refactoring Engineer  
**Mục tiêu:**
1. Phân rã file `src/brain_research/domain/transformations.py` (3,666 dòng) thành package `src/brain_research/domain/ast/` gồm 7 submodules gắn kết chặt chẽ (<600 dòng/file) theo chuẩn kiến trúc Everything Claude Code (ECC).
2. Tách bạch 6 nhóm nghiệp vụ: Node tree representation, AST parser & structural decomposition, Root sanitizers & un-wrapping, Denominator stabilizers & zero-division guards, AST Genetic Engine, MCTS mutation engine, và Remediation transforms.
3. Rút gọn `src/brain_research/domain/transformations.py` thành Thin Facade (~100 dòng) re-export toàn bộ public API, bảo đảm 100% tương thích ngược (Zero Regression).

**Nguồn tham chiếu:**
- `docs/decisions/148-refactor-alpha-agent-dual-harness-into-cohesive-package.md`
- `CLAUDE.md` (ECC guidelines & Clean Architecture)

**Phạm vi tác động:**
- `src/brain_research/domain/ast/` (package mới)
- `src/brain_research/domain/transformations.py` (thin facade)

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

1. **Sự quá tải của `domain/transformations.py`:**
   - File tích tụ 3,666 dòng mã với hơn 35 hàm và lớp khác nhau.
   - Gộp chung cú pháp toán học AST, đột biến di truyền, quy tắc ổn định mẫu số, khử trùng lặp neutralization và các luật heuristic cổ điển.
2. **Rủi ro phụ thuộc chéo (Circular Import):**
   - Tầng `domain` vốn là tầng nghiệp vụ cốt lõi, không được phép phụ thuộc vào tầng `application`. Việc cô lập toàn bộ logic AST, MCTS và turnover risk ngay trong `domain/ast/` giúp triệt tiêu hoàn toàn nguy cơ circular import và tuân thủ chuẩn Clean Architecture.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

Tạo package `src/brain_research/domain/ast/` gồm:
1. `node.py`: Cây cú pháp AST, `ASTNode`, `_get_node_precedence`, `is_complex_subtree`.
2. `parser.py`: Parser `parse_fast_expr`, tính độ sâu `get_ast_depth`, phát hiện họ toán tử `contains_operator_family`, hàm phân rã biểu thức `decompose_signal_components`.
3. `sanitizers.py`: Bóc tách root wrappers (`sanitize_ast_root_wrappers`), khử double decay, khử trùng lặp neutralization (`remove_duplicate_outer_neutralization`).
4. `stabilizers.py`: Bảo vệ mẫu số an toàn, chống chia cho 0 (`has_unconstrained_divide`, `stabilize_unstable_denominators`).
5. `mcts.py`: Cây MCTS (`MCTSNode`, `MCTSMutationEngine`) thuần túy cho cây cú pháp AST.
6. `genetic.py`: Động cơ lai ghép `ASTGeneticEngine`, `ast_crossover`, `ast_subtree_mutation`.
7. `remediation.py`: Các luật biến đổi định lượng (`apply_metric_remediation`, `SubUniverseStabilizer`, `estimate_turnover_risk`).
8. `__init__.py`: Re-export toàn bộ 35+ biểu tượng.
9. `src/brain_research/domain/transformations.py`: Rút gọn thành Thin Facade re-exporting.

---

## 3. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. 100% tests liên quan đến AST và Transformations (`test_transformations.py`, `test_ast_hygiene.py`, `test_metric_driven_mutation.py`) đều PASS.
2. `uv run ruff check src/brain_research/domain/` đạt chuẩn 100%.
3. `uv run python -m compileall -q src/brain_research/domain/` biên dịch sạch.
4. `transformations.py` giảm từ 3,666 dòng xuống ~100 dòng.
