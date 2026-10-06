# Kế Hoạch Triển Khai: Thanh Lọc 100% Prompts Theo Chuẩn Pure Grammar (Zero Priming)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-02  
**Tác giả:** Lead Quantitative Validation Engineer & System Architect  
**Mục tiêu:** Xóa bỏ hoàn toàn tất cả các chuỗi ví dụ công thức mẫu (`rank(...)`, `multiply(...)`, `if_else(...)`), số ma thuật và mẫu hình gợi ý cố định trong tất cả các system/user prompts của hệ thống; chỉ cung cấp cú pháp ngữ pháp AST trừu tượng (FASTEXPR grammar) và danh mục chữ ký toán tử động từ `BrainCatalog`.  
**Nguồn tham chiếu:** ADR-158, ADR-159, `docs/dev_rules/LLM_PROMPT_RULES.md`, `CLAUDE.md`, Báo cáo kiểm toán Trace `b496d88a0b3a7ebf5f48382e9d54b806`.  
**Phạm vi tác động:** `src/brain_research/agents/alpha/modeler.py`, `src/brain_research/agents/alpha/strategist.py`, `src/brain_research/application/generation/generator.py`, `src/brain_research/application/generation/taxonomy.py`, `src/brain_research/application/context_compiler.py`, `src/brain_research/application/analysis.py`, `tests/unit/test_deep_ast_optimizer_and_prompt_hygiene.py`, `tests/unit/test_subuniverse_scaling_and_prompt_debiasing.py`.

---

## 1. Bối cảnh & Điểm Nghẽn Kỹ Thuật

Qua kiểm toán chi tiết Trace `b496d88a0b3a7ebf5f48382e9d54b806`, các prompt gửi tới LLM vẫn bị dính lỗi **Prompt Priming** (mớm bài):
1. `src/brain_research/agents/alpha/modeler.py`:
   - Dòng 67: `(e.g. multiply(0.7, ...), 0.3, 0.67)` và `(rank(A) + rank(B))`
   - Dòng 68: `(e.g. if_else(returns > 0, ...))` và `(such as ts_corr, signed_power, ts_rank, group_zscore)`
   - Dòng 74, 345: `(e.g. multiply(a, b), subtract(a, b), add(a, b), divide(a, b))`
   - Dòng 339: `(e.g. ts_decay_linear, ts_mean)` và `(e.g. group_zscore)`
   - Dòng 366: `(e.g. swap subtraction operands subtract(A, B) -> subtract(B, A))`
2. `src/brain_research/application/generation/generator.py`:
   - Dòng 216, 799: `(e.g. max(abs(denom), epsilon))`
3. `src/brain_research/application/generation/taxonomy.py`:
   - Dòng 387: Hardcode công thức hurdle sàn Brain `subuniverse_sharpe >= 0.75 * sqrt(subuniverse_size / alpha_universe_size) * alpha_sharpe`.
4. `src/brain_research/application/context_compiler.py` & `src/brain_research/application/analysis.py`:
   - Các chỉ thị khắc phục chứa `(e.g. using group_rank or group_zscore)`, `(e.g. swap subtraction operands...)`.

**Hậu quả:** Khi có ví dụ công thức cụ thể, LLM bị thiên kiến định hướng (inductive bias), sao chép thụ động lại các mẫu cấu trúc này thay vì suy luận ra mô hình toán học tối ưu nhất cho giả thuyết.

---

## 2. Giả định & Phụ thuộc (Assumptions & Dependencies)

- **Giả định:**
  - LLM (Gemini 3.8 Flash, Claude Sonnet 3.5, GPT-4o) hiểu đầy đủ ngữ pháp FASTEXPR trừu tượng dựa trên danh mục chữ ký toán tử (`BrainCatalog`) được truyền động trong prompt mà không cần ví dụ minh họa bằng chuỗi cụ thể.
  - Việc loại bỏ các ví dụ chuỗi công thức không làm suy giảm tỷ lệ biểu thức hợp lệ AST (AST validity rate) nhờ bộ tiền kiểm tra cú pháp AST (`ExpressionCompiler`, `ASTValidator`).
- **Phụ thuộc:**
  - Bộ từ điển `BrainCatalog` và các danh mục chữ ký toán tử đã được nạp chuẩn trong runtime.
  - Bộ kiểm duyệt tuân thủ prompt (`lint_prompt_compliance`) mở rộng để tự động phát hiện các chuỗi priming mới.

