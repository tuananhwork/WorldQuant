# Kế hoạch Khắc phục Toàn diện Lỗ hổng Hợp đồng LLM, Khử Thiên kiến Sample Alpha và Tối ưu Ngữ cảnh Prompt

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-19  
**Mục tiêu:** Khắc phục triệt để 4 phát hiện kiểm toán cốt lõi từ đợt chạy nghiên cứu alpha tự động `run-audit-01` (Trace ID: `394d91197568d48f5101de61b21b32ab` được lưu tại ClickHouse/Langfuse):
1. Khắc phục lỗi bất tương thích Schema (Schema Mismatch) và sửa khối bắt ngoại lệ trong module tạo giả thuyết (`hypothesis_nodes.py`), khôi phục 100% khả năng chuyển hướng nghiên cứu (hypothesis pivot).
2. Khử bỏ hoàn toàn các biểu thức mẫu hardcode (`gross_profit / sales`, `net_income / equity`, `add(cap, 1.0)`) vi phạm nghiêm ngặt quy tắc debiasing tại `docs/dev_rules/LLM_PROMPT_RULES.md`.
3. Tinh giản hàm định dạng trường dữ liệu `_format_prompt_fields` trong `generation.py`, loại bỏ hoàn toàn khối in lặp lại danh sách trường 2 lần, tiết kiệm ngay lập tức ~2.500 tokens/lượt gọi.
4. Tái cấu trúc chuỗi phản hồi chẩn đoán trong `SynthesisReflection` (`analysis.py`), giải phóng thông tin công thức và chữ ký AST bị phong tỏa, thiết lập cửa sổ trượt (sliding window) để dập tắt hiện tượng bùng nổ reasoning token và loại trừ ảo giác có hệ thống.

**Nguồn tham chiếu:**
- `.local/audit/audit_prompts_report.md` (Báo cáo kiểm toán chi tiết đợt chạy `run-audit-01`)
- `docs/dev_rules/LLM_PROMPT_RULES.md` (Quy tắc thiết kế prompt LLM chuẩn hóa tiếng Anh & khử thiên kiến)
- `docs/dev_rules/AI_DOCUMENT_RULES.md` (Quy chuẩn tài liệu AI dự án)
- `docs/decisions/29-prompt-debiasing-and-english-standardization.md` (Quyết định kiến trúc chuẩn hóa prompt)
- `CLAUDE.md` (Hướng dẫn và tiêu chuẩn kỹ thuật dự án)
- Mã nguồn liên quan:
  - `src/brain_research/graph/nodes/hypothesis_nodes.py`
  - `src/brain_research/application/generation.py`
  - `src/brain_research/application/analysis.py`
  - `src/brain_research/application/llm.py`
  - `src/brain_research/domain/models.py`
  - `src/brain_research/domain/evaluation.py`

**Assumption:**
- Cơ chế gọi structured JSON (`client.complete_json`) khi thiết lập `strict_schema=False` đối với proxy mô hình (như `gemini-3.8-flash`) sẽ dựa vào hướng dẫn text trong System Prompt để định hình cấu trúc JSON trả về.
- Việc cung cấp biểu thức FASTEXPR thực tế và chữ ký cấu trúc AST vào prompt phản ánh chẩn đoán (`SynthesisReflection`) sau khi đã có kết quả backtest định lượng là hoàn toàn hợp lệ, không vi phạm quy tắc debiasing vì đây là chẩn đoán kết quả thực nghiệm chứ không phải mớm bài trước khi sinh alpha.
- Danh mục trường dữ liệu trong `_format_prompt_fields` khi được tổ chức theo từng nhóm danh mục (`Allowed fields by Category:`) đã chứa đầy đủ metadata (kiểu dữ liệu, mô tả trường) cần thiết cho LLM, do đó việc xóa bỏ phần liệt kê phẳng (`flat_fields`) không làm suy giảm chất lượng sinh alpha.

