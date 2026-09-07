# Đặc tả Kỹ thuật: Cơ Chế Phòng Vệ Mô Phỏng & Phễu Kiểm Tra Độ Phủ Dữ Liệu (Simulation Guardrails & Pre-Simulation Coverage Gate)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-08  
**Tác giả:** Quant Architecture Subagent (WorldQuant Brain Alpha Engineering Team)  
**Mục tiêu:** Thiết lập tầng hạ tầng phòng vệ kỹ thuật bảo vệ quota mô phỏng WorldQuant BRAIN, ngăn chặn các lỗi tập trung trọng số (CONCENTRATED_WEIGHT) và lỗi ngoại lai do phép chia không an toàn (unprotected division), đồng thời đảm bảo cam kết Zero-Bias không can thiệp vào tính sáng tạo toán học của mô hình sinh alpha (LLM).  
**Nguồn tham chiếu:**
- `docs/decisions/37-unbiased-alpha-quality-and-diversification-architecture.md` (Quyết định 37: Kiến Trúc Nâng Cao Hiệu Quả Sinh Alpha Không Thiên Lệch)
- `docs/decisions/36-hierarchical-vector-hybrid-data-field-retrieval.md` (Quyết định 36: Phễu Lọc Phân Cấp và Truy Xuất Lai Ghép cho Data Fields)
- `docs/specs/worldquant-brain-configurable-evaluation-and-sim-settings-spec.md` (Cấu hình hóa các tham số mô phỏng WQB)
- `src/brain_research/domain/models.py` (Các domain models hiện hành)
- `src/brain_research/domain/alpha.py` (CatalogField, CatalogOperator, ExpressionCompiler)
- `src/brain_research/adapters/direct_api.py` (Direct HTTP API adapter cho WQB)
- `src/brain_research/config.py` (Application Settings)

**Assumption:**
- Tài nguyên hạn ngạch mô phỏng hàng ngày (Daily Simulation Quota) của tài khoản WorldQuant BRAIN là hữu hạn (thường dao động 10–50 mô phỏng/ngày), cần được bảo tồn tối đa cho các biểu thức có tính khả thi kỹ thuật cao.
- Nền tảng WorldQuant BRAIN cung cấp metadata độ phủ (`coverage`, `date_coverage`, `denominator_safe`) trong API danh mục dữ liệu (`/data-fields`), đã được chuẩn hóa vào `CatalogField`.
- Tham số mô phỏng `truncation: 0.08` là chuẩn mực thực hành tốt nhất trên WQB nhằm đảm bảo không có bất kỳ cổ phiếu nào chiếm quá 8% tỷ trọng danh mục, ngăn ngừa rủi ro vi phạm ngưỡng kiểm tra `CONCENTRATED_WEIGHT <= 10%`.

**Câu hỏi mở:**
- *Cơ chế xử lý phép chia:* Nên ưu tiên chế độ cảnh báo tĩnh (`LINT_WARN` cung cấp Diagnostic Cue cho LLM tự sửa) hay chế độ bọc tự động (`AUTO_SHIELD` tự động chèn offset bảo vệ trước khi gửi API)? -> *Đặc tả hỗ trợ cả 2 chế độ cấu hình linh hoạt, mặc định là `LINT_WARN` trong vòng lặp nghiên cứu để LLM học hỏi, và `AUTO_SHIELD` ở bước fallback cuối cùng.*
- *Dữ liệu sự kiện đặc thù (Event/Footnote):* Đối với các trường mang tính sự kiện thưa tự nhiên (ví dụ thông báo chia cổ tức, cảnh báo kiểm toán), làm thế nào để không chặn nhầm ý tưởng đầu tư? -> *Thiết lập ngoại lệ kiểm tra độ phủ dựa trên cờ `field.is_event` hoặc ngưỡng riêng biệt `min_event_coverage`.*

**Change log:**
- 2026-09-08: Khởi tạo đặc tả kỹ thuật chi tiết cho Trụ cột B theo Quyết định 37 (Simulation Guardrails, Pre-Simulation Coverage Gate, Safe Division Linting, và Zero-Bias Commitment).

---

## 1. Bối Cảnh Thực Tế & Dẫn Chứng Định Lượng (Realistic Context & Empirical Evidence)

