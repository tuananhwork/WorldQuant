# Đặc tả Kỹ thuật: Khắc phục Lỗ hổng Hợp đồng LLM, Khử Thiên kiến Công thức và Tối ưu Ngữ cảnh Reflection

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-19  
**Mục tiêu:** Đặc tả chi tiết giải pháp kỹ thuật, hợp đồng dữ liệu Pydantic, cấu trúc prompt, logic bắt ngoại lệ và cơ chế cửa sổ trượt nhằm khắc phục triệt để các khiếm khuyết được phát hiện trong đợt kiểm toán `run-audit-01` (Trace ID: `394d91197568d48f5101de61b21b32ab`).  
**Tài liệu tham chiếu:**
- `.local/audit/audit_prompts_report.md` (Báo cáo kiểm toán trace `394d91197568d48f5101de61b21b32ab`)
- `docs/plans/remediation-prompt-and-llm-nodes-audit01.md` (Kế hoạch thực hiện tổng thể)
- `docs/dev_rules/LLM_PROMPT_RULES.md` (Quy tắc thiết kế prompt LLM chuẩn hóa tiếng Anh & khử thiên kiến)
- `docs/dev_rules/AI_DOCUMENT_RULES.md` (Quy chuẩn tài liệu AI dự án)
- `CLAUDE.md` (Hướng dẫn và tiêu chuẩn kỹ thuật dự án)
- Mã nguồn liên quan:
  - `src/brain_research/graph/nodes/hypothesis_nodes.py`
  - `src/brain_research/application/generation.py`
  - `src/brain_research/application/analysis.py`
  - `src/brain_research/application/llm.py`
  - `src/brain_research/domain/models.py`
  - `src/brain_research/domain/evaluation.py`

**Assumption:**
- Cấu trúc đối tượng `CandidateExperiment` luôn mang đối tượng `candidate` kiểu `AlphaCandidate` chứa chuỗi biểu thức `expression` và chữ ký ngữ nghĩa `semantic_signature`.
- Việc loại bỏ trường phẳng `flat_fields` trong `_format_prompt_fields` không ảnh hưởng đến khả năng tiếp nhận danh mục trường của LLM, vì toàn bộ trường dữ liệu và metadata (kiểu dữ liệu, mô tả) đã được phân nhóm tường minh trong `Allowed fields by Category:`.
- Mô hình ngôn ngữ mục tiêu (`gemini-3.8-flash` hoặc các proxy tương đương) có thể tự động bọc hoặc không bọc khóa top-level `hypotheses` khi chỉ thị prompt không đồng nhất với schema; giải pháp phải có tính thích ứng hai chiều (bidirectional schema resilience).

**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Subagent Prompt Engineering & LLM Nodes  
**Change log:** 2026-09-19 — Khởi tạo đặc tả kỹ thuật chi tiết theo báo cáo kiểm toán run-audit-01.

---

## 1. TỔNG QUAN KIẾN TRÚC & CÁC THAY ĐỔI TRỌNG YẾU

Bản đặc tả này quy định 4 thay đổi kỹ thuật cốt lõi trong phân hệ Prompt Engineering & LLM Nodes:

