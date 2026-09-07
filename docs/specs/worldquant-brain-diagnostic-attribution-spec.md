# Đặc tả kỹ thuật — Sửa đổi Cơ chế Chẩn đoán Quy kết Lỗi (Diagnostic Attribution), Tính toán Peak Metrics và Phân định Phản hồi Turnover

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-08  
**Mục tiêu:** Phân tích nguyên nhân gốc rễ và đặc tả giải pháp kỹ thuật sửa đổi cơ chế chẩn đoán sai lệch (false attribution) trong trace `0a73b40b958d8af165f8a12b26f8f7d1`: ngăn chặn lỗi quy kết `UNSTABLE_DENOMINATOR` trên các biểu thức không có phép chia, khắc phục tính toán `max_sharpe = 0.0` trong Peak Metrics khi toàn bộ Sharpe thử nghiệm là số âm, và chuẩn hóa phân định phản hồi giữa `LOW_TURNOVER` (< 0.01) và `HIGH_TURNOVER` (> 0.70) trong prompt LLM và hệ thống lập kế hoạch.  
**Tài liệu tham chiếu:**  
- `src/brain_research/application/analysis.py`  
- `src/brain_research/application/generation.py`  
- `src/brain_research/application/planner.py`  
- `src/brain_research/agents/evaluation_agent.py`  
- `src/brain_research/agents/alpha_agent.py`  
- `src/brain_research/domain/transformations.py`  
- `docs/specs/worldquant-brain-two-branch-trap-and-turnover-remediation.md`  
- `docs/specs/worldquant-brain-alpha-state-contract.md`  
**Giả định (Assumptions):**  
- Hệ thống phân tích cú pháp AST (`parse_fast_expr`) của `transformations.py` cung cấp thông tin cấu trúc chính xác để xác định sự tồn tại của toán tử chia (`divide`, `/`) và vị trí node mẫu số.  
- Tiêu chuẩn mô phỏng WorldQuant Brain quy định biên độ Turnover In-Sample (IS) hợp lệ là `0.01 <= turnover <= 0.70`. Giá trị `turnover < 0.01` cấu thành lỗi `LOW_TURNOVER` (tín hiệu đóng băng, không giao dịch), trong khi `turnover > 0.70` cấu thành lỗi `HIGH_TURNOVER` (giao dịch quá mức / churn).  
- Một chu kỳ nghiên cứu giả thuyết có thể chứa danh sách các thực nghiệm mà toàn bộ Sharpe đều âm; hệ thống phải phản ánh trung thực phân phối thực nghiệm này thay vì gán giá trị mặc định 0.0.  
**Câu hỏi mở (Open Questions):**  
- Khi một alpha vừa có `LOW_TURNOVER` (< 0.01) vừa có `LOW_SHARPE` âm, chiến lược prompt và planner nên ưu tiên tăng tần suất giao dịch (rút ngắn lookback window) hay thay thế toàn bộ feature cơ bản?  
- Đối với các hàm chuẩn hóa ngoại lai như `clip` và `quantile`, có nên bổ sung cảnh báo riêng nếu drawdown xuất phát từ hiện tượng lệch cụm trọng số (concentration risk)?  
**Người/agent tạo:** Subagent (DeepSeek Harness)  
**Lịch sử thay đổi (Change Log):**  
- 2026-09-08: Khởi tạo tài liệu đặc tả kỹ thuật sửa đổi diagnostic attribution, peak metrics max_sharpe, và chuẩn hóa prompt turnover feedback dựa trên phân tích thực tế từ trace `0a73b40b958d8af165f8a12b26f8f7d1`.

---

## 1. Bối cảnh & Hiện tượng Lỗi Thực tế (Trace `0a73b40b958d8af165f8a12b26f8f7d1`)

Trong quá trình vận hành tự động vòng lặp nghiên cứu alpha của WorldQuant Brain Alpha Factory, trace thực thi `0a73b40b958d8af165f8a12b26f8f7d1` đã ghi nhận chuỗi hành vi chẩn đoán và phản hồi lệch lạc nghiêm trọng giữa module phân tích định lượng (`AlphaDiagnosticEngine`, `FindingSynthesizer`) và các LLM Prompt Generator. 