### 1.1. Hiện trạng Thất bại do Dữ liệu Thưa và Lỗi CONCENTRATED_WEIGHT
Trong quá trình vận hành hệ thống nghiên cứu Alpha tự động và qua phân tích thực nghiệm từ 49 lượt mô phỏng thực tế trên WorldQuant BRAIN API (tiêu biểu như ứng viên `Grdk5aA0`):
1. **Hiện tượng danh mục teo tóp (Micro-Portfolios):**
   - Khi biểu thức sử dụng các trường dữ liệu chuyên sâu nhưng rất thưa (ví dụ một số trường phân tích chi tiết dòng tiền hoặc ghi chú tài chính có độ phủ vũ trụ $\text{coverage} < 30\%$), số lượng cổ phiếu có đủ dữ liệu để tính toán tín hiệu trong ngày giao dịch bị co lại nghiêm trọng.
   - Kết quả mô phỏng thực tế cho thấy `longCount` và `shortCount` chỉ đạt **3 đến 9 cổ phiếu** (thay vì hàng trăm cổ phiếu trong vũ trụ TOP3000).
2. **Hệ quả vi phạm `CONCENTRATED_WEIGHT` (> 10%):**
   - Với danh mục chỉ có 3–5 cổ phiếu ở mỗi nhánh, phân bổ vốn tối thiểu đã là $\frac{1}{3} \approx 33.3\% > 10\%$ hoặc $\frac{1}{5} = 20\% > 10\%$.
   - Đặc biệt, vào những ngày có sự kiện giá đột biến (ví dụ ghi nhận ngày 03/11/2023), tỷ trọng một cổ phiếu bị dồn cục bộ lên tới **50%**, trực tiếp dẫn đến phán quyết **FAIL IS Check: CONCENTRATED_WEIGHT**.
3. **Lãng phí Quota mô phỏng quý giá:**
   - Mỗi tác vụ mô phỏng WQB tiêu tốn từ 30 đến 180 giây chờ đợi và trừ trực tiếp vào hạn ngạch mô phỏng trong ngày. Việc gửi các biểu thức mà bản chất dữ liệu đầu vào không đủ khả năng tạo thành danh mục phân tán là sự lãng phí tài nguyên nghiêm trọng.

### 1.2. Hiện tượng Phép Chia Không Được Bảo Vệ (Unprotected Division Anomaly)
- Các biểu thức chứa phép toán chia tỷ lệ dạng:
  $$\text{Alpha} = \frac{\text{metric}_A}{\text{metric}_B}$$
  hoặc `divide(metric_a, metric_b)` khi $\text{metric}_B$ chưa được bảo vệ.
- Trong thực tế thị trường, $\text{metric}_B$ (ví dụ: `debt`, `volume`, `capex`, \text{chênh lệch giá}) hoàn toàn có thể bằng $0$ hoặc tiệm cận $0$ đối với một số mã cổ phiếu tại các ngày cụ thể.
- Khi mẫu số tiệm cận $0$, giá trị phân số tiến tới vô cùng ($10^6 - 10^9$) hoặc trả về NaN/Inf (khi WQB tắt chế độ nanHandling). Trọng số tối ưu hóa danh mục bị hút toàn bộ về 1 cổ phiếu có giá trị đột biến đó, kích hoạt lỗi `CONCENTRATED_WEIGHT` ngay cả khi trường dữ liệu có độ phủ toàn diện ($100\%$).

### 1.3. Bác bỏ Giải Pháp Cưỡng Chế Cấu Trúc AST Cũ (Anti-Pattern Rejection)
- Trước đây, một số tiếp cận đề xuất ép buộc mọi biểu thức phải qua các hàm bọc cố định như `group_neutralize(ts_decay_linear(...))`. 
- Thực nghiệm chứng minh cách làm này dẫn đến **LLM Mode Collapse**, triệt tiêu các cấu trúc alpha đột phá (alpha phi tuyến tính, alpha cấu trúc vi mô lệnh, alpha phân kỳ).
- **Nguyên tắc Kiến trúc mới:** Chuyển toàn bộ nhiệm vụ phòng vệ kỹ thuật sang hạ tầng hệ thống (`Infrastructure Guardrails`), giữ cho không gian sinh công thức của LLM hoàn toàn tự do và không thiên lệch (`Zero-Bias`).

