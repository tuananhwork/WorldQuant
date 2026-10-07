# Kế Hoạch Triển Khai: Tối Giản Hóa Schema Đầu Ra Của Các Node LLM (Output Schema Leaning) Và Cắt Bỏ Trọng Lượng Văn Tự Thừa (Dead Narrative Pruning) - ADR-169

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-10-06  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:**  
1. Triệt tiêu sự mất cân đối kinh tế token (Token Economics Asymmetry) bằng cách cắt bỏ các trường văn tự chết (Dead Narrative Weight) trong schema đầu ra của các node tầng thực thi (`SyntaxRepairResponse`, `GeneratedAlphaBatch`, `AlphaRefinementResponse`).  
2. Đưa các node thực thi sang chế độ Toán học Thuần túy (Zero-Prose, Pure-Math), giảm hơn 50% độ trễ vòng lặp và ngăn ngừa lỗi cắt cụt JSON khi chạm trần token.  

**Nguồn tham chiếu:**  
- Quyết định Kiến trúc: `docs/decisions/169-output-schema-leaning-and-dead-narrative-pruning.md`  
- Bằng chứng kiểm toán Langfuse Trace: `54604ac01b447a547f9cefb0fb6a031b`  
- Quy tắc phát triển: `docs/dev_rules/LLM_PROMPT_RULES.md`, `docs/dev_rules/AI_DOCUMENT_RULES.md`, `docs/dev_rules/CLAUDE.md`  

**Assumption:**  
1. Các trường văn tự như `economic_analysis` trong `SyntaxRepairResponse` và `AlphaRefinementResponse`, hay `rationale` trong `GeneratedAlphaBatch` không bao giờ được tiêu thụ bởi bất kỳ logic tính toán, lọc, hay nộp biểu thức nào downstream trong `src/brain_research/`.  
2. Khi dùng `client.complete_json(strict_schema=True)`, OpenAPI/Pydantic JSON schema yêu cầu LLM phải sinh mọi trường có mặt trong schema. Do đó, việc loại bỏ trường thừa ở tầng Pydantic model sẽ trực tiếp ngăn LLM sinh token thừa.  
3. Có một agent coding khác đang làm việc song song trên phạm vi riêng (`context_compiler.py`, `formatting.py`, `hypothesis_nodes.py`, `test_vector_field_retrieval.py`, ADR-165, ADR-170). Kế hoạch này tuyệt đối KHÔNG đụng chạm hay gây xung đột với các file trong phạm vi của agent đó.  

**Câu hỏi mở:**  
- Trường `RefinedAlphaCandidate` có cần cắt bỏ `rationale` và `intended_improvements` ngay không?  
  *Kết luận qua probe:* Giữ `RefinedAlphaCandidate` với các trường `rationale: str = ""` và `intended_improvements: list[str] = []` có giá trị mặc định để bảo toàn 100% tương thích cho các unit test hiện có, trong khi loại bỏ hoàn toàn `economic_analysis` ở tầng cha `AlphaRefinementResponse` đã giúp cắt giảm ngay lập tức >70% token văn xuôi dài của Refinement.  

**Phạm vi tác động (In-Scope):**  
- `src/brain_research/domain/models.py` (`SyntaxRepairResponse`, `AlphaRefinementResponse`)  
- `src/brain_research/application/generation/models.py` (`GeneratedAlphaBatch`)  
- `src/brain_research/agents/alpha/modeler.py` (System prompt và parser xử lý repair/refine)  
- Các unit test liên quan:  
  * `tests/unit/test_prompt_context_optimization.py`  
  * `tests/unit/test_alpha_refiner_llm.py`  
  * `tests/unit/test_decision113_llm_sovereignty.py`  
  * `tests/unit/test_candidate_id_entropy.py`  
  * `tests/unit/test_iteration_progression.py`  
  * `tests/unit/test_decision_nodes.py`  
  * `tests/unit/test_adaptive_rollback_ceiling.py`  
  * `tests/unit/test_ast_integrity_and_llm_sovereignty.py`  
  * `tests/unit/test_fitness_dynamics_prompt_guidance.py`  
  * `tests/unit/test_refinement_grouping_field_switch.py`  
  * `tests/unit/test_llm_formula_sovereignty_pipeline.py`  

