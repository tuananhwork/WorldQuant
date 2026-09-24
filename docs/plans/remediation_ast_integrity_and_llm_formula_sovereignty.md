# Kế Hoạch Triển Khai: Thẩm Định AST, Bảo Vệ Toàn Vẹn Công Thức và Trao Toàn Quyền Quyết Định Cho LLM

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-24  
**Tác giả / Agent:** Subagent 3 - AST Integrity & Formula Sovereignty Planner  
**Mục tiêu:** Thiết lập kế hoạch kỹ thuật chi tiết để loại bỏ hoàn toàn các cơ chế mã nguồn can thiệp/sửa đổi biểu thức tự động (Deterministic Auto-Repair, Denominator Wrapping, Arity Stripping, Template Mutations); chuẩn hóa trình thẩm định AST Compiler nhằm khắc phục triệt để các lỗi bắt nhầm (False Positive) và lọt lỗi (False Negative); đồng thời chuyển hóa 100% quy trình sửa lỗi cú pháp, mẫu số bất ổn và tối ưu hóa số liệu sang mô hình Phản Hồi Chẩn Đoán Khách Quan (Objective Diagnostic Feedback) để LLM tự quyết định cấu trúc toán học của Alpha thông qua hợp đồng `llm:AlphaRefinementResponse`.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/reports/probe_ast_validation_and_formula_integrity.md`
- `docs/decisions/64-eliminate-rulebased-remediation-and-enable-full-llm-formula-decisions.md` (ADR-64)
- `docs/decisions/70-pure-llm-dual-agent-evolution-harness.md` (ADR-70)
- `docs/decisions/76-eliminate-offline-formula-fallbacks-and-enforce-fail-closed-pure-llm.md` (ADR-76)
- `docs/decisions/93-llm-input-prompt-hardening-clean-truncation-and-catalog-metadata-repair.md` (ADR-93)
- `docs/decisions/95-alpha-evolution-pipeline-remediation-and-near-pass-optimization.md` (ADR-95)
- Mã nguồn lõi: `src/brain_research/domain/alpha.py`, `src/brain_research/domain/transformations.py`, `src/brain_research/application/ast_validator.py`, `src/brain_research/graph/nodes/expression_nodes.py`, `src/brain_research/application/generation.py`, `src/brain_research/agents/alpha_agent.py`  
**Assumption:**
- Mọi mô hình Foundation LLM tích hợp trong hệ thống (Claude 3.5 Sonnet, GPT-4o, Gemini 1.5 Pro) có đầy đủ năng lực suy luận toán học và hiểu rõ ngữ nghĩa FASTEXPR nếu được cung cấp chẩn đoán lỗi (Diagnostic Feedback) cụ thể, khách quan và phi định kiến bằng 100% tiếng Anh chuẩn.
- Nền tảng WorldQuant Brain Direct API thực thi cú pháp FASTEXPR nghiêm ngặt; việc gửi biểu thức chứa mẫu số thả rông hoặc cú pháp không hợp lệ sẽ dẫn đến từ chối mô phỏng hoặc crash tính toán. Do đó, Static Validation phải là một "Người Gác Cổng" (Strict Gatekeeper) kiên quyết từ chối biểu thức không an toàn nhưng tuyệt đối không được tự ý "chữa cháy" thay cho LLM.  
**Câu hỏi mở:**
- Tần suất LLM sửa thành công mẫu số không an toàn qua một lượt gọi `AlphaRefinementResponse` là bao nhiêu? Cần đặt giới hạn `max_repair_attempts` tối đa là bao nhiêu vòng lặp để tránh lãng phí token (khuyến nghị: 2-3 lượt)?  
- Đối với các bài kiểm thử unit hiện hữu đang assert việc tự động chèn `add(abs(x), 0.0001)`, cần lộ trình refactor như thế nào để vừa duy trì coverage >= 80% vừa phản ánh chuẩn xác hợp đồng mới?  
**Người/agent tạo:** Subagent 3 - AST Integrity & Formula Sovereignty Planner  
**Change log:**
- 2026-09-24: Khởi tạo kế hoạch chi tiết khắc phục toàn diện AST Compiler, xóa bỏ can thiệp chuỗi tự động, bãi bỏ template cứng `SubUniverseStabilizer`, và hoàn thiện vòng lặp Diagnostic Feedback cho LLM Refinement.

---

## 1. Bối Cảnh, Động Lực & Vấn Đề Thực Tế (Context & Problem Statement)

### 1.1. Vi Phạm Nguyên Tắc Tối Thượng "100% Công Thức Do LLM Quyết Định"
Theo Quyết định Kiến trúc ADR-64, ADR-70 và quy chuẩn `docs/dev_rules/LLM_PROMPT_RULES.md`, hệ thống nghiên cứu Alpha định lượng tự hành phải để LLM làm chủ 100% cấu trúc toán học và trực giác kinh tế của biểu thức. Mã nguồn Python chỉ đóng vai trò thẩm định kỹ thuật, phát hiện rủi ro và cung cấp phản hồi chẩn đoán khách quan.

Tuy nhiên, cuộc kiểm toán độc lập tại `docs/reports/probe_ast_validation_and_formula_integrity.md` đã phát hiện hệ thống hiện tại đang can thiệp thô bạo vào biểu thức của LLM:
1. **Tự động bọc mẫu số (`stabilize_unstable_denominators`):** Được gọi tự động tại **11 vị trí** trong mã nguồn (`expression_nodes.py`, `generation.py`, `alpha_agent.py`), tự ý biến đổi `divide(a, b)` thành `divide(a, add(abs(b), 0.0001))` hoặc `divide(a, max(abs(b), 0.0001))`. Việc này:
   - Làm triệt tiêu dấu định hướng của mẫu số (phá hủy ý đồ kinh tế khi mẫu số mang ý nghĩa đối xứng như `returns`, `skewness`, `cashflow`).
   - Gán hằng số tùy tiện `0.0001` làm bóp méo quy mô tín hiệu với các trường micro-level.
   - Vi phạm tính toàn vẹn nguồn gốc (Lineage & Provenance): biểu thức lưu trong cơ sở dữ liệu và mô phỏng trên sàn khác hoàn toàn biểu thức LLM sinh ra.
2. **Âm thầm cắt bỏ tham số (Arity Auto-Stripping):** Khi LLM sinh `winsorize(x, 3)` hoặc `scale(x, 1)`, hàm `_validate_cached` trong `domain/alpha.py` âm thầm thực thi `arguments = [arguments[0]]`, che giấu lỗ hổng hiểu biết cú pháp của LLM thay vì báo lỗi để LLM học hỏi và tự điều chỉnh.
3. **Template gán cứng tàn dư (`SubUniverseStabilizer`):** Vẫn tồn tại 5 công thức gán cứng (`group_neutralize(multiply(...))`...) và được gọi tự động trong `evaluation_agent.py` và `evaluator.py`, tạo ra các biến thể đột biến cơ học không qua suy luận.

### 1.2. Sai Lệch Trình Biên Dịch AST (False Positives & False Negatives)
1. **Bắt nhầm nghiêm trọng (False Positives):**
   - **Unit Checking nhân tạo:** Chặn đứng các phép toán ma trận trừ/cộng hằng số vô hướng (`close - 10`, `volume - 1000`, `subtract(close, 10)`) với lỗi `UNIT_INCOMPATIBLE`, dù WQ Brain thực tế hỗ trợ đầy đủ.
   - **Xung đột đơn vị giữa `densify` và `bucket`:** Toán tử `bucket` chưa được khai báo `output_unit = 'Group'`, khiến biểu thức hợp lệ `densify(bucket(rank(close), 5))` bị ném lỗi `SEMANTIC_DENSIFY_UNIT_MISMATCH`.
   - **Tokenizer không nhận diện chuỗi ký tự và boolean:** Ký tự `"` trong `bucket(rank(close), "0, 1, 0.1")` và keyword `false`/`true` trong `bucket(x, 5, false, false)` bị tokenizer coi là lỗi cú pháp hoặc trường dữ liệu không tồn tại.
   - **Hạn chế độ sâu AST cục bộ ($\le 6$ hoặc $\le 8$):** Trong khi sàn cho phép độ sâu 10, một số hàm tự ép trần xuống 6 hoặc 8 làm triệt tiêu các alpha đa tầng.