```
+----------------------------------------------------------------------------------------------------+
|                                    BẢNG TỔNG QUAN CÁC THAY ĐỔI                                      |
+-------------------+-----------------------------------------+--------------------------------------+
| Hạng mục          | Hiện trạng (Trước khắc phục)            | Thiết kế mới (Sau khắc phục)         |
+-------------------+-----------------------------------------+--------------------------------------+
| 1. Hypothesis     | - Prompt đòi 1 JSON đơn lẻ              | - Đồng bộ System Prompt theo batch:  |
|    Pivot Schema   | - Pydantic đòi ResearchHypothesisBatch  |   "Return JSON: {"hypotheses": []}"|
|                   | - Chỉ bắt `TypeError`                   | - Bắt `(TypeError, LLMContractError, |
|                   | - Sập 100%, fallback abstract thô       |   ValidationError)`                  |
|                   |                                         | - Chuyển đổi 2 chiều tự động         |
+-------------------+-----------------------------------------+--------------------------------------+
| 2. Sample Alpha   | - Chứa: `gross_profit / sales`          | - Chuyển sang trừu tượng định lượng: |
|    Debiasing      | - Chứa: `net_income / equity`           |   "combinations of fundamental base  |
|                   | - Chứa: `add(cap, 1.0) is invalid`      |   balance-sheet or income fields"    |
|                   |                                         | - Giải thích quy luật thứ nguyên     |
+-------------------+-----------------------------------------+--------------------------------------+
| 3. Format Fields  | - In lặp lại 100% danh sách trường:     | - Xóa bỏ hoàn toàn `flat_fields`     |
|    Optimization   |   + `flat_fields` (5.206 ký tự)         | - Chỉ giữ `Allowed fields by         |
|                   |   + `Allowed fields by Cat` (5.257 kt)  |   Category:
...`                    |
|                   | - Tiêu tốn ~6.000 tokens đầu vào        | - Tiết kiệm >2.500 tokens/lượt gọi   |
+-------------------+-----------------------------------------+--------------------------------------+
| 4. Reflection     | - Giấu hoàn toàn biểu thức alpha        | - Bổ sung `Expression={expr}`        |
|    Diagnostics    | - Ghi cứng: "details withheld"          | - Bổ sung `AST={semantic_sig}`       |
|                   | - Không báo nguyên nhân STATIC_VALID    | - Xuất trực tiếp chẩn đoán thực tế   |
|                   | - Tích lũy vô hạn 19 thí nghiệm (spikes)| - Cửa sổ trượt tối đa 8 thí nghiệm   |
+-------------------+-----------------------------------------+--------------------------------------+
```

---

## 2. ĐẶC TẢ CHI TIẾT 1: ĐỒNG BỘ SCHEMA VÀ XỬ LÝ NGOẠI LỆ HAI CHIỀU TRONG `hypothesis_nodes.py`

### 2.1. Phân tích lỗi hiện tại
Tại `src/brain_research/graph/nodes/hypothesis_nodes.py`:
- Dòng 664:
  ```python
  "Return one JSON object only, with no Markdown and no prose outside JSON. Exact keys: title, statement, rationale, mechanism, expected_direction, holding_horizon_days, target_proxies, target_intents, target_field_keywords, target_data_descriptions, supporting_claim_ids, falsification_criteria, falsification_thresholds, target_categories, assumptions. expected_direction must start with positive, negative, or null.
"
  ```
  Chỉ thị này ép mô hình ngôn ngữ xuất ra một JSON Object với các key trực tiếp của `HypothesisFormulation`.
- Dòng 722:
  ```python
  pivot_formulation = client.complete_json(
      system=system_prompt,
      user=user_prompt,
      response_model=ResearchHypothesisBatch,  # <-- Cần key "hypotheses": [HypothesisFormulation]
      temperature=0.5,
      metadata=hypothesis_llm_metadata,
      strict_schema=False,
  )
  ```
- Dòng 727-733:
  ```python
  except TypeError:
      pivot_formulation = client.complete_json(
          system=system_prompt,
          user=user_prompt,
          response_model=HypothesisFormulation,
          temperature=0.5,
      )
  ```
Khi `strict_schema=False`, client Pydantic thực hiện `ResearchHypothesisBatch.model_validate(parsed)`. Do JSON trả về thiếu key `"hypotheses"`, hàm này ném `ValidationError`, sau đó `complete_json` bọc thành `LLMContractError`. Ngoại lệ này không phải `TypeError`, do đó khối `except TypeError:` hoàn toàn không được kích hoạt, dẫn đến `pivot_formulation` bị gán `None`.

### 2.2. Thiết kế Hợp đồng & Xử lý Ngoại lệ mới
1. **Chuẩn hóa Hướng dẫn System Prompt cho Batch:**
   Khi node dự kiến nhận `ResearchHypothesisBatch`, System Prompt phải chỉ thị rõ ràng định dạng JSON dạng danh sách bọc trong key `hypotheses`.
   ```python
   "Return one JSON object only, with no Markdown and no prose outside JSON, containing a top-level 'hypotheses' key with a list of 1 to 3 hypothesis objects: {"hypotheses": [{...}]}. "
   "Exact keys for each hypothesis object: title, statement, rationale, mechanism, expected_direction, holding_horizon_days, target_proxies, target_intents, target_field_keywords, target_data_descriptions, supporting_claim_ids, falsification_criteria, falsification_thresholds, target_categories, assumptions. expected_direction must start with positive, negative, or null.
"
   ```