---

## 2. Thiết Kế Cơ Chế Phòng Vệ Kỹ Thuật (Technical Guardrails Architecture)

Hệ thống thiết lập 3 lớp phòng vệ kỹ thuật trước khi request rời khỏi máy trạm:

```
       [LLM Alpha Expression Generator]
                      │
                      ▼
    ┌─────────────────────────────────────────┐
    │       LỚP 1: PRE-SIM COVERAGE GATE       │
    │  - Trích xuất trường từ AST / Regex      │
    │  - Kiểm tra coverage < min_coverage      │
    │  - Chặn & cảnh báo sớm danh mục thưa     │
    └──────────────────┬──────────────────────┘
                       │ PASS
                       ▼
    ┌─────────────────────────────────────────┐
    │     LỚP 2: SAFE DIVISION STATIC LINTER  │
    │  - Quét mẫu số phép chia a / b          │
    │  - Phát hiện denominator thiếu offset    │
    │  - LINT_WARN hoặc AUTO_SHIELD           │
    └──────────────────┬──────────────────────┘
                       │ PASS / SHIELDED
                       ▼
    ┌─────────────────────────────────────────┐
    │   LỚP 3: SIMULATION SETTINGS GUARDRAILS │
    │  - Cưỡng chế truncation: 0.08           │
    │  - Thiết lập decay, maxStockWeight      │
    │  - Chuẩn hóa payload WQB API            │
    └──────────────────┬──────────────────────┘
                       │ SAFE REQUEST
                       ▼
          [WorldQuant BRAIN API Gateway]
```

### 2.1. Lớp 1: Cấu hình Simulation Tự Động Tối Ưu (Simulation Configuration Guardrails)
Đảm bảo mọi cấu hình gửi đến WQB API đều được chuẩn hóa và kẹp biên an toàn:
1. **Cưỡng chế `truncation: 0.08` (Chặn trần 8% trọng số):**
   - WorldQuant BRAIN áp dụng quy tắc kiểm tra IS Check: tỷ trọng danh mục của bất kỳ cổ phiếu nào không được vượt quá 10% vốn danh mục.
   - Bằng cách cấu hình tham số mô phỏng `truncation: 0.08`, thuật toán phân bổ vốn của BRAIN sẽ tự động san bằng (truncate) bất kỳ trọng số nào vượt quá 8% và tái phân phối cho các cổ phiếu khác. Điều này triệt tiêu rủi ro tập trung do biến động điểm tín hiệu ở các đuôi phân phối nếu danh mục có quy mô đủ lớn.
2. **Cấu hình tham số mặc định chuẩn hóa:**
   - `decay`: Mặc định $6$ (hoặc lấy từ `Settings.wqb_default_decay`, nằm trong khoảng an toàn $4 - 10$ nhằm giảm thiểu rủi ro `HIGH_TURNOVER`).
   - `neutralization`: Mặc định `"SUBINDUSTRY"` (giúp triệt tiêu rủi ro thiên lệch ngành).
   - `pasteurization`: `"ON"` (làm sạch dữ liệu ngoại lai cực hạn).
   - `unitHandling`: `"VERIFY"` (chống cảnh báo sai lệch đơn vị tiền tệ/khối lượng).
   - `maxStockWeight`: Ghi nhận giới hạn tối đa $0.08$.

### 2.2. Lớp 2: Pre-Simulation Coverage Gate (Phễu Kiểm Tra Độ Phủ Dữ Liệu)
Trước khi đưa một ứng viên Alpha vào danh sách mô phỏng tiêu tốn quota, hệ thống thực hiện phân tích độ phủ tĩnh:
1. **Trích xuất trường dữ liệu:**
   - Sử dụng AST Parser (thông qua `ExpressionCompiler`) hoặc Token Extractor để lấy toàn bộ danh sách `fields` tham gia vào biểu thức.