### 1.1. Biểu thức mục tiêu và kết quả mô phỏng
Biểu thức alpha được kiểm thử trong trace:
```text
group_neutralize(multiply(rank(fscore_bfl_quality), rank(cashflow_efficiency_rank_derivative)), exchange)
```
Kết quả mô phỏng thực tế:
- `sharpe`: `-0.37` (Hiệu quả kém, lợi nhuận âm liên tục)
- `turnover`: `0.01` (Cực thấp, nằm ở ngưỡng sàn 1% của WQB, vi phạm điều kiện thanh khoản tối thiểu)
- `drawdown`: `0.30` (Vượt ngưỡng rủi ro cho phép `0.25`)
- Trạng thái kiểm duyệt: `REJECTED` với các mã vi phạm: `DRAWDOWN_EXCEEDED`, `LOW_TURNOVER`, `LOW_SHARPE`.

### 1.2. Ba triệu chứng chẩn đoán sai lệch (False Attributions)

1. **Chẩn đoán sai lỗi mẫu số (`UNSTABLE_DENOMINATOR`) trên biểu thức không có phép chia**:
   - Hệ thống chẩn đoán gán:
     ```text
     Diagnostic Culprit: rank(fscore_bfl_quality)
     Fault Reason: UNSTABLE_DENOMINATOR
     Root Cause: Instability/Drawdown is driven by unconstrained denominator 'rank(fscore_bfl_quality)'.
     Actionable Prescription: Wrap denominator with 'max(abs(rank(fscore_bfl_quality)), 0.01)' or apply rank normalization.
     ```
   - *Nghịch lý thực tế*: Biểu thức hoàn toàn là phép nhân (`multiply`) giữa hai hạng tử đã được xếp hạng (`rank`) và trung hòa theo sàn (`group_neutralize`). Biểu thức **không hề chứa toán tử chia (`divide`, `/`) hay bất kỳ đại lượng mẫu số nào**. Hạng tử `rank(fscore_bfl_quality)` là một nhân tố xếp hạng độc lập từ 0 đến 1, không thể là một "mẫu số mất ổn định".

2. **Tính toán sai lệch `max_sharpe = 0.0` trong Peak Metrics**:
   - Khi tổng hợp kết quả của giả thuyết để gửi cho LLM `SynthesisReflection`, khối thông tin `Peak Metrics` hiển thị:
     ```json
     {
       "max_sharpe": 0.0,
       "best_turnover": 0.0,
       "best_fitness": 0.0,
       "total_experiments": 1,
       "supporting_count": 0,
       "contradicting_count": 1,
       "has_passed": false
     }
     ```
   - *Nghịch lý thực tế*: Mọi thực nghiệm thực tế chỉ đạt Sharpe âm (`-0.37`). Việc gán cứng `max_sharpe = 0.0` khiến LLM hiểu sai rằng biểu thức đã từng đạt mức hòa vốn (Sharpe = 0.0), đồng thời kéo theo `best_turnover = 0.0` và `best_fitness = 0.0`, bóp méo toàn bộ dữ liệu định lượng thực nghiệm.

3. **Gán nhãn sai `[FAILED - High Turnover (0.01)]` và phản hồi ngược logic tài chính**:
   - Trong prompt phản hồi lịch sử gửi cho LLM Alpha Generator, hệ thống hiển thị:
     ```text
     - [FAILED - High Turnover (0.01)]: 'group_neutralize(...)' -> Reason: Turnover exceeded the policy limit. Fix: reduce trading churn or sensitivity using available Time Series smoothing or regime-filtering options in context.
       => Biểu thức '...' đạt Sharpe=-0.37 nhưng bị vi phạm Turnover=0.01. Hãy đề xuất các phương án catalog-valid làm giảm turnover và kiểm chứng độc lập qua simulation.
     ```
   - *Nghịch lý thực tế*: Turnover `0.01` (1%) là cực kỳ thấp, vi phạm cận dưới `LOW_TURNOVER`. Thế nhưng prompt lại kết luận là "High Turnover" và yêu cầu *"giảm trading churn"*, *"làm giảm turnover"* bằng cách bọc thêm `ts_decay_linear` hay `ts_mean`. Nếu áp dụng làm mượt trên một tín hiệu vốn đã có turnover 0.01, turnover sẽ tiếp tục tụt về 0.00, phá hủy hoàn toàn khả năng giao dịch của alpha.

---

## 2. Phân tích Nguyên nhân Gốc rễ trong Codebase (Root Cause Analysis)

### 2.1. Nguy cơ tự động quy kết `UNSTABLE_DENOMINATOR` trong `analysis.py`

Vị trí code tại `src/brain_research/application/analysis.py`, dòng 302-322:

```python
        # 2. Toxic Denominator / Drawdown failure
        elif (
            any(a.role == "Noise / Toxic Denominator" for a in attributions)
            or drawdown > 0.25
            or any("DRAWDOWN" in m or "MARGIN" in m for m in failure_modes)
        ):
            denom_attrs = [a for a in attributions if a.role == "Noise / Toxic Denominator"]
            culprit_attr = denom_attrs[0] if denom_attrs else attributions[0]
            culprit_attr.is_fault_culprit = True
            culprit_attr.fault_reason = "UNSTABLE_DENOMINATOR"
            fault_culprit = culprit_attr.component_expression
            fault_reason = "UNSTABLE_DENOMINATOR"

            root_cause_attribution = (
                f"Instability/Drawdown is driven by unconstrained denominator '{fault_culprit}'."
            )
            actionable_prescription = (
                f"Wrap denominator with 'max(abs({fault_culprit}), 0.01)' or apply rank normalization."
            )
            culprit_attr.actionable_prescription = actionable_prescription
```

**Phân tích lỗi logic:**
- Điều kiện `elif` được kích hoạt khi `drawdown > 0.25` hoặc có nhãn `DRAWDOWN` trong `failure_modes`.
- Tuy nhiên, bên trong khối lệnh, tác giả giả định rằng *mọi trường hợp Drawdown cao đều do lỗi mẫu số gây ra*.
- Khi biểu thức không có bất kỳ thành phần nào mang role `"Noise / Toxic Denominator"`, biến `denom_attrs` trở thành danh sách rỗng (`[]`).
- Biểu thức fallback `denom_attrs[0] if denom_attrs else attributions[0]` đã lấy ngay phần tử đầu tiên `attributions[0]` (trong trace là `rank(fscore_bfl_quality)`).
- Hệ thống cưỡng bức gán `fault_reason = "UNSTABLE_DENOMINATOR"` và in ra thông báo vô căn cứ rằng drawdown là do mẫu số không bị ràng buộc.

### 2.2. Khởi tạo `max_sharpe = 0.0` trong `FindingSynthesizer`

Vị trí code tại `src/brain_research/application/analysis.py`, dòng 777-814:

```python
        max_sharpe = 0.0
        best_exp: Experiment | None = None
        has_passed = False

        for exp in hyp_exps:
            metrics = exp.metrics
            sharpe = metrics.get("sharpe", 0.0)
            turnover = metrics.get("turnover", 0.0)
            ...
            if sharpe > max_sharpe:
                max_sharpe = sharpe
                best_exp = exp
```

**Phân tích lỗi logic:**
- Biến `max_sharpe` được khởi tạo bằng giá trị số thực `0.0`.
- Khi một giả thuyết mới thất bại và tất cả các thực nghiệm đều có Sharpe âm (ví dụ `-0.37`, `-1.20`), phép so sánh `sharpe > max_sharpe` (`-0.37 > 0.0`) trả về `False`.
- Hệ quả kép:
  1. `max_sharpe` không bao giờ được cập nhật, giữ nguyên giá trị giả tạo `0.0`.
  2. `best_exp` giữ nguyên `None`.
- Dẫn đến tại dòng 806-814:
  ```python
  peak_metrics: dict[str, Any] = {
      "max_sharpe": max_sharpe,  # Trả về 0.0
      "best_turnover": best_exp.metrics.get("turnover", 0.0) if best_exp else 0.0,  # best_exp is None => 0.0
      "best_fitness": best_exp.metrics.get("fitness", 0.0) if best_exp else 0.0,    # best_exp is None => 0.0
      ...
  }
  ```
- Dữ liệu rác này được đóng gói trực tiếp vào prompt `_build_reflection_prompt` gửi sang LLM.

### 2.3. Bẫy gộp chuỗi `"TURNOVER"` trong `evaluation_agent.py`, `generation.py` và `planner.py`

Vấn đề xuất phát từ việc quy chụp từ khóa `"TURNOVER"` mà không kiểm tra độ lớn định lượng:

1. **Tại `src/brain_research/agents/evaluation_agent.py` (dòng 57-64)**:
   ```python
   if (
       turnover > 0.70
       or "THRESHOLD_FAILED:turnover" in reasons_set
       or any("TURNOVER" in r for r in reasons_set)
   ):
       if "HIGH_TURNOVER" not in extracted:
           extracted.append("HIGH_TURNOVER")
   ```
   Nếu kết quả mô phỏng trả về lý do `THRESHOLD_FAILED:turnover` (do turnover < 0.01) hoặc `LOW_TURNOVER`, điều kiện `any("TURNOVER" in r for r in reasons_set)` lập tức thỏa mãn và cưỡng bức thêm `HIGH_TURNOVER` vào danh sách lỗi!