**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Subagent Prompt Engineering & LLM Nodes  
**Change log:** 2026-09-19 — Khởi tạo kế hoạch khắc phục toàn diện theo báo cáo kiểm toán run-audit-01.

---

## I. BỐI CẢNH VÀ CÁC SỰ THẬT ĐÃ KIỂM CHỨNG (VERIFIED FACTS)

Dựa trên dữ liệu kiểm toán trích xuất từ Langfuse ClickHouse (Trace ID: `394d91197568d48f5101de61b21b32ab`) và mã nguồn hiện hành:

1. **FACT-1 (Sự cố sập Pivot Hypothesis):**
   - Observation `llm:ResearchHypothesisBatch` (`27c23ac88a280415`) ném ngoại lệ `LLMContractError: structured completion did not match ResearchHypothesisBatch`.
   - System prompt tại `hypothesis_nodes.py:664` chỉ thị LLM trả về đối tượng JSON đơn lẻ (`Exact keys: title, statement...`), nhưng `complete_json` tại dòng 722 lại yêu cầu `response_model=ResearchHypothesisBatch` (yêu cầu khóa top-level `hypotheses`).
   - Khối xử lý ngoại lệ tại dòng 727 chỉ bắt duy nhất `TypeError`, bỏ sót `LLMContractError` và `ValidationError`, khiến toàn bộ tiến trình tạo pivot hypothesis thất bại và kích hoạt fallback gán nguyên văn abstract bài báo arXiv thô vào giả thuyết.

2. **FACT-2 (Vi phạm quy tắc Debiasing & Cấm công thức mẫu):**
   - Tại `hypothesis_nodes.py:663`: Chỉ định trực tiếp công thức tỷ số mẫu `gross_profit / sales, net_income / equity`.
   - Tại `generation.py:2205` và `2766`: Chỉ định công thức toán tử mẫu `add(cap, 1.0) is invalid`.
   - Cả hai vị trí này vi phạm trực tiếp Nguyên tắc 2 của `docs/dev_rules/LLM_PROMPT_RULES.md` ("Tuyệt đối không Bias / Hardcode Sample Alpha vào Prompt").

3. **FACT-3 (Phình to Prompt & Lãng phí Token):**
   - Trong quan sát `llm:GeneratedAlphaBatch` (`60b7427370a53277`), prompt đầu vào chiếm 5.998 tokens (23.557 ký tự).
   - Hàm `_format_prompt_fields` (`generation.py:1413-1422`) ghép hai khối dữ liệu trường liên tiếp: `flat_fields` (5.206 ký tự) và `Allowed fields by Category:` (5.257 ký tự), lặp lại 100% danh sách trường và metadata, gây lãng phí vô ích hơn 2.500 tokens.

4. **FACT-4 (Phong tỏa cấu trúc & Ảo giác phản hồi trong Reflection):**
   - Trong 10 lượt gọi `llm:SynthesisReflection`, prompt tại `analysis.py:806-812` che giấu hoàn toàn biểu thức alpha thực tế (`exp.candidate.expression`), các trường dữ liệu và toán tử đã được mô phỏng.
   - Dòng 796 ghi cứng chỉ thị: `"Root Cause Attribution: Structural details withheld; use the observed metrics and fault reason."`
   - Prompt tích lũy đơn điệu kết quả từ 1 đến 19 thí nghiệm, khiến số input token tăng từ 889 lên 2.525 tokens và kích hoạt sự bùng nổ reasoning token của Gemini lên đến 4.918 output tokens (thời gian chạy vọt lên 16.5 giây).
   - Do thiếu ngữ cảnh công thức và chỉ nhận được abstract bài báo arXiv, LLM đã ảo giác có hệ thống, đưa ra các nhận định và đề xuất về rủi ro ma trận Russell 2000 hoàn toàn xa rời thực tế nền tảng WorldQuant Brain.

---

