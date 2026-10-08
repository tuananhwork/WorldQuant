# Kế hoạch Triển khai: Tái cấu trúc Toàn diện Tầng Schema LLM (LLM Contracts Layer)

**Trạng thái:** IN_PROGRESS  
**Ngày cập nhật:** 2026-10-08  
**Tác giả / Agent:** Lead Architect / DeepSeek Harness  
**Mục tiêu:** Thực hiện tái cấu trúc kiến trúc quản lý LLM Schema, chuyển dịch toàn bộ các tương tác LLM sang mô hình Typed Executable Contracts (`src/brain_research/llm_contracts/`), chuẩn hóa Pydantic Tools và dọn sạch các thủ thuật mock khỏi code production.  
**Nguồn tham chiếu:**
- `docs/decisions/197-llm-contracts-and-schema-architecture.md`
- `docs/dev_rules/LLM_SCHEMA_RULES.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

---

## 1. Phạm vi & Giả định (Scope & Assumptions)

### 1.1. Phạm vi (Scope)
- **Core Abstractions:** Tạo `src/brain_research/llm_contracts/base.py`, `tools/base.py`, `base_agentic.py`, `registry.py`.
- **Domain Tasks:**
  - `llm_contracts/strategist/`: Refactor `AlphaStrategist` và `_research_decision`.
  - `llm_contracts/refinement/`: Refactor `AlphaModeler` (`refine_alpha_with_llm` và `repair_syntax_with_llm`).
  - `llm_contracts/cartography/`: Refactor `DataCartographerAgent` sang Pydantic-driven tools và `BaseAgenticTask`.
  - `llm_contracts/hypothesis/`: Refactor `hypothesis_nodes.py` (`_formulate_llm_hypothesis` và `_pivot_llm_hypothesis`).
  - `llm_contracts/generation/`: Refactor `AlphaGenerator` (`generate_candidates`).
  - `llm_contracts/synthesis/`: Refactor `ResearchSynthesisService` và `FindingSynthesizer`.
- **Client Protocol & Cleanup:**
  - Bổ sung `chat_turn` vào `OpenAICompatibleClient`.
  - Dọn sạch các đoạn introspection `is_mock_obj` trong `analysis.py`.
  - Giữ backward-compatible aliases trong `domain/models.py`.

### 1.2. Giả định (Assumptions)
- Không làm thay đổi kết quả thuật toán sinh alpha hay phá vỡ các hợp đồng LangGraph state hiện có.
- Mọi mô hình Pydantic chuyển vị trí đều có alias tương đương tại vị trí cũ.
- Unit tests vẫn chạy độc lập và không yêu cầu kết nối mạng hay external API key.

---

## 2. Các giai đoạn triển khai (Phased Implementation)

### Giai đoạn 1: Xây dựng nền tảng Abstraction (`llm_contracts/core`)
- Viết test cho `BaseLLMTask`, `BaseTool`, `BaseAgenticTask`.
- Triển khai `StrictContractModel`, `LLMClientProtocol`, `StepResult`.

### Giai đoạn 2: Triển khai các Domain Modules & Pydantic Tools
- `llm_contracts/strategist/`: Schemas, Prompts, Task.
- `llm_contracts/refinement/`: Schemas, Prompts, Tasks.
- `llm_contracts/cartography/`: Schemas, Tools (`ConceptSearchTool`, `ExactSearchTool`, `DatasetBrowseTool`, `InspectSpecsTool`), Agentic Task.
- `llm_contracts/hypothesis/`: Schemas, Prompts, Tasks.
- `llm_contracts/generation/`: Schemas, Prompts, Task.
- `llm_contracts/synthesis/`: Schemas, Prompts, Tasks.

### Giai đoạn 3: Nâng cấp Client & Tích hợp vào Agents / Graph Nodes
- Cập nhật `OpenAICompatibleClient` hỗ trợ `chat_turn`.
- Nối `AlphaStrategist`, `AlphaModeler`, `DataCartographerAgent`, `AlphaGenerator`, `hypothesis_nodes.py` vào các task mới.
- Dọn dẹp introspection code trong `analysis.py`.

### Giai đoạn 4: Kiểm thử, Khử lỗi & Nghiệm thu
- Chạy `compileall`, `ruff`, `mypy`.
- Chạy toàn bộ pytest suite, kiểm chứng coverage >= 80%.

---

## 3. Tiêu chí Dừng & Điều kiện Rollback (Stop & Rollback Conditions)
- Dừng ngay nếu phát hiện regression làm gãy các luồng mô phỏng, AST validation hay evaluation logic cốt lõi.
- Rollback về commit trước nếu nảy sinh circular dependency giữa `llm_contracts` và `domain`.
