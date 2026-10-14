# Quyết định Kiến trúc 212: Thực Thi Chủ Quyền Công Thức Pure LLM Tuyệt Đối, Vòng Lặp Chẩn Đoán Reprompt & Cơ Chế Fail-Closed Toàn Diện (Pure LLM Sovereignty, Fail-Closed & Diagnostic Reprompt)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-13  
**Tác giả / Agent:** AI Agent  
**Mục tiêu:** Khắc phục toàn diện các vi phạm Pure LLM, chấm dứt việc dùng code Python rule-based tự ý sửa đổi cây AST của LLM, xóa bỏ các nhánh fallback cơ học vô lý khi LLM thất bại sau retry (thực thi Fail-Closed 100%), làm sạch sample alphas trong prompt, và tích hợp vòng lặp chẩn đoán toàn diện (`validate_and_diagnose`) vào Reprompt Loop để LLM tự sửa lỗi.  
**Nguồn tham chiếu:**
- `docs/plans/2026-10-13-pure-llm-fail-closed-and-pipeline-remediation.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CODEBASE_DESIGN_RULES.md`
- `docs/decisions/161-decommission-mechanical-optimizer-to-pure-llm-refinement.md`
- `docs/decisions/176-restore-pure-llm-formula-sovereignty-and-debias-generation-prompt.md`
**Phạm vi tác động:**
- `src/brain_research/domain/ast/stabilizers.py`
- `src/brain_research/llm_contracts/generation/task.py`
- `src/brain_research/llm_contracts/generation/prompts.py`
- `src/brain_research/llm_contracts/refinement/prompts.py`
- `src/brain_research/application/generation/generator.py`
- `src/brain_research/agents/alpha/modeler.py`
- `src/brain_research/application/optimizer.py`
- `src/brain_research/graph/nodes/expression_nodes.py`
- `tests/unit/test_pure_llm_sovereignty_and_fail_closed_adr212.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua rà soát toàn diện hệ thống tạo Alpha, 4 nhóm bất cập lớn được phát hiện:
1. **Can thiệp Rule-Based AST Mutation:** Các module `AlphaModeler`, `RefinementService`, `AlphaOptimizerEngine` tự động gọi chuỗi hàm Python (`auto_flatten_nested_group_ranks`, `auto_align_heterogeneous_quantiles`, `auto_patch_safe_denominators`, `ensure_anti_concentration_bounds`, `auto_prune_ast_depth`) để sửa đè biểu thức do LLM sinh ra, vi phạm ADR-161 và ADR-176.
2. **Fallback Vô Lý Khi LLM Failed:** Khi biểu thức của LLM bị loại ở cổng kiểm tra, `generator.py` tự động kích hoạt `fallback_selection_seed` gọi `_catalog_fallback_expressions` để chế công thức mẫu; `expression_nodes.py` cho phép `FieldIntentMapper` (regex cũ) ghi đè kết quả `DataCartographyContract` hợp lệ thành `UNSUPPORTED`.
3. **Điểm Gãy Reprompt & System Prompt:** `generator.py` truyền `system_prompt=None` vào `AlphaGenerationInput` làm mất toàn bộ ngữ cảnh toán học; `execute_with_reprompt` chỉ kiểm tra cú pháp cơ bản mà không kiểm tra mẫu số trần (`unconstrained_divide`), phạm vi trường dữ liệu hay độ sâu group rank, khiến LLM không được báo lỗi để tự sửa và bị chặn tại `browser_simulate`.
4. **Mớm Công Thức Mẫu Trong Prompt:** `generation/prompts.py` và `refinement/prompts.py` chứa các công thức mẫu (`252`, `divide(actual_eps - consensus, close)`, `add(rank_A, rank_B)`, `ts_decay_linear(15 to 22)`) vi phạm `LLM_PROMPT_RULES.md`.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **`ExpressionStabilizer.validate_and_diagnose` (Pure Diagnostic Validator):**
   - Bổ sung phương thức kiểm định tĩnh toàn diện không sửa đổi biểu thức (`was_modified=False`), kiểm tra cú pháp, phạm vi trường cho phép, mẫu số an toàn, độ sâu group nesting $\le 2$, và độ sâu AST $\le 8$.
   - Trả về danh sách lỗi chẩn đoán cụ thể (`diagnostics`) để bơm trực tiếp vào vòng lặp `execute_with_reprompt` cho LLM tự sửa công thức.
2. **Chấm Dứt 100% Rule-Based AST Mutation Trong Luồng LLM:**
   - Gỡ bỏ hoàn toàn các lệnh tự động sửa AST trong `RefinementService`, `AlphaModeler`, và `AlphaOptimizerEngine`.
3. **Thực Thi Fail-Closed & Chủ Quyền Cartography:**
   - Không tự động sinh `fallback_selection_seed` trong `AlphaGenerator.generate()` để chấm dứt việc gọi `_catalog_fallback_expressions` khi LLM trả về rỗng.
   - Bảo vệ trạng thái `IntentMapStatus.SUPPORTED` trong `expression_nodes.py` khi `DataCartographerAgent` đã cung cấp `selected_prompt_fields`.
4. **Khôi Phục System Prompt & Khử Thiên Kiến Prompt:**
   - Truyền đầy đủ `system_prompt` từ `AlphaGenerator` vào `AlphaGenerationInput`.
   - Làm sạch toàn bộ công thức mẫu và magic numbers trong `generation/prompts.py`, `refinement/prompts.py`, và `generator.py`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tích cực:** Đảm bảo 100% biểu thức đưa vào mô phỏng là sản phẩm trí tuệ thuần túy của LLM đã vượt qua kiểm định an toàn toán học; chấm dứt hiện tượng bị chặn oan `UNCONSTRAINED_DIVIDE` tại `browser_simulate`; loại bỏ hoàn toàn các biểu thức rác từ rule-based fallback.
- **Rủi ro & Kiểm soát:** Giữ nguyên hàm `ExpressionStabilizer.stabilize()` cho các unit test di sản kiểm thử riêng lẻ, trong khi toàn bộ luồng production sử dụng `validate_and_diagnose()` kết hợp reprompt.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. `ExpressionStabilizer.validate_and_diagnose` giữ nguyên 100% biểu thức gốc và trả về chẩn đoán chính xác.
2. `AlphaGenerationTask.execute_with_reprompt` tự động reprompt khi phát hiện `unconstrained_divide` hoặc `group_rank` lồng sâu $> 2$.
3. `AlphaGenerator` truyền đầy đủ `system_prompt` tới `AlphaGenerationInput`.
4. `RefinementService` và `AlphaModeler` không tự ý mutate biểu thức của LLM.
5. Toàn bộ test suite mới (`tests/unit/test_pure_llm_sovereignty_and_fail_closed_adr212.py`) và regression tests đạt 100% PASS.