2. **Tại `src/brain_research/application/generation.py` (dòng 1154-1172 và 1301-1319)**:
   ```python
   elif (
       turnover > 0.70
       or "HIGH_TURNOVER" in reasons_combined
       or "TURNOVER" in reasons_combined
   ):
       lines.append(
           f"- [FAILED - High Turnover ({turnover:.2f})]: '{expr}' -> "
           "Reason: Turnover exceeded the policy limit. Fix: reduce trading churn..."
       )
   ```
   Do `reasons_combined` chứa từ khóa `TURNOVER`, nhánh High Turnover được kích hoạt bất chấp giá trị `turnover = 0.01`.

3. **Tại `src/brain_research/application/planner.py` (dòng 707-765)**:
   ```python
   if "HIGH_TURNOVER" in failure_str or "TURNOVER" in failure_str:
       decay_window = _select_decay_window(...)
       ...
       # Lập kế hoạch bọc ts_decay_linear để "giảm turnover" cho alpha turnover 0.01!
   ```

4. **Tại `src/brain_research/agents/alpha_agent.py` (dòng 602 & 715)**:
   ```python
   has_turnover = "HIGH_TURNOVER" in reason_upper or "TURNOVER" in reason_upper
   ...
   elif has_turnover:
       # Áp dụng đột biến làm mượt giảm churn
   ```

---

## 3. Thiết kế Giải pháp Kỹ thuật Chi tiết (Detailed Technical Design)

### 3.1. Cơ chế xác thực Mẫu số AST và Tách bạch Chẩn đoán Drawdown

Để loại bỏ triệt để lỗi gán nhãn sai `UNSTABLE_DENOMINATOR`, hệ thống phân tích định lượng phải tuân thủ nguyên tắc: **Chỉ được gán lỗi mẫu số khi và chỉ khi biểu thức có chứa toán tử chia và hạng tử bị chỉ điểm thực sự nằm ở vị trí mẫu số.**

#### 3.1.1. Hàm xác định sự tồn tại của toán tử chia và trích xuất mẫu số
Bổ sung tiện ích phân tích cú pháp AST trong `src/brain_research/domain/transformations.py` hoặc `src/brain_research/application/analysis.py`:

```python
def has_division_operator(expression: str) -> bool:
    """Check if expression contains division operations either as function or operator."""
    clean = expression.strip()
    if "divide(" in clean or " / " in clean or "/" in clean:
        try:
            ast = parse_fast_expr(clean)
            return _has_division_node(ast)
        except Exception:
            # Fallback to lexical verification if AST fails
            return "divide(" in clean or "/" in clean
    return False

def _has_division_node(node: ASTNode) -> bool:
    """Recursively search AST for division function or binary operator '/'."""
    if node.kind == "function" and node.value == "divide":
        return True
    if node.kind == "binary_op" and node.value == "/":
        return True
    return any(_has_division_node(child) for child in node.children)

def extract_denominator_components(expression: str) -> list[str]:
    """Extract sub-expressions that act strictly as denominators in division operations."""
    try:
        ast = parse_fast_expr(expression)
    except Exception:
        return []

    denominators: list[str] = []

    def _walk(node: ASTNode) -> None:
        if node.kind == "function" and node.value == "divide" and len(node.children) >= 2:
            # The second child is the denominator: divide(numerator, denominator)
            denominators.append(node.children[1].to_expr().strip())
        elif node.kind == "binary_op" and node.value == "/" and len(node.children) >= 2:
            # The right child is the denominator: left / right
            denominators.append(node.children[1].to_expr().strip())
        for child in node.children:
            _walk(child)

    _walk(ast)
    return denominators
```

#### 3.1.2. Tái cấu trúc logic `attribute_faults` trong `analysis.py`

