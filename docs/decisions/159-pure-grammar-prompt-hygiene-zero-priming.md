# Quyết định Kiến trúc 159: Thanh Lọc 100% Prompts Theo Chuẩn Pure Grammar (Zero Priming)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-02  
**Tác giả / Agent:** Lead Quantitative Validation Engineer & System Architect  
**Mục tiêu:** Xóa bỏ triệt để tất cả các chuỗi ví dụ công thức mẫu (`rank(...)`, `multiply(...)`, `if_else(...)`), số ma thuật và mẫu hình gợi ý cố định trong tất cả các system/user prompts của hệ thống; chuyển đổi hoàn toàn sang cú pháp ngữ pháp AST trừu tượng (FASTEXPR grammar) và danh mục chữ ký toán tử động từ `BrainCatalog`.  
**Nguồn tham chiếu:** ADR-158, `docs/plans/2026-10-02-pure-grammar-prompt-hygiene-zero-priming.md`, `docs/dev_rules/LLM_PROMPT_RULES.md`, `CLAUDE.md`, Audit Trace `b496d88a0b3a7ebf5f48382e9d54b806`.  
**Phạm vi tác động:** `src/brain_research/agents/alpha/modeler.py`, `src/brain_research/agents/alpha/strategist.py`, `src/brain_research/application/generation/generator.py`, `src/brain_research/application/generation/taxonomy.py`, `src/brain_research/application/context_compiler.py`, `src/brain_research/application/analysis.py`, `src/brain_research/application/generation/feedback.py`, `tests/unit/test_deep_ast_optimizer_and_prompt_hygiene.py`, `tests/unit/test_subuniverse_scaling_and_prompt_debiasing.py`.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua quá trình kiểm toán chi tiết Trace `b496d88a0b3a7ebf5f48382e9d54b806`, các prompt gửi tới LLM vẫn bị dính lỗi **Prompt Priming** (mớm bài):
1. **`src/brain_research/agents/alpha/modeler.py`**:
   - Dòng 67: Chứa ví dụ công thức mẫu cụ thể `(e.g. multiply(0.7, ...), 0.3, 0.67)` và `(rank(A) + rank(B))`.
   - Dòng 68: Chứa ví dụ mẫu `(e.g. if_else(returns > 0, ...))` và danh sách toán tử gợi ý `(such as ts_corr, signed_power, ts_rank, group_zscore)`.
   - Dòng 74, 345: Chứa ví dụ tiền tố `(e.g. multiply(a, b), subtract(a, b), add(a, b), divide(a, b))`.
   - Dòng 339: Chứa gợi ý toán tử `(e.g. ts_decay_linear, ts_mean)` và `(e.g. group_zscore)`.
   - Dòng 366: Chứa chỉ dẫn mớm đổi chỗ toán hạng `(e.g. swap subtraction operands subtract(A, B) -> subtract(B, A))`.
2. **`src/brain_research/application/generation/generator.py`**:
   - Dòng 216, 799: Chứa ví dụ chuỗi mẫu số an toàn `(e.g. max(abs(denom), epsilon))`.
3. **`src/brain_research/application/generation/taxonomy.py`**:
   - Dòng 387: Hardcode công thức hurdle sàn Brain `subuniverse_sharpe >= 0.75 * sqrt(subuniverse_size / alpha_universe_size) * alpha_sharpe`.
4. **Các module phụ trợ (`context_compiler.py`, `analysis.py`, `strategist.py`)**:
   - Xuất hiện rải rác các chuỗi `(e.g. using group_rank or group_zscore)`, `(e.g. swap subtraction operands...)`.

**Hậu quả:** Khi có ví dụ công thức cụ thể, LLM bị thiên kiến định hướng (inductive bias), sao chép thụ động lại các mẫu cấu trúc này thay vì suy luận ra mô hình toán học tối ưu nhất cho giả thuyết.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Chuẩn hóa `AlphaModeler` sang Pure Abstract Grammar**:
   - Xóa bỏ mọi biểu thức ví dụ chuỗi (`multiply(0.7, ...)`, `rank(A) + rank(B)`, `if_else(returns > 0, ...)`, `multiply(a, b)`, `subtract(A, B) -> subtract(B, A)`).
   - Thay thế bằng nguyên lý toán học trừu tượng: *"Formulate continuous monotonic relationships using catalog operators; avoid piecewise step functions and floating-point arbitrary weights."*
   - Chuyển hướng dẫn đổi chiều phân cực thành: *"Apply mathematical polarity inversion by inverting operand order, sign, or ranking direction to capture positive alpha."*
   - Chuyển hướng dẫn an toàn mẫu số thành: *"Ensure scale denominators are bounded away from zero using dynamic scale metrics or valid non-zero lower bounds conforming to field dimension."*
2. **Chuẩn hóa `AlphaGenerator`**:
   - Thay thế chuỗi `(e.g. max(abs(denom), epsilon))` bằng nguyên lý trừu tượng không có ví dụ chuỗi.
3. **Chuẩn hóa `Taxonomy`**:
   - Loại bỏ công thức toán `0.75 * sqrt(...)` trong `ABSTRACT_MATH_PRIMITIVES`.
   - Chuyển thành nguyên tắc định tính: *"Ensure alpha signal variance does not concentrate solely on large-cap stocks so performance remains robust across liquid sub-universes. Avoid size-inverting transformations on market capitalization or total assets that disproportionately shift capital to illiquid micro-caps, and utilize group neutralization to ensure structural profitability transfers cleanly to liquid subsets."*
4. **Mở rộng `lint_prompt_compliance`**:
   - Cập nhật thêm các regex pattern kiểm duyệt các chuỗi priming mới để bảo vệ không hồi quy.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - LLM không còn bị thiên kiến hay sao chép rập khuôn các công thức mẫu.
  - Tuân thủ 100% nguyên tắc `LLM_PROMPT_RULES.md` (Zero Sample Alpha, Pure Standard English, Zero Priming).
- **Rủi ro:**
  - Nguy cơ LLM sinh sai cú pháp chia nếu không hiểu quy tắc: Đã được bảo vệ 2 lớp bởi `ASTValidator` và `ExpressionCompiler`.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

- **Tiêu chí nghiệm thu:**
  - 100% prompt không chứa chuỗi ví dụ công thức mẫu hay số ma thuật.
  - Bộ unit test prompt hygiene quét tự động đạt 100% PASS.
  - Không có bất kỳ hồi quy chức năng nào trên toàn bộ test suite.
