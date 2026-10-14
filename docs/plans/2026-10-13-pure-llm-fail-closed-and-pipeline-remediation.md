# Kế Hoạch Khắc Phục Toàn Diện: Thực Thi 100% Pure LLM Sovereignty, Diagnostic Reprompt & Fail-Closed Pipeline (ADR-212)

**Ngày lập:** 2026-10-13  
**Trạng thái:** APPROVED  
**Tác giả:** AI Agent  
**Tham chiếu:** `docs/decisions/212-pure-llm-sovereignty-fail-closed-and-diagnostic-reprompt.md`, `docs/dev_rules/LLM_PROMPT_RULES.md`, `docs/dev_rules/CODEBASE_DESIGN_RULES.md`, `docs/dev_rules/CODE_COMMENT_AND_GRAPH_RULES.md`.

---

## 1. Bối Cảnh & Mục Tiêu (Context & Objectives)

Qua kiểm toán toàn diện luồng tạo Alpha (End-to-End Alpha Generation Pipeline), hệ thống phát hiện 4 nhóm vi phạm kiến trúc và điểm gãy logic làm suy giảm chất lượng biểu thức hoặc gây thất bại LLM:

1. **Vi phạm Pure LLM Formula Sovereignty (Tự ý dùng Rule-Based sửa đổi AST của LLM):**
   - `AlphaModeler`, `RefinementService`, `AlphaOptimizerEngine`, và `AlphaAgent` tự động gọi các hàm Python (`auto_flatten_nested_group_ranks`, `auto_align_heterogeneous_quantiles`, `auto_patch_safe_denominators`, `ensure_anti_concentration_bounds`, `auto_prune_ast_depth`, `sanitize_ast_root_wrappers`) để sửa đè biểu thức do LLM sinh ra.
2. **Vi phạm Nguyên tắc Fail-Closed (Fallback vô lý sang Rule-Based khi LLM Failed sau Retry):**
   - Khi LLM thất bại sau retry hoặc trả về biểu thức không đạt cổng kiểm tra, các bước trong pipeline lại tự động gọi fallback cơ học: `_catalog_fallback_expressions` (ghép công thức mẫu), `ASTGeneticEngine.crossover`, `AlphaMutationEngine` (ghép f-string mẫu), gán cứng mảng trường `["volume", "adv20", ...]` tại Cartographer, hoặc nối chuỗi giả thuyết `"(Orthogonal variant N...)"`.
3. **Vi phạm `LLM_PROMPT_RULES.md` (Mớm công thức mẫu & Hằng số cứng trong Prompt):**
   - `llm_contracts/generation/prompts.py`, `llm_contracts/refinement/prompts.py`, và `generator.py` chứa các công thức mẫu (`ts_delay(field, 252)`, `divide(actual_eps - consensus, close)`, `add(rank_A, rank_B)`, `ts_decay_linear(15 to 22)`, `max(abs(denom), positive_constant)`) và ép buộc cấu trúc (`ALWAYS wrap with group_neutralize`).
4. **Điểm gãy luồng & Bất đồng bộ kỹ thuật:**
   - `generator.py` truyền `system_prompt=None` vào `AlphaGenerationInput`, làm mất toàn bộ ngữ cảnh toán học trong `_build_system_prompt`.
   - `AlphaGenerationTask.execute_with_reprompt` chỉ kiểm tra cú pháp cơ bản (`compiler.validate`), bị "mù" trước các lỗi `unconstrained_divide`, `out_of_context`, `rank_topology`, dẫn tới việc biểu thức không được reprompt để LLM tự sửa mà bị chặn đứng tại `browser_simulate`.
   - `expression_nodes.py` chạy `FieldIntentMapper` (regex cũ) đè lên kết quả `DataCartographyContract` hợp lệ.

---

## 2. Kiến Trúc Mục Tiêu (Target Flow-First Architecture)