2. **Lọt lỗi nguy hiểm (False Negatives):**
   - **Lọt phép chia cho 0 tĩnh dạng hàm:** Compiler chỉ kiểm tra `operator == "/"` với mẫu số là `0.0`, hoàn toàn bỏ lọt `divide(close, 0)`, dẫn đến nguy cơ gửi lệnh lỗi làm crash mô phỏng trên sàn WorldQuant Brain.

---

## 2. Nguyên Tắc Bất Biến Của Kế Hoạch (Core Invariant Principles)

1. **LLM Formula Sovereignty (Chủ Quyền Tuyệt Đối Của LLM Đối Với Biểu Thức):**
   - Tuyệt đối không có bất kỳ dòng code Python nào được tự ý nối chuỗi, bọc hàm bảo vệ (`add`, `abs`, `max`), cắt bỏ đối số, hoặc thay thế toán tử vào biểu thức của LLM.
   - Mọi thay đổi về công thức đều phải xuất phát từ đầu ra của LLM (`llm:AlphaRefinementResponse` hoặc `llm:AlphaGeneration`).
2. **Fail-Closed & Objective Diagnostic Guard (Thẩm Định Chặt Chẽ & Phản Hồi Khách Quan):**
   - Nếu biểu thức vi phạm cú pháp, chứa phép chia cho 0 tĩnh, mẫu số chưa được bảo vệ, hoặc sai số lượng tham số: Hệ thống đánh dấu `valid = False` tại cổng Static Validation.
   - Thay vì sửa giùm LLM, hệ thống biên dịch mã lỗi thành thông điệp **Diagnostic Feedback** chi tiết, định lượng, khách quan và gửi lại cho LLM qua lượt tinh chỉnh tiếp theo.
3. **100% Pure Standard English Prompting (Chuẩn Hóa Tiếng Anh & Không Thiên Kiến):**
   - Toàn bộ Diagnostic Feedback gửi tới LLM phải viết bằng 100% tiếng Anh kỹ thuật định lượng chuẩn (`docs/dev_rules/LLM_PROMPT_RULES.md`).
   - Tuyệt đối không hardcode công thức mẫu (Zero Sample Alpha Hardcoding). Chỉ nêu rõ bản chất lỗi kỹ thuật (quantitative cues, observed vs expected) và cung cấp các lựa chọn toán học trừu tượng để LLM tự quyết định.
4. **AST Compiler Parity với WorldQuant Brain:**
   - Hành vi phân tích cú pháp của `ExpressionCompiler` và `StrictAstPreflightValidator` phải tương thích 1:1 với nền tảng WQ Brain thực tế: Cho phép cộng/trừ hằng số vô hướng, hỗ trợ `bucket` làm nhóm cho `densify`, nhận diện chuỗi tham số, và tôn trọng trần độ sâu AST = 10.

---

## 3. Phạm Vi Thay Đổi Chi Tiết (Detailed Scope & Architectural Contracts)

Kế hoạch tác động trực tiếp lên 6 khu vực mã nguồn và toàn bộ các bài kiểm thử liên quan:

```
                                      BẢN ĐỒ PHẠM VI TÁC ĐỘNG
                                                 │
        ┌────────────────────────┬───────────────┴───────────────┬────────────────────────┐
        ▼                        ▼                               ▼                        ▼
1. transformations.py      2. alpha.py &                   3. Generation &          4. Evaluation &
   - Gỡ bỏ sửa chuỗi         ast_validator.py                 Node Pipeline            Downstream
   - is_denominator_safe     - Cho phép ma trận - scalar      - Bỏ 11 điểm auto-wrap   - Bãi bỏ SubUniverse-
   - find_unconstrained_     - bucket output_unit='Group'     - Tích hợp chẩn đoán       Stabilizer templates
     denominators            - Tokenizer chuỗi/boolean          vào AlphaRefinement    - Chuyển 100% sang
   - Bãi bỏ template cứng    - Bắt divide(x, 0)                 Response                 LLM Refiner
                             - Ném lỗi Arity winsorize/scale
```

