# Kế Hoạch Triển Khai: Khắc Phục Triệt Để Các Điểm Gãy Logic & Ký Ức Hệ Thống Từ Trace 140d9acf

**Trạng thái:** PROPOSED  
**Ngày lập:** 2026-10-15  
**Tác giả:** Lead Quantitative Architect & Observability Specialist  
**Tài liệu tham chiếu:** `docs/reports/audit-trace-140d9acf-semantic-logic-fracture.md`  
**Quy chuẩn tuân thủ:** `CLAUDE.md`, `docs/dev_rules/CLAUDE.md`, `docs/dev_rules/TESTING_RULES.md`, `docs/dev_rules/CODEBASE_DESIGN_RULES.md`, `docs/dev_rules/LLM_PROMPT_RULES.md`.

---

## 1. Tóm Tắt Mục Tiêu & Phạm Vi (Scope)

Cuộc kiểm toán trace `140d9acfd8bea408a59c77096fa83d8f` phát hiện hệ sinh alpha bị suy giảm hiệu quả nghiêm trọng do 4 điểm gãy kỹ thuật cốt lõi:
1. **Lỗi Triệt Tiêu Ký Ức Nghiên Cứu (Memory Amnesia Bug - P0):** Hàm `compact_research_memory_summary` gọi `getattr()` trên Python dictionary, khiến `LLMResearchIdea` bị mù ký ức 100%, liên tục lặp lại các cơ chế bị cấm (`Option Implied Volatility Skew` trong `TOP3000`) qua 3 iterations liên tiếp.
2. **Đứt Gãy Ngữ Nghĩa Khi Roll Back (Semantic Provenance Rupture - P1):** Khi Strategist ra lệnh roll back về candidate dòng tiền hoạt động (`cashflow_op / cap`), ngữ cảnh `current_hypothesis` không được cập nhật tương ứng, khiến prompt truyền vào LLM Refinement bị "loạn ngữ nghĩa" (đối tượng tối ưu là Cash Flow nhưng giả thuyết lại là Option Skew).
3. **Mỏng Manh Cú Pháp AST & Lãng Phí Token (AST Overflow & 9x Syntax Repairs - P1):** Thiếu các ràng buộc cứng (Hard Constraints) về độ sâu AST (depth <= 9), giới hạn lồng rank (nesting <= 4), và cấm hằng số thập phân tự ý trong prompt của Generator/Refinement, dẫn đến 9 cuộc gọi sửa cú pháp tốn kém.
4. **Mất Tri Thức Harvested Alpha & Vòng Lặp Vô Tận (Harvest Amnesia & Infinite Loop - P2):** Khi alpha đạt chuẩn sản xuất (Sharpe 1.35, Fitness 1.10, Robustness PASS) được thu hoạch ở trạng thái `PENDING_APPROVAL` (do cờ chính sách an toàn `POLICY_DISABLED`), Iteration tiếp theo không nhận được thông tin về alpha đã thu hoạch, dẫn đến vòng lặp mò mẫm lại từ đầu.

---

## 2. Các Quy Chuẩn Dev Rules Bắt Buộc Tuân Thủ

| Quy chuẩn | Tài liệu | Yêu cầu bắt buộc |
|---|---|---|
| **Type Boundary Discipline** | `CLAUDE.md:94-100` | LangGraph `GraphState` là `TypedDict`. Domain entities là Pydantic `BaseModel`. Tuyệt đối **không gọi `.get()` trên Pydantic** và **không gọi `getattr()` trên dictionary**. |
| **Surgical Changes & Simplicity** | `docs/dev_rules/CLAUDE.md:29-44` | Can thiệp phẫu thuật đúng dòng bị lỗi; không tự ý tái cấu trúc các module xung quanh; không trừu tượng hóa suy đoán. |
| **Test-Driven Development (TDD)** | `docs/dev_rules/TESTING_RULES.md` | Bắt buộc chu trình Red-Green-Refactor. Viết unit test tái hiện lỗi trước khi sửa mã nguồn. Mục tiêu coverage >= 80%. Không nới lỏng assertion. |
| **LLM Prompt Architecture** | `docs/dev_rules/LLM_PROMPT_RULES.md` | 100% Pure Standard English across all prompts & cues; Zero sample alpha hardcoding; Zero prompt priming; Ràng buộc AST tường minh. |
| **Type Safety Verification** | `CLAUDE.md:23-31` | Mọi thay đổi mã nguồn phải vượt qua `uv run mypy src/brain_research main.py` và `uv run ruff check src tests main.py`. |

---

## 3. Các Giai Đoạn Triển Khai (Phases)

### Giai Đoạn 1: Vá Lỗi Triệt Tiêu Ký Ức & Tái Cung Cấp Falsified Mechanisms (P0)

