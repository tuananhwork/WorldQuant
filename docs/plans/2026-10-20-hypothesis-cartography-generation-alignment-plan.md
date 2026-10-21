# Kế hoạch Triển khai: Đồng Bộ Hóa Ngữ Nghĩa Toàn Diện Giữa Sinh Giả Thuyết, Bản Đồ Dữ Liệu và Tạo Biểu Thức Alpha

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-10-20  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Kết quả Xác minh:**
- `uv run ruff check .`: PASS (0 errors)
- `uv run mypy src/brain_research main.py`: PASS (159 files checked, 0 errors)
- `uv run pytest tests/unit/test_generation_polarity_and_concept_mapping.py`: PASS (5 passed)
- `uv run pytest tests/unit/test_cartographer_*.py tests/unit/test_cartography_*.py tests/unit/test_data_cartographer_*.py`: PASS (34 passed)
- `uv run pytest tests/unit/test_generation_request_dto.py tests/unit/test_hypothesis_*.py`: PASS (41 passed)
**Mục tiêu:** Khắc phục triệt để 4 điểm lệch pha ngữ nghĩa và kỹ thuật giữa `hypothesis_agent`, `data_cartographer_agent` và `expression_agent` được phát hiện qua kiểm toán Trace `41f9f50c397b7818b44e7b017f8a788d`:
1. Bổ sung `concept_mappings` có cấu trúc vào `AlphaGenerationInput` để bảo toàn quan hệ toán học giữa các biến đơn vị.
2. Bổ sung `expected_direction` vào `AlphaGenerationInput` và tiêm chỉ thị Trade Polarity Directive tường minh vào Prompt Generator.
3. Khóa chốt chặn `[GUARD:UNIVERSE_PARITY]` để đồng bộ 100% không gian cổ phiếu (Universe) giữa giả thuyết và runtime simulation.
4. Thiết lập `[GUARD:CONCENTRATION]` nhận diện dữ liệu thưa (`is_sparse`) và ngăn chặn bẫy sập tỷ trọng danh mục.

**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/LLM_SCHEMA_RULES.md`
- `docs/dev_rules/CODEBASE_DESIGN_RULES.md`
- `docs/dev_rules/CODE_COMMENT_AND_GRAPH_RULES.md`
- `docs/dev_rules/TESTING_RULES.md`
- `docs/decisions/165-catalog-first-grounding-and-structural-slot-datafield-selection.md`
- `docs/decisions/181-autonomous-data-cartographer-agent.md`
- `docs/decisions/182-pure-llm-datafield-sovereignty.md`
- `docs/decisions/202-enforce-concept-coverage-and-factor-interaction-architectures.md`
- `docs/decisions/206-flow-datafield-mismatch-and-factor-interaction-remediation.md`

**Phạm vi tác động:**
- `src/brain_research/llm_contracts/generation/schemas.py`
- `src/brain_research/llm_contracts/generation/prompts.py`
- `src/brain_research/application/generation/models.py`
- `src/brain_research/application/generation/generator.py`
- `src/brain_research/graph/nodes/expression_nodes.py`
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `src/brain_research/application/hypothesis_planning.py`
- `src/brain_research/llm_contracts/cartography/schemas.py`
- `tests/unit/test_generation_polarity_and_concept_mapping.py`

---

## 1. Giai đoạn 1: Nâng cấp Typed Contracts & Generator Prompt (F1 & F2)

### 1.1. Schema `AlphaGenerationInput` (`src/brain_research/llm_contracts/generation/schemas.py`)
- Thêm trường `expected_direction: Literal["POSITIVE", "NEGATIVE", "NEUTRAL"] = "POSITIVE"`.
- Thêm trường `concept_mappings: dict[str, list[str]] = Field(default_factory=dict)`.

### 1.2. Prompt Builder `build_generation_user_prompt` (`src/brain_research/llm_contracts/generation/prompts.py`)
- Hiển thị khối `concept_to_field_mapping` có cấu trúc trong context JSON gửi tới LLM.
- Bổ sung chỉ thị `TRADE POLARITY CONVENTION` dựa trên `expected_direction` (chuẩn hóa 100% tiếng Anh kỹ thuật, không sample alpha).

### 1.3. Pipeline & DTO Wiring (`generator.py` & `expression_nodes.py`)
- Trích xuất `expected_direction` và `concept_mappings` từ `DataCartographyContract` / `ResearchHypothesis` và truyền vào `GenerationRequest` -> `AlphaGenerationInput`.

---

## 2. Giai đoạn 2: Universe Parity Guard (F3)

### 2.1. Thắt chặt Prompt của `hypothesis_agent` (`src/brain_research/graph/nodes/hypothesis_nodes.py`)
- Ép buộc `MANDATORY UNIVERSE: The research is strictly scoped to {prompt_target_univ}`.

### 2.2. Kiểm tra và Chuẩn hóa Trong `hypothesis_planning.py`
- Bổ sung logic `[GUARD:UNIVERSE_PARITY]` trong `normalize_hypothesis_formulation`: nếu văn bản giả thuyết nhắc đến universe mâu thuẫn với runtime universe, tự động chuẩn hóa về đúng runtime universe.

---

## 3. Giai đoạn 3: Chống Sập Tỷ Trọng Cho Dữ Liệu Thưa (F4)

### 3.1. Cờ `is_sparse` trong `FieldSpecification`
- Khai báo `is_sparse: bool = False` trong `FieldSpecification`.
- Đánh dấu `is_sparse = True` nếu `coverage < 0.70` (hoặc cadence thưa/dữ liệu dạng sự kiện).

### 3.2. Chỉ thị `[GUARD:CONCENTRATION]` trong `AlphaGenerator`
- Nếu phát hiện 2 trường trở lên có cờ `is_sparse`, tự động tiêm `SPARSITY & ANTI-CONCENTRATION DIRECTIVE`: cấm nhân chéo hai phân vị thưa (`multiply(group_rank, group_rank)`), bắt buộc dùng `add` hoặc `subtract` để bảo toàn số lượng cổ phiếu (breadth >= 300 stocks).

---

## 4. Giai đoạn 4: Kiểm Thử Đơn Vị (TDD) & Xác Minh Toàn Diện

- Xây dựng file test `tests/unit/test_generation_polarity_and_concept_mapping.py` tuân thủ `TESTING_RULES.md`:
  - Black-box test qua `AlphaGenerator.generate(GenerationRequest)`.
  - Kiểm tra semantic invariants của prompt JSON payload và polarity directives.
  - Kiểm tra `[GUARD:UNIVERSE_PARITY]` và `[GUARD:CONCENTRATION]`.
- Chạy toàn bộ kiểm tra chất lượng mã:
  - `uv run ruff check .`
  - `uv run mypy src/brain_research main.py`
  - `uv run pytest tests/unit/test_generation_polarity_and_concept_mapping.py`
