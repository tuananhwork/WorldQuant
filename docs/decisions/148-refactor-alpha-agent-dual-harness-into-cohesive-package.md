# Quyết định Kiến trúc 148: Phân rã God Agent AlphaAgent (3,851 dòng) và Tách bạch Dual Agent Harness (Strategist & Modeler) theo chuẩn ECC

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-01  
**Tác giả / Agent:** Principal Quantitative Architect & Refactoring Engineer  
**Mục tiêu:**
1. Phân rã file `src/brain_research/agents/alpha_agent.py` (3,851 dòng) thành package `src/brain_research/agents/alpha/` theo chuẩn ECC (<600 dòng/file).
2. Tách bạch hoàn toàn hai vai trò trong Dual Agent Harness:
   - **The Strategist** (`alpha/strategist.py`): Tổng hợp kinh tế, chẩn đoán định tính và ra quyết định chiến lược (`SynthesisReflectionDecision`).
   - **The Modeler** (`alpha/modeler.py`): Hiện thực hóa chỉ đạo thành biểu thức, tự động sửa lỗi AST (`StrictAstPreflightValidator`).
3. Đóng gói động cơ giải tương quan và đột biến vào `alpha/mutation.py` (`ASTDecorrelator`, MCTS mutation, genetic crossover).
4. Rút gọn `src/brain_research/agents/alpha_agent.py` thành Facade mỏng (<250 dòng) điều phối luồng, bảo toàn 100% tương thích ngược (Zero Regression).

**Nguồn tham chiếu:**
- `docs/plans/2026-10-01-refactor-alpha-agent-dual-harness.md`
- `docs/decisions/147-refactor-generation-god-module-into-cohesive-package.md`
- `CLAUDE.md`

**Phạm vi tác động:**
- `src/brain_research/agents/alpha/` (package mới)
- `src/brain_research/agents/alpha_agent.py` (facade)

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

1. **God Agent vi phạm nguyên tắc SRP:**
   - `alpha_agent.py` (3,851 dòng) gộp chung:
     - Logic chiến lược vĩ mô của Strategist (`reflect_and_decide_strategy`).
     - Logic cú pháp vi mô của Modeler (`refine_with_strategic_directive`).
     - Logic giải tương quan AST (`ASTDecorrelator`).
     - Logic đột biến biểu thức (`mutate_expression`, `mutate`).
     - Logic lọc trường và taxonomy GICS (`_curate_grouping_fields`, `_resolve_thematic_fields`).
2. **Khó bảo trì và kiểm thử độc lập:**
   - Việc kiểm thử phản xạ chiến lược bị ràng buộc chặt chẽ với logic compiler và parser AST, khiến việc debug các trace thực tế trở nên cồng kềnh.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Tạo Package `src/brain_research/agents/alpha/` gồm 4 modules:**
   - `fields.py` (~250 dòng): Lọc grouping fields và giải quyết trường theo chủ đề (`_curate_grouping_fields`, `_resolve_thematic_fields`).
   - `mutation.py` (~600 dòng): `ASTDecorrelator`, `AlphaMutationEngine` (`mutate`, `crossover`, `mutate_mcts`, `run_evolution`, subtree mutation).
   - `strategist.py` (~500 dòng): `AlphaStrategist` (`reflect_and_decide_strategy`, batch dispositions, momentum preservation guard).
   - `modeler.py` (~600 dòng): `AlphaModeler` (`refine_with_strategic_directive`, `_build_refinement_prompt`, `refine_candidate_with_llm`, AST repair).
2. **`alpha_agent.py` làm Facade Coordinator (<250 dòng):**
   - Khởi tạo `self.strategist`, `self.modeler`, `self.mutation_engine`.
   - Giữ nguyên toàn bộ public interface để zero regression cho mọi LangGraph node (`decision_nodes.py`, `expression_nodes.py`) và các test suites.

---

## 3. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. 100% unit tests (1,657 tests) và acceptance/integration tests đều PASS.
2. `uv run ruff check src tests main.py` $\rightarrow$ Clean.
3. `uv run python -m compileall -q src tests main.py` $\rightarrow$ Clean.
4. `alpha_agent.py` giảm kích thước từ 3,851 dòng xuống dưới 250 dòng.