2. **Tra cứu Metadata Độ phủ (`CatalogField.coverage`):**
   - Với mỗi trường $f$, lấy giá trị $f.\text{coverage} \in [0.0, 1.0]$ và $f.\text{date\_coverage} \in [0.0, 1.0]$.
   - Nếu $f.\text{coverage}$ chưa có (None), áp dụng chính sách cấu hình (`PERMISSIVE` hoặc `WARN`).
3. **Ngưỡng kiểm định:**
   - Ngưỡng tối thiểu cho từng trường: $\text{min\_field\_coverage} = 0.35$ ($35\%$ số lượng cổ phiếu trong vũ trụ mục tiêu có dữ liệu hợp lệ).
   - Ngưỡng trung bình toàn biểu thức: $\text{min\_average\_coverage} = 0.40$.
4. **Quy tắc Phán quyết (Gate Verdict):**
   - **TRƯỜNG HỢP FAIL (Block/Warn):** Nếu tồn tại trường $f$ có $\text{coverage} < 0.35$ mà biểu thức sử dụng độc lập (không có cơ chế fallback hoặc bù đắp từ trường dense):
     - Ở chế độ `BLOCK`: Hủy lượt mô phỏng, đánh dấu ứng viên với trạng thái `PRE_SIM_COVERAGE_GATE_FAIL`, trả về chẩn đoán định lượng:
       ```
       Sparse Field Violation: Field 'fscore_detailed_sub_ratio' has coverage 0.18 (< 0.35 threshold).
       Estimated portfolio size: 3-9 stocks. High probability of CONCENTRATED_WEIGHT (>10%).
       Remediation Cue: Combine with dense core financial fields (e.g. sales, assets, equity) or use conditional fallback.
       ```
     - Quota mô phỏng được bảo tồn $100\%$.
   - **NGOẠI LỆ HỢP LỆ (Event & Fallback Pass):**
     - Nếu trường được đánh dấu `is_event == True` hoặc `category == "EVENT"`, áp dụng ngưỡng riêng $\text{min\_event\_coverage} = 0.10$.
     - Nếu biểu thức sử dụng cơ chế bảo vệ rẽ nhánh: ví dụ `if_else(is_nan(sparse_field), dense_field, sparse_field)`, hệ thống công nhận cơ chế fallback và cho phép PASS.

### 2.3. Lớp 3: Safe Division Static Linting & Auto-Shield
Phát hiện và vô hiệu hóa nguy cơ nổ ngoại lai do chia cho 0:
1. **Nhận diện phép chia trong AST:**
   - Nhận diện các toán tử chia: `divide(a, b)` hoặc toán tử infix `a / b`.
2. **Kiểm tra độ an toàn của mẫu số $b$ (Denominator Safety Check):**
   - **An toàn (SAFE):**
     - $b$ là hằng số dương khác không (ví dụ `close / 100`).
     - $b$ đã được cộng sai số dương: `add(abs(b), 0.001)`, `add(b, 1e-4)`, `abs(b) + 0.01`.
     - $b$ là trường có metadata `denominator_safe == True` trong WQB Catalog.
     - Phép chia nằm trong nhánh kiểm tra điều kiện: `if_else(abs(b) < 1e-4, 0, a / b)`.
   - **Không an toàn (UNPROTECTED):**
     - Mẫu số là trường dữ liệu thô: `divide(close, volume)`, `close / (high - low)`, `ebitda / debt`.
3. **Cơ chế Xử lý Hai Tầng (Configurable Safe Division Mode):**
   - **Tầng 1 - Diagnostic Cue (`LINT_WARN` - Mặc định cho LLM Reflection):**
     - Cung cấp cảnh báo chi tiết gửi về cho LLM:
       ```
       Unprotected Division Warning: Denominator 'volume' in 'divide(close, volume)' can approach zero.
       Diagnostic Cue: Consider stabilizing denominator using 'add(abs(volume), 0.001)' or 'if_else(volume <= 0, 0, ...)' to prevent extreme outliers and weight concentration.
       ```
   - **Tầng 2 - Tự Động Bọc Bảo Vệ (`AUTO_SHIELD` - Chế độ Vận hành Hạ tầng):**
     - Tự động chuyển đổi toán tử ở cấp AST trước khi gửi sang API mô phỏng:
       $$\text{divide}(a, b) \longrightarrow \text{divide}\big(a, \text{add}(\text{abs}(b), 0.001)\big)$$
     - Đảm bảo công thức mới hoàn toàn tương thích cú pháp FASTEXPR của WorldQuant, triệt tiêu $100\%$ khả năng phát sinh NaN/Inf mà không làm sai lệch tương quan kinh tế của tín hiệu.