**Phạm vi ngoài lề (Out-of-Scope - Không đụng chạm):**  
- `src/brain_research/application/context_compiler.py` (thuộc agent song song)  
- `src/brain_research/application/generation/formatting.py` (thuộc agent song song)  
- `src/brain_research/graph/nodes/hypothesis_nodes.py` (thuộc agent song song)  
- `tests/unit/test_vector_field_retrieval.py` (thuộc agent song song)  

---

## 1. Kết Quả Probe Thực Tế Mã Nguồn (Probe Findings)

### 1.1. Hiện trạng `SyntaxRepairResponse`
- **Định nghĩa hiện tại (`domain/models.py:949-962`):**
  ```python
  class SyntaxRepairResponse(StrictModel):
      expression: str = Field(default="", min_length=0, max_length=16_384)
      rationale: str = Field(default="", max_length=4096)
      economic_analysis: str = Field(default="", max_length=8192)
      refined_candidates: list[RefinedAlphaCandidate] = Field(default_factory=list)

      @model_validator(mode="after")
      def _populate_expression(self) -> Self: ...
  ```
- **Điểm nghẽn:** Schema bị ô nhiễm bởi `economic_analysis` và danh sách `refined_candidates`. Khi gọi `complete_json`, JSON schema bắt LLM phải sinh văn bản phân tích kinh tế dài dặc và danh sách ứng viên, dù downstream code tại `modeler.py:788-790` và `modeler.py:1260-1262` chỉ lấy duy nhất:
  `raw_expr = str(repaired_resp.expression).strip()`
- **Hệ quả thực tế:** 1,834 output tokens cho một lần sửa cú pháp chỉ để lấy 1 biểu thức ~180 ký tự.

### 1.2. Hiện trạng `GeneratedAlphaBatch`
- **Định nghĩa hiện tại (`application/generation/models.py:37-48`):**
  ```python
  class GeneratedAlphaBatch(StrictModel):
      hypothesis: str = Field(min_length=1, max_length=8_192)
      expressions: list[str] = Field(min_length=1, max_length=32)
      rationale: list[str] = Field(default_factory=list, max_length=32)
      hypothesis_id: str | None = Field(default=None, max_length=128)
      lineage_id: str | None = Field(default=None, max_length=128)
      context_snapshot_hash: str | None = Field(default=None, min_length=64, max_length=64)
  ```
- **Điểm nghẽn:** Trường `rationale: list[str]` không bao giờ được truy cập trong toàn bộ codebase `generator.py` và downstream nodes. Prompt của Generator tại `generator.py:206, 839` chỉ yêu cầu: `(keys: 'hypothesis' and 'expressions')`. Việc schema chứa `rationale` ép LLM sinh thêm hàng trăm token giải thích cho từng biểu thức.

### 1.3. Hiện trạng `AlphaRefinementResponse`
- **Định nghĩa hiện tại (`domain/models.py:942-947`):**
  ```python
  class AlphaRefinementResponse(StrictModel):
      economic_analysis: str = Field(default="", max_length=8192)
      refined_candidates: list[RefinedAlphaCandidate] = Field(default_factory=list)
  ```
- **Điểm nghẽn:** `economic_analysis` chiếm từ 1,200 đến 4,000 ký tự văn tự tự sự trong mỗi response của Modeler. Tuy nhiên tại `modeler.py:709-723` và `1181-1195`, mã nguồn chỉ lặp qua `response.refined_candidates` và lấy `item.expression`. Trường `economic_analysis` hoàn toàn bị vứt bỏ sau khi parse.

### 1.4. System Prompt của Modeler (`modeler.py`)
- Tại `modeler.py:386`, `471`, và `81`, prompt vẫn yêu cầu:
  `"Provide distinct mathematical formulations with clear economic rationale and intended quantitative improvements."`
