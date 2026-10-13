# Kế Hoạch Triển Khai: Tái Cấu Trúc Toàn Diện LLM Schema, Xóa Bỏ Prompt Bypass và Tối Ưu Hóa Chi Phí Token (ADR-205)

**Trạng thái:** PROPOSED  
**Ngày tạo:** 2026-10-09  
**Mục tiêu:** Chuẩn hóa toàn bộ 7 LLM nodes theo đúng `LLM_SCHEMA_RULES.md` và `LLM_PROMPT_RULES.md`: xóa bỏ hoàn toàn prompt bypass (`custom_*_prompt`, `system/user_prompt` nhồi trong input), kích hoạt lại các executable task classes, khắc phục sự cố bùng nổ 31.000 tokens tại node `analyze`, loại bỏ xung đột phản tư giữa `analyze` và `research_decision`, và bổ sung metadata chữ ký toán tử cùng tần số dữ liệu (cadence) cho Modeler.  
**Trace đối chứng:** `6235cc398f948e0e8c1ddc27bc5af1db` (Run ID: `run-63cb51bf-9e31-4d12-9404-f62c91cbeeae`)  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_SCHEMA_RULES.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/197-llm-contracts-and-schema-architecture.md`
- `docs/decisions/204-remediate-research-loop-bottlenecks-and-trace-4e21340b.md`

---

## 1. Bối Cảnh & Các Vấn Đề Cốt Lõi Từ Trace Thực Tế

Đối chứng từ trace thực tế `6235cc398f948e0e8c1ddc27bc5af1db` trên Langfuse cho thấy 5 điểm nghẽn nghiêm trọng:
1. **Bùng nổ token tại Node Analyze:** Observation `fda77e82fb150d18` tiêu tốn **125.555 ký tự (~31.000 tokens)** do `model_dump()` toàn bộ 5 đối tượng `Experiment` quá khứ vào prompt.
2. **Xung đột nhận định giữa 2 node liên tiếp:** Node `analyze` (Obs `fda77e82fb150d18`) kết luận giả thuyết thất bại hoàn toàn (confidence 0.15), nhưng 12 giây sau node `research_decision` (Obs `7d22ef6040c84933`) lại khẳng định tín hiệu tốt và chọn `ORTHOGONAL_PIVOT`, lãng phí 1 LLM turn và gây mâu thuẫn bộ nhớ.
3. **Bypass Typed Contract:** Các node `hypothesis_agent` và `expression_agent` truyền chuỗi prompt tự ghép thô vào `custom_*_prompt` và `system_prompt/user_prompt`, làm vô hiệu hóa các trường dữ liệu định kiểu của Input Schema.
4. **Bỏ rơi Task Layer:** `generator.py`, `modeler.py`, và `research_synthesis.py` tự gọi `complete_json()` trực tiếp, bỏ rơi các class Task (`AlphaGenerationTask`, `AlphaRefinementTask`, `SyntaxRepairTask`, `ResearchIdeaSynthesisTask`) và duy trì các khối `try...except TypeError` (mock leakage vi phạm Rule 5).
5. **Thiếu Operator Signatures & Cadence Metadata:** Modeler viết sai arity của `trade_when` vì `RefinementInput` chỉ truyền danh sách tên toán tử dạng chuỗi phẳng mà không có chữ ký đối số, buộc phải tốn thêm lượt gọi `SyntaxRepairTask`.

---

## 2. Kiến Trúc Luồng Sau Tái Cấu Trúc (Target Flow)

```
  Evaluate Node
       │
       ▼
 [Analyze Node] ────────────────► Pure Deterministic Attribution & Risk Diagnostics (NO LLM CALL)
       │                         (Tiết kiệm 31.000 tokens context cho mỗi vòng lặp)
       ▼
 [Strategist Decision Node] ─────► 1 LLM Turn Duy Nhất: Chẩn đoán định tính + Quyết định hướng đi
       │                         Task: StrategistDecisionTask (name: llm:strategist_decision)
       ▼ [DEEP_REFINE / ORTHOGONAL_PIVOT]
 [Modeler Refinement Node] ──────► Task: AlphaRefinementTask (Được gọi trực tiếp từ modeler.py)
                                  Input: Nhận Directive, Forbidden Motifs, và Operator Arity Signatures
