# Đặc tả kỹ thuật — Xóa bỏ "Bẫy Khuôn đúc 2 Nhánh" và Tái cấu trúc Cơ chế Giảm Turnover / Tương quan

**Trạng thái:** DRAFT  
**Ngày cập nhật:** 2026-09-05  
**Mục tiêu:** Đặc tả chi tiết nguyên nhân gốc rễ của "Bẫy khuôn đúc 2 nhánh" (Two-Branch Canonical Trap), cơ chế tương quan cao (0.82 - 0.87), chuẩn hóa vai trò định lượng của các toán tử làm mượt turnover (trade_when, ts_mean, quantile so với clip, winsorize), và quy định hợp đồng kỹ thuật cho việc refactor alpha_agent.py:mutate_expression kết hợp Reflection Loop.  
**Nguồn tham chiếu:** src/brain_research/agents/alpha_agent.py; src/brain_research/application/generation.py; src/brain_research/graph/autonomous.py; docs/specs/worldquant-brain-orthogonal-portfolio-selection.md; docs/reports/worldquant-brain-residual-expression-bias-audit.md; docs/reports/worldquant-brain-simulation-failure-analysis.md.  
**Assumption:** Active catalog là chân lý xác thực cú pháp và toán tử; danh mục OS hiện có (31 alpha) là cơ sở để đo khoảng cách AST và tương quan PnL.  
**Câu hỏi mở:** Có nên chuyển 100% việc xử lý HIGH_TURNOVER cho LLM Reflection hay duy trì một tập fallback AST genetic perturbation nhẹ không tạo vỏ bọc cố định?  
**Người/agent tạo:** DeepSeek Harness Supervisor  
**Change log:** 2026-09-05 — Khởi tạo đặc tả kỹ thuật xử lý Two-Branch Canonical Trap và cải tiến mutation/turnover remediation.

---

## 1. Bối cảnh & Bản chất Vấn đề "Bẫy Khuôn đúc 2 Nhánh"

### 1.1. Hiện tượng "Khuôn đúc 2 nhánh" (Two-Branch Canonical Trap)
Trong quá trình vận hành nghiên cứu tự động, phần lớn các alpha vượt qua ngưỡng In-Sample (IS) của bot có cấu trúc hình học hội tụ về một dạng chuẩn tắc:
```text
group_neutralize(ts_decay_linear(multiply/add(Branch_1, Branch_2), d), subindustry)
```
Trong đó:
* **Branch 1 (Nhân tố Cơ bản / Định giá)**: Thường là tỉ số thanh toán hoặc khả năng sinh lời cơ bản như:
  `group_rank(sales/equity - operating_income/assets, subindustry)`
* **Branch 2 (Nhân tố Kỹ thuật / Đảo chiều giá / Thanh khoản)**: Thường là đảo chiều giá ngắn hạn hoặc tỉ số volume:
  `group_rank((open - close)/(high - low), subindustry)` hoặc `group_rank(ts_mean(volume, 5)/ts_mean(volume, 60), subindustry)`

### 1.2. Tại sao mô hình này đạt IS cao nhưng tự triệt tiêu (Self-Correlation 0.82 - 0.87)?
1. **Ưu điểm In-Sample (IS)**:
   * Cặp nhân tố này là "công thức kinh điển": Branch 1 cung cấp drift xu hướng cơ bản (dài hạn), Branch 2 cung cấp tín hiệu mean-reversion ngắn hạn.
   * Vỏ bọc `group_neutralize(ts_decay_linear(..., d), subindustry)` triệt tiêu rủi ro biến động ngành và làm mịn chuỗi theo thời gian, giúp Sharpe dễ dàng vượt mốc 1.25 và Fitness >= 1.0.