---

### Mô-đun 1: `src/brain_research/domain/transformations.py`

#### 1. Khảo sát & Chuyển đổi `stabilize_unstable_denominators`:
- **Hiện trạng:** Hàm thực hiện duyệt cây AST, tự ý chèn `add(abs(denom), 0.0001)` hoặc `max(abs(denom), 0.0001)` và trả về chuỗi biểu thức đã bị biến đổi.
- **Giải pháp chuyển đổi:**
  - Ngừng hoàn toàn hành vi sửa chuỗi. Hàm `stabilize_unstable_denominators(expr)` sẽ bị đánh dấu deprecated hoặc giữ lại dạng passthrough không làm biến đổi chuỗi trong giai đoạn chuyển tiếp, sau đó loại bỏ.
  - Xây dựng hai hàm phân tích tĩnh chuyên trách:
    ```python
    def is_denominator_stabilized(denom_expr: str) -> bool:
        """Check whether a denominator sub-expression is protected against near-zero division.
        
        Protected patterns include:
        - Bounded addition/max with positive constant epsilon: add(abs(x), eps), max(abs(x), eps), add(x, eps) where eps >= 1e-4
        - Normalized bounds: rank(x), group_rank(x, g), ts_rank(x, d)
        - Standardized bounds: ts_zscore, group_zscore, zscore (when properly bounded)
        - Non-zero numeric constants: e.g. '10', '100.0'
        """

    def find_unconstrained_denominators(expression: str) -> list[str]:
        """Parse expression AST and return a list of raw denominator sub-expressions
        lacking zero-division or extreme-leverage protection.
        """
    ```

#### 2. Rà soát & Bãi bỏ Template Gán Cứng trong `apply_metric_remediation` và `SubUniverseStabilizer`:
- **Hiện trạng:** `SubUniverseStabilizer.generate_stabilized_variants` chứa danh sách 5 khuôn mẫu cứng:
  `candidate_patterns = [group_neutralize(multiply(core_expr, log(liq_field)), subindustry), ...]`
- **Giải pháp chuyển đổi:**
  - Bãi bỏ hoàn toàn việc tự sinh biến thể từ danh sách template cứng.
  - Chuyển đổi `SubUniverseStabilizer`: Nếu không có `explicit_candidates`, trả về danh sách rỗng `[]` và cung cấp cấu trúc chỉ dẫn định lượng (Qualitative & Quantitative Diagnostic Directives) để node đánh giá hoặc node quyết định chuyển tiếp cho LLM Refiner.
  - Hàm `apply_metric_remediation`: Tuyệt đối không sinh template cứng; chỉ đóng vai trò validator cho các ứng viên do LLM cung cấp (`explicit_candidates`).

---

### Mô-đun 2: `src/brain_research/domain/alpha.py` & `src/brain_research/application/ast_validator.py`

#### 1. Loại bỏ Arity Auto-Stripping đối với `winsorize` và `scale`:
- **Hiện trạng tại `domain/alpha.py` (dòng 479–484):**
  ```python
  if token.value in {"scale", "winsorize"} and count > 1:
      arguments = [arguments[0]]
      count = 1
  ```
- **Giải pháp chuyển đổi:**
  - Xóa bỏ hoàn toàn đoạn mã tự gọt đối số trên.
  - Để logic kiểm tra arity chuẩn mực thực thi:
    ```python
    if not min_args <= count <= max_args:
        raise _semantic_failure(
            operator=token.value,
            rule_code="ARITY_MISMATCH",
            message=f"Operator '{token.value}' on WorldQuant Brain Direct API strictly expects {min_args} argument(s), but received {count}.",
            remediation=(
                f"Rewrite '{token.value}' with exactly {min_args} positional argument: {token.value}(x). "
                "For custom clipping bounds, use 'clip(x, low, high)'."
                if token.value == "winsorize"
                else f"Provide exactly {min_args} argument(s) for '{token.value}'."
            ),
        )
    ```

#### 2. Khắc phục Lỗi Bắt Nhầm Unit Checking (False Positive):
- **Hiện trạng tại `domain/alpha.py` (dòng 611–638 và 940–960):** Phép toán `close - 10` hoặc `volume + 1000` bị từ chối vì `is_lit1 ^ is_lit2` đòi hỏi toán hạng phi vô hướng phải có đơn vị `dimensionless`.
- **Giải pháp chuyển đổi:**
  - Cho phép kết hợp ma trận có đơn vị thực (`price`, `volume`, `currency`, `shares`) với hằng số vô hướng (numeric literal) trong các phép cộng/trừ.
  - Khi một toán hạng là hằng số vô hướng và toán hạng kia là ma trận có thứ nguyên: Phép toán kế thừa thứ nguyên của ma trận (`result_unit = non_lit_unit`).
  - Chỉ cấm cộng/trừ khi cả hai toán hạng đều có thứ nguyên rõ ràng nhưng mâu thuẫn nhau (ví dụ: `close - volume`, `price` vs `volume`).

#### 3. Đồng bộ Toán Tử `bucket` và `densify`:
- **Hiện trạng:** `bucket` có `output_unit = None` hoặc `dimensionless`, dẫn đến `densify(bucket(...))` bị chặn bởi lỗi `SEMANTIC_DENSIFY_UNIT_MISMATCH`.
- **Giải pháp chuyển đổi:**
  - Trong `domain/alpha.py` và catalog metadata: Khai báo `output_unit = "Group"` cho toán tử `bucket`.
  - Cập nhật hàm `validate_densify_units` trong `ast_validator.py` và `_validate_cached` trong `alpha.py`: Thừa nhận đầu ra của `bucket(...)` là một phân nhóm hợp lệ cho `densify`.