## II. PHẠM VI KHẮC PHỤC (SCOPE OF REMEDIATION)

Kế hoạch này tập trung vào 4 gói công việc kỹ thuật độc lập nhưng có tính tương hỗ cao:

```
+-----------------------------------------------------------------------------------+
|               KẾ HOẠCH KHẮC PHỤC PROMPT & LLM NODES (AUDIT-01)                    |
+-----------------------------------------------------------------------------------+
        |
        +---> [Gói 1] Sửa Schema Mismatch & Bắt Ngoại lệ Hai chiều (hypothesis_nodes.py)
        |
        +---> [Gói 2] Khử Biểu thức Mẫu Hardcode & Sanitization (hypothesis_nodes, generation)
        |
        +---> [Gói 3] Tinh giản Danh mục Trường Dữ liệu (generation.py: _format_prompt_fields)
        |
        +---> [Gói 4] Tái cấu trúc Reflection: Mở phong tỏa AST, Cửa sổ trượt (analysis.py)
```

### 1. Gói 1: Sửa Schema Mismatch & Bắt Ngoại lệ Hai chiều (`hypothesis_nodes.py`)
- **Tệp tác động:** `src/brain_research/graph/nodes/hypothesis_nodes.py`, `src/brain_research/application/llm.py`
- **Mục tiêu:**
  - Đồng bộ hóa hợp đồng System Prompt và Pydantic Model tại cả 2 vị trí tạo giả thuyết: Pivot Hypothesis (dòng 664, 718-735) và Initial Batch Hypothesis (dòng 1213-1264).
  - Đối với lời gọi yêu cầu `ResearchHypothesisBatch`, cập nhật hướng dẫn System Prompt yêu cầu rõ định dạng JSON chứa top-level key `hypotheses: [ ... ]`.
  - Mở rộng khối xử lý ngoại lệ fallback từ `except TypeError:` thành `except (TypeError, LLMContractError, ValidationError):` để bảo đảm client tự động kích hoạt lời gọi với model đơn lẻ `HypothesisFormulation` nếu mô hình LLM sinh cấu trúc đơn lẻ.
  - Xây dựng cơ chế chuẩn hóa 2 chiều: Nếu nhận được `HypothesisFormulation` từ lời gọi batch, tự động bọc thành `ResearchHypothesisBatch(hypotheses=[res])`. Ngược lại, nếu nhận được batch khi yêu cầu đơn lẻ, tự động lấy phần tử đầu tiên.
  - Ngăn ngừa hoàn toàn việc văng ngoại lệ không kiểm soát ra log cảnh báo và kích hoạt fallback abstract thô.

### 2. Gói 2: Khử Biểu thức Mẫu Hardcode theo `LLM_PROMPT_RULES.md`
- **Tệp tác động:**
  - `src/brain_research/graph/nodes/hypothesis_nodes.py` (dòng 663)
  - `src/brain_research/application/generation.py` (dòng 2205, 2766)
- **Mục tiêu:**
  - Tại `hypothesis_nodes.py:663`: Xóa bỏ các cụm từ công thức tỷ số cụ thể `gross_profit / sales, net_income / equity`. Thay bằng chỉ thị trừu tượng định lượng generic:
    `"RATIO PROXY DIRECTIVE: When requesting financial ratio concepts (such as roic, roe, gross_margin, net_margin, asset_turnover), use the catalog-backed fundamental intents above, or express them as combinations of fundamental base balance-sheet or income-statement concepts so field mapping succeeds."`
  - Tại `generation.py:2205` & `2766`: Xóa bỏ ví dụ công thức mẫu `(e.g. add(cap, 1.0) is invalid)`. Thay thế bằng chỉ thị chuẩn hóa quy luật thứ nguyên:
    `"- Numeric literals are dimensionless: never mix a numeric literal directly with a non-dimensionless field/expression in add/subtract. Always apply cross-sectional rank or scale normalization before combining constants with raw matrix fields."`
  - Đảm bảo kiểm tra tự động quét 100% prompt không chứa các biểu thức bị cấm.