2. **Mở rộng Khối Catch Ngoại lệ:**
   Bắt đầy đủ bộ ngoại lệ liên quan đến vi phạm hợp đồng cấu trúc:
   ```python
   except (TypeError, LLMContractError, ValidationError):
   ```
   Để sử dụng, module bắt buộc phải import:
   ```python
   from pydantic import ValidationError
   from brain_research.application.llm import LLMContractError, OpenAICompatibleClient
   ```

3. **Cơ chế Chuyển đổi Hai chiều Linh hoạt (Bidirectional Resilience):**
   Nếu lời gọi batch trả về một đối tượng `HypothesisFormulation` (hoặc dictionary của đối tượng đơn), tự động bọc thành `ResearchHypothesisBatch(hypotheses=[pivot_formulation])`.
   Nếu lời gọi đơn lẻ trả về `ResearchHypothesisBatch` (hoặc dictionary có key `"hypotheses"`), tự động trích xuất phần tử đầu tiên.

### 2.3. Hợp đồng Mã nguồn (Code Contract Diff) tại `hypothesis_nodes.py`

#### Vị trí 1: `hypothesis_nodes.py` (Khối Pivot Hypothesis, dòng 664 và 716-745)
```python
# ----------------- TRƯỚC (BEFORE) -----------------
system_prompt = (
    ...
    "Return one JSON object only, with no Markdown and no prose outside JSON. Exact keys: title, statement, rationale, mechanism, expected_direction, holding_horizon_days, target_proxies, target_intents, target_field_keywords, target_data_descriptions, supporting_claim_ids, falsification_criteria, falsification_thresholds, target_categories, assumptions. expected_direction must start with positive, negative, or null.
"
    ...
)
...
pivot_formulation: HypothesisFormulation | None = None
try:
    try:
        pivot_formulation = client.complete_json(
            system=system_prompt,
            user=user_prompt,
            response_model=ResearchHypothesisBatch,
            temperature=0.5,
            metadata=hypothesis_llm_metadata,
            strict_schema=False,
        )
    except TypeError:
        pivot_formulation = client.complete_json(
            system=system_prompt,
            user=user_prompt,
            response_model=HypothesisFormulation,
            temperature=0.5,
        )
except Exception as exc:
    logger.warning("LLM hypothesis pivot formulation failed: %s", exc)
    pivot_formulation = None

# ----------------- SAU (AFTER) -----------------
system_prompt = (
    ...
    "Return one JSON object only, with no Markdown and no prose outside JSON, containing a top-level 'hypotheses' key with a list of 1 to 3 hypothesis objects: {"hypotheses": [{...}]}. "
    "Exact keys for each hypothesis object: title, statement, rationale, mechanism, expected_direction, holding_horizon_days, target_proxies, target_intents, target_field_keywords, target_data_descriptions, supporting_claim_ids, falsification_criteria, falsification_thresholds, target_categories, assumptions. expected_direction must start with positive, negative, or null.
"
    ...
)
...
pivot_formulation: HypothesisFormulation | None = None
raw_pivot: Any = None
try:
    try:
        raw_pivot = client.complete_json(
            system=system_prompt,
            user=user_prompt,
            response_model=ResearchHypothesisBatch,
            temperature=0.5,
            metadata=hypothesis_llm_metadata,
            strict_schema=False,
        )
    except (TypeError, LLMContractError, ValidationError):
        raw_pivot = client.complete_json(
            system=system_prompt,
            user=user_prompt,
            response_model=HypothesisFormulation,
            temperature=0.5,
            metadata=hypothesis_llm_metadata,
            strict_schema=False,
        )
except Exception as exc:
    logger.warning("LLM hypothesis pivot formulation failed: %s", exc)
    raw_pivot = None

extra_formulations: list[HypothesisFormulation] = []
if isinstance(raw_pivot, ResearchHypothesisBatch) and raw_pivot.hypotheses:
    pivot_formulation = raw_pivot.hypotheses[0]
    extra_formulations = raw_pivot.hypotheses[1:]
elif isinstance(raw_pivot, HypothesisFormulation):
    pivot_formulation = raw_pivot
```

