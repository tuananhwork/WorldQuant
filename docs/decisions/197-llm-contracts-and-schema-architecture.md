# Quyết định Kiến trúc 197: Tái cấu trúc Toàn diện Tầng Schema LLM bằng Typed Contracts, Pydantic Tools và Phân lập Domain

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-08  
**Tác giả / Agent:** Lead Architect / DeepSeek Harness  
**Mục tiêu:** Tái cấu trúc và chuẩn hóa tầng giao tiếp LLM qua kiến trúc `llm_contracts`, thiết lập hợp đồng hai đầu định kiểu chặt chẽ (Dual Typed Contracts: `InputT` và `OutputT`), chuẩn hóa Pydantic-driven Tools cho ReAct Agentic Task, và phân lập triệt để Domain Models khỏi LLM Transport Schemas.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_SCHEMA_RULES.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `CLAUDE.md`
**Phạm vi tác động:** `src/brain_research/llm_contracts/`, `src/brain_research/domain/models.py`, `src/brain_research/agents/`, `src/brain_research/graph/nodes/`, `src/brain_research/application/`, `tests/`.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua đợt audit toàn diện mã nguồn `src/brain_research`, hệ thống đang vận hành 10 điểm gọi LLM nhưng bộc lộ 5 khiếm khuyết kiến trúc nghiêm trọng:
1. **Hoàn toàn thiếu Typed Input Schema:** Mọi hàm gọi LLM chỉ nhận `system: str` và `user: str`. Dữ liệu đầu vào (scorecards, failure reasons, catalog context) được ghép thủ công qua f-strings hoặc tự đóng gói thành `dict[str, Any]` rồi `json.dumps()`, khiến linter/mypy không thể bắt được lỗi sai kiểu hoặc thiếu trường.
2. **Output Schema phân tán và làm ô nhiễm Domain Models:** Các response DTOs của LLM bị vứt rải rác: 6 schema nằm trong `domain/models.py` (`ResearchHypothesisBatch`, `HypothesisFormulation`, `AlphaRefinementResponse`, `SyntaxRepairResponse`, `SynthesisReflectionDecision`, `DataCartographyContract`), 1 schema nằm ở `application/generation/models.py`, 1 schema nằm sâu trong `context_compiler.py`, và thậm chí có schema rỗng `_RawThesisProposal(StrictModel)` với `extra="allow"` không hề có ràng buộc trường.
3. **Tool Calling viết tay rủi ro:** `DataCartographerAgent` khai báo gần 100 dòng JSON Schema dictionary thô (`TOOL_DEFINITIONS`), dispatch công cụ bằng chuỗi `if/elif` thủ công kèm `args.get()` và tự ép kiểu, tự parse markdown bằng `strip("`").removeprefix("json")`.
4. **Leakage của Test Mocks vào Production Code:** `application/analysis.py` chứa hơn 150 dòng mã kiểm tra `is_mock_obj` và `mock_children` để chiều theo các mock test không chuẩn hóa.
5. **Khối try-except bừa bãi:** Các node lồng 2–3 tầng `try...except TypeError` chỉ vì signature của client mock trong test thiếu `metadata`, `max_tokens` hay `strict_schema`.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Thiết lập Package Tập trung `src/brain_research/llm_contracts/`
Tạo package chuyên trách quản lý hợp đồng LLM với phân lớp rõ ràng:
- `llm_contracts/base.py`: Định nghĩa `StrictContractModel`, `BaseLLMTask[InputT, OutputT]`, `LLMClientProtocol`, `StepResult`.
- `llm_contracts/tools/base.py`: Định nghĩa `BaseTool[ArgsT, ReturnT]` tự sinh JSON schema từ Pydantic `args_schema`, tự động validate arguments.
- `llm_contracts/base_agentic.py`: Định nghĩa `BaseAgenticTask[InputT, OutputT]` đóng gói chu trình ReAct, trần `max_turns`, bound observations và deterministic fallback synthesis.
- Các sub-packages theo nghiệp vụ:
  - `llm_contracts/strategist/`: `StrategistInput`, `StrategistDecisionOutput`, prompts, task.
  - `llm_contracts/refinement/`: `RefinementInput`, `AlphaRefinementOutput`, `SyntaxRepairInput`, `SyntaxRepairOutput`, prompts, tasks.
  - `llm_contracts/cartography/`: `CartographyInput`, `CartographyContractOutput`, Pydantic tools (`ConceptSearchTool`, `ExactSearchTool`, `DatasetBrowseTool`, `InspectSpecsTool`), agentic task.
  - `llm_contracts/hypothesis/`: `HypothesisInput`, `HypothesisFormulationOutput`, `ResearchHypothesisBatchOutput`, prompts, tasks.
  - `llm_contracts/generation/`: `AlphaGenerationInput`, `GeneratedAlphaBatchOutput`, prompts, task.
  - `llm_contracts/synthesis/`: `ResearchSynthesisInput`, `ResearchIdeaOutput`, `SynthesisReflectionOutput`, prompts, tasks.

### 2.2. Bảo toàn Tương thích Ngược cho Domain Models
Các class trong `domain/models.py` được re-export alias trực tiếp từ `llm_contracts` để không phá vỡ bất kỳ điểm gọi nào đang phụ thuộc, đồng thời chuyển định nghĩa gốc về đúng tầng transport.

### 2.3. Chuẩn hóa `OpenAICompatibleClient` & `LLMClientProtocol`
- Mở rộng client hỗ trợ `chat_turn(messages, tools, temperature)` trả về `StepResult` có cấu trúc.
- Xóa bỏ hoàn toàn mã kiểm tra `is_mock_obj` trong `analysis.py` và các khối `try...except TypeError` bừa bãi.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:** Type safety 100% hai đầu (Input và Output), kiểm soát chặt chẽ schema tool calls, loại bỏ triệt để nợ kỹ thuật và code introspection phòng thủ giả tạo.
- **Rủi ro:** Khi chuyển đổi các mock client trong tests, nếu mock không trả về model đúng type hoặc không khớp signature thì test có thể fail.
- **Biện pháp giảm thiểu:** Re-export alias backward-compatible đầy đủ; hỗ trợ fallback linh hoạt trong `BaseLLMTask` và giữ tương thích hoàn toàn với các contract hiện có.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. Package `src/brain_research/llm_contracts/` được khởi tạo đầy đủ với các base abstractions và 6 domain task modules.
2. Tất cả các tool của `DataCartographerAgent` chuyển đổi sang `BaseTool` với `args_schema` Pydantic.
3. Không còn bất kỳ đoạn mã kiểm tra `is_mock_obj` nào trong `src/brain_research/application/analysis.py`.
4. Cú pháp và kiểu dữ liệu: `uv run python -m compileall -q src tests main.py` đạt exit code 0; `uv run ruff check src tests main.py` sạch 100%.
5. Toàn bộ test suite liên quan đến LLM và toàn dự án (`uv run pytest tests/unit -m "not slow" -q`) pass.