```

---

## 3. Kế Hoạch Triển Khai Chi Tiết (4 Giai Đoạn)

### Giai đoạn 1: Khắc Phục Khẩn Cấp Bùng Nổ Token tại `Analyze` & Phân Định Luồng
- **File tác động:**
  - `src/brain_research/llm_contracts/synthesis/schemas.py`
  - `src/brain_research/llm_contracts/synthesis/prompts.py`
  - `src/brain_research/application/analysis.py`
  - `src/brain_research/graph/nodes/evaluation_nodes.py`
  - `src/brain_research/llm_contracts/strategist/task.py`
- **Các bước thực hiện:**
  1. Thêm schema định kiểu nhẹ `CompactExperimentSignal(StrictContractModel)` trong `synthesis/schemas.py`:
     - `experiment_id: str`
     - `expression: str`
     - `sharpe: float`
     - `fitness: float`
     - `failed_checks: list[str]`
  2. Cập nhật `FindingReflectionInput`: thay `experiments: list[Any]` bằng `experiments: list[CompactExperimentSignal]`.
  3. Cắt tỉa `build_finding_reflection_user_prompt` trong `synthesis/prompts.py`: chỉ lấy top 3 experiments tóm tắt, trần tối đa 2.000 ký tự.
  4. Đổi `task_name` trong `src/brain_research/llm_contracts/strategist/task.py` từ `"finding_synthesis_reflection"` thành `"strategist_reflection_decision"` để phân tách rõ ràng với `synthesis/task.py`.
  5. Đưa `analyze` node về chế độ ưu tiên phân tích tất định; khi gọi LLM reflection chỉ dùng payload đã nén gọn.

### Giai đoạn 2: Dọn Dẹp Schemas & Loại Bỏ Prompt Bypass
- **File tác động:**
  - `src/brain_research/llm_contracts/hypothesis/schemas.py`
  - `src/brain_research/llm_contracts/hypothesis/prompts.py`
  - `src/brain_research/llm_contracts/hypothesis/task.py`
  - `src/brain_research/graph/nodes/hypothesis_nodes.py`
  - `src/brain_research/llm_contracts/generation/schemas.py`
  - `src/brain_research/llm_contracts/generation/prompts.py` (Tạo mới)
  - `src/brain_research/llm_contracts/generation/task.py`
  - `src/brain_research/application/generation/generator.py`
- **Các bước thực hiện:**
  1. Trong `HypothesisFormulation`:
     - Xóa các trường hash hệ thống: `lineage_id`, `context_snapshot_hash` khỏi Output schema của LLM.
     - Hợp nhất `target_field_descriptions` vào `target_data_descriptions`.
     - Bổ sung `target_atomic_concepts: list[str]`.
  2. Trong `HypothesisInput`:
     - Xóa `custom_system_prompt` và `custom_user_prompt`.
     - Chuyển toàn bộ logic ghép prompt từ `hypothesis_nodes.py` vào `HypothesisBatchTask.build_user_prompt()` và `HYPOTHESIS_SYSTEM_PROMPT`.
     - Cập nhật `hypothesis_nodes.py` truyền dữ liệu có cấu trúc vào `HypothesisInput`.
  3. Trong `generation/`:
     - Tạo mới `src/brain_research/llm_contracts/generation/prompts.py` tuân thủ 100% `LLM_PROMPT_RULES.md`.
     - Tái cấu trúc `AlphaGenerationInput`: Xóa `system_prompt`, `user_prompt`. Nhận trực tiếp: `hypothesis_statement`, `candidate_fields: list[str]`, `allowed_operators: list[str]`, `grouping_fields: list[str]`, `prior_experiments: list[dict]`, `reflection_directives: list[str]`.
     - Cập nhật `GeneratedAlphaBatch`: Kích hoạt sử dụng `candidates: list[GeneratedCandidate]` (hoặc giữ `expressions: list[str]` nhưng xóa bỏ `rationale: Any`, `lineage_id`, `context_snapshot_hash`).

### Giai đoạn 3: Tích Hợp Task Layer & Xóa Bỏ Mock Leakage
- **File tác động:**
  - `src/brain_research/application/generation/generator.py`
  - `src/brain_research/agents/alpha/modeler.py`
  - `src/brain_research/application/research_synthesis.py`
  - `src/brain_research/llm_contracts/refinement/schemas.py`
  - `src/brain_research/llm_contracts/refinement/prompts.py`
  - `src/brain_research/llm_contracts/refinement/task.py`
- **Các bước thực hiện:**
  1. Cập nhật `RefinementInput`:
     - Bổ sung `forbidden_motifs: list[str]` nhận trực tiếp từ Strategist.
     - Bổ sung `operator_signatures: dict[str, str]` (ví dụ arity và hướng dẫn cú pháp cho `trade_when`, `ts_decay_linear`...) để Modeler không sinh sai cú pháp.
     - Bổ sung `field_cadences: dict[str, str]` (ví dụ `cash_flow_from_operations: quarterly`, `volume: daily`).
  2. Cập nhật `AlphaModeler` (`modeler.py`):
     - Thay thế các lệnh gọi `complete_json()` trực tiếp tại dòng 793 và 1310 bằng `AlphaRefinementTask().execute()`.
     - Thay thế lệnh gọi sửa cú pháp tại dòng 897 và 1414 bằng `SyntaxRepairTask().execute()`.
     - Xóa bỏ các khối `try...except TypeError` và kiểm tra mock rác.
  3. Cập nhật `AlphaGenerator` (`generator.py`):
     - Thay thế lệnh gọi `self.client.complete_json()` tại dòng 1069 và 1125 bằng `AlphaGenerationTask().execute_with_reprompt()`.
  4. Cập nhật `PureLLMResearchGenerator` (`research_synthesis.py`):
     - Gọi thông qua `ResearchIdeaSynthesisTask().execute()`.

### Giai đoạn 4: Dọn Dẹp Schema Di Sản & Xác Thực Kiểm Thử Toàn Diện
- **File tác động:**
  - `src/brain_research/application/context_compiler.py` (Xóa bỏ/đánh dấu deprecate `ThematicDatafieldSelection`)
  - `tests/unit/` (Cập nhật và bổ sung test suites)
- **Các bước thực hiện:**
  1. Dọn dẹp schema mồ côi `ThematicDatafieldSelection` trong `context_compiler.py:898`.
  2. Viết unit test mới:
     - `test_analyze_prompt_token_compression.py`: Kiểm chứng prompt của analyze không bao giờ vượt quá 3.000 ký tự.
     - `test_generation_task_direct_invocation.py`: Kiểm chứng generator và modeler gọi qua task layer, không bypass.
     - `test_refinement_operator_signatures.py`: Kiểm chứng `RefinementInput` mang chữ ký toán tử và ngăn ngừa lỗi arity của `trade_when`.
  3. Chạy toàn bộ test suites hiện có để bảo đảm 100% regression pass:
     `uv run pytest tests/unit -m "not slow" -q`
     `uv run ruff check src tests`
     `uv run mypy src/brain_research`

---

## 4. Quản Lý Rủi Ro & Biện Pháp Giảm Thiểu

| Rủi ro | Mức độ | Biện pháp giảm thiểu |
| :--- | :---: | :--- |
| Mock test cũ bị gãy do mock `complete_json` thiếu tham số mới | Cao | Cập nhật mocks trong `tests/unit/` tuân thủ đúng signature của `LLMClientProtocol`, không viết code production để chiều theo mock lỗi. |
| LLM phản hồi không đúng `GeneratedCandidate` nếu đổi cấu trúc | Trung bình | Duy trì `expressions: list[str]` tương thích ngược bên cạnh `candidates`, dùng validator linh hoạt ở tầng schema. |
| Prompt của generator thay đổi gây ảnh hưởng đến tỷ lệ pass AST | Thấp | Kiểm tra qua `execute_with_reprompt` với trần 2 lần reprompt tự động khi AST thất bại. |

---

## 5. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. [ ] Prompt của `analyze` node giảm từ **125.555 ký tự xuống dưới 3.000 ký tự** (giảm >97% kích thước context).
2. [ ] Hoàn toàn không còn trường `custom_system_prompt`, `custom_user_prompt`, `system_prompt`, `user_prompt` trong các Input Model của `llm_contracts`.
3. [ ] Các class `AlphaGenerationTask`, `AlphaRefinementTask`, `SyntaxRepairTask` được gọi trực tiếp trong code production (`generator.py`, `modeler.py`).
4. [ ] Không còn khối `try...except TypeError` bọc quanh `complete_json` trong `generator.py` và `modeler.py`.
5. [ ] `RefinementInput` truyền đầy đủ `operator_signatures` và `forbidden_motifs`.
6. [ ] Tạo ADR-205 tại `docs/decisions/205-llm-schema-streamlining-and-token-efficiency-remediation.md` và index vào `docs/decisions/README.md`.
7. [ ] Toàn bộ unit tests, linter ruff và type checking mypy pass sạch sẽ.