```
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│                LUỒNG TẠO ALPHA CHUẨN HOÁ (100% PURE LLM & FAIL-CLOSED)                   │
└────────────────────────────────────────────┬─────────────────────────────────────────────┘
                                             │
                                             ▼
                    [1. Research Agent (Pure LLM Synthesis, Retry 3x)]
                                             │
                             ┌───────────────┴───────────────┐
                          SUCCESS                        FAIL ALL
                             │                               │
                             ▼                               ▼
             [2. Hypothesis Agent (Pure LLM)]      [FAIL-CLOSED: RESEARCH_BLOCKED]
                             │
              ┌──────────────┴──────────────┐
           SUCCESS                      FAIL ALL (Queue Empty)
              │                             │
              ▼                             ▼
  [3. Data Cartographer (ReAct)]  [FAIL-CLOSED: HYPOTHESIS_BLOCKED]
              │
       ┌──────┴──────┐
    SUCCESS      FAIL ALL
       │             │
       ▼             ▼
  [Authoritative]  [FAIL-CLOSED: CARTOGRAPHY_FAILED]
  [Field Contract] (Pop next hypothesis or stop)
       │
       ▼
  [4. AlphaGenerator & AlphaGenerationTask (Pure LLM)]
       │  • Inject full dynamic System Prompt + User Prompt (Zero Sample Alphas)
       │  • Smart Diagnostic Reprompt Loop (Max 3 attempts):
       │    ┌────────────────────────────────────────────────────────────┐
       │    │ LLM Generates Batch                                        │
       │    │      ▼                                                     │
       │    │ ExpressionStabilizer.validate_and_diagnose (NO Mutation!): │
       │    │  1. FASTEXPR Syntax & Arity valid?                         │
       │    │  2. Referenced fields in Allowed Cartography Scope?        │
       │    │  3. Division denominators mathematically bounded?          │
       │    │  4. Group nesting <= 2 & AST depth <= 8?                   │
       │    │      │                                                     │
       │    │   [IF ANY FAIL] ──► Return exact diagnostic errors to LLM  │
       │    │                     for self-correction in next attempt!   │
       │    └────────────────────────────────────────────────────────────┘
       │
       ├─────────────────────────────┬─────────────────────────────┐
       ▼ (Valid Expressions >= 1)    ▼ (0 Valid after Retries)     ▼ (Infra/LLM Error)
  [5. Browser Simulate]        [Pop Next Hypothesis]         [FAIL-CLOSED: GENERATION_FAILED]
       │                       (If queue empty -> BLOCKED)   (No rule-based fallback!)
       ▼
  [6. Evaluate & StrategicDecisionService (Pure LLM)]
       ├──► Passed All Checks ──────► [PROMOTE -> Submit]
       ├──► Strategist LLM (Retry) ─► [FAIL ALL -> FAIL-CLOSED: DECISION_FAILED]
       └──► Deep Refine / Optimize ─► [RefinementService (Pure LLM + Diagnostic Reprompt)]
                                         • NO mechanical AST mutation!
                                         • NO genetic crossover / string-wrapping fallback!
```

---

## 3. Các Giai Đoạn Triển Khai (Implementation Phases)

### Phase 1: Nâng cấp `ExpressionStabilizer` thành Pure Diagnostic Validator & Smart Reprompt Loop
1. Bổ sung phương thức `ExpressionStabilizer.validate_and_diagnose(expression, *, allowed_fields=None, max_depth=8) -> StabilizationResult`:
   - Giữ nguyên 100% chuỗi `expression` của LLM (`was_modified=False`).
   - Kiểm tra toàn diện: cú pháp `ExpressionCompiler.validate`, phạm vi trường `allowed_fields`, mẫu số an toàn `find_unconstrained_denominators`, độ sâu group operator `compute_rank_topology` ($\le 2$), và độ sâu AST `compute_ast_depth` ($\le 8$).
   - Trả về `is_valid: bool` và danh sách chẩn đoán chi tiết `diagnostics: tuple[str, ...]`.