2. **Hậu quả Self-Correlation trên danh mục thực tế**:
   * Khi tài khoản đã có 31 alpha OS (tại Region USA, Equity), việc liên tục sinh các alpha mang cùng cấu trúc này khiến chuỗi PnL hàng ngày của chúng gần như trùng khít với các alpha đã submit.
   * Kết quả đo kiểm thực tế trên WQB ghi nhận lỗi `SELF_CORRELATION: FAIL` với hệ số tương quan đạt `0.8264` đến `0.875` (vượt xa ngưỡng cấm > 0.70 của WQB).
   * Hệ thống bị rơi vào bẫy lặp vô tận: Sinh alpha -> Pass IS -> Submit WQB -> Fail Self-Correlation -> Đột biến -> Lại bọc ts_decay_linear + group_neutralize -> Lại fail tương quan.

---

## 2. Phân tích Bản chất Định lượng của các Cơ chế Giảm Turnover

Một hiểu lầm phổ biến là xem mọi toán tử làm mịn mặt cắt chéo như giải pháp giảm turnover. Cần phân định rõ cơ chế toán học và tài chính của từng nhóm toán tử:

| Toán tử | Phân loại toán học | Tác động lên Turnover | Nhận định & Khuyến nghị sử dụng |
| :--- | :--- | :--- | :--- |
| **`ts_decay_linear(x, d)`** | Làm mượt thời gian (Time-Series Linear Decay) | **Giảm mạnh** | Tạo phân phối trọng số trễ giảm dần. Giảm turnover rất tốt nhưng nếu dùng cố định d=10, 15 cho mọi alpha sẽ tạo khuôn mẫu tương quan cao. |
| **`ts_mean(x, d)`** | Làm mượt thời gian (Time-Series SMA) | **Giảm mạnh** | Trọng số phẳng trên cửa sổ trễ. Là giải pháp thay thế trực tiếp hoàn hảo cho ts_decay_linear, tạo phân bổ PnL độc lập hơn. |
| **`trade_when(open, x, exit)`** | Chuyển đổi trạng thái (Regime / Holding State) | **Giảm triệt để** | Giữ nguyên danh mục khi điều kiện chưa đổi, loại bỏ việc tái cân bằng mỗi ngày. Rất mạnh cho tín hiệu đảo chiều nhưng cần bảo đảm hợp đồng 3-4 tham số cú pháp hợp lệ. |
| **`quantile(x, n)`** | Rời rạc hóa mặt cắt chéo (Cross-Sectional Bucketing) | **Giảm nhẹ / Trung bình** | Chia cổ phiếu vào n phân vị. Triệt tiêu các biến động nhỏ li ti quanh biên, giảm số lượng lệnh vi mô. |
| **`clip(x, min, max)`** | Chặn ngưỡng ngoại lai (Cross-Sectional Bounding) | ❌ **KHÔNG giảm turnover cho tín hiệu đảo chiều** | Giúp tránh tập trung trọng số (CONCENTRATED_WEIGHT). Nhưng nếu tín hiệu gốc là (open - close) đổi dấu mỗi ngày, vị thế vẫn đảo chiều 100% mỗi ngày! Không thể dùng đơn lẻ để sửa HIGH_TURNOVER. |
| **`winsorize(x, std)`** | Nén đuôi phân phối (Cross-Sectional Winsorization) | ❌ **KHÔNG giảm turnover cho tín hiệu đảo chiều** | Tương tự clip, chỉ xử lý outlier phân phối, không có cơ chế giữ vị thế hay trễ thời gian. |

---

## 3. Thiết kế Kiến trúc Tái cấu trúc (Refactoring Architecture)

