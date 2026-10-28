# Quy tắc Kiến trúc Schema LLM: Typed Contracts, Tool Calling và Phân lập Domain

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-28  
**Mục tiêu:** Thiết lập quy chuẩn bất biến cho việc định nghĩa, xác thực dữ liệu đầu vào (Input), đầu ra (Output), công cụ (Tools) và vòng đời thực thi của toàn bộ các LLM nodes trong dự án WorldQuant BRAIN Alpha Factory.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `CLAUDE.md`

---

## 1. Nguyên tắc 1: Hợp đồng Hai đầu Định kiểu Chặt chẽ (Dual Typed Contracts)

Mọi tương tác với LLM trong hệ thống (dù là single-turn hay multi-turn agentic) **bắt buộc phải có hai Pydantic model rõ ràng**:
1. **Input Schema (`InputT`):** Đóng gói toàn bộ bối cảnh dữ liệu cần thiết trước khi xây dựng prompt.
   - Tuyệt đối **CẤM** truyền `dict[str, Any]` thô, kwargs tự do hoặc ghép chuỗi f-strings không được kiểm định kiểu.
   - Mọi dữ liệu trích xuất từ `GraphState`, `CandidateEvaluation`, `SimulationResult`, hoặc `BrainCatalog` phải được validate qua Pydantic trước khi chuyển thành prompt.
2. **Output Schema (`OutputT`):** Khuôn mẫu JSON có cấu trúc mà LLM bắt buộc phải tuân thủ nghiêm ngặt (`complete_json(..., response_model=OutputT)`).
   - Cấm sử dụng các model rỗng dạng `extra="allow"` không khai báo trường.
   - Mọi trường dữ liệu trả về phải có kiểu cụ thể (`str`, `float`, `list[str]`, `Enum`), có mô tả ý nghĩa (`Field(description=...)`) và ràng buộc biên (`ge`, `le`, `min_length`).
3. **Immutability & Strictness:** Cả `InputT` và `OutputT` đều phải kế thừa từ `StrictContractModel` (cấu hình `frozen=True, extra="forbid"`).

---

## 2. Nguyên tắc 2: Phân lập Tuyệt đối giữa LLM Transport Schemas và Core Domain Entities

Để bảo vệ tính toàn vẹn của mô hình miền (Domain-Driven Design):
1. **Thư mục `src/brain_research/domain/models.py`:**
   - Chỉ được chứa các thực thể nghiệp vụ cốt lõi của hệ thống: `AlphaCandidate`, `CandidateSimulation`, `CandidateEvaluation`, `EvaluationPolicy`, `GraphState`, `RunStatus`.
   - **Tuyệt đối KHÔNG** chứa các response envelopes, transport DTOs hay reflection payloads của LLM (như `GeneratedAlphaBatch`, `AlphaRefinementResponse`, `SyntaxRepairResponse`, `SynthesisReflectionDecision`, `DataCartographyContract`). Các module domain **không được re-export** các envelope này; nơi dùng phải import trực tiếp từ `llm_contracts.<task>`. Ngoại lệ có chủ đích: domain có thể import một contract type khi nó là một phần của state/value object (ví dụ `run_state.py` giữ `DataCartographyContract`).
2. **Thư mục `src/brain_research/llm_contracts/`:**
   - Là nơi quản lý tập trung toàn bộ các LLM Tasks trong hệ thống.
   - Được phân chia theo từng domain con:
     - `llm_contracts/hypothesis/`: Sinh giả thuyết nghiên cứu và pivot sau falsification.
     - `llm_contracts/generation/`: Sinh biểu thức alpha FASTEXPR từ catalog context.
     - `llm_contracts/strategist/`: Phản tư kinh tế và ra quyết định chiến lược (PROMOTE, REFINE, DISCARD).
     - `llm_contracts/refinement/`: Tinh chỉnh toán học và sửa lỗi cú pháp AST FASTEXPR.
     - `llm_contracts/cartography/`: Khám phá và bản đồ hóa danh mục trường dữ liệu.
     - `llm_contracts/synthesis/`: Tổng hợp ý tưởng học thuật và bài học dài hạn vào bộ nhớ.
     - `llm_contracts/intent_grounding/`: Ground intent của giả thuyết lên field trong shortlist catalog (ADR-220).
     - `llm_contracts/tools/`: `BaseTool` và các tool dùng chung cho agentic task.
   - Mỗi task con gồm bộ 3 file tiêu chuẩn: `schemas.py` (Input/Output models), `prompts.py` (System/User builders tuân thủ `LLM_PROMPT_RULES.md`), và `task.py` (Executable Contract).

---

## 3. Nguyên tắc 3: Chuẩn hóa Tool Calling bằng Pydantic (Pydantic-Driven Tools)