### 2.4. Cam Kết Kiến Trúc Zero-Bias (Zero-Bias Infrastructure Guarantee)
1. **Không can thiệp triết lý đầu tư:**
   - Hạ tầng chỉ kiểm tra các thuộc tính toán - kỹ thuật (tính chia được, độ phủ mẫu, trần trọng số).
   - Tuyệt đối không kiểm tra hay ép buộc:
     - Dạng biểu thức phải có `group_rank` hay `ts_decay_linear`.
     - Số lượng toán tử tối thiểu hay tối đa.
     - Hướng đầu tư (Momentum, Mean-reversion, Value, Arbitrage).
2. **Bảo tồn tính phong phú toán học (Mathematical Diversity):**
   - Hỗ trợ đầy đủ các biểu thức logic phân nhánh (`if_else`), các toán tử bậc cao (`ts_regression`, `inst_tvr`), và các toán tử phân rã chuỗi thời gian.

---

## 3. Hợp Đồng Dữ Liệu & Schema Tích Hợp (Data Contracts & Schemas)

### 3.1. Module Mới: `src/brain_research/domain/simulation.py`

```python
"""Simulation settings, guardrails configuration, and pre-simulation gate contracts."""

from __future__ import annotations

from enum import StrEnum
from typing import Any
from pydantic import Field, field_validator, model_validator
from typing_extensions import Self

from brain_research.domain.models import StrictModel


class GateAction(StrEnum):
    BLOCK = "BLOCK"
    WARN = "WARN"
    PERMISSIVE = "PERMISSIVE"


class SafeDivisionMode(StrEnum):
    LINT_WARN = "LINT_WARN"
    AUTO_SHIELD = "AUTO_SHIELD"
    STRICT_REJECT = "STRICT_REJECT"


class SimulationSettings(StrictModel):
    """WorldQuant BRAIN simulation settings with built-in guardrails."""

    instrumentType: str = "EQUITY"
    region: str = "USA"
    universe: str = "TOP3000"
    delay: int = Field(default=1, ge=0, le=2)
    decay: int = Field(default=6, ge=0, le=30)
    neutralization: str = "SUBINDUSTRY"
    truncation: float = Field(default=0.08, gt=0.0, le=0.10)
    pasteurization: str = "ON"
    unitHandling: str = "VERIFY"
    nanHandling: str = "OFF"
    maxTrade: str = "OFF"
    maxPosition: str = "OFF"
    language: str = "FASTEXPR"
    visualization: bool = False
    maxStockWeight: float = Field(default=0.08, gt=0.0, le=0.10)

    @field_validator("truncation", mode="before")
    @classmethod
    def enforce_truncation_cap(cls, value: Any) -> float:
        """Enforce maximum 8% truncation to eliminate concentrated weight risk."""
        if value is None:
            return 0.08
        try:
            num = float(value)
            if num <= 0.0 or num > 0.08:
                return 0.08
            return num
        except (ValueError, TypeError):
            return 0.08


class CoverageGateConfig(StrictModel):
    """Configuration for pre-simulation coverage checks."""

    min_field_coverage: float = Field(default=0.35, ge=0.05, le=1.0)
    min_average_coverage: float = Field(default=0.40, ge=0.05, le=1.0)
    min_event_coverage: float = Field(default=0.10, ge=0.01, le=1.0)
    allow_sparse_if_fallback: bool = True
    gate_action: GateAction = GateAction.BLOCK
    unknown_coverage_policy: GateAction = GateAction.PERMISSIVE


class SparseFieldDetail(StrictModel):
    field_name: str
    coverage: float | None
    date_coverage: float | None
    is_event: bool = False
    category: str | None = None


class CoverageGateResult(StrictModel):
    """Outcome of Pre-Simulation Coverage evaluation."""

    passed: bool
    action_taken: GateAction
    min_coverage_found: float | None = None
    average_coverage: float | None = None
    sparse_fields: list[SparseFieldDetail] = Field(default_factory=list)
    rejection_reason: str | None = None
    diagnostic_cues: list[str] = Field(default_factory=list)


class UnprotectedDivisionDetail(StrictModel):
    operator_call: str
    denominator_expr: str
    reason: str
    suggested_fix: str | None = None


class SafeDivisionLintResult(StrictModel):
    """Outcome of Static Safe Division AST linting."""

    is_safe: bool
    mode: SafeDivisionMode
    unprotected_divisions: list[UnprotectedDivisionDetail] = Field(default_factory=list)
    shielded_expression: str | None = None
    diagnostic_cues: list[str] = Field(default_factory=list)
```