- Điều này tạo xung đột nhận thức cho LLM khi schema không còn trường narrative. Prompt cần được chuẩn hóa đồng bộ sang hướng **Pure-Math FASTEXPR**.

---

## 2. Kế Hoạch Triển Khai Chi Tiết (Implementation Plan)

### Giai đoạn 1: Tối Giản Schema `SyntaxRepairResponse` (Pillar 1)
1. **Sửa `src/brain_research/domain/models.py`**:
   - Cắt bỏ hoàn toàn `rationale`, `economic_analysis`, `refined_candidates`, và `_populate_expression` validator.
   - Định nghĩa lại theo ADR-169:
     ```python
     class SyntaxRepairResponse(StrictModel):
         """Minimal schema for deterministic AST syntax repair."""

         expression: str = Field(min_length=1, max_length=2048)
     ```
2. **Cập nhật các test liên quan**:
   - `tests/unit/test_prompt_context_optimization.py`: cập nhật `test_syntax_repair_response_schema` để chỉ kiểm tra `repair.expression`.
   - `tests/unit/test_alpha_refiner_llm.py`: cập nhật mock client để khởi tạo `SyntaxRepairResponse(expression=...)` (bỏ `rationale`).

### Giai đoạn 2: Tinh Giản Schema `GeneratedAlphaBatch` (Pillar 2 - Phần 1)
1. **Sửa `src/brain_research/application/generation/models.py`**:
   - Loại bỏ trường `rationale: list[str]`.
   - Giảm trần độ dài `hypothesis` xuống 1024 (thay vì 8192) và trần danh sách `expressions` xuống 16 (thay vì 32):
     ```python
     class GeneratedAlphaBatch(StrictModel):
         """Bounded LLM batch whose identity must match the formulation context."""

         hypothesis: str = Field(min_length=1, max_length=1024)
         expressions: list[str] = Field(min_length=1, max_length=16)
         hypothesis_id: str | None = Field(default=None, max_length=128)
         lineage_id: str | None = Field(default=None, max_length=128)
         context_snapshot_hash: str | None = Field(
             default=None, min_length=64, max_length=64
         )
     ```
     *(Lưu ý: Giữ lại `hypothesis_id`, `lineage_id`, `context_snapshot_hash` dưới dạng optional `None` để bảo toàn tương thích ngược cho metadata assertions).*
2. **Cập nhật các test liên quan**:
   - `tests/unit/test_decision113_llm_sovereignty.py`: xóa tham số `rationale=[...]` tại các dòng 122 và 132.

### Giai đoạn 3: Tinh Giản Schema `AlphaRefinementResponse` (Pillar 2 - Phần 2)
1. **Sửa `src/brain_research/domain/models.py`**:
   - Loại bỏ trường `economic_analysis: str`.
   - Cập nhật định nghĩa:
     ```python
     class AlphaRefinementResponse(StrictModel):
         """Structured response contract for pure-LLM alpha formula refinement."""

         refined_candidates: list[RefinedAlphaCandidate] = Field(
             default_factory=list, max_length=12
         )
     ```
2. **Cập nhật các test liên quan**:
   - Xóa tham số `economic_analysis=...` tại 9 file test unit:
     * `tests/unit/test_adaptive_rollback_ceiling.py`
     * `tests/unit/test_ast_integrity_and_llm_sovereignty.py`
     * `tests/unit/test_fitness_dynamics_prompt_guidance.py`
     * `tests/unit/test_refinement_grouping_field_switch.py`
     * `tests/unit/test_llm_formula_sovereignty_pipeline.py`
     * `tests/unit/test_candidate_id_entropy.py`
     * `tests/unit/test_decision_nodes.py`
     * `tests/unit/test_iteration_progression.py`
     * `tests/unit/test_alpha_refiner_llm.py`