#### 4. Mở Rộng Tokenizer Regex Hỗ Trợ Chuỗi Ký Tự và Booleans:
- **Hiện trạng:** Tokenizer chỉ nhận diện chữ cái, số và dấu ngoặc.
- **Giải pháp chuyển đổi:**
  - Cập nhật biểu thức chính quy trong `ExpressionCompiler._token`:
    ```python
    _token = re.compile(
        r"\s*(?:(?P<string>"[^"]*")|"
        r"(?P<bool>true|false|True|False)|"
        r"(?P<name>[A-Za-z_][A-Za-z0-9_.]*)|"
        r"(?P<number>(?:\d+(?:\.\d*)?|\.\d+))|"
        r"(?P<punct>[(),+\-*/]))"
    )
    ```
  - Xử lý token `<string>` như một literal tham số hợp lệ (ví dụ: range của bucket `"0, 1, 0.1"`).
  - Xử lý token `<bool>` như giá trị logic boolean literal, không coi là tên field dữ liệu.

#### 5. Bắt Lỗi Phép Chia Tĩnh Cho 0 Dạng Hàm `divide(x, 0)`:
- **Hiện trạng:** Chỉ kiểm tra phép chia trung tố `operator == "/"`.
- **Giải pháp chuyển đổi:** Trong nhánh xử lý hàm `divide` của `_validate_cached`:
  ```python
  if token.value == "divide" and len(arguments) == 2:
      if _numeric_literal(arguments[1].text) == 0.0:
          raise _semantic_failure(
              operator="divide",
              rule_code="STATIC_DIVISION_BY_ZERO",
              message="Static division by zero detected in 'divide' operator: denominator is literal 0.",
              remediation="Ensure denominator is a non-zero quantity or add a positive guard."
          )
  ```

#### 6. Thống Nhất Trần Độ Sâu AST Tối Đa Là 10:
- Thống nhất toàn bộ trần kiểm tra độ sâu AST trong `alpha.py`, `ast_validator.py`, `generation.py` và `alpha_agent.py` về mức **10** (chuẩn WQ Brain), loại bỏ các rào cản cục bộ $\le 6$ hoặc $\le 8$.

---

### Mô-đun 3: Pipeline Nodes & Phản Hồi Chẩn Đoán Cho LLM Refinement

#### 1. Loại bỏ Toàn Bộ Các Lời Gọi `stabilize_unstable_denominators`:
- **`src/brain_research/graph/nodes/expression_nodes.py`:**
  - Xóa bỏ việc tự ý mutate biểu thức tại dòng 211, 470, 722, 919, 1021, 1113.
  - Trong node `_static_validate` (dòng 1301): Xóa bỏ dòng:
    `stab_expr = stabilize_unstable_denominators(candidate.expression, catalog)`
    `candidate = candidate.model_copy(update={"expression": stab_expr})`
  - Thay vào đó: Kiểm tra tính an toàn của mẫu số qua `preflight_validator.validate_expression(candidate.expression)`. Nếu có mẫu số không an toàn, candidate bị đánh dấu `STATIC_VALIDATION_FAILED` với mã lỗi `UNCONSTRAINED_DENOMINATOR`.
- **`src/brain_research/application/generation.py`:**
  - Xóa bỏ các lời gọi tại dòng 542, 2996, 3170. Biểu thức thô từ LLM được giữ nguyên bản 100%.
- **`src/brain_research/agents/alpha_agent.py`:**
  - Xóa bỏ lời gọi tại dòng 2673.

#### 2. Kiến Trúc Diagnostic Feedback Truyền Vào Prompt Cho `AlphaRefinementResponse`:
Khi biểu thức của LLM bị từ chối tại Static Validation hoặc trong vòng lặp tạo biểu thức của `AlphaAgent`, hệ thống không âm thầm sửa mà kích hoạt vòng lặp tự sửa (Self-Repair Loop) qua `AlphaRefinementResponse`:

```python
# Cấu trúc Diagnostic Feedback chuẩn mực gửi tới LLM:
diagnostic_hints: list[str] = []

if "UNCONSTRAINED_DIVIDE" in error_codes or "UNCONSTRAINED_DENOMINATOR" in error_codes:
    diagnostic_hints.append(
        "UNCONSTRAINED DENOMINATOR DETECTED: Division operator contains raw unconstrained denominator. "
        "On WorldQuant Brain, denominators near zero cause simulation crashes and extreme weight concentration. "
        "Safeguard the denominator using mathematical bounds such as: "
        "(1) Positive bounded guard: divide(num, add(abs(denom), 0.001)), "
        "(2) Percentile normalization: divide(num, rank(denom)), or "
        "(3) Reformulate as a spread/difference instead of a raw ratio."
    )

if "ARITY_MISMATCH" in error_codes:
    diagnostic_hints.append(
        "OPERATOR ARITY MISMATCH: Verify operator signatures against allowed catalog. "
        "Notice that 'winsorize(x)' and 'scale(x)' accept exactly ONE positional argument. "
        "Do not pass secondary threshold parameters to winsorize or scale."
    )

if "STATIC_DIVISION_BY_ZERO" in error_codes:
    diagnostic_hints.append(
        "STATIC DIVISION BY ZERO: Denominator is evaluated to constant zero. Provide a non-zero denominator."
    )
```

Luồng tương tác với LLM thông qua hợp đồng:
```
LLM Candidate Expression -> Compiler Thẩm Định (Fail) -> Biên Soạn Diagnostic Feedback (English)
-> Gửi Prompt Tinh Chỉnh (AlphaRefinementResponse) -> LLM Tự Sửa Cấu Trúc -> Compiler Thẩm Định Lại (Pass)
```

---

### Mô-đun 4: Dọn Dẹp Downstream Modules Khỏi Template-Based Mutations