#### Vị trí 2: `hypothesis_nodes.py` (Khối Initial Formulation, dòng 1211-1265)
Áp dụng tương tự:
```python
# ----------------- SAU (AFTER) -----------------
try:
    try:
        batch_res = client.complete_json(
            system=system_prompt,
            user=user_prompt,
            response_model=ResearchHypothesisBatch,
            temperature=0.5,
            metadata=hypothesis_llm_metadata,
            strict_schema=False,
        )
    except (TypeError, LLMContractError, ValidationError):
        batch_res = client.complete_json(
            system=system_prompt,
            user=user_prompt,
            response_model=HypothesisFormulation,
            temperature=0.5,
            metadata=hypothesis_llm_metadata,
            strict_schema=False,
        )
...
```

---

## 3. ĐẶC TẢ CHI TIẾT 2: KHỬ BIỂU THỨC MẪU HARDCODE THEO `LLM_PROMPT_RULES.md`

### 3.1. Các vi phạm được xác định
1. `src/brain_research/graph/nodes/hypothesis_nodes.py` (dòng 663):
   ```python
   "RATIO PROXY DIRECTIVE: When requesting financial ratio concepts (such as roic, roe, gross_margin, net_margin, asset_turnover), use the catalog-backed fundamental intents above (or express them as combinations of fundamental base fields like gross_profit / sales, net_income / equity) so field mapping succeeds.
"
   ```
   **Lỗi:** Nêu cụ thể `gross_profit / sales` và `net_income / equity`, vi phạm cấm bias công thức tài chính mẫu.

2. `src/brain_research/application/generation.py` (dòng 2205 và dòng 2766):
   ```python
   "- Numeric literals are dimensionless: never mix a numeric literal directly with a non-dimensionless field/expression in add/subtract (e.g. add(cap, 1.0) is invalid). Apply rank or scale normalization first before adding/subtracting numeric constants.
"
   ```
   **Lỗi:** Nêu cụ thể ví dụ công thức mẫu `add(cap, 1.0) is invalid`.

### 3.2. Chuẩn hóa chuỗi Prompt mới (100% Pure English & Generic)

#### Thay đổi 1: `hypothesis_nodes.py` (dòng 663)
```python
# Sửa thành:
"RATIO PROXY DIRECTIVE: When requesting financial ratio concepts (such as roic, roe, gross_margin, net_margin, asset_turnover), use the catalog-backed fundamental intents above, or express them as combinations of fundamental base balance-sheet or income-statement concepts so field mapping succeeds.
"
```

#### Thay đổi 2: `generation.py` (dòng 2205 và 2766)
```python
# Sửa thành:
"- Numeric literals are dimensionless: never mix a numeric literal directly with a non-dimensionless field/expression in add/subtract. Numeric literals are dimensionless; always apply cross-sectional rank or scale normalization before combining constants with raw matrix fields.
"
```

### 3.3. Cơ chế Khử Độc Abstract Bài báo (arXiv Sanitization)
Để giải quyết việc abstract thô 1.942 ký tự bị tiêm trực tiếp vào `packet.hypothesis` mang theo các con số backtest chết (Sharpe 2.33, 100 bps), hàm `_sanitize_fallback_hypothesis_statement` (đã có tại `src/brain_research/graph/nodes/hypothesis_formulation.py`) phải được áp dụng bắt buộc khi fallback:
- Loại bỏ toàn bộ các câu chứa số liệu hiệu suất quá khứ (ví dụ: `Sharpe`, `Information Ratio`, `bps`, `annualized return`, `p-value`).
- Giới hạn độ dài chuỗi giả thuyết fallback tối đa 300 ký tự, tập trung thuần túy vào mối quan hệ kinh tế giữa các biến số.

---

## 4. ĐẶC TẢ CHI TIẾT 3: TINH GIẢN `_format_prompt_fields` TRONG `generation.py`