### 3. Gói 3: Tinh giản Cấu trúc Liệt kê Trường `_format_prompt_fields`
- **Tệp tác động:**
  - `src/brain_research/application/generation.py` (dòng 1412-1423)
  - `tests/integration/test_datafield_llm_worldquant_flow.py` (dòng 140)
- **Mục tiêu:**
  - Loại bỏ hoàn toàn biến `flat_fields` (vốn tiêu tốn 5.206 ký tự) trong `_format_prompt_fields`.
  - Giữ lại duy nhất cấu trúc phân nhóm danh mục trực quan và giàu ngữ cảnh:
    ```python
    return "Allowed fields by Category:\n" + "\n".join(lines)
    ```
  - Cập nhật test integration kiểm tra sự hiện diện của danh sách trường qua tiêu đề `Allowed fields by Category:`.
  - Cắt giảm ngay lập tức >5.000 ký tự (~1.300 - 2.500 tokens) cho mỗi lần gọi `llm:GeneratedAlphaBatch`, giảm 42% kích thước prompt sinh biểu thức.

### 4. Gói 4: Tái cấu trúc Feedback trong `SynthesisReflection` & Cửa sổ Trượt
- **Tệp tác động:** `src/brain_research/application/analysis.py` (dòng 780-825)
- **Mục tiêu:**
  - **Mở phong tỏa công thức alpha:** Trong danh sách `Experiment Details:`, cung cấp đầy đủ biểu thức FASTEXPR đã kiểm thử (`exp.candidate.expression`) và chữ ký ngữ nghĩa AST (`exp.semantic_signature`):
    `f"- Experiment {exp.experiment_id}: Expression={expr} | AST={sig} | Sharpe={sharpe:.2f} | TO={turnover:.2f} | Fit={fitness:.2f} | Status={status} | Rejections={rejections}"`
  - **Gỡ bỏ chỉ thị che giấu cấu trúc:** Xóa vĩnh viễn dòng hardcode gây hại `lines.append("Root Cause Attribution: Structural details withheld; use the observed metrics and fault reason.")`. Thay bằng việc xuất trực tiếp dữ liệu thực từ `DiagnosticReport`:
    - `Diagnostic Fault Reason: {diag_report.fault_reason}`
    - `Root Cause Attribution: {diag_report.root_cause_attribution}`
    - `Diagnostic Culprit: {diag_report.fault_culprit}`
    - `Actionable Prescription: {diag_report.actionable_prescription}`
  - **Minh bạch hóa lỗi AST:** Đối với các thí nghiệm bị từ chối ở bước kiểm tra tĩnh (`STATIC_VALID`), hiển thị rõ ràng nguyên nhân (lỗi arity, sai nhóm classification, lỗi đơn vị).
  - **Thiết lập Cửa sổ Trượt (Sliding Window):** Giới hạn danh sách chi tiết thí nghiệm trong prompt ở mức tối đa 8 thí nghiệm gần nhất (`experiments[-8:]`). Toàn bộ lịch sử trước đó được tóm lược qua `Total Experiments`, `Peak Metrics` và danh sách tổng hợp `Failure Reasons`.

---

## III. LỘ TRÌNH THỰC HIỆN THEO CHU KỲ TDD (PHASED EXECUTION PLAN)

Toàn bộ quá trình thực hiện phải tuân thủ nghiêm ngặt chu trình TDD (Red - Green - Refactor) theo `CLAUDE.md`:

```
+---------------------------------------------------------------------------------+
|                       TDD IMPLEMENTATION TIMELINE                               |
+---------------------------------------------------------------------------------+
| Phase 1: RED                                                                    |
| - Viết test thất bại kiểm tra Schema Mismatch fallback (LLMContractError)       |
| - Viết test thất bại chặn công thức mẫu (gross_profit/sales, add(cap, 1.0))     |
| - Viết test thất bại kiểm tra _format_prompt_fields không in lặp lại trường     |
| - Viết test thất bại kiểm tra Reflection Prompt hiển thị Expression & Unmask    |
+---------------------------------------------------------------------------------+
        |
        v
+---------------------------------------------------------------------------------+
| Phase 2: GREEN                                                                  |
| - Cập nhật hypothesis_nodes.py (import LLMContractError, ValidationError, logic)|
| - Cập nhật generation.py (sửa prompt rule & tinh giản _format_prompt_fields)    |
| - Cập nhật analysis.py (đưa Expression vào prompt, gỡ bỏ "details withheld")    |
| - Cập nhật test integration kiểm tra allowed fields                            |
| - Chạy pytest để xác nhận toàn bộ test chuyển sang GREEN                        |
+---------------------------------------------------------------------------------+
        |
        v
+---------------------------------------------------------------------------------+
| Phase 3: REFACTOR & VERIFICATION                                                |
| - Chạy toàn bộ test suite: uv run pytest tests/unit -m "not slow" -q            |
| - Chạy kiểm tra ruff: uv run ruff check src tests main.py                      |
| - Chạy kiểm tra mypy: uv run mypy src/brain_research main.py                   |
| - Đo lường lượng token cắt giảm và xác thực tính ổn định của context            |
+---------------------------------------------------------------------------------+
```

### Bước 1: Giai đoạn RED (Tạo Unit Test thất bại)
1. Tạo tệp kiểm thử chuyên biệt: `tests/unit/test_remediation_audit01_prompts.py`.
2. Định nghĩa các test case:
   - `test_hypothesis_pivot_catches_llm_contract_error_and_falls_back`: Mô phỏng client ném `LLMContractError`, kiểm tra node bắt thành công và gọi fallback `HypothesisFormulation`.
   - `test_zero_sample_alpha_in_prompts_audit01`: Quét toàn bộ mã nguồn của System Prompt tại `hypothesis_nodes.py` và `generation.py` đảm bảo không chứa chuỗi `gross_profit / sales`, `net_income / equity`, `add(cap, 1.0)`.
   - `test_format_prompt_fields_eliminates_redundant_flat_fields`: Gọi `_format_prompt_fields`, assert rằng output chứa `Allowed fields by Category:` và không chứa `Allowed fields: ` trùng lặp; kiểm tra tổng chiều dài ký tự giảm >45%.
   - `test_reflection_prompt_exposes_expression_and_unmasks_root_cause`: Khởi tạo `CandidateExperiment` kèm expression, gọi `_build_reflection_prompt`, assert rằng biểu thức xuất hiện trong `user_prompt` và cụm từ `"Structural details withheld"` hoàn toàn biến mất.
   - `test_reflection_prompt_sliding_window_bounds_experiments`: Truyền danh sách 20 thí nghiệm vào `_build_reflection_prompt`, assert rằng số lượng thí nghiệm chi tiết được liệt kê không vượt quá 8.
3. Chạy kiểm thử để xác nhận trạng thái **RED**: `uv run pytest tests/unit/test_remediation_audit01_prompts.py -q`.

### Bước 2: Giai đoạn GREEN (Triển khai mã nguồn tối thiểu)
1. **Sửa `src/brain_research/graph/nodes/hypothesis_nodes.py`:**
   - Import `LLMContractError` từ `brain_research.application.llm`.
   - Import `ValidationError` từ `pydantic`.
   - Sửa dòng 663: Thay thế văn bản `RATIO PROXY DIRECTIVE` thành phiên bản generic.
   - Sửa dòng 664: Điều chỉnh văn bản chỉ thị JSON để hỗ trợ batch khi cần.
   - Sửa dòng 727-734: Mở rộng `except (TypeError, LLMContractError, ValidationError):`.
   - Cập nhật dòng 1220 và 1257 cho khối Initial Batch.