Thay đổi cấu trúc phân nhánh ưu tiên trong `AlphaDiagnosticEngine.attribute_faults`:
1. **Phân nhánh Turnover**: Tách rõ `HIGH_TURNOVER` và `LOW_TURNOVER`.
2. **Phân nhánh Mẫu số không ổn định (`UNSTABLE_DENOMINATOR`)**:
   - Chỉ kích hoạt khi:
     ```python
     has_division = has_division_operator(expression)
     denom_candidates = [
         a for a in attributions 
         if a.role == "Noise / Toxic Denominator" or a.component_expression in extract_denominator_components(expression)
     ]
     ```
   - Chỉ gán `fault_reason = "UNSTABLE_DENOMINATOR"` khi `has_division and len(denom_candidates) > 0`.
   - Chọn `culprit_attr = denom_candidates[0]`.
3. **Phân nhánh Drawdown cao không do mẫu số (`HIGH_DRAWDOWN_VOLATILITY`)**:
   - Kích hoạt khi `drawdown > 0.25` hoặc `failure_modes` chứa `"DRAWDOWN"` / `"MARGIN"` nhưng **KHÔNG có mẫu số**.
   - Gán `fault_reason = "HIGH_DRAWDOWN_VOLATILITY"` (hoặc `UNHEDGED_DRAWDOWN`).
   - Lựa chọn `culprit_attr`:
     - Chọn thành phần không phải là bộ lọc/chuẩn hóa (`a.role != "Normalizer / Filter"`) có độ nhạy biến động lớn nhất.
   - Sinh `root_cause_attribution`:
     `"High drawdown ({drawdown:.1%}) is driven by unhedged volatility in sub-term '{fault_culprit}' without adequate market/sector neutralization."`
   - Sinh `actionable_prescription`:
     `"Apply sector neutralization 'group_neutralize({fault_culprit}, subindustry)' or add risk-bounding via 'clip' / 'quantile'."`

### 3.2. Chuẩn hóa Tính toán `max_sharpe` và Peak Metrics trong `FindingSynthesizer`

Vị trí: `src/brain_research/application/analysis.py`, phương thức `synthesize`.

#### 3.2.1. Logic tính toán bất biến cho Sharpe âm và danh sách rỗng
```python
        max_sharpe: float = float("-inf")
        best_exp: Experiment | None = None
        has_passed = False

        for exp in hyp_exps:
            metrics = exp.metrics or {}
            sharpe = metrics.get("sharpe", float("-inf"))
            turnover = metrics.get("turnover", 0.0)
            passed = exp.evaluation.passed if exp.evaluation else False

            if passed or (sharpe >= 1.25 and turnover <= 0.70):
                supporting.append(exp.experiment_id)
                has_passed = True
            elif sharpe < 0.8 or any("SHARPE" in r for r in exp.rejection_reasons):
                contradicting.append(exp.experiment_id)

            # Cập nhật best_exp và max_sharpe chuẩn xác kể cả khi Sharpe âm
            if sharpe > max_sharpe or best_exp is None:
                max_sharpe = sharpe
                best_exp = exp

            for reason in exp.rejection_reasons:
                if reason not in all_failures:
                    all_failures.append(reason)

        # Bảo đảm an toàn khi hyp_exps có metrics thiếu trường "sharpe"
        if max_sharpe == float("-inf"):
            max_sharpe = 0.0
            best_exp = hyp_exps[0] if hyp_exps else None
```

#### 3.2.2. Đảm bảo tính nhất quán của `peak_metrics`
```python
        peak_metrics: dict[str, Any] = {
            "max_sharpe": round(max_sharpe, 4),
            "best_turnover": round(best_exp.metrics.get("turnover", 0.0), 4) if best_exp else 0.0,
            "best_fitness": round(best_exp.metrics.get("fitness", 0.0), 4) if best_exp else 0.0,
            "total_experiments": len(hyp_exps),
            "supporting_count": len(supporting),
            "contradicting_count": len(contradicting),
            "has_passed": has_passed,
        }
```
*Kết quả đạt được*: Với trace `0a73b40b958d8af165f8a12b26f8f7d1`, `max_sharpe` sẽ phản ánh chính xác `-0.37`, `best_turnover` là `0.01`, `best_fitness` là giá trị thực tế của thử nghiệm, giúp LLM nhận định rõ ràng thất bại của giả thuyết.

### 3.3. Chuẩn hóa Phân định Phản hồi `LOW_TURNOVER` và `HIGH_TURNOVER`

#### 3.3.1. Phân loại chuẩn trong `evaluation_agent.py`
Cập nhật phương thức `_extract_failure_reasons` tại `src/brain_research/agents/evaluation_agent.py`:

```python
        # Phân định rõ ràng Turnover vi phạm cận trên (> 0.70) và cận dưới (< 0.01)
        if turnover > 0.70 or "THRESHOLD_FAILED:max_turnover" in reasons_set or "HIGH_TURNOVER" in reasons_set:
            if "HIGH_TURNOVER" not in extracted:
                extracted.append("HIGH_TURNOVER")
        elif (0.0 < turnover < 0.01) or "THRESHOLD_FAILED:min_turnover" in reasons_set or "LOW_TURNOVER" in reasons_set:
            if "LOW_TURNOVER" not in extracted:
                extracted.append("LOW_TURNOVER")
        elif "THRESHOLD_FAILED:turnover" in reasons_set:
            if turnover > 0.70:
                if "HIGH_TURNOVER" not in extracted:
                    extracted.append("HIGH_TURNOVER")
            elif turnover < 0.01:
                if "LOW_TURNOVER" not in extracted:
                    extracted.append("LOW_TURNOVER")
```

#### 3.3.2. Chuẩn hóa định dạng Prompt trong `generation.py`
Cập nhật cả 2 khối định dạng feedback (`_format_history_feedback` và `_format_feedback_item`) trong `src/brain_research/application/generation.py`:

```python
        # 1. High Turnover (> 0.70)
        if turnover > 0.70 or "HIGH_TURNOVER" in reasons_combined:
            lines.append(
                f"- [FAILED - High Turnover ({turnover:.2f})]: '{expr}' -> "
                "Reason: Turnover exceeded policy ceiling (> 0.70). Fix: reduce trading churn "
                "using Time Series smoothing (ts_decay_linear, ts_mean) or increase lookback window."
            )
            lines.append(
                f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                f"Rejections: {reasons_str}"
            )
            lines.append(
                f"  => Biểu thức '{expr}' đạt Sharpe={sharpe:.2f} nhưng bị vi phạm High Turnover={turnover:.2f} (> 0.70). "
                "Hãy đề xuất các phương án catalog-valid làm giảm turnover (làm mượt chuỗi thời gian)."
            )

        # 2. Low Turnover (< 0.01)
        elif (0.0 < turnover < 0.01) or "LOW_TURNOVER" in reasons_combined:
            lines.append(
                f"- [FAILED - Low Turnover ({turnover:.2f})]: '{expr}' -> "
                "Reason: Turnover below policy floor (< 0.01), indicating an inactive/stagnant signal. "
                "Fix: shorten lookback window, reduce excessive decay/smoothing, or introduce price/volume dynamics."
            )
            lines.append(
                f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                f"Rejections: {reasons_str}"
            )
            lines.append(
                f"  => Biểu thức '{expr}' đạt Sharpe={sharpe:.2f} nhưng bị vi phạm Low Turnover={turnover:.2f} (< 0.01). "
                "Tín hiệu bị đóng băng hoặc làm mượt quá mức. Hãy rút ngắn cửa sổ trễ hoặc loại bỏ các toán tử làm chậm tín hiệu."
            )
```

#### 3.3.3. Cập nhật cơ chế lập kế hoạch (`planner.py`) và đột biến (`alpha_agent.py`)
- Trong `planner.py`:
  - Thay đổi điều kiện: `if "HIGH_TURNOVER" in failure_str:` mới áp dụng `_select_decay_window` và bọc thêm hàm làm mượt.
  - Bổ sung nhánh: `if "LOW_TURNOVER" in failure_str:`, đề xuất giải pháp rút ngắn cửa sổ trễ (ví dụ: chuyển lookback từ 60 xuống 10, hoặc thay `ts_mean(x, 60)` bằng `ts_delta(x, 5)`).
- Trong `alpha_agent.py`:
  - Thay thế `has_turnover = "HIGH_TURNOVER" in reason_upper or "TURNOVER" in reason_upper` thành:
    ```python
    has_high_turnover = "HIGH_TURNOVER" in reason_upper or (turnover > 0.70)
    has_low_turnover = "LOW_TURNOVER" in reason_upper or (0.0 < turnover < 0.01)
    ```
  - Không kích hoạt logic giảm churn khi `has_low_turnover` là `True`.

---

## 4. Hợp đồng Dữ liệu & Logic Thay đổi (Contracts & Schemas)

### 4.1. Hợp đồng Phân loại Lỗi Định lượng (Quantitative Fault Enum / Taxonomy)