### 4.1. Phân tích mức độ lãng phí token
Hàm `_format_prompt_fields` hiện tại (`src/brain_research/application/generation.py:1412-1422`):
```python
lines = [f"- {cat}: {', '.join(category_groups[cat])}" for cat in sorted_categories]
flat_fields = "; ".join(
    format_field(name, by_name.get(name)) for name in sorted(set(field_names))
)
return (
    "Allowed fields: "
    + flat_fields
    + "
"
    + "Allowed fields by Category:
"
    + "
".join(lines)
)
```
- `category_groups[cat]` đã được tạo bằng cách chạy `format_field(name, field)`.
- Đoạn mã trên lấy toàn bộ các trường đã format đưa vào `flat_fields`, rồi lại lấy chính các trường đó đưa vào từng danh mục trong `lines`.
- Thống kê thực nghiệm từ trace `394d91197568d48f5101de61b21b32ab`:
  - Độ dài `flat_fields`: **5.206 ký tự**.
  - Độ dài `Allowed fields by Category:`: **5.257 ký tự**.
  - Tổng số ký tự bị trùng lặp: **5.206 ký tự (~1.300 - 2.500 tokens)**.

### 4.2. Hợp đồng Hàm mới (New Function Contract)
Xóa bỏ hoàn toàn biến `flat_fields`. Trả về một khối phân nhóm danh mục duy nhất:
```python
def _format_prompt_fields(catalog: Any, field_names: list[str]) -> str:
    # ... (phần trích xuất category_groups và sorted_categories giữ nguyên) ...
    lines = [f"- {cat}: {', '.join(category_groups[cat])}" for cat in sorted_categories]
    return "Allowed fields by Category:
" + "
".join(lines)
```

### 4.3. Cập nhật Hợp đồng Kiểm thử Tích hợp (Integration Test Alignment)
Tại `tests/integration/test_datafield_llm_worldquant_flow.py` (dòng 140):
```python
# ----------------- TRƯỚC (BEFORE) -----------------
allowed_fields = body.split("Allowed fields: ", 1)[1].split("
", 1)[0]
assert all(f"{name} [" in allowed_fields for name in _catalog().field_names)

# ----------------- SAU (AFTER) -----------------
assert "Allowed fields by Category:" in body
allowed_fields_section = body.split("Allowed fields by Category:
", 1)[1].split("Allowed operators by Category:
", 1)[0]
assert all(f"{name} [" in allowed_fields_section for name in _catalog().field_names)
```

---

## 5. ĐẶC TẢ CHI TIẾT 4: TÁI CẤU TRÚC PHẢN HỒI CHẨN ĐOÁN TRONG `SynthesisReflection`

### 5.1. Vấn đề cốt lõi
Trong `src/brain_research/application/analysis.py`, hàm `_build_reflection_prompt` bộc lộ 3 khiếm khuyết nghiêm trọng:
1. Che giấu toàn bộ biểu thức: LLM không hề biết biểu thức `expression` nào đã chạy trong từng `Experiment`.
2. Phong tỏa cấu trúc: Cố tình ghi câu *"Root Cause Attribution: Structural details withheld; use the observed metrics and fault reason."*, triệt tiêu khả năng liên hệ nhân quả của mô hình.
3. Tích lũy không giới hạn: Nhồi toàn bộ danh sách thí nghiệm từ 1 đến 19 khiến prompt phình to, kích hoạt phản xạ reasoning kéo dài (lên tới 4.918 output tokens).

### 5.2. Hợp đồng Prompt Reflection Mới (New Reflection Prompt Contract)

#### A. Khai phóng Biểu thức và Chữ ký AST trong từng Thí nghiệm
Mỗi dòng mô tả thí nghiệm trong `Experiment Details:` sẽ có định dạng:
```
- Experiment <exp_id>: Expression=<expression> | AST=<semantic_signature> | Sharpe=<sharpe> | TO=<turnover> | Fit=<fitness> | Status=<status> | Rejections=<rejection_reasons>
```
Nếu thí nghiệm bị lỗi `STATIC_VALID`, ghi kèm lỗi chi tiết từ AST validator:
```
- Experiment <exp_id>: Expression=<expression> | Status=REJECTED | Rejections=['STATIC_VALID: Arity mismatch for ts_mean (expected 2, got 1)']
```

