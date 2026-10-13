# Quyết định Kiến trúc 205: Tái Cấu Trúc Toàn Diện LLM Schema, Xóa Bỏ Prompt Bypass và Tối Ưu Hóa Chi Phí Token

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-09  
**Tác giả / Agent:** Codex / Claude  
**Mục tiêu:** Chuẩn hóa toàn bộ 7 LLM nodes theo đúng `LLM_SCHEMA_RULES.md` và `LLM_PROMPT_RULES.md`: loại bỏ prompt bypass (`custom_*_prompt`, `system/user_prompt` nhồi trong input), kích hoạt lại các executable task classes, xử lý sự cố bùng nổ 31.000 tokens tại node `analyze`, loại bỏ xung đột phản tư giữa `analyze` và `research_decision`, bổ sung metadata chữ ký toán tử cùng tần số dữ liệu cho Modeler.  
**Nguồn tham chiếu:**
- `docs/plans/2026-10-09-llm-contracts-and-schema-architecture-remediation.md`
- `docs/dev_rules/LLM_SCHEMA_RULES.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/decisions/197-llm-contracts-and-schema-architecture.md`
- `docs/decisions/204-remediate-research-loop-bottlenecks-and-trace-4e21340b.md`
**Phạm vi tác động:**
- `src/brain_research/llm_contracts/`
- `src/brain_research/application/generation/`
- `src/brain_research/application/analysis.py`
- `src/brain_research/agents/alpha/modeler.py`
- `src/brain_research/agents/alpha/strategist.py`
- `src/brain_research/graph/nodes/`

---

## 1. Bối Cảnh & Vấn Đề Thực Tế (Context & Problem Statement)

Đối chứng từ trace thực tế `6235cc398f948e0e8c1ddc27bc5af1db` trên Langfuse (Run ID: `run-63cb51bf-9e31-4d12-9404-f62c91cbeeae`, iteration-4 & iteration-5) phát hiện 5 điểm nghẽn kiến trúc nghiêm trọng:

1. **Bùng nổ token tại Node Analyze (31.000 tokens / 125.555 ký tự):**
   Observation `fda77e82fb150d18` (`llm:finding_synthesis_reflection`) serialize toàn bộ raw object của 5 `Experiment` gần nhất qua `exp.model_dump(mode="json")`, làm tăng chi phí token và độ trễ vòng lặp gấp nhiều lần giới hạn cho phép.
2. **Xung đột suy luận giữa 2 Node chạy liền kề:**
   Node `analyze` (Obs `fda77e82fb150d18`) kết luận giả thuyết thất bại hoàn toàn (confidence 0.15), nhưng ngay sau đó node `research_decision` (Obs `7d22ef6040c84933`) lại khẳng định tín hiệu tốt và chọn `ORTHOGONAL_PIVOT`. Hai node cùng dùng tên task `finding_synthesis_reflection`, gây mâu thuẫn nhận định kinh tế và lãng phí 1 LLM turn.
3. **Bypass Typed Contract bằng Prompt thô:**
   `HypothesisInput` và `AlphaGenerationInput` nhận chuỗi tự ghép `custom_*_prompt` và `system_prompt/user_prompt`, làm tê liệt hoàn toàn các trường dữ liệu định kiểu của Input Schema.
4. **Bỏ rơi Task Layer & Duy trì Mock Leakage:**
   `generator.py`, `modeler.py`, và `research_synthesis.py` tự gọi `complete_json()` trực tiếp, bỏ rơi các class Task (`AlphaGenerationTask`, `AlphaRefinementTask`, `SyntaxRepairTask`) và duy trì các khối `try...except TypeError` (vi phạm Rule 5 của `LLM_SCHEMA_RULES.md`).
5. **Thiếu Operator Signatures & Cadence Metadata:**
   Modeler viết sai arity của `trade_when` (thiếu tham số exit) vì `RefinementInput` chỉ truyền danh sách tên toán tử dạng chuỗi phẳng mà không có chữ ký đối số.