- **`src/brain_research/agents/evaluation_agent.py` & `src/brain_research/application/evaluator.py`:**
  - Loại bỏ việc khởi tạo và gọi `SubUniverseStabilizer.generate_stabilized_variants` khi phát hiện `LOW_SUB_UNIVERSE_SHARPE` hoặc `CONCENTRATED_WEIGHT`.
  - Thay thế bằng việc đính kèm quantitative failure metrics (ví dụ: `sub_universe_sharpe = -0.65 vs threshold = 0.40`, `top_10_weight_concentration = 0.28 vs threshold = 0.08`) vào `scorecard` và `rejection_reasons`.
  - Toàn bộ thông tin này sẽ được `AlphaAgent.refine_candidate_with_llm` tiêu thụ để LLM tự quyết định giải pháp (ví dụ: thêm `group_neutralize` theo ngành, phân tầng `bucket`, hoặc điều chỉnh trọng số thanh khoản).

---

## 4. Kế Hoạch Triển Khai Chi Tiết Theo Chu Trình TDD (Red-Green-Refactor)

Quy trình triển khai được phân rã thành **5 Phase kế tiếp nhau**, tuân thủ nghiêm ngặt nguyên tắc Red-Green-Refactor của TDD:

```
┌──────────────────────────────────────────────────────────────────────────────────────────────┐
│                                 TIẾN TRÌNH TRIỂN KHAI TDD                                    │
│                                                                                              │
│  Phase 1: AST Compiler Correction (False Positives/Negatives, Arity Stripping Elimination)   │
│                                              │                                               │
│                                              ▼                                               │
│  Phase 2: Denominator Safety Inspector & Deprecate String Manipulation (`transformations.py`)│
│                                              │                                               │
│                                              ▼                                               │
│  Phase 3: Pipeline Nodes & Pure-LLM Diagnostic Feedback (`expression_nodes.py`, etc.)        │
│                                              │                                               │
│                                              ▼                                               │
│  Phase 4: Purge SubUniverseStabilizer Templates from Downstream (`evaluator.py`, etc.)       │
│                                              │                                               │
│                                              ▼                                               │
│  Phase 5: Refactor & Synchronize Complete Unit Test Battery (Coverage >= 80%)                │
└──────────────────────────────────────────────────────────────────────────────────────────────┘
```

---

### Phase 1: Thẩm Định AST Compiler & Xóa Bỏ Arity Auto-Stripping (Red-Green-Refactor)

#### Bước 1.1: Viết Test Đỏ (Red) trong `tests/unit/test_ast_compiler_sovereignty.py`
- Kiểm tra `close - 10`, `volume - 1000`, `subtract(close, 10)` là `valid = True` với thứ nguyên được bảo toàn.
- Kiểm tra `bucket(rank(close), 5)` trả về đơn vị `Group`.
- Kiểm tra `densify(bucket(rank(close), 5))` là `valid = True`.
- Kiểm tra `bucket(rank(close), "0, 1, 0.1")` và `bucket(rank(close), 5, false, false)` parse thành công, không báo lỗi cú pháp.
- Kiểm tra `divide(close, 0)` bị từ chối với lỗi `STATIC_DIVISION_BY_ZERO`.
- Kiểm tra `winsorize(pe, 3)` và `scale(pe, 1)` **BỊ TỪ CHỐI** với lỗi `ARITY_MISMATCH` kèm remediation message, KHÔNG bị âm thầm cắt bỏ tham số.

#### Bước 1.2: Triển Khai Mã Xanh (Green)
- Chỉnh sửa `src/brain_research/domain/alpha.py`:
  - Mở rộng `ExpressionCompiler._token` hỗ trợ chuỗi và boolean.
  - Cập nhật logic toán tử số học: cho phép kết hợp hằng số vô hướng với ma trận có thứ nguyên.
  - Khai báo `output_unit = "Group"` cho `bucket`.
  - Bắt lỗi tĩnh chia cho 0 trong nhánh hàm `divide`.
  - Xóa bỏ khối mã `if token.value in {"scale", "winsorize"} and count > 1: arguments = [arguments[0]]`.
- Chỉnh sửa `src/brain_research/application/ast_validator.py`: Cập nhật `validate_densify_units` chấp nhận `bucket(...)`.

#### Bước 1.3: Tái Cấu Trúc (Refactor)
- Tối ưu hóa cấu trúc parse token, đảm bảo không suy giảm hiệu năng xử lý cache của AST Compiler.

---

### Phase 2: Thanh Tra Mẫu Số An Toàn & Bãi Bỏ Can Thiệp Chuỗi trong `transformations.py`

#### Bước 2.1: Viết Test Đỏ (Red) trong `tests/unit/test_denominator_safety_inspector.py`
- Kiểm tra hàm `find_unconstrained_denominators`:
  - Nhận diện chính xác mẫu số thả rông: `divide(close, open)`, `close / (high - low)`, `divide(sales, assets)`.
  - Nhận diện chính xác mẫu số đã được bảo vệ: `divide(close, add(abs(open), 0.001))`, `divide(close, max(abs(open), 1e-4))`, `divide(close, rank(volume))`, `divide(close, 10)`.
- Kiểm tra `stabilize_unstable_denominators`: Tuyệt đối không làm thay đổi biểu thức đầu vào (giữ nguyên bản 100%) hoặc chuyển đổi hoàn toàn sang hàm kiểm tra boolean `is_denominator_stabilized`.

#### Bước 2.2: Triển Khai Mã Xanh (Green)
- Chỉnh sửa `src/brain_research/domain/transformations.py`:
  - Hiện thực hóa `find_unconstrained_denominators(expression: str) -> list[str]`.
  - Hiện thực hóa `is_denominator_stabilized(denom_expr: str) -> bool`.
  - Cập nhật `stabilize_unstable_denominators`: Giữ hàm như một passthrough an toàn (`return expression`) kèm cảnh báo logging để tránh làm gãy các module phụ thuộc chưa chuyển đổi.

#### Bước 2.3: Tái Cấu Trúc (Refactor)
- Tối ưu hóa thuật toán duyệt cây AST để phát hiện đệ quy các mẫu số lồng nhau.