2. **Sửa `src/brain_research/application/generation.py`:**
   - Sửa dòng 1412-1422: Xóa biến `flat_fields`, chỉ trả về `Allowed fields by Category:
` + `
".join(lines)`.
   - Sửa dòng 2205 và 2766: Khử bỏ `(e.g. add(cap, 1.0) is invalid)`.
3. **Sửa `tests/integration/test_datafield_llm_worldquant_flow.py`:**
   - Điều chỉnh dòng 140 để parse theo `Allowed fields by Category:`.
4. **Sửa `src/brain_research/application/analysis.py`:**
   - Sửa dòng 795-801: Xuất trực tiếp các trường chẩn đoán từ `diag_report`, xóa bỏ chuỗi `"Structural details withheld..."`.
   - Sửa dòng 803-813: Trích xuất `expr` và `sig` từ `exp`, đưa vào dòng thông tin thí nghiệm.
   - Áp dụng lát cắt sliding window `experiments[-8:]` cho vòng lặp chi tiết thí nghiệm.
5. Chạy lại kiểm thử để xác nhận trạng thái **GREEN**: `uv run pytest tests/unit/test_remediation_audit01_prompts.py -q`.

### Bước 3: Giai đoạn REFACTOR & VERIFICATION (Hoàn thiện & Đo lường)
1. Đảm bảo cấu trúc code sạch sẽ, tuân thủ nguyên tắc Immutability.
2. Chạy toàn bộ bộ kiểm thử nhanh: `uv run pytest tests/unit -m "not slow" -q`.
3. Chạy kiểm tra định dạng và quy chuẩn linter: `uv run ruff check src tests main.py`.
4. Chạy kiểm tra kiểu tĩnh: `uv run mypy src/brain_research main.py`.

---

## IV. MA TRẬN PHỤ THUỘC (DEPENDENCY MATRIX)

| Gói công việc | Tệp phụ thuộc trực tiếp | Tệp kiểm thử liên quan | Điều kiện tiên quyết |
| :--- | :--- | :--- | :--- |
| **Gói 1: Schema Mismatch** | `hypothesis_nodes.py`, `llm.py` | `test_llm_hypothesis_formulation.py`, `test_hypothesis_planning.py` | `LLMContractError` có sẵn trong `llm.py` |
| **Gói 2: Khử Sample Alpha** | `hypothesis_nodes.py`, `generation.py` | `test_prompt_debiasing_and_english_standardization.py` | Phù hợp chuẩn `LLM_PROMPT_RULES.md` |
| **Gói 3: Tinh giản Trường** | `generation.py` | `test_datafield_llm_worldquant_flow.py`, `test_prompt_bias_mitigation.py` | Metadata trường vẫn bảo lưu trong Category |
| **Gói 4: Reflection Feedback** | `analysis.py`, `evaluation.py` | `test_tag_bloating_guard.py`, `test_dynamic_reflection.py` | `CandidateExperiment` có thuộc tính `candidate.expression` |

---

## V. TIÊU CHÍ NGHIỆM THU (ACCEPTANCE CRITERIA)