### Giai đoạn 4: Chuẩn Hóa System Prompt Của Modeler (Pillar 3)
1. **Sửa `src/brain_research/agents/alpha/modeler.py`**:
   - Tại dòng 81 (`_build_system_prompt`): Thay đổi chỉ thị:
     *Cũ:* `"Provide 3 to 4 distinct, highly creative candidate expressions with economic rationales and intended metric improvements."`
     *Mới:* `"Provide 3 to 4 distinct, highly creative mathematical candidate expressions in pure FASTEXPR syntax, directly addressing the quantitative bottlenecks without narrative commentary."`
   - Tại dòng 386 & 471 (`_build_refinement_prompt`): Tương tự, chuyển đổi câu chỉ thị sang **Zero-Prose, Pure-Math**.

### Giai đoạn 5: Kiểm Chứng & Audit Toàn Diện
1. Chạy targeted unit tests cho toàn bộ các file được sửa đổi:
   `uv run pytest tests/unit/test_prompt_context_optimization.py tests/unit/test_alpha_refiner_llm.py tests/unit/test_decision113_llm_sovereignty.py tests/unit/test_generation.py tests/unit/test_candidate_id_entropy.py tests/unit/test_iteration_progression.py tests/unit/test_decision_nodes.py tests/unit/test_adaptive_rollback_ceiling.py tests/unit/test_ast_integrity_and_llm_sovereignty.py tests/unit/test_fitness_dynamics_prompt_guidance.py tests/unit/test_refinement_grouping_field_switch.py tests/unit/test_llm_formula_sovereignty_pipeline.py -q`
2. Kiểm tra linting và syntax:
   `uv run ruff check src/brain_research/domain/models.py src/brain_research/application/generation/models.py src/brain_research/agents/alpha/modeler.py`
   `uv run python -m compileall -q src/ tests/`

---

## 3. Rủi Ro, Điều Kiện Dừng (Stop Conditions) & Biện Pháp Giảm Thiểu

| Rủi Ro | Mức Độ | Biện Pháp Giảm Thiểu |
|---|---|---|
| **Xung đột file với Agent đang chạy song song** | CAO | **Tuyệt đối không chạm vào** `context_compiler.py`, `formatting.py`, `hypothesis_nodes.py`, `test_vector_field_retrieval.py`. Các file trong scope ADR-169 hoàn toàn phân tách độc lập. |
| **Gãy unit tests do StrictModel extra="forbid"** | TRUNG BÌNH | Đã rà soát toàn bộ 11 file test có truyền `economic_analysis` hay `rationale` và đưa cụ thể vào danh sách cập nhật đồng thời. |
| **OpenAI / Gemini JSON Schema Validation Failure** | THẤP | Việc rút gọn schema loại bỏ trường narrative giúp JSON schema đơn giản hơn rất nhiều, giảm nguy cơ chạm token limit hay lỗi parse JSON. |

**Điều kiện dừng (Stop Condition):**
- Nếu phát hiện bất kỳ xung đột git nào hoặc agent khác bắt đầu sửa đổi vào `domain/models.py` hay `modeler.py`, dừng ngay lập tức để đồng bộ lại trạng thái.
- Nếu sau khi sửa schema có bất kỳ test nào ngoài danh sách 11 file trên bị fail, dừng lại để phân tích nguyên nhân trước khi tiếp tục.

---

## 4. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

- **AC-1:** `SyntaxRepairResponse.model_json_schema()` chỉ chứa duy nhất trường `expression: str` với `maxLength: 2048`.
- **AC-2:** `GeneratedAlphaBatch.model_json_schema()` không còn trường `rationale`.
- **AC-3:** `AlphaRefinementResponse.model_json_schema()` không còn trường `economic_analysis`.
- **AC-4:** System prompt của Modeler trong `modeler.py` được chuẩn hóa theo quy tắc **Zero-Prose, Pure-Math**, không yêu cầu LLM viết văn xuôi giải thích kinh tế.
- **AC-5:** Toàn bộ 11 file unit test liên quan đều pass 100% với `exitCode: 0`.