---

### Phase 3: Pipeline Nodes & Phản Hồi Chẩn Đoán Cho LLM Refinement

#### Bước 3.1: Viết Test Đỏ (Red) trong `tests/unit/test_llm_formula_sovereignty_pipeline.py`
- Kiểm tra Node `_static_validate`:
  - Đưa vào `divide(close, open)` -> `valid = False`, `errors` chứa `UNCONSTRAINED_DIVIDE`. Biểu thức của candidate **KHÔNG BỊ THAY ĐỔI**.
  - Không còn hiện tượng chuỗi candidate bị biến thành `add(abs(...))` sau khi đi qua node `_static_validate`.
- Kiểm tra `AlphaAgent.refine_candidate_with_llm`:
  - Khi Modeler LLM sinh ra `divide(sales, assets)`, compiler phát hiện lỗi mẫu số rủi ro.
  - Mock client nhận được prompt chứa `Diagnostic syntax hints: UNCONSTRAINED DENOMINATOR DETECTED...`.
  - Modeler LLM sinh lại phiên bản đã bảo vệ: `divide(sales, add(abs(assets), 0.001))` -> Compiler chấp thuận và tạo candidate thành công.
- Kiểm tra `AlphaGenerator._generate_structured_candidates`: Biểu thức thô từ LLM không bị auto-repair.

#### Bước 3.2: Triển Khai Mã Xanh (Green)
- Chỉnh sửa `src/brain_research/graph/nodes/expression_nodes.py`:
  - Gỡ bỏ toàn bộ các lời gọi `stabilize_unstable_denominators`.
  - Trong `_static_validate`, chỉ thẩm định biểu thức nguyên bản qua `StrictAstPreflightValidator` và `ExpressionCompiler`.
- Chỉnh sửa `src/brain_research/application/generation.py`:
  - Xóa bỏ việc bọc mẫu số trước khi compiler validate.
- Chỉnh sửa `src/brain_research/agents/alpha_agent.py`:
  - Cập nhật nhánh tự sửa lỗi của `AlphaAgent`: Bổ sung Diagnostic Feedback chi tiết cho `UNCONSTRAINED_DIVIDE`, `ARITY_MISMATCH`, và `STATIC_DIVISION_BY_ZERO`.

#### Bước 3.3: Tái Cấu Trúc (Refactor)
- Đảm bảo toàn bộ thông điệp chẩn đoán tuân thủ 100% tiếng Anh kỹ thuật và Zero Sample Alpha Hardcoding (`docs/dev_rules/LLM_PROMPT_RULES.md`).

---

### Phase 4: Bãi Bỏ Template `SubUniverseStabilizer` và Clean-Up Downstream

#### Bước 4.1: Viết Test Đỏ (Red) trong `tests/unit/test_pure_llm_subuniverse_remediation.py`
- Kiểm tra `SubUniverseStabilizer.generate_stabilized_variants` khi `explicit_candidates=None` trả về `[]`, không sinh ra 5 template gán cứng.
- Kiểm tra `EvaluationAgent` và `Evaluator`: Khi gặp lỗi `LOW_SUB_UNIVERSE_SHARPE`, hệ thống chỉ ghi nhận rejection reasons định lượng và chuyển giao cho LLM Strategist/Modeler xử lý, không chèn biến thể template vào pipeline.

#### Bước 4.2: Triển Khai Mã Xanh (Green)
- Chỉnh sửa `src/brain_research/domain/transformations.py`: Xóa bỏ danh sách `candidate_patterns` cứng trong `SubUniverseStabilizer`.
- Chỉnh sửa `src/brain_research/agents/evaluation_agent.py` và `src/brain_research/application/evaluator.py`: Ngừng kích hoạt sinh template cứng.

#### Bước 4.3: Tái Cấu Trúc (Refactor)
- Dọn dẹp các import không sử dụng và tối giản hóa class `SubUniverseStabilizer`.

---

### Phase 5: Cập Nhật Toàn Bộ Unit Test Battery & Đo Lường Độ Che Phủ (Coverage)

#### Bước 5.1: Cập Nhật Các Test Case Cũ Đang Kỳ Vọng Auto-Wrapping
Một số test case hiện hữu được viết từ giai đoạn trước đang assert việc tự động chèn `add(abs(...))` hoặc `max(abs(...))`. Cần cập nhật các test này để phản ánh đúng hợp đồng mới:
1. `tests/unit/test_autonomous_loop_mutation_and_denominator_stability.py`:
   - Chuyển `test_stabilize_unstable_denominators_wraps_raw_denominator` thành kiểm tra `find_unconstrained_denominators` phát hiện đúng mẫu số rủi ro, và kiểm tra biểu thức giữ nguyên vẹn.
2. `tests/unit/test_expression_feasibility_and_auto_repair.py`:
   - Chuyển `test_stabilize_unstable_denominators_wraps_raw_division` thành kiểm tra `find_unconstrained_denominators`.
   - Cập nhật `test_generation_auto_repairs_unconstrained_denominators` thành kiểm tra quy trình Diagnostic Feedback từ chối biểu thức thả rông và yêu cầu LLM tự sửa.
3. `tests/unit/test_remediation_alpha_logic_audit01.py`:
   - Cập nhật `test_denominator_protection_stabilizes_division` sang kiểm tra phát hiện mẫu số rủi ro.
4. `tests/unit/test_sub_universe_stabilization.py`:
   - Cập nhật test không kỳ vọng sinh 5 template cứng khi không có `explicit_candidates`.

#### Bước 5.2: Chạy Toàn Bộ Test Suite & Đo Lường Coverage
- Chạy toàn bộ test suite: `uv run pytest tests/unit -m "not slow" -q`.
- Kiểm tra coverage: `uv run pytest --cov=src --cov-report=term-missing` (đảm bảo $\ge 80\%$).
- Chạy linter: `uv run ruff check src tests main.py`.
- Chạy type-checker: `uv run mypy src/brain_research main.py`.