* **Mục tiêu:** Đảm bảo `LLMResearchIdea` nhận đầy đủ bản tóm tắt ký ức nghiên cứu, đặc biệt là danh sách các cơ chế kiểm chứng thất bại (`falsified_mechanisms`) để chấm dứt hiện tượng đề xuất lại các nhánh ngõ cụt.
* **Chi tiết thay đổi:**
  1. **Sửa `src/brain_research/application/research_synthesis.py`**:
     * Cập nhật `compact_research_memory_summary(memory: Any | None, ...)`:
       * Chuẩn hóa truy cập an toàn bằng helper function `_safe_get(obj, key, default)` hỗ trợ cả Python `dict` và `ResearchMemory`.
       * Trích xuất thêm `falsified_mechanisms` từ `memory` (nếu `memory` là `ResearchMemory`, gọi `get_topic_scaffolded_findings`; nếu là `dict`, trích xuất từ danh sách `findings`).
       * Bổ sung mục `falsified_mechanisms` vào kết quả trả về của `compact_research_memory_summary`.
     * Cập nhật `build_research_prompt(...)`:
       * Render rõ ràng mục `FALSIFIED PRIOR MECHANISMS (Negative Falsifications to Strictly Avoid)` vào `user_prompt` của `LLMResearchIdea`.
  2. **Sửa `src/brain_research/agents/research_agent.py`**:
     * Tại `synthesize_pure_llm_packet(...)`: Nếu `memory` là `dict`, gọi `_research_memory_from_payload(memory)` để tạo `ResearchMemory` hợp lệ thay vì để `mem_obj = None`.
* **Kế hoạch TDD (Unit Tests):**
  * Tạo test file: `tests/unit/test_research_memory_dict_amnesia_remediation.py`.
  * *Test Case 1 (Red)*: Truyền `dict` chứa `hypotheses`, `findings` (có failure reasons) vào `compact_research_memory_summary` -> xác minh hàm trả về danh sách đầy đủ, không bị rỗng.
  * *Test Case 2 (Red)*: Xác minh `build_research_prompt` chứa phần `FALSIFIED PRIOR MECHANISMS` khi truyền `dict` ký ức.
  * *Green*: Sửa mã nguồn và chạy test pass.

---

### Giai Đoạn 2: Đồng Bộ Hóa Ngữ Nghĩa Khi Roll Back & Ràng Buộc Cứng AST (P1)

* **Mục tiêu:** 
  1. Loại bỏ "loạn ngữ nghĩa" (semantic schizophrenia) khi Strategist roll back về một candidate thuộc họ nhân tố khác với hypothesis hiện tại.
  2. Đưa các ràng buộc AST cứng vào Prompt và bộ tạo biến thể của Optimizer để triệt tiêu 9 lần gọi `SyntaxRepairResponse`.
* **Chi tiết thay đổi:**
  1. **Sửa `src/brain_research/graph/nodes/decision_nodes.py` (hoặc `planning_nodes.py`)**:
     * Khi Strategist đưa ra quyết định `ORTHOGONAL_PIVOT` hoặc `REMAP_FIELDS` và chọn `target_candidate_id`:
       * Kiểm tra xem họ nhân tố và biểu thức của target candidate có khác biệt với `current.current_hypothesis` hay không.
       * Nếu khác biệt, tự động cập nhật hoặc tổng hợp một `ResearchHypothesis` đồng bộ với cơ chế kinh tế của candidate đó (ví dụ: chuyển từ Option Skew sang Operating Cash Flow Yield).
       * Gắn `hypothesis_statement` đã đồng bộ vào `current.current_hypothesis` trước khi chuyển sang `AlphaRefinementResponse`.
  2. **Sửa `src/brain_research/llm_contracts/generation/prompts.py` & `src/brain_research/application/generation/generator.py`**:
     * Bổ sung chỉ thị AST chuẩn tiếng Anh vào System Prompt:
       * `AST COMPLEXITY LIMITS: Maximum tree depth <= 9 (hard system threshold is 10). Keep expressions compact.`
       * `RANK OPERATOR LIMITS: Maximum 4 rank operations per expression. Never stack rank inside rank, and avoid excessive parallel ranks in arithmetic operators.`
       * `NUMERICAL CONSTANT DISCIPLINE: Never multiply factors by arbitrary decimal constants (e.g., multiply(0.4, ...)). Combine orthogonal factors additively or use signed_power(factor, exponent) with exponent in [1.2, 1.8].`
  3. **Sửa `src/brain_research/application/optimizer.py`**:
     * Trước khi sinh các biến thể (variants), tự động kiểm tra `ast_depth` và áp dụng `flatten_nested_wrappers`. Tuyệt đối không cho phép Optimizer phát sinh biến thể có `ast_depth >= 10`.
* **Kế hoạch TDD (Unit Tests):**
  * Tạo test file: `tests/unit/test_semantic_provenance_and_ast_guardrails.py`.
  * *Test Case 1*: Kiểm tra tính đồng bộ của `current_hypothesis` khi thực hiện `rollback` sang candidate thuộc họ khác.
  * *Test Case 2*: Kiểm tra bộ sinh biến thể Optimizer không bao giờ sinh ra biểu thức depth >= 10 hoặc chứa hằng số nhân tự ý (`ARBITRARY_MAGIC_WEIGHTS`).

---

### Giai Đoạn 3: Kế Thừa Tri Thức Harvested Alpha & Quản Trị Hạn Mức Vòng Lặp (P2)