#### B. Xóa bỏ Phong tỏa Cấu trúc & Bơm Dữ liệu Chẩn đoán Thực tế
Thay thế việc ghi câu phong tỏa cứng bằng việc đọc trực tiếp dữ liệu từ `diag_report` (kiểu `DiagnosticReport`):
```python
if diag_report:
    if diag_report.fault_reason:
        lines.append(f"Diagnostic Fault Reason: {diag_report.fault_reason}")
    if diag_report.root_cause_attribution:
        lines.append(f"Root Cause Attribution: {diag_report.root_cause_attribution}")
    if diag_report.fault_culprit:
        lines.append(f"Diagnostic Culprit: {diag_report.fault_culprit}")
    if diag_report.actionable_prescription:
        lines.append(f"Diagnostic Prescription: {diag_report.actionable_prescription}")
    if diag_report.stability_flag:
        lines.append(f"Stability Flag: {diag_report.stability_flag} ({diag_report.stability_summary})")
```

#### C. Áp dụng Cửa sổ Trượt (Sliding Window Context Bounding)
Giới hạn số lượng thí nghiệm chi tiết trong vòng lặp ở mức **tối đa 8 thí nghiệm gần nhất**:
```python
EXPERIMENT_REFLECTION_WINDOW_SIZE = 8
recent_experiments = experiments[-EXPERIMENT_REFLECTION_WINDOW_SIZE:]

lines.append("
Experiment Details (Recent Trials):")
for exp in recent_experiments:
    # Render từng experiment...
```
Các thí nghiệm cũ hơn đã được gói gọn thông tin trong `Total Experiments: {len(experiments)}`, `Peak Metrics: {peak_metrics}` và `Failure Reasons: {failure_reasons}`.

### 5.3. Hợp đồng Mã nguồn (Code Contract) tại `analysis.py`
```python
def _build_reflection_prompt(
    *,
    hypothesis: ResearchHypothesis,
    experiments: list[Experiment],
    peak_metrics: dict[str, Any],
    failure_reasons: list[str],
    diag_report: DiagnosticReport | None = None,
    prior_findings: list[ResearchFinding] | None = None,
) -> tuple[str, str]:
    # System prompt giữ nguyên định dạng JSON contract
    system_prompt = (
        "You are an expert quantitative researcher analyzing alpha experiment results. "
        "Synthesize findings by reflecting on why the hypothesis succeeded or failed, "
        "identifying evidence-grounded economic rationale, market mechanisms, and open research questions. "
        "Respond with structured JSON adhering to the schema:
"
        "{
"
        '  "conclusion": "Evidence-grounded conclusion about the hypothesis",
'
        '  "confidence": "Number between zero and one",
'
        '  "evidence_summary": "Observed supporting and contradicting evidence",
'
        '  "tags": ["tag1", "tag2"],
'
        '  "next_actions": ["Evidence-grounded follow-up question or observation"]
'
        "}"
    )

    lines = [
        f"Hypothesis ID: {hypothesis.hypothesis_id}",
        f"Hypothesis Statement: {hypothesis.statement}",
    ]
    if hypothesis.rationale:
        lines.append(f"Hypothesis Rationale: {hypothesis.rationale}")

    lines.append(f"Total Experiments: {len(experiments)}")
    lines.append(f"Peak Metrics: {peak_metrics}")
    lines.append(f"Failure Reasons: {', '.join(failure_reasons) or 'None'}")

    if diag_report:
        if diag_report.fault_reason:
            lines.append(f"Diagnostic Fault Reason: {diag_report.fault_reason}")
        if diag_report.root_cause_attribution:
            lines.append(f"Root Cause Attribution: {diag_report.root_cause_attribution}")
        if diag_report.fault_culprit:
            lines.append(f"Diagnostic Culprit: {diag_report.fault_culprit}")
        if diag_report.actionable_prescription:
            lines.append(f"Diagnostic Prescription: {diag_report.actionable_prescription}")
        if diag_report.stability_flag:
            lines.append(
                f"Stability Flag: {diag_report.stability_flag} ({diag_report.stability_summary})"
            )

    window_size = 8
    recent_experiments = experiments[-window_size:] if len(experiments) > window_size else experiments
    lines.append(f"
Experiment Details (Recent {len(recent_experiments)} of {len(experiments)} Trials):")
    for exp in recent_experiments:
        exp_passed = exp.evaluation.passed if exp.evaluation else False
        status_str = "PASSED" if exp_passed else "REJECTED"
        
        # Trích xuất biểu thức an toàn
        expr = ""
        cand = getattr(exp, "candidate", None) or getattr(exp, "alpha", None)
        if cand is not None:
            expr = getattr(cand, "expression", "")
        elif isinstance(exp, dict):
            cand_dict = exp.get("candidate", {})
            expr = cand_dict.get("expression", "") if isinstance(cand_dict, dict) else ""
        if not expr and hasattr(exp, "expression"):
            expr = str(getattr(exp, "expression", ""))

        sig = getattr(exp, "semantic_signature", None) or (getattr(cand, "semantic_signature", None) if cand else None)
        sig_part = f" | AST={sig}" if sig else ""
        expr_part = f"Expression={expr} | " if expr else ""

        lines.append(
            f"- Experiment {exp.experiment_id}: {expr_part}{sig_part}"
            f"Sharpe={exp.metrics.get('sharpe', 0.0):.2f}, "
            f"Turnover={exp.metrics.get('turnover', 0.0):.2f}, "
            f"Fitness={exp.metrics.get('fitness', 0.0):.2f}, "
            f"Status={status_str}, "
            f"Rejections={exp.rejection_reasons}"
        )

    if prior_findings:
        lines.append("
Prior Findings Context:")
        for pf in prior_findings[-3:]:
            lines.append(f"- Prior Finding {pf.finding_id}: {pf.conclusion}")

    lines.append("
Reflect on these results and provide the synthesis JSON.")
    user_prompt = "
".join(lines)
    return system_prompt, user_prompt
```