---

## 5. Danh Sách Bài Kiểm Thử Unit Test Chi Tiết (Test Matrix & Red-Green Specifications)

Dưới đây là ma trận chi tiết các bài kiểm thử cần tạo mới hoặc cập nhật:

| STT | File Kiểm Thử | Tên Test Case Cụ Thể | Mục Tiêu Kiểm Chứng (Assertion Contract) | Trạng Thái Ban Đầu |
|---|---|---|---|---|
| 1 | `tests/unit/test_ast_compiler_sovereignty.py` | `test_matrix_minus_scalar_allowed` | `close - 10`, `subtract(close, 10)`, `volume - 1000` đạt `valid=True`, unit kế thừa ma trận | **RED** (Hiện tại fail `UNIT_INCOMPATIBLE`) |
| 2 | `tests/unit/test_ast_compiler_sovereignty.py` | `test_bucket_output_unit_is_group` | Toán tử `bucket` trả về đơn vị `Group` | **RED** (Hiện tại trả về `None`/`dimensionless`) |
| 3 | `tests/unit/test_ast_compiler_sovereignty.py` | `test_densify_accepts_bucket_output` | `densify(bucket(rank(close), 5))` đạt `valid=True` | **RED** (Hiện tại fail `SEMANTIC_DENSIFY_UNIT_MISMATCH`) |
| 4 | `tests/unit/test_ast_compiler_sovereignty.py` | `test_bucket_string_and_bool_parameters` | `bucket(x, "0, 1, 0.1")` và `bucket(x, 5, false, false)` parse thành công | **RED** (Hiện tại Regex tokenizer báo lỗi cú pháp) |
| 5 | `tests/unit/test_ast_compiler_sovereignty.py` | `test_static_divide_by_zero_rejected` | `divide(close, 0)` bị từ chối với lỗi `STATIC_DIVISION_BY_ZERO` | **RED** (Hiện tại lọt lỗi, compiler báo `valid=True`) |
| 6 | `tests/unit/test_ast_compiler_sovereignty.py` | `test_winsorize_and_scale_arity_enforcement` | `winsorize(x, 3)` và `scale(x, 1)` ném lỗi `ARITY_MISMATCH`, không bị âm thầm cắt bỏ tham số | **RED** (Hiện tại code âm thầm xóa đối số thứ 2) |
| 7 | `tests/unit/test_ast_compiler_sovereignty.py` | `test_ast_depth_limit_is_10` | Biểu thức có độ sâu AST = 9 hoặc 10 hợp lệ, không bị chặn bởi trần cục bộ 6 hoặc 8 | **RED** (Hiện tại một số nơi ép trần 6 hoặc 8) |
| 8 | `tests/unit/test_denominator_safety_inspector.py` | `test_find_unconstrained_denominators_detects_raw_divide` | Trả về chính xác các mẫu số thả rông trong cây AST | **NEW / GREEN** |
| 9 | `tests/unit/test_denominator_safety_inspector.py` | `test_is_denominator_stabilized_recognizes_safe_patterns` | Nhận diện đúng các mẫu số có epsilon/rank/zscore an toàn | **NEW / GREEN** |
| 10 | `tests/unit/test_llm_formula_sovereignty_pipeline.py` | `test_static_validation_node_preserves_raw_expression` | Node `_static_validate` tuyệt đối không thay đổi chuỗi `candidate.expression` | **RED** (Hiện tại tự bọc `add(abs(...))`) |
| 11 | `tests/unit/test_llm_formula_sovereignty_pipeline.py` | `test_llm_refinement_self_repairs_unconstrained_denominator` | Compiler từ chối mẫu số rủi ro, gửi diagnostic hints, LLM tự trả về biểu thức an toàn qua `AlphaRefinementResponse` | **NEW / GREEN** |
| 12 | `tests/unit/test_llm_formula_sovereignty_pipeline.py` | `test_llm_refinement_self_repairs_arity_mismatch` | LLM tự sửa `winsorize(x, 3)` thành `winsorize(x)` khi nhận được chẩn đoán `ARITY_MISMATCH` | **NEW / GREEN** |
| 13 | `tests/unit/test_pure_llm_subuniverse_remediation.py` | `test_sub_universe_stabilizer_no_hardcoded_templates` | `generate_stabilized_variants` không sinh 5 template cứng khi không có `explicit_candidates` | **RED** (Hiện tại sinh 5 template gán cứng) |
| 14 | `tests/unit/test_autonomous_loop_mutation_and_denominator_stability.py` | `test_stabilize_unstable_denominators_wraps_raw_denominator` | Refactor: Cập nhật sang kiểm tra phát hiện mẫu số rủi ro thay vì assert chuỗi bị bọc | **REFACTOR** |
| 15 | `tests/unit/test_expression_feasibility_and_auto_repair.py` | `test_stabilize_unstable_denominators_wraps_raw_division` | Refactor: Cập nhật sang kiểm tra inspector | **REFACTOR** |
| 16 | `tests/unit/test_expression_feasibility_and_auto_repair.py` | `test_generation_auto_repairs_unconstrained_denominators` | Refactor: Cập nhật sang hợp đồng Diagnostic Feedback thay vì auto-repair | **REFACTOR** |
| 17 | `tests/unit/test_remediation_alpha_logic_audit01.py` | `test_denominator_protection_stabilizes_division` | Refactor: Cập nhật sang kiểm tra inspector | **REFACTOR** |

---

## 6. Ma Trận Rủi Ro, Kế Hoạch Giảm Thiểu & Rollback (Risk & Rollback Strategy)