| Fault Code | Tiêu chí Định lượng Kích hoạt | Yêu cầu Mẫu số AST | Hành động Đề xuất (Actionable Prescription) |
| :--- | :--- | :--- | :--- |
| `HIGH_TURNOVER_DRIVER` | `turnover > 0.70` hoặc có `HIGH_TURNOVER` | Không yêu cầu | Bọc hàm làm mượt `ts_decay_linear` / `ts_mean` hoặc tăng lookback window |
| `LOW_TURNOVER_STAGNATION` | `0.0 < turnover < 0.01` hoặc có `LOW_TURNOVER` | Không yêu cầu | Rút ngắn lookback window, bỏ bớt bộ làm mượt, tăng độ nhạy tín hiệu |
| `UNSTABLE_DENOMINATOR` | `drawdown > 0.25` và biểu thức có toán tử chia và mẫu số không chặn | **BẮT BUỘC CÓ MẪU SỐ** | Bọc mẫu số bằng `max(abs(denom), 0.01)` hoặc chuẩn hóa `rank(denom)` |
| `HIGH_DRAWDOWN_VOLATILITY` | `drawdown > 0.25` hoặc `DRAWDOWN_EXCEEDED` nhưng **KHÔNG CÓ PHÉP CHIA** | **KHÔNG CÓ MẪU SỐ** | Bọc `group_neutralize(..., subindustry)` hoặc áp dụng `clip` / `quantile` |
| `NOISY_SUBTERM` | `sharpe < 0.80` và không vi phạm drawdown nặng | Không yêu cầu | Thay thế bằng nhân tố trực giao hoặc bọc `group_rank` / `ts_zscore` |

### 4.2. Hợp đồng Payload Peak Metrics (`SynthesisReflection`)

```typescript
interface PeakMetricsPayload {
  max_sharpe: number;          // Giá trị Sharpe lớn nhất thực tế (kể cả số âm), không bao giờ fallback 0.0 nếu có exp
  best_turnover: number;       // Turnover tương ứng của experiment có Sharpe tốt nhất
  best_fitness: number;        // Fitness tương ứng của experiment có Sharpe tốt nhất
  total_experiments: number;   // Tổng số experiment thuộc giả thuyết
  supporting_count: number;    // Số experiment pass IS
  contradicting_count: number; // Số experiment fail IS
  has_passed: boolean;         // Có ít nhất 1 experiment pass toàn bộ gate
}
```

### 4.3. Hợp đồng Prompt Feedback Item

```typescript
interface PromptFeedbackItem {
  label: string;               // "[FAILED - High Turnover (0.85)]" hoặc "[FAILED - Low Turnover (0.01)]"
  expression: string;          // Biểu thức alpha
  reason: string;              // Giải thích nguyên nhân định lượng
  fix_guidance: string;        // Hướng dẫn khắc phục tương ứng với loại vi phạm
  vietnamese_lesson: string;   // Khuyến nghị hành động bằng tiếng Việt cho LLM Generator
}
```

---

## 5. Tiêu chí Nghiệm thu (Acceptance Criteria)

- **AC-1 (Zero-Division Drawdown Protection)**: Biểu thức `group_neutralize(multiply(rank(fscore_bfl_quality), rank(cashflow_efficiency_rank_derivative)), exchange)` với metrics `drawdown = 0.30, sharpe = -0.37` khi chạy qua `AlphaDiagnosticEngine.attribute_faults` **TUYỆT ĐỐI KHÔNG** trả về `fault_reason = "UNSTABLE_DENOMINATOR"` và không chứa chuỗi `"unconstrained denominator"`. Lỗi phải được phân loại về `HIGH_DRAWDOWN_VOLATILITY` hoặc `NOISY_SUBTERM`.
- **AC-2 (True Denominator Verification)**: Biểu thức `divide(ts_rank(close, 5), cap)` với metrics `drawdown = 0.35` phải được chẩn đoán chính xác `UNSTABLE_DENOMINATOR` với culprit là `cap`.
- **AC-3 (Negative Sharpe Peak Metrics Accuracy)**: Với một giả thuyết có danh sách thực nghiệm mang Sharpe âm (ví dụ `[-0.37, -0.85]`), `FindingSynthesizer.synthesize` phải trả về `peak_metrics["max_sharpe"] = -0.37`, `best_exp` không được là `None`, và `best_turnover`, `best_fitness` phải trích xuất đúng từ thực nghiệm đạt Sharpe `-0.37`.
- **AC-4 (Low Turnover Differentiation)**: Một alpha có `turnover = 0.01` (hoặc `0.005`) và vi phạm policy khi format qua `generation.py` phải hiển thị nhãn `[FAILED - Low Turnover (0.01)]`, đề xuất tăng độ nhạy / rút ngắn lookback; **TUYỆT ĐỐI KHÔNG** được gán nhãn `High Turnover` hay khuyên "giảm trading churn".
- **AC-5 (High Turnover Differentiation)**: Một alpha có `turnover = 0.85` khi format qua `generation.py` phải hiển thị nhãn `[FAILED - High Turnover (0.85)]` và khuyến nghị bọc time-series smoothing.
- **AC-6 (Planner & Mutation Alignment)**: Module `planner.py` và `alpha_agent.py` không được áp dụng các đột biến tăng lookback window hay bọc `ts_decay_linear` đối với các alpha có lỗi `LOW_TURNOVER`.
- **AC-7 (Regression Test Integrity)**: Toàn bộ test suite hiện hành (`uv run pytest tests/unit -m "not slow" -q`) tiếp tục vượt qua 100%, không phát sinh lỗi phá vỡ hợp đồng state hay serialization.