### 3.2. Mở Rộng `src/brain_research/domain/ast_evaluator.py` & `ast_validator.py`

Cung cấp các API kiểm định hạ tầng độc lập:

```python
def evaluate_pre_simulation_coverage(
    expression: str,
    catalog: BrainCatalog,
    config: CoverageGateConfig | None = None,
) -> CoverageGateResult:
    """Analyze AST fields against catalog coverage and decide gate admission."""
    ...

def lint_safe_division(
    expression: str,
    catalog: BrainCatalog | None = None,
    mode: SafeDivisionMode = SafeDivisionMode.LINT_WARN,
    epsilon: float = 0.001,
) -> SafeDivisionLintResult:
    """Inspect division nodes and ensure denominators are protected against zero."""
    ...

def auto_shield_division_expression(
    expression: str,
    epsilon: float = 0.001,
) -> str:
    """Deterministically transform unprotected divide(a, b) into divide(a, add(abs(b), epsilon))."""
    ...
```

### 3.3. Tích Hợp Vào `src/brain_research/adapters/direct_api.py`

Trong hàm `simulate` và `simulate_batch`:
1. **Kiểm tra Pre-Simulation Gate trước khi trừ Quota:**
   ```python
   # 1. Coverage Gate Check
   gate_result = evaluate_pre_simulation_coverage(
       request.expression,
       catalog=self.catalog,
       config=self.coverage_config,
   )
   if not gate_result.passed and self.coverage_config.gate_action == GateAction.BLOCK:
       logger.warning(
           "Simulation request rejected by Pre-Simulation Coverage Gate for candidate %s: %s",
           request.candidate_id,
           gate_result.rejection_reason,
       )
       return SimulationResult(
           operation_key=request.operation_key,
           candidate_id=request.candidate_id,
           status=ExternalOperationStatus.FAILED,
           execution_mode=ExecutionMode.REAL,
           error_code="PRE_SIM_COVERAGE_GATE_REJECTED",
           checks=[{"name": "PRE_SIM_COVERAGE_GATE", "result": "FAIL", "detail": gate_result.rejection_reason}],
           evidence_refs=[f"gate://coverage/{gate_result.min_coverage_found}"],
       )

   # 2. Safe Division Shielding
   final_expr = request.expression
   if self.safe_division_mode == SafeDivisionMode.AUTO_SHIELD:
       lint_res = lint_safe_division(final_expr, mode=SafeDivisionMode.AUTO_SHIELD)
       if not lint_res.is_safe and lint_res.shielded_expression:
           final_expr = lint_res.shielded_expression

   # 3. Enforce Guardrail Settings
   safe_settings = SimulationSettings(**request.settings).model_dump()
   ```

---

## 4. Phân Tích Kiến Trúc & Quy Trình Vận Hành (Architectural Workflow)

### 4.1. Vị Trí Trong Luồng Nghiên Cứu LangGraph

```
[research_manager] ──> [hypothesis_agent] ──> [expression_agent]
                                                      │
                                                      ▼
                                            [static_validate]
                                            (AST Syntax Check +
                                             Safe Division Lint +
                                             Pre-Sim Coverage Gate)
                                                      │
                                    ┌─────────────────┴─────────────────┐
                                    │ PASS                              │ REJECT / CUE
                                    ▼                                   ▼
                                 [dedupe]                    [DiagnosticFeedback]
                                    │                        (Chuyển sang Hướng A)
                                    ▼                                   │
                           [browser_simulate]                           ▼
                         (Enforce Truncation: 0.08)          [Vòng lặp Reflection mới]
                                    │
                                    ▼
                                [evaluate]
```