---

## 2. Quyết Định Kiến Trúc (Architectural Decision)

### 2.1. Nén Token và Tách Bạch Ranh Giới Analyze vs Strategist
1. Bổ sung `CompactExperimentSignal(StrictContractModel)` trong `synthesis/schemas.py`: chỉ giữ 5 trường (`experiment_id`, `expression`, `sharpe`, `fitness`, `failed_checks`).
2. Cập nhật `FindingReflectionInput` nhận `experiments: list[CompactExperimentSignal]`, trần prompt dưới 2.000 ký tự.
3. Node `analyze` đóng vai trò phân tích định lượng tất định; toàn bộ việc phản tư định tính và ra quyết định chiến lược tập trung vào `StrategistDecisionTask`. Đổi tên task của Strategist thành `llm:strategist_decision`.

### 2.2. Xóa Bỏ Prompt Bypass & Chuẩn Hóa Input/Output Schemas
1. Xóa bỏ `custom_system_prompt` và `custom_user_prompt` trong `HypothesisInput`. Đưa logic ghép prompt vào `HypothesisBatchTask.build_user_prompt()`.
2. Tạo mới `src/brain_research/llm_contracts/generation/prompts.py` tuân thủ 100% `LLM_PROMPT_RULES.md`.
3. Tái cấu trúc `AlphaGenerationInput` nhận dữ liệu định kiểu (`hypothesis_statement`, `candidate_fields`, `allowed_operators`, `grouping_fields`, `reflection_directives`).
4. Xóa bỏ `lineage_id`, `context_snapshot_hash` khỏi output schemas của `HypothesisFormulation` và `GeneratedAlphaBatch` (hệ thống tự gán tất định). Xóa bỏ `rationale: Any`.

### 2.3. Bắt Buộc Sử Dụng Task Layer & Xóa Bỏ Mock Leakage
1. `generator.py` bắt buộc gọi qua `AlphaGenerationTask().execute_with_reprompt()`.
2. `modeler.py` bắt buộc gọi qua `AlphaRefinementTask().execute()` và `SyntaxRepairTask().execute()`.
3. Xóa bỏ toàn bộ các khối `try...except TypeError` bọc quanh `complete_json` trong code production.

### 2.4. Bổ Sung Operator Signatures & Cadence Metadata cho Modeler
1. `RefinementInput` bổ sung:
   - `forbidden_motifs: list[str]`
   - `operator_signatures: dict[str, str]` (ví dụ arity và hướng dẫn cho `trade_when`, `ts_decay_linear`...)
   - `field_cadences: dict[str, str]` (phân định rõ trường quý vs trường ngày).

---

## 3. Tác Động Hệ Thống & Rủi Ro (Impact & Risks)

- **Tích cực:** Giảm hơn 95% token tại node Analyze (từ 31.000 tokens xuống dưới 1.000 tokens); xóa bỏ xung đột suy luận; 100% lệnh gọi LLM tuân thủ Typed Contract và Re-prompt loop.
- **Rủi ro:** Một số unit test cũ mock thiếu tham số có thể fail -> Khắc phục: Sửa mock test theo đúng giao diện `LLMClientProtocol`, không thỏa hiệp code production.

---

## 4. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

- [ ] Prompt của `analyze` node không vượt quá 3.000 ký tự.
- [ ] Hoàn toàn không còn trường `custom_system_prompt`, `custom_user_prompt`, `system_prompt`, `user_prompt` trong các Input Model của `llm_contracts`.
- [ ] Các class `AlphaGenerationTask`, `AlphaRefinementTask`, `SyntaxRepairTask` được gọi trực tiếp trong `generator.py` và `modeler.py`.
- [ ] Không còn khối `try...except TypeError` bọc quanh `complete_json` trong `generator.py` và `modeler.py`.
- [ ] `RefinementInput` mang đầy đủ `operator_signatures` và `forbidden_motifs`.
- [ ] Bổ sung các unit test chuyên biệt và toàn bộ test suites pass xanh.
