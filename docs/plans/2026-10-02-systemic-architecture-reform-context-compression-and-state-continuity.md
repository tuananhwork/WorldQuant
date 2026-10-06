# Kế hoạch Triển khai: Cải Tổ Cơ Chế Tổng Thể: Tinh Gọn Ngữ Cảnh LLM, Khắc Phục Đứt Gãy Vòng Đời State Và Chuẩn Hóa Cổng Tối Ưu Hóa (ADR-156)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-02  
**Tác giả / Agent:** Lead Quantitative Systems Architect & Research Director  
**Mục tiêu:** Thực thi các quyết định kiến trúc tại ADR-156 nhằm giải quyết dứt điểm 4 điểm nghẽn nghiêm trọng phát hiện qua kiểm toán Trace `1ea4308ee5dea16bd524b27414b9eb2e`:
1. Sửa lỗi đứt gãy state khi đổi hypothesis: Ngăn chặn `CatalogContextUnsupportedError` làm `BLOCKED` cả iteration.
2. Tinh gọn context LLM: Giảm system prompt từ 11.103 ký tự xuống < 3.500 ký tự và xóa bỏ chỉ thị ép đột biến phức tạp.
3. Nâng ngưỡng kích hoạt Refine lên Sharpe $\ge 0.70$, ngăn chặn việc ép hàm phi tuyến trên các alpha yếu dẫn đến Sharpe âm sâu.
4. Tiền xử lý cú pháp AST tự động chuẩn hóa toán tử so sánh `>` thành `greater()`, chấm dứt vòng lặp gọi SyntaxRepair 13 lần.

**Nguồn tham chiếu:**
- `docs/decisions/156-systemic-architecture-reform-context-compression-and-state-continuity.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

**Phạm vi tác động:**
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/graph/nodes/expression_nodes.py`
- `src/brain_research/application/generation/generator.py`
- `src/brain_research/application/ast_validator.py`
- `tests/unit/test_systemic_architecture_reform_adr156.py`

---

## 1. Chi Tiết Các Pha Triển Khai (Execution Phases)

### Pha 1: Làm Sạch State Lifecycle Khi Chuyển Sang `NEW_HYPOTHESIS`
- **Tập tin:** `src/brain_research/graph/nodes/decision_nodes.py` và `src/brain_research/application/generation/generator.py`
- **Vấn đề cần giải quyết:** Khi `research_decision` chuyển sang `NEW_HYPOTHESIS`, state cũ vẫn giữ nguyên `allocation_contract` và intent map của hypothesis trước. Khi gọi `generator.generate()`, contract cũ không tương thích với danh mục trường mới dẫn đến exception `CatalogContextUnsupportedError`, làm node `expression_agent` bị `BLOCKED` và mất trắng hypothesis mới.
- **Hành động kỹ thuật:**
  1. Trong `_research_decision_impl`: Khi `chosen_decision == ExperimentDecision.NEW_HYPOTHESIS.value`, gán reset sạch sẽ:
     ```python
     output["allocation_contract"] = None
     output["field_intent_map"] = None
     output["selected_prompt_fields"] = None
     output["hypothesis_card"] = None
     output["candidate_queue"] = []
     output["candidate"] = None
     ```
  2. Trong `generator.py` (dòng 937-945): Bổ sung kiểm tra tính hợp lệ của `allocation_contract_data`. Nếu contract không thuộc về `hypothesis_id` đang sinh, bỏ qua kiểm tra `not compat_dict.get("catalog_supported", False)` để không chặn đứng việc sinh biểu thức của hypothesis mới.

### Pha 2: Tinh Gọn Ngữ Cảnh & Xóa Bỏ Chỉ Thị Mâu Thuẫn
- **Tập tin:** `src/brain_research/graph/nodes/expression_nodes.py` và `src/brain_research/application/generation/generator.py`
- **Vấn đề cần giải quyết:** Context phình to gần 7.000 tokens input cho mỗi lần gọi LLM. Chỉ thị `"TRIVIAL PARAMETER MUTATION FORBIDDEN: You MUST perform structural mutation by altering core operators... or combining independent new signal factors"` ép Modeler phải kết hợp các toán tử phi tuyến và z-score giá vào một công thức 5 tầng lồng nhau khiến Sharpe sụp đổ thành -0.73.
- **Hành động kỹ thuật:**
  1. Trong `expression_nodes.py:630`: Xóa bỏ hoàn toàn chuỗi `forbid_triv_msg`.
  2. Trong `generator.py`: Tái cấu trúc `system_prompt` theo hướng tối giản:
     - Giảm độ dài từ 11.103 ký tự xuống < 3.500 ký tự.
     - Giữ lại các nguyên tắc toán học cốt lõi (Chuẩn hóa tỷ số không thứ nguyên, Đối xứng hướng kinh tế).
     - Bổ sung ràng buộc cú pháp: Biểu thức phải có độ sâu AST $\le 5$ (Parsimonious AST), cấm lồng quá 2 tầng toán tử nhân chia liên tiếp.