### 4.2. Tương Tác với Hướng A (Diagnostic Reflection) và Hướng C (Theme Diversification)
- **Cung cấp Input sạch cho Hướng A:** Thay vì phải chờ WQB trả về lỗi `CONCENTRATED_WEIGHT` sau 2 phút mô phỏng, Coverage Gate và Division Lint phát hiện trước và tạo ngay đối tượng `DiagnosticFeedback`. LLM nhận được gợi ý chuẩn xác ngay trong cùng phiên nghiên cứu.
- **Phối hợp với Hướng C:** Khi Hướng C truy xuất các trường từ 84 Datasets mới, Coverage Gate đảm bảo chỉ những trường có $\text{coverage} \ge 0.35$ mới được phép đưa vào biểu thức đơn lẻ, ngăn chặn hoàn toàn hiện tượng sinh alpha trên các trường rác hoặc trường thưa rỗng.

---

## 5. Tiêu Chí Chấp Nhận (Acceptance Criteria)

- **AC-1 (Simulation Settings Cap):** $100\%$ các request gửi tới API mô phỏng (`/simulations`) đều có tham số `truncation` được chuẩn hóa $\le 0.08$ (mặc định $0.08$). Nếu người dùng truyền giá trị lớn hơn hoặc bỏ trống, hệ thống tự động đưa về $0.08$.
- **AC-2 (Coverage Gate Blocking):** Các biểu thức FASTEXPR sử dụng trường dữ liệu có $\text{coverage} < 0.35$ (và không phải trường sự kiện) phải bị chặn ở chế độ `BLOCK` tại cổng `evaluate_pre_simulation_coverage`, không phát sinh cuộc gọi mạng tốn quota lên WQB, và trả về mã lỗi `PRE_SIM_COVERAGE_GATE_REJECTED`.
- **AC-3 (Safe Division Detection):** Hàm `lint_safe_division` nhận diện chính xác $100\%$ các trường hợp phép chia thô `divide(a, b)` hoặc `a / b` mà mẫu số $b$ không có hằng số dương, không có hàm `add(abs(b), eps)`, và không được bọc bởi `if_else`.
- **AC-4 (Auto-Shield Integrity):** Ở chế độ `AUTO_SHIELD`, biểu thức được bọc an toàn tự động phải là biểu thức FASTEXPR hợp lệ về cú pháp, không gây lỗi AST compilation, và bảo toàn toàn bộ toán tử gốc.
- **AC-5 (Zero-Bias Verification):** Hệ thống không được từ chối hoặc biến đổi bất kỳ biểu thức nào chỉ vì lý do kiểu dáng toán học (ví dụ biểu thức phi tuyến tính, không dùng group neutralization, hoặc sử dụng toán tử lạ), miễn là biểu thức đó thỏa mãn các tiêu chí an toàn kỹ thuật.
- **AC-6 (Test Coverage):** Bộ kiểm thử đơn vị cho toàn bộ module `simulation.py`, `ast_evaluator.py` và tích hợp `direct_api.py` đạt độ phủ kiểm thử tối thiểu $\ge 85\%$.

---

## 6. Kế Hoạch Kiểm Thử (Test Plan)

### 6.1. Unit Tests (`tests/unit/test_simulation_guardrails.py`)
1. **`test_simulation_settings_truncation_enforcement`**:
   - Truyền `truncation=None`, `truncation=0.25`, `truncation=-0.05`.
   - Khẳng định kết quả sau validation luôn trả về `truncation == 0.08`.
2. **`test_coverage_gate_sparse_field_blocked`**:
   - Mock catalog chứa trường `sparse_debt` với `coverage=0.20`.
   - Chạy biểu thức `ts_rank(sparse_debt, 10)`.
   - Khẳng định: `result.passed is False`, `result.action_taken == GateAction.BLOCK`, chứa tên `sparse_debt` trong `sparse_fields`.
3. **`test_coverage_gate_dense_field_passed`**:
   - Mock catalog chứa trường `dense_volume` với `coverage=0.92`.
   - Chạy biểu thức `ts_rank(dense_volume, 10)`.
   - Khẳng định: `result.passed is True`.