Đối với các agentic nodes có khả năng gọi công cụ (như `DataCartographerAgent` hoặc các search/audit agents):
1. **Cấm viết tay JSON Schema dictionary:**
   - Tuyệt đối cấm khai báo các mảng dict thô `TOOL_DEFINITIONS = [{"type": "function", ...}]`.
   - Mọi tool phải được kế thừa từ `BaseTool[ArgsT, ReturnT]`. Schema của tool được tự động trích xuất trực tiếp từ `args_schema: type[BaseModel]` qua `model_json_schema()`.
2. **Tự động thẩm định tham số (Automatic Arguments Validation):**
   - Khi LLM phát ra `tool_calls`, chuỗi JSON arguments phải được parse và thẩm định qua `args_schema.model_validate_json()`.
   - Tuyệt đối cấm viết code dispatch thủ công bằng `if/elif` kèm `args.get()` và ép kiểu bằng tay (`int()`, `float()`).
3. **Type-Safe Handler:**
   - Hàm thực thi của tool (`run(self, args: ArgsT) -> ReturnT`) nhận trực tiếp đối tượng đã được validate, đảm bảo type safety 100%.

---

## 4. Nguyên tắc 4: Đóng gói Chu trình Agentic ReAct (BaseAgenticTask)

Mọi node LLM có vòng lặp Tool Calling phải được đóng gói thành `BaseAgenticTask[InputT, OutputT]`:
1. **Giới hạn số bước an toàn (`max_turns`):** Bắt buộc phải có trần vòng lặp (mặc định `BaseAgenticTask.max_turns = 5`) để chống kẹt vô tận và bùng nổ chi phí token.
2. **Bound Token & Sanitized Observations:** Dữ liệu trả về từ tools khi đưa ngược lại vào conversation context phải được nén gọn, cắt tỉa boundary an toàn (dưới 2.000 ký tự cho mỗi kết quả quan sát).
3. **Chuyển hóa về Output Schema cuối cùng:**
   - Khi kết thúc quá trình gọi tool, agentic task bắt buộc phải chuyển hóa toàn bộ các phát hiện thành đúng `OutputT` thông qua structured completion.
   - **Fail-Closed (ADR-76/212):** Nếu structured synthesis thất bại sau số lần thử tối đa, `BaseAgenticTask._finalize` ném `RuntimeError`; tuyệt đối không có `fallback_synthesis()` rule-based. Lỗi hạ tầng tạm thời được xử lý ở run loop (bounded backoff), không phải trong task.

---

## 5. Nguyên tắc 5: Thống nhất Client Protocol & Cấm Leakage Test Mock

1. **Chuẩn hóa Giao diện `LLMClientProtocol`:**
   - Mọi component trong hệ thống chỉ phụ thuộc vào interface `LLMClientProtocol` cung cấp 2 phương thức chuẩn:
     - `complete_json(*, system, user, response_model, temperature, max_tokens=None, metadata=None, timeout_seconds=None) -> OutputT`
     - `chat_turn(*, messages, tools=None, temperature, metadata=None) -> StepResult`
   - Ngân sách token và timeout là thuộc tính của task (`default_max_tokens`, `default_timeout_seconds` trên `BaseLLMTask`), không truyền số cứng ở call site. Client tự tăng ngân sách khi phản hồi bị cắt hoặc rỗng, trong trần `LLM_MAX_COMPLETION_TOKENS`.
2. **Cấm Code Production chiều theo Test Mocks:**
   - Tuyệt đối cấm các đoạn mã kiểm tra `is_mock_obj`, `_mock_children`, hay `hasattr(client, "complete_json")` trong code nghiệp vụ.
   - Các unit test và integration test bắt buộc phải mock client theo đúng signature và giao diện của `LLMClientProtocol`.
   - Cấm bọc các khối `try...except TypeError` bừa bãi xung quanh lệnh gọi LLM chỉ để đối phó với mock thiếu tham số.

---

## 6. Danh mục Kiểm tra Nghiệm thu (Checklist)

Trước khi nghiệm thu bất kỳ LLM node hoặc task mới nào:
- [ ] Task có file `schemas.py` định nghĩa cả `InputSchema` và `OutputSchema` kế thừa `StrictContractModel`.
- [ ] Toàn bộ trường trong schemas có type annotation cụ thể, không dùng `Any` hay `extra="allow"`.
- [ ] System prompt và User prompt được tách thành `prompts.py` và tuân thủ 100% `LLM_PROMPT_RULES.md`.
- [ ] Không có bất kỳ response envelope nào của LLM nằm trong `src/brain_research/domain/models.py`.
- [ ] Nếu có Tool Calling: các tool kế thừa `BaseTool`, có `args_schema` Pydantic, không viết tay JSON dictionary.
- [ ] ReAct loop được bọc trần `max_turns` và fail-closed khi synthesis thất bại (không có fallback rule-based).
- [ ] Không có mã kiểm tra `is_mock_obj` hay `try...except TypeError` để chiều theo mock trong code production.