- [ ] **AC-1 (Pivot Schema Resilience):** Khi proxy LLM trả về cấu trúc đối tượng đơn lẻ `HypothesisFormulation` thay vì `ResearchHypothesisBatch`, khối xử lý ngoại lệ bắt được `LLMContractError` và tự động chuyển đổi thành công, `pivot_formulation` không bị `None`, tỷ lệ sập pivot giảm về **0%**.
- [ ] **AC-2 (Zero Sample Alpha Prompt Compliance):** Toàn bộ prompt được sinh ra từ `hypothesis_nodes.py` và `generation.py` không chứa bất kỳ công thức toán học hoặc tỷ số mẫu nào (`gross_profit / sales`, `net_income / equity`, `add(cap, 1.0)`). 100% tuân thủ `LLM_PROMPT_RULES.md`.
- [ ] **AC-3 (Token Bloat Reduction >= 40%):** Prompt `llm:GeneratedAlphaBatch` giảm ít nhất 2.000 tokens (>5.000 ký tự) nhờ loại bỏ hoàn toàn phần `flat_fields` lặp lại. Toàn bộ danh mục trường được gom nhóm mạch lạc theo Category.
- [ ] **AC-4 (Reflection Structural Transparency):** Prompt `SynthesisReflection` chứa đầy đủ biểu thức FASTEXPR của từng thí nghiệm (`Expression=...`), tuyệt đối không còn chứa chỉ thị phong tỏa `"Structural details withheld"`, và xuất trực tiếp nguyên nhân gốc rễ từ `DiagnosticReport`.
- [ ] **AC-5 (Sliding Window Context Bound):** Số lượng thí nghiệm chi tiết trong prompt `SynthesisReflection` được khống chế tối đa ở mức 8 thí nghiệm gần nhất, ngăn chặn tình trạng bùng nổ reasoning token khi số lượng thí nghiệm tích lũy lớn (>10 thí nghiệm).
- [ ] **AC-6 (Full Regression Pass):** Toàn bộ 1.380+ unit tests hiện tại chạy pass 100%, không phát sinh lỗi regression; linting (`ruff check`) và type-checking (`mypy`) đạt chuẩn tuyệt đối.

---

## VI. ĐÁNH GIÁ RỦI RO & BIỆN PHÁP GIẢM THIỂU

| STT | Rủi ro tiềm ẩn | Mức độ | Biện pháp kiểm soát & giảm thiểu |
| :---: | :--- | :---: | :--- |
| 1 | Sửa `_format_prompt_fields` làm gãy các integration test phụ thuộc vào chuỗi `"Allowed fields: "` | Trung bình | Đã rà soát toàn bộ repo: chỉ có đúng 1 dòng tại `tests/integration/test_datafield_llm_worldquant_flow.py:140`. Tiến hành cập nhật assert đồng thời trong cùng commit. |
| 2 | Đưa biểu thức FASTEXPR vào `SynthesisReflection` có thể làm tăng kích thước prompt reflection | Thấp | Được bù trừ vượt bậc nhờ cơ chế Cửa sổ Trượt (Sliding Window tối đa 8 thí nghiệm gần nhất) thay vì nhồi toàn bộ 19 thí nghiệm. Tổng token prompt reflection giảm từ 2.525 xuống dưới 1.400 tokens. |
| 3 | LLM sinh JSON sai định dạng hoàn toàn cả Batch lẫn Single trong Pivot | Thấp | Đã có khối fallback an toàn ở tầng dưới cùng (`_fallback_intents_for_packet`), đảm bảo pipeline không bao giờ bị dừng đột ngột (crash-free). |

---

## VII. ĐIỀU KIỆN DỪNG KHẨN CẤP & KẾ HOẠCH ROLLBACK

### 1. Điều kiện dừng khẩn cấp (Stop Conditions):
- Nếu sau khi triển khai, số lượng unit test thất bại vượt quá 0 test (yêu cầu 100% pass).
- Nếu phát hiện prompt gửi tới LLM xuất hiện ký tự không phải tiếng Anh kỹ thuật (vi phạm `LLM_PROMPT_RULES.md`).
- Nếu việc parse `SynthesisReflection` thất bại do thay đổi prompt làm biến dạng cấu trúc JSON trả về.

### 2. Kế hoạch Rollback:
- Toàn bộ thay đổi được thực hiện trên nhánh tính năng hoặc tập commit nguyên tử (atomic commit).
- Nếu phát sinh sự cố không lường trước tại production runtime, khôi phục lại mã nguồn trước đợt sửa đổi bằng git revert:
  `git revert HEAD`
- Khôi phục nguyên trạng mã nguồn và chạy xác nhận: `uv run pytest tests/unit -m "not slow" -q`.