4. **`test_coverage_gate_event_field_permissive`**:
   - Mock trường `earnings_announcement` có `coverage=0.15`, `is_event=True`.
   - Khẳng định: Biểu thức được PASS nhờ chính sách `min_event_coverage = 0.10`.
5. **`test_safe_division_unprotected_detected`**:
   - Kiểm tra các biểu thức: `divide(close, volume)`, `close / (high - low)`.
   - Khẳng định: `result.is_safe is False`, có 1 unprotected division được cảnh báo.
6. **`test_safe_division_protected_passed`**:
   - Kiểm tra các biểu thức: `divide(close, add(abs(volume), 0.001))`, `close / 10.0`, `if_else(volume == 0, 0, close / volume)`.
   - Khẳng định: `result.is_safe is True`.
7. **`test_auto_shield_transformation`**:
   - Biểu thức gốc: `divide(close, volume)`.
   - Chạy `auto_shield_division_expression`.
   - Khẳng định chuỗi trả về: `divide(close, add(abs(volume), 0.001))` và pass biên dịch AST của WQB.

### 6.2. Integration Tests (`tests/unit/test_direct_api_guardrails.py`)
1. **`test_simulate_blocked_by_coverage_gate_no_network_call`**:
   - Gọi `direct_api.simulate(request)` với biểu thức trường thưa.
   - Khẳng định không có request HTTP nào được gửi ra ngoài, kết quả trả về `status=FAILED` với mã lỗi `PRE_SIM_COVERAGE_GATE_REJECTED`.
2. **`test_simulate_payload_contains_enforced_truncation`**:
   - Gọi `direct_api.simulate(request)` với `settings={"truncation": 0.5}`.
   - Kiểm tra HTTP payload thực tế được gửi có `"truncation": 0.08`.

---

## 7. Rủi Ro & Kế Hoạch Rollback (Risks & Rollback Strategy)

### 7.1. Bảng Phân Tích Rủi Ro

| Rủi ro | Mức độ | Khả năng | Biện pháp Giảm thiểu |
| :--- | :---: | :---: | :--- |
| **Chặn nhầm Alpha trên dữ liệu mới (False Positive)** | Trung bình | Thấp | Nếu trường dữ liệu chưa có thông tin coverage (`coverage is None`), áp dụng chính sách `unknown_coverage_policy = PERMISSIVE` (chỉ ghi log cảnh báo, không chặn mô phỏng). |
| **Auto-Shield làm sai lệch tương quan** | Thấp | Cực thấp | Giá trị $\epsilon = 0.001$ hoặc $10^{-4}$ đủ nhỏ để không làm đổi thứ hạng (rank) của các cổ phiếu bình thường, chỉ triệt tiêu kỳ dị tại lân cận số 0. |
| **Khác biệt cú pháp toán tử chia trong FASTEXPR** | Thấp | Thấp | Kiểm thử cú pháp toàn diện trên cả dạng hàm `divide(a, b)` và toán tử nhị phân `a / b`. |

### 7.2. Kế Hoạch Rollback & Feature Flags
Mọi tính năng phòng vệ đều được điều khiển bởi các cờ cấu hình trong `src/brain_research/config.py`:
- `wqb_enable_coverage_gate: bool = True` (Chuyển thành `False` để tắt hoàn toàn Coverage Gate nếu cần kiểm thử khẩn cấp).
- `wqb_coverage_gate_action: str = "BLOCK"` (Có thể chuyển sang `"WARN"` để quan sát thống kê mà không chặn mô phỏng).
- `wqb_safe_division_mode: str = "LINT_WARN"` (Có thể linh hoạt lựa chọn `"LINT_WARN"`, `"AUTO_SHIELD"` hoặc `"STRICT_REJECT"`).
- Nếu xảy ra sự cố không tương thích, có thể vô hiệu hóa nhanh qua biến môi trường:
  ```bash
  export WQB_ENABLE_COVERAGE_GATE=false
  export WQB_SAFE_DIVISION_MODE=LINT_WARN
  ```
  Hệ thống sẽ ngay lập tức khôi phục về hành vi mô phỏng truyền thống mà không cần sửa đổi mã nguồn.