| Rủi Ro Kỹ Thuật | Mức Độ | Tác Động Tiềm Tàng | Biện Pháp Giảm Thiểu (Mitigation Plan) | Kế Hoạch Rollback Nếu Thất Bại |
|---|---|---|---|---|
| **1. Tăng Tỷ Lệ Candidate Bị Reject Do Mẫu Số Rủi Ro** | TRUNG BÌNH | Nếu LLM liên tục sinh mẫu số thả rông, candidate có thể bị fail tĩnh nhiều hơn thay vì được sửa tự động. | Cung cấp chẩn đoán `Diagnostic syntax hints` cực kỳ rõ ràng kèm 3 hướng giải quyết toán học cụ thể trong prompt của `AlphaRefinementResponse`. Cấp tối đa 3 vòng retry để LLM tự sửa. | Nếu tỷ lệ sinh thất bại tăng quá 40%, tạm thời nới lỏng preflight validator sang chế độ cảnh báo (warning mode) với các mẫu số ít biến động. |
| **2. Bị Lệch Thứ Nguyên Khi Cho Phép Ma Trận Cộng/Trừ Vô Hướng** | THẤP | Biểu thức có thể mang đơn vị không đồng nhất nếu triển khai thiếu chặt chẽ. | Chỉ cho phép kết hợp khi một toán hạng là hằng số số thực (`numeric literal`) hoặc `dimensionless scalar`. Nếu cả 2 toán hạng đều là trường dữ liệu có đơn vị khác nhau (`price` vs `volume`), compiler vẫn kiên quyết ném lỗi `UNIT_INCOMPATIBLE`. | Khôi phục lại nhánh kiểm tra đơn vị cũ trong `domain/alpha.py` qua git commit riêng biệt. |
| **3. Phá Vỡ Các Bài Unit Test Hiện Hữu Đang Kỳ Vọng Auto-Wrapping** | TRUNG BÌNH | Một số bài test cũ kiểm tra xem chuỗi có chứa `add(abs(...))` hay không sẽ bị fail. | Thực hiện cập nhật có chủ đích (intentional test refactoring) trong Phase 5, chuyển đổi assertion từ việc kiểm tra chuỗi bị bọc sang kiểm tra tính an toàn của mẫu số và tính toàn vẹn của biểu thức. | Git commit tách bạch giữa code ứng dụng và test để dễ dàng truy vết và hoàn tác. |
| **4. Nguy Cơ Crash Mô Phỏng Trên Sàn WQ Brain Do Mẫu Số Thả Rông** | CAO | Nếu gỡ bỏ auto-wrap mà bộ lọc tĩnh bị lọt lỗi, biểu thức chia cho 0 có thể bị gửi lên API sàn. | Bộ kiểm tra `has_unconstrained_divide` và `StrictAstPreflightValidator` đóng vai trò "cửa sổ đóng chặt" (fail-closed gate) tại `_static_validate`: Tuyệt đối không cho phép bất kỳ candidate nào có mẫu số thả rông được dispatch sang node mô phỏng. | Khôi phục logic auto-wrap tại riêng cổng dispatch nếu phát hiện lỗi crash thực tế trên WQ Brain. |

---

## 7. Tiêu Chí Nghiệm Thu Định Lượng & Bằng Chứng Handoff (Acceptance Criteria)

Kế hoạch được coi là hoàn thành xuất sắc khi thỏa mãn đầy đủ các tiêu chí định lượng sau:

1. **AC-1 (Zero Deterministic String Manipulation):**
   - Tìm kiếm mã nguồn không còn bất kỳ lời gọi nào tới hàm sửa chuỗi tự động `stabilize_unstable_denominators` trong luồng xử lý candidate (`expression_nodes.py`, `generation.py`, `alpha_agent.py`).
   - Biểu thức của candidate tại node mô phỏng trùng khớp 100% với biểu thức do LLM sinh ra hoặc tự sửa qua `AlphaRefinementResponse`.
2. **AC-2 (AST False Positive Remediation):**
   - `close - 10`, `volume - 1000`, `subtract(close, 10)` vượt qua kiểm tra AST thành công (`valid = True`), không còn lỗi `UNIT_INCOMPATIBLE`.
   - `densify(bucket(rank(close), 5))` vượt qua kiểm tra AST thành công (`valid = True`), không còn lỗi `SEMANTIC_DENSIFY_UNIT_MISMATCH`.
   - `bucket(rank(close), "0, 1, 0.1")` và `bucket(rank(close), 5, false, false)` parse thành công, nhận diện đúng string và boolean literals.
3. **AC-3 (AST False Negative & Arity Hardening):**
   - `divide(close, 0)` bị compiler phát hiện và ném lỗi `STATIC_DIVISION_BY_ZERO` với `valid = False`.
   - `winsorize(pe, 3)` và `scale(pe, 1)` bị compiler phát hiện và ném lỗi `ARITY_MISMATCH` với `valid = False`, tuyệt đối không âm thầm cắt bỏ tham số.
4. **AC-4 (Objective Diagnostic Feedback & LLM Sovereignty):**
   - Khi phát hiện mẫu số thả rông hoặc lỗi arity trong quy trình sinh/tinh chỉnh alpha, hệ thống gửi phản hồi chẩn đoán 100% tiếng Anh chuẩn định lượng tới LLM.
   - LLM tự quyết định cấu trúc biểu thức thay thế trong `AlphaRefinementResponse` và vượt qua kiểm tra tĩnh mà không cần sự can thiệp của code Python.
5. **AC-5 (Zero Hardcoded Remediation Templates):**
   - Xóa bỏ hoàn toàn 5 template gán cứng trong `SubUniverseStabilizer`. Hệ thống không sinh ra bất kỳ công thức hardcode nào khi xử lý lỗi `LOW_SUB_UNIVERSE_SHARPE` hay `CONCENTRATED_WEIGHT`.
6. **AC-6 (Quality & Regression Gate):**
   - Toàn bộ unit tests trong `tests/unit/` chạy thành công với `0 failed`.
   - Độ che phủ kiểm thử (Test Coverage) duy trì $\ge 80\%$ trên toàn bộ thư mục `src/`.
   - Linter `uv run ruff check src tests main.py` trả về exit code `0`.
   - Type-checker `uv run mypy src/brain_research main.py` không phát hiện lỗi kiểu dữ liệu nghiêm trọng.