---

## 6. Kế hoạch Kiểm chứng Thực nghiệm (Test Plan & Verification Commands)

### 6.1. Unit Test Mới Cần Bổ Sung
1. `tests/unit/test_diagnostic_attribution_fixes.py`:
   - `test_no_division_drawdown_does_not_trigger_unstable_denominator()`: Kiểm tra trực tiếp biểu thức trace `group_neutralize(multiply(rank(...), rank(...)), exchange)`.
   - `test_has_division_operator_and_denominators()`: Kiểm tra parser trích xuất đúng mẫu số của `divide(a, b)`, `a / b`, `add(a, divide(b, c))`.
   - `test_finding_synthesizer_negative_sharpe_peak_metrics()`: Kiểm tra `max_sharpe` khi toàn bộ experiment có Sharpe âm.
   - `test_turnover_feedback_differentiation()`: Kiểm tra chuỗi prompt sinh ra cho turnover = 0.01 (Low) so với turnover = 0.85 (High).

### 6.2. Lệnh Kiểm thử và Tiêu chuẩn Đầu ra
```bash
# 1. Chạy unit test kiểm tra riêng tính năng chẩn đoán và tổng hợp
uv run pytest tests/unit/test_quantitative_feature_importance.py -q

# 2. Chạy toàn bộ test suite unit test
uv run pytest tests/unit -m "not slow" -q

# 3. Kiểm tra định dạng mã nguồn và typing
uv run ruff check src tests main.py
uv run mypy src/brain_research main.py
```

---

## 7. Phân tích Rủi ro & Kế hoạch Rollback (Risks & Rollback)

### 7.1. Ma trận Rủi ro
| Rủi ro | Mức độ | Biện pháp Giảm thiểu |
| :--- | :---: | :--- |
| **Lỗi parse AST với biểu thức quá phức tạp** | Thấp | Bổ sung cơ chế fallback kiểm tra chuỗi (lexical fallback: kiểm tra sự xuất hiện của ký tự `/` hoặc token `divide`) để không làm gián đoạn luồng chẩn đoán khi gặp lỗi cú pháp bất thường. |
| **Sai lệch kỳ vọng ở các unit test cũ** | Trung bình | Rà soát toàn bộ các assert trong `test_quantitative_feature_importance.py`. Các test case cũ sử dụng `divide(..., cap)` đã có phép chia thực tế nên tiếp tục pass hoàn toàn. |
| **Ảnh hưởng đến các prompt template của LLM** | Thấp | Các thay đổi trong `generation.py` chỉ làm rõ ngữ nghĩa chuỗi mô tả lỗi và hướng dẫn khắc phục; cấu trúc JSON và các schema output của LLM không bị thay đổi. |

### 7.2. Kế hoạch Rollback
- Các thay đổi hoàn toàn nằm trong lớp mã nguồn ứng dụng (`src/brain_research/application/` và `src/brain_research/agents/`), không can thiệp vào cấu trúc cơ sở dữ liệu (database schema), không sinh ra Alembic migration mới và không làm thay đổi định dạng checkpoint của LangGraph.
- Khi phát sinh sự cố hồi quy ngoài ý muốn, chỉ cần thực hiện revert commit trên Git:
  ```bash
  git revert HEAD --no-edit
  uv run pytest tests/unit -m "not slow" -q
  ```