2. Nâng cấp `AlphaGenerationTask.execute_with_reprompt` và `AlphaRefinementTask.execute_with_reprompt`:
   - Sử dụng `ExpressionStabilizer.validate_and_diagnose` trong vòng lặp reprompt.
   - Khi biểu thức vi phạm bất kỳ quy tắc nào, truyền chính xác lỗi chẩn đoán cụ thể cho LLM để LLM tự sửa trong lượt kế tiếp.

### Phase 2: Loại bỏ Can thiệp Rule-Based AST Mutation & Khôi phục System Prompt
1. Tại `src/brain_research/agents/alpha/modeler.py`:
   - Trong `RefinementService.refine()` và `AlphaModeler.refine_candidate_with_llm()`: Xoá bỏ các lệnh gọi `auto_flatten_nested_group_ranks`, `auto_align_heterogeneous_quantiles`, `auto_patch_safe_denominators`, `ensure_anti_concentration_bounds`. Thay bằng kiểm định tĩnh và reprompt.
2. Tại `src/brain_research/application/optimizer.py`:
   - Xoá bỏ `auto_prune_ast_depth` trong `generate_optimization_variants`.
3. Tại `src/brain_research/application/generation/generator.py`:
   - Truyền `system_prompt=system_prompt` vào `AlphaGenerationInput` (khắc phục lỗi truyền `None`).
   - Xoá hàm dead code `_expression_priority` chứa lỗi `NameError: norm_expr`.

### Phase 3: Thực thi Cơ chế Fail-Closed & Bảo vệ Quyền Tối Thượng của Cartography
1. Tại `src/brain_research/application/generation/generator.py`:
   - Vô hiệu hoá việc tự động gán `fallback_selection_seed` trong luồng chạy chuẩn để không bao giờ gọi `_catalog_fallback_expressions` khi LLM trả về rỗng.
2. Tại `src/brain_research/graph/nodes/expression_nodes.py`:
   - Khi `current.selected_prompt_fields` đã được xác lập bởi `DataCartographerAgent`, giữ nguyên trạng thái `IntentMapStatus.SUPPORTED`, không để `FieldIntentMapper` ghi đè thành `UNSUPPORTED`.
   - Loại bỏ 4 tầng `try...except TypeError` dư thừa.
3. Làm sạch toàn bộ công thức mẫu và magic numbers trong `llm_contracts/generation/prompts.py`, `llm_contracts/refinement/prompts.py`, và `generator.py`.

---

## 4. Kế Hoạch Kiểm Chứng (Verification & Acceptance Criteria)

1. **TDD Test Suite Mới (`tests/unit/test_pure_llm_sovereignty_and_fail_closed_adr212.py`):**
   - Kiểm chứng `ExpressionStabilizer.validate_and_diagnose` phát hiện chính xác mẫu số trần, lồng group rank > 2, trường ngoài phạm vi mà **không sửa đổi biểu thức gốc**.
   - Kiểm chứng `AlphaGenerationTask.execute_with_reprompt` gửi đúng thông điệp chẩn đoán cho LLM khi biểu thức có `unconstrained_divide` hoặc `group_rank` lồng sâu, giúp LLM tự sửa ở lượt 2.
   - Kiểm chứng `AlphaGenerator` truyền đầy đủ `system_prompt` tới `AlphaGenerationInput`.
   - Kiểm chứng `RefinementService` giữ nguyên 100% công thức hợp lệ của LLM mà không tự ý chèn `add(abs(...), 0.001)`.
   - Kiểm chứng Prompts trong `generation/prompts.py` và `refinement/prompts.py` hoàn toàn sạch bóng công thức mẫu (`252`, `add(rank_A, rank_B)`, `divide(actual_eps`).
2. **Regression Suite, Ruff & Compile Check:**
   - Chạy toàn bộ unit tests liên quan, đảm bảo 0 lỗi.
   - `uv run ruff check src tests main.py` -> All checks passed!
   - `uv run python -m compileall -q src tests main.py` -> Exit code 0.