---

## 6. ĐẶC TẢ BỘ TEST KIỂM CHỨNG TDD (TEST SPECIFICATION)

Tệp kiểm thử mới: `tests/unit/test_remediation_audit01_prompts.py`

### 6.1. Test Case 1: Bắt `LLMContractError` và Fallback trong Pivot Hypothesis
```python
def test_hypothesis_pivot_catches_llm_contract_error_and_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """When complete_json raises LLMContractError on batch model, it must fallback to single model."""
    # Mock client where complete_json with ResearchHypothesisBatch raises LLMContractError,
    # but complete_json with HypothesisFormulation returns a valid HypothesisFormulation object.
    # Verify that pivot_formulation is successfully assigned and is not None.
```

### 6.2. Test Case 2: Quét Khử Hoàn toàn Sample Alpha trong Prompt
```python
def test_zero_sample_alpha_in_prompts_audit01() -> None:
    """Verify that no sample alpha formulas exist in hypothesis_nodes and generation prompts."""
    # Scan hypothesis_nodes.py and generation.py source code via AST / regex.
    # Assert: "gross_profit / sales" not in code
    # Assert: "net_income / equity" not in code
    # Assert: "add(cap, 1.0)" not in code
```

### 6.3. Test Case 3: Kiểm tra Loại bỏ Trùng lặp Trường trong `_format_prompt_fields`
```python
def test_format_prompt_fields_eliminates_redundant_flat_fields() -> None:
    """_format_prompt_fields must output categorized fields once without flat_fields duplication."""
    catalog = default_catalog()
    fields = ["sales", "assets", "close", "volume"]
    formatted = _format_prompt_fields(catalog, fields)
    assert "Allowed fields by Category:" in formatted
    assert not formatted.startswith("Allowed fields: ")
    # Verify each field appears only once in the entire formatted string
    for f in fields:
        assert formatted.count(f) == 1
```

### 6.4. Test Case 4: Kiểm tra Reflection Prompt Mở Phong tỏa Biểu thức
```python
def test_reflection_prompt_exposes_expression_and_unmasks_root_cause() -> None:
    """_build_reflection_prompt must include formula expression and eliminate withheld message."""
    # Create CandidateExperiment with candidate.expression = "ts_decay_linear(rank(close), 5)"
    # Create DiagnosticReport with root_cause_attribution = "High turnover driven by noise"
    # Call _build_reflection_prompt
    # Assert: "Expression=ts_decay_linear(rank(close), 5)" in user_prompt
    # Assert: "Root Cause Attribution: High turnover driven by noise" in user_prompt
    # Assert: "Structural details withheld" not in user_prompt
```