---

## 3. Phạm vi Công việc (Scope of Work)

1. **Chuẩn hóa `modeler.py`**:
   - Loại bỏ mọi biểu thức mẫu cụ thể.
   - Thay thế bằng hướng dẫn nguyên lý toán học trừu tượng: "Formulate continuous monotonic relationships using catalog operators; avoid piecewise step functions and floating-point arbitrary weights."
   - Thay thế các gợi ý toán tử bằng tham chiếu trực tiếp tới danh mục chữ ký toán tử được truyền vào prompt.
   - Chuẩn hóa hướng dẫn bảo vệ mẫu số thành nguyên lý trừu tượng không có ví dụ chuỗi.
2. **Chuẩn hóa `generator.py`**:
   - Thay thế hướng dẫn bảo vệ mẫu số `max(abs(denom), epsilon)` bằng nguyên lý trừu tượng: "Ensure scale denominators are bounded away from zero using dynamic scale metrics or valid non-zero lower bounds conforming to field dimension."
3. **Chuẩn hóa `taxonomy.py`**:
   - Loại bỏ công thức toán cụ thể về sub-universe hurdle.
   - Chuyển thành nguyên tắc định tính: "Ensure alpha signal variance does not concentrate solely on large-cap stocks so performance remains robust across liquid sub-universes. Avoid size-inverting transformations on market capitalization or total assets that disproportionately shift capital to illiquid micro-caps, and utilize group neutralization to ensure structural profitability transfers cleanly to liquid subsets."
4. **Chuẩn hóa các module phụ trợ (`context_compiler.py`, `analysis.py`, `strategist.py`)**:
   - Khử toàn bộ các chuỗi ví dụ công thức và danh sách toán tử mớm bài.
5. **Mở rộng `lint_prompt_compliance` và Viết Unit Tests bảo vệ không hồi quy (Anti-Regression)**:
   - Thêm các mẫu cấm vào `lint_prompt_compliance` (`e.g. multiply`, `e.g. if_else`, `subtract(A, B)`, `max(abs(denom), epsilon)`, `rank(A) + rank(B)`, `subuniverse_sharpe >=`).
   - Cập nhật test `test_abstract_math_primitives_contains_subuniverse_scaling` để xác nhận nguyên tắc định tính.
   - Viết test quét tự động toàn bộ prompt strings được sinh ra bởi `AlphaModeler` và `Generator`, assert không chứa bất kỳ chuỗi cấm nào.

---

## 4. Rủi ro & Biện pháp Giảm thiểu (Risks & Mitigations)

| Rủi ro | Mức độ | Biện pháp giảm thiểu |
|---|---|---|
| LLM sinh sai cú pháp chia an toàn nếu không có `max(abs(...))` cụ thể | Thấp | Cú pháp chia an toàn đã được kiểm tra và tự động chuẩn hóa bởi `ASTValidator` / `ExpressionCompiler` trước khi mô phỏng. |
| Test cũ kiểm tra chuỗi công thức sub-universe bị fail | Thấp | Cập nhật assertion trong test unit tương ứng sang nguyên tắc định tính. |
| LLM sinh biểu thức suy biến nếu thiếu ràng buộc | Thấp | Đã có nguyên lý toán học trừu tượng (Scale Invariance, Parsimonious Composition, Anti-Concentration) định hướng toàn diện. |

---

## 5. Điều kiện Dừng và Rollback (Stop & Rollback Conditions)

- **Điều kiện dừng:** Nếu sau khi thanh lọc prompt, tỷ lệ biên dịch AST hợp lệ trong test suite giảm dưới 95% hoặc xuất hiện lỗi cú pháp hồi quy.
- **Rollback:** Khôi phục các định nghĩa prompt về trạng thái commit trước đó thông qua Git `git checkout HEAD -- src/ tests/`.

---

## 6. Tiêu chí Nghiệm thu (Acceptance Criteria)

- [ ] Không còn bất kỳ chuỗi ví dụ công thức mẫu hay số ma thuật nào trong prompt.
- [ ] 100% prompt tuân thủ tiêu chuẩn tiếng Anh kỹ thuật thuần khiết (`LLM_PROMPT_RULES.md`).
- [ ] `lint_prompt_compliance` được cập nhật và kiểm duyệt toàn diện.
- [ ] 100% unit tests của hệ thống chạy đạt kết quả PASS (không có hồi quy).