* **Mục tiêu:** Khi alpha đạt chuẩn sản xuất nhưng bị hoãn nộp vì `POLICY_DISABLED`, lưu giữ tri thức thành công và truyền sang Iteration kế tiếp để ngăn chặn việc lặp lại từ đầu.
* **Chi tiết thay đổi:**
  1. **Sửa `src/brain_research/graph/nodes/decision_promotion.py` (`submit_preflight`)**:
     * Khi candidate đạt `PROMOTED` nhưng `autonomous_submit_enabled: false`:
       * Ghi nhận biểu thức alpha vào `research_memory.submitted_alpha_exprs` (hoặc `promising_alphas`) kèm metadata `{"harvest_status": "PENDING_APPROVAL", "sharpe": active_candidate.sharpe, "factor_family": ...}`.
       * Lưu trữ bản ghi vào `submission_store` với trạng thái `PENDING_APPROVAL`.
  2. **Sửa `src/brain_research/application/service.py`**:
     * Tại điểm nối giữa các Iteration (`research_loop`): Bổ sung chỉ thị Anti-Anchoring vào context của Iteration tiếp theo:
       * *"Alpha harvest successful for [factor_family]. In this new iteration, explore strictly orthogonal unexplored domains."*
* **Kế hoạch TDD (Unit Tests):**
  * Tạo test file: `tests/unit/test_harvested_alpha_memory_handoff.py`.
  * *Test Case 1*: Giả lập `submit_preflight` với `autonomous_submit_enabled=False`, xác minh `research_memory` và store lưu trữ đúng bản ghi và không bị mất dấu ở iteration tiếp theo.

---

## 4. Kế Hoạch Kiểm Thử & Nghiệm Thu Toàn Diện (Verification Matrix)

Mọi thay đổi phải vượt qua toàn bộ ma trận kiểm định theo quy định tại `CLAUDE.md`:

```bash
# Bước 1: Chạy kiểm thử đơn vị nhanh cho các test mới viết
uv run pytest tests/unit/test_research_memory_dict_amnesia_remediation.py -v
uv run pytest tests/unit/test_semantic_provenance_and_ast_guardrails.py -v
uv run pytest tests/unit/test_harvested_alpha_memory_handoff.py -v

# Bước 2: Chạy toàn bộ test suite đơn vị không thuộc nhóm slow
uv run pytest tests/unit -m "not slow" -q

# Bước 3: Kiểm tra kiểu dữ liệu nghiêm ngặt với Mypy (MANDATORY)
uv run mypy src/brain_research main.py

# Bước 4: Kiểm tra Linter và Format với Ruff
uv run ruff check src tests main.py

# Bước 5: Kiểm tra cú pháp bytecode
uv run python -m compileall -q src tests main.py
```

---

## 5. Bảng Phân Tách Nhiệm Vụ & Trách Nhiệm (Action Items)

| Mã Task | Mô tả nhiệm vụ | File đích can thiệp | File Test TDD | Mức ưu tiên |
|---|---|---|---|---|
| **TASK-1.1** | Vá lỗi truy cập dictionary trong `compact_research_memory_summary` | `src/brain_research/application/research_synthesis.py` | `tests/unit/test_research_memory_dict_amnesia_remediation.py` | **P0** |
| **TASK-1.2** | Parse `ResearchMemory` an toàn từ `dict` trong `synthesize_pure_llm_packet` | `src/brain_research/agents/research_agent.py` | `tests/unit/test_research_memory_dict_amnesia_remediation.py` | **P0** |
| **TASK-1.3** | Bơm danh sách `FALSIFIED PRIOR MECHANISMS` vào prompt `LLMResearchIdea` | `src/brain_research/application/research_synthesis.py` | `tests/unit/test_research_memory_dict_amnesia_remediation.py` | **P0** |
| **TASK-2.1** | Đồng bộ hóa `current_hypothesis` khi Strategist roll back candidate | `src/brain_research/graph/nodes/decision_nodes.py` | `tests/unit/test_semantic_provenance_and_ast_guardrails.py` | **P1** |
| **TASK-2.2** | Đưa ràng buộc cứng AST Depth <= 9, Rank Nesting <= 4 vào Prompt | `src/brain_research/llm_contracts/generation/prompts.py` | `tests/unit/test_semantic_provenance_and_ast_guardrails.py` | **P1** |
| **TASK-2.3** | Gọt tỉa AST depth và loại bỏ magic weights trong Optimizer | `src/brain_research/application/optimizer.py` | `tests/unit/test_semantic_provenance_and_ast_guardrails.py` | **P1** |
| **TASK-3.1** | Lưu trữ Harvested Alpha vào Ký ức Nghiên cứu khi bị hoãn nộp | `src/brain_research/graph/nodes/decision_promotion.py` | `tests/unit/test_harvested_alpha_memory_handoff.py` | **P2** |
| **TASK-3.2** | Bàn giao chỉ thị Anti-Anchoring cho Iteration kế tiếp | `src/brain_research/application/service.py` | `tests/unit/test_harvested_alpha_memory_handoff.py` | **P2** |