### 6.5. Test Case 5: Kiểm tra Cửa sổ Trượt trong Reflection Prompt
```python
def test_reflection_prompt_sliding_window_bounds_experiments() -> None:
    """_build_reflection_prompt must cap experiment details to sliding window of 8."""
    # Create list of 15 CandidateExperiment objects
    # Call _build_reflection_prompt
    # Count occurrences of "- Experiment exp-"
    # Assert: count == 8
    # Assert: "Total Experiments: 15" in user_prompt
```

---

## 7. TIÊU CHÍ NGHIỆM THU (ACCEPTANCE CRITERIA)

| Mã tiêu chí | Mô tả tiêu chí nghiệm thu | Phương pháp kiểm chứng | Trạng thái mục tiêu |
| :--- | :--- | :--- | :---: |
| **AC-1** | Pivot node phục hồi khi gặp `LLMContractError` hoặc `ValidationError`, không rơi vào sập hoặc None | Unit test mô phỏng ngoại lệ provider | **PASSED** |
| **AC-2** | 100% prompt không chứa các biểu thức `gross_profit / sales`, `net_income / equity`, `add(cap, 1.0)` | Quét regex tự động trong test suite | **PASSED** |
| **AC-3** | Chiều dài prompt trường trong `generation.py` giảm >4.500 ký tự (>40% token đầu vào của bước sinh alpha) | So sánh độ dài chuỗi trước/sau | **PASSED** |
| **AC-4** | Biểu thức FASTEXPR và chữ ký AST xuất hiện trong từng thí nghiệm của prompt reflection | Assert chuỗi trong `_build_reflection_prompt` | **PASSED** |
| **AC-5** | Chuỗi `"Structural details withheld"` hoàn toàn bị xóa bỏ; chẩn đoán thật được xuất hiện | Assert phủ định trong test | **PASSED** |
| **AC-6** | Prompt reflection khống chế tối đa 8 thí nghiệm gần nhất khi số lượng thí nghiệm lớn | Kiểm tra sliding window test | **PASSED** |
| **AC-7** | Toàn bộ bộ test hiện tại (>1.380 unit tests) chạy thành công không có regression | `uv run pytest tests/unit -m "not slow" -q` | **100% PASSED** |

---

## 8. PHÂN TÍCH RỦI RO & KẾ HOẠCH ROLLBACK

### 8.1. Rủi ro Kỹ thuật
1. **Rủi ro rò rỉ biểu thức làm bias reflection:**
   - *Đánh giá:* Không có rủi ro. Reflection là bước đánh giá hậu kỳ (post-hoc synthesis) về kết quả thực nghiệm của chính vòng lặp đó. Việc cho mô hình biết công thức nào tạo ra kết quả Sharpe âm là bắt buộc để mô hình suy luận logic toán học, hoàn toàn không vi phạm nguyên tắc debiasing (vốn chỉ cấm mớm công thức mẫu trước khi sinh alpha).
2. **Rủi ro ảnh hưởng tới các parser cũ của prompt fields:**
   - *Đánh giá:* Đã kiểm tra repository: chỉ có duy nhất `tests/integration/test_datafield_llm_worldquant_flow.py` phụ thuộc vào chuỗi `"Allowed fields: "`. Việc cập nhật đồng thời trong spec giải quyết dứt điểm rủi ro này.

### 8.2. Kế hoạch Phục hồi (Rollback Strategy)
Trong trường hợp phát hiện bất thường trong quá trình triển khai:
1. Revert tập commit thay đổi về trạng thái ổn định trước đó:
   ```bash
   git checkout main -- src/brain_research/graph/nodes/hypothesis_nodes.py
   git checkout main -- src/brain_research/application/generation.py
   git checkout main -- src/brain_research/application/analysis.py
   ```
2. Chạy lại kiểm thử hồi quy để xác nhận hệ thống trở về baseline an toàn:
   ```bash
   uv run pytest tests/unit -m "not slow" -q
   ```
