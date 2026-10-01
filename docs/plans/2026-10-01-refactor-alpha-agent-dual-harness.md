# Kế hoạch Refactor `src/brain_research/agents/alpha_agent.py` (3,851 dòng) theo Chuẩn Kiến trúc ECC

- **Trạng thái:** APPROVED
- **Ngày cập nhật:** 2026-10-01
- **Tác giả / Agent:** Principal Quantitative Architect & Refactoring Engineer
- **Mục tiêu:**
  1. Phân rã "God Agent" `src/brain_research/agents/alpha_agent.py` (3,851 dòng) thành package `src/brain_research/agents/alpha/` với các submodule chuyên biệt (<600 dòng), tuân thủ nguyên tắc Single Responsibility Principle (SRP) và ngưỡng chuẩn ECC.
  2. Tách bạch hoàn toàn hai vai trò cốt lõi trong Dual Agent Harness:
     - **The Strategist** (`alpha/strategist.py`): Chuyên trách phản xạ kinh tế vĩ mô, chẩn đoán thất bại, phân loại batch dispositions và lựa chọn hướng đi chiến lược (`PROMOTE`, `DEEP_REFINE`, `PIVOT`).
     - **The Modeler** (`alpha/modeler.py`): Chuyên trách hiện thực hóa chỉ đạo chiến lược thành biểu thức toán học, xây dựng prompt tinh chỉnh và vòng lặp tự sửa lỗi AST (`StrictAstPreflightValidator`).
  3. Đóng gói logic đột biến cấu trúc, lai ghép và giải tương quan thành `alpha/mutation.py` (`ASTDecorrelator`, genetic crossover, MCTS mutation).
  4. Thu gọn `src/brain_research/agents/alpha_agent.py` thành một Facade mỏng (<250 dòng) điều phối 3 components trên, đảm bảo 100% tương thích ngược (Zero Regression).
- **Phạm vi tác động:**
  - `src/brain_research/agents/alpha/` (package mới gồm 4 submodules)
  - `src/brain_research/agents/alpha_agent.py` (tinh giản thành Facade)
- **Nguồn tham chiếu:**
  - `docs/decisions/147-refactor-generation-god-module-into-cohesive-package.md`
  - `CLAUDE.md` (ECC guidelines & Clean Architecture)

---

## Kiến trúc Phân rã (Decomposition Architecture)

```text
src/brain_research/agents/
├── alpha/
│   ├── __init__.py           # Re-exports các component con
│   ├── fields.py             # Lọc nhóm phân loại GICS & tuyển chọn trường ngữ nghĩa (~300 dòng)
│   ├── strategist.py         # The Strategist: Synthesis Reflection & Strategic Decisions (~500 dòng)
│   ├── modeler.py            # The Modeler: Prompt building, mathematical refinement & AST repair (~600 dòng)
│   └── mutation.py           # AST Decorrelator, genetic crossover, MCTS & subtree mutation (~600 dòng)
└── alpha_agent.py            # Facade chính (<250 dòng) điều phối Strategist, Modeler & Mutation
```

---

## Kế hoạch Triển khai Từng bước

### Bước 1: Tạo Package `src/brain_research/agents/alpha/` và các Submodules
1. `alpha/fields.py`: Chuyển `_curate_grouping_fields`, `_resolve_thematic_fields` và các helper lọc trường.
2. `alpha/mutation.py`: Chuyển `ASTDecorrelator`, `_replace_expression_fields`, `_generate_inner_subtree_and_window_mutations`, `assess_expression_diversity`, `check_extended_field_coverage`, `AlphaMutationEngine` (chứa `mutate_expression`, `mutate`, `crossover`, `mutate_mcts`, `run_evolution`).
3. `alpha/strategist.py`: Chuyển `reflect_and_decide_strategy`, phân loại `batch_dispositions`, momentum preservation guard và logic fallback tất định.
4. `alpha/modeler.py`: Chuyển `_build_refinement_prompt`, `refine_candidate_with_llm`, `refine_with_strategic_directive` và vòng lặp tự sửa lỗi cú pháp AST.
5. `alpha/__init__.py`: Re-export các lớp và hàm con.

### Bước 2: Tái cấu trúc `alpha_agent.py` thành Thin Facade
- Lớp `AlphaAgent` giữ nguyên signature và toàn bộ method công khai (`reflect_and_decide_strategy`, `refine_with_strategic_directive`, `refine_candidate_with_llm`, `mutate`, `crossover`, `compile_plan`, v.v.).
- Bên trong, `AlphaAgent` ủy quyền (delegate) trực tiếp cho `self.strategist`, `self.modeler`, `self.mutation_engine`.
- File giảm từ **3,851 dòng xuống dưới 250 dòng**.

### Bước 3: Nghiệm thu Toàn diện (Verification Gate)
1. `uv run ruff check src tests main.py` $\rightarrow$ Clean.
2. `uv run python -m compileall -q src tests main.py` $\rightarrow$ Clean.
3. Chạy test bộ unit test cốt lõi liên quan tới `alpha_agent`:
   ```bash
   uv run pytest tests/unit/test_alpha_agent.py tests/unit/test_alpha_refiner_llm.py tests/unit/test_anti_concentration_adr145.py -q
   ```
4. Chạy toàn bộ 1,657 unit tests (`uv run pytest tests/unit -m "not slow" -q`) $\rightarrow$ 100% PASS.

### Bước 4: Ban hành ADR-148 & Commit Đóng gói
1. Tạo `docs/decisions/148-refactor-alpha-agent-dual-harness-into-cohesive-package.md`.
2. Đăng ký vào bảng `docs/decisions/README.md`.
3. Commit theo chuẩn Conventional Commits.