### Pha 3: Chuẩn Hóa Cổng Kích Hoạt Refine (Anti-Premature Refinement)
- **Tập tin:** `src/brain_research/graph/nodes/decision_nodes.py`
- **Vấn đề cần giải quyết:** Alpha chỉ có Sharpe 0.29 nhưng đã kích hoạt toàn bộ chu trình Refinement phức tạp (Strategist + Modeler), dẫn tới overfitting và biến thành Sharpe âm sâu.
- **Hành động kỹ thuật:**
  1. Trong hàm ra quyết định của `decision_nodes.py`:
     - Chỉ cho phép chuyển sang `CONTINUE_HYPOTHESIS` (Refinement) nếu:
       $$\text{Sharpe} \ge 0.70$$
     - Nếu $\text{Sharpe} < 0.70$:
       - Nếu `candidate_queue` còn ứng viên: Ưu tiên tiêu thụ ứng viên tiếp theo trong queue (`QUEUE_CONSUMPTION`).
       - Nếu `candidate_queue` rỗng: Chuyển sang `NEW_HYPOTHESIS` để khai phá đề tài mới thay vì cố ép sửa một tín hiệu yếu.

### Pha 4: Tiền Xử Lý Cú Pháp AST & Chấm Dứt Vòng Lặp Syntax Repair
- **Tập tin:** `src/brain_research/application/ast_validator.py` và `src/brain_research/agents/alpha/modeler.py`
- **Vấn đề cần giải quyết:** LLM gọi `SyntaxRepairResponse` tới 13 lần vì modeler sinh toán tử infix `>` trong `if_else`.
- **Hành động kỹ thuật:**
  1. Viết hàm tiền xử lý `sanitize_fastexpr_syntax(expression: str) -> str`:
     - Tự động thay thế `if_else(A > B, ...)` thành `if_else(greater(A, B), ...)`
     - Tự động thay thế `A < B` thành `less(A, B)`
     - Tự động thay thế `A >= B` thành `greater_equal(A, B)`
     - Tự động thay thế `A <= B` thành `less_equal(A, B)`
  2. Bổ sung `sanitize_fastexpr_syntax` vào đầu chu trình parse AST của `ExpressionCompiler` hoặc trước khi gọi compiler.
  3. Giới hạn số lần retry sửa cú pháp xuống tối đa 1 lần (nếu không hợp lệ sau 1 lần sửa thì loại bỏ ngay).

---

## 2. Kế Hoạch Kiểm Chứng & Tiêu Chí Nghiệm Thu (Verification Plan)

### A. Bộ Kiểm Thử Mới (`tests/unit/test_systemic_architecture_reform_adr156.py`)
1. `test_new_hypothesis_resets_stale_contracts`: Xác nhận khi chuyển sang `NEW_HYPOTHESIS`, state cũ được làm sạch hoàn toàn và `CatalogContextUnsupportedError` không bị ném ra.
2. `test_system_prompt_compression_and_no_mutation_coercion`: Xác nhận System Prompt trong `generator.py` có độ dài $< 4.000$ ký tự và không chứa chỉ thị cưỡng bức đột biến.
3. `test_refinement_gating_threshold`: Xác nhận candidate có Sharpe = 0.29 không được phép kích hoạt `CONTINUE_HYPOTHESIS` mà phải tiêu thụ queue hoặc chuyển sang hypothesis mới.
4. `test_fastexpr_infix_pre_sanitization`: Xác nhận các biểu thức chứa `>` hay `<` được tự động chuyển đổi thành `greater()` và `less()` trước khi validate AST.

### B. Kiểm Thử Toàn Diện & Không Hồi Quy
- Chạy toàn bộ fast unit tests: `uv run pytest tests/unit -m "not slow" -q` (yêu cầu 100% PASS).
- Kiểm tra linting và chuẩn mã nguồn: `uv run ruff check src tests main.py` (All checks passed).
- Kiểm tra biên dịch cú pháp: `uv run python -m compileall -q src tests main.py`.