* **Stage 1 (Generation)**: LLM sinh alpha tự do kèm Dynamic Portfolio Gap Guidance (thông báo bão hòa 80% đảo chiều, ưu tiên các chiều dữ liệu mới). Tuyệt đối không hardcode câu cấm tiêu cực.
* **Stage 2 (Selection & Screening)**: Hai tầng lọc trực giao: khoảng cách AST (AST_Similarity <= 0.80) và tương quan PnL cục bộ (rho < 0.68) với danh mục OS trước khi đưa vào mô phỏng/submit.
* **Stage 3 (Closed-Loop Reflection & Remediation Route)**:
  - **Route A (LLM Reflection)**: Khi candidate fail do HIGH_TURNOVER hoặc LOW_FITNESS, truyền payload phản hồi sang LLM Generator với reflection prompt (yêu cầu áp dụng ts_mean, trade_when hoặc điều chỉnh lookback/hypothesis).
  - **Route B (AST Mutation via Genetic / MCTS)**: Nếu thực hiện mutation mã nguồn, tuyệt đối không bọc chuỗi f"group_neutralize(ts_decay_linear(...))". Chỉ áp dụng hoán vị toán tử tương thích từ catalog hoặc biến đổi tham số cửa sổ trễ.

---

## 4. Hợp đồng Giao diện & Mã nguồn (Code Contract)

### 4.1. Hợp đồng AlphaAgent.mutate_expression
Hàm `mutate_expression` phải tuân thủ nguyên tắc **Không sinh template bọc cứng**:

```python
class AlphaAgent:
    def mutate_expression(
        self,
        expression: str,
        *,
        rejection_reasons: list[str] | None = None,
        limit: int = 3,
        explicit_candidates: list[str] | None = None,
        metrics: dict[str, float] | None = None,
    ) -> list[str]:
        """Generate candidate variants without hardcoded template wrapping.
        
        Rules:
        1. If explicit_candidates provided: validate against active catalog and return valid ones.
        2. If rejection_reasons contains HIGH_TURNOVER:
           - NEVER hardcode f"group_neutralize(ts_decay_linear({expression}, ...), subindustry)"
           - Use catalog-supported time-series smoothing operators (ts_mean, ts_decay_linear)
             or structural AST parameter perturbation (changing lookback window).
        3. If rejection_reasons contains SELF_CORRELATION:
           - Delegate to ASTDecorrelator or ASTGeneticEngine to alter underlying factor fields.
        4. When no structured mutation applies, fail closed (return []) to trigger LLM reflection.
        """
```

### 4.2. Hợp đồng Reflection Feedback trong autonomous.py
Khi một candidate thất bại ở khâu Evaluation, workflow chuyển ngữ cảnh thất bại thành reflection prompt cho LLM thay vì fallback mù quáng vào mutation nối chuỗi:

```python
def build_evaluation_reflection_feedback(
    candidate_expr: str,
    metrics: dict[str, float],
    rejection_reasons: list[str],
) -> str:
    """Construct actionable, educational reflection guidance for the next generation turn."""
```

---

## 5. Tiêu chí Chấp nhận (Acceptance Criteria)

1. **No Template Concatenation**: Trong toàn bộ `alpha_agent.py`, không còn bất kỳ dòng code nào ghép chuỗi cố định dạng `f"group_neutralize(ts_decay_linear({expression}, ...))"` hoặc `f"{g_op}({s_op}({expression}, ...))"`.
2. **Operator Arity & Catalog Conformance**: Mọi biến thể sinh ra phải pass `ExpressionCompiler.validate` theo đúng active catalog, đặc biệt với `trade_when` (3-4 args), `ts_mean` (2 args).
3. **Turnover Operator Distinction**: Không sử dụng `clip` hoặc `winsorize` như biện pháp độc lập để giải quyết lỗi `HIGH_TURNOVER`.
4. **Self-Correlation Guard**: 100% candidate trước khi submit thật phải được lọc qua `PortfolioOrthogonalityFilter` (`AST_Similarity <= 0.80`) và `LocalCorrelationProxy` (`rho < 0.68`).
5. **Zero Regression**: Toàn bộ unit tests hiện có (`tests/unit/`) tiếp tục pass hoặc được cập nhật hợp đồng rõ ràng; linter (`ruff`) và type checker (`mypy`) sạch lỗi.
