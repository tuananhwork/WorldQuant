# Đặc Tả Kỹ Thuật: Chuẩn Hóa Prompt Theo Nguyên Tắc Sub-Universe Scaling WorldQuant BRAIN, Khử Magic Numbers và Kích Hoạt Ngoại Lệ Nâng Cấp +10% Sharpe

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-27  
**Tham chiếu ADR:** `docs/decisions/123-worldquant-subuniverse-scaling-prompt-debiasing-and-dynamic-threshold-injection.md`  
**Phạm vi:**
- `src/brain_research/application/context_compiler.py`
- `src/brain_research/application/generation.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/application/dynamic_diagnostic.py`
- `src/brain_research/application/evaluator.py`
- `src/brain_research/adapters/direct_api.py`
- `tests/unit/test_subuniverse_scaling_and_prompt_debiasing.py`

---

## 1. Yêu Cầu Chức Năng (Functional Requirements)

### 1.1. Khử Thiên Kiến và Magic Numbers trong Prompt Templates
- Trong `context_compiler.py`:
  - `build_abstract_operator_grammar_and_intuition()`: Loại bỏ các số cứng (`<0.30`, `5 to 20 days`) và loại bỏ việc nêu đích danh toán tử `(such as ts_decay_linear ...)` và `(group_neutralize)`.
- Trong `alpha_agent.py`:
  - Các hàm tạo prompt (`_build_refinement_prompt`, `_build_strategist_prompt`, `_build_modeler_prompt`): Đọc và tiêm động các ngưỡng `min_fitness` và `min_sharpe` từ đối tượng `policy` (nếu không có thì mặc định lấy từ `settings`). Không viết cứng chuỗi `(|Returns| >= 0.07)` hay `Fitness >= 1.0`.
  - Trong `HIGH_SHARPE_FITNESS_BOTTLENECK`: Chuyển chuỗi chỉ định cứng thành định hướng định lượng tổng quát dựa trên observed turnover, trade margin và policy thresholds.
- Trong `dynamic_diagnostic.py`:
  - `NEAR_MISS_FITNESS_TURNOVER_CHURN`: `actionable_prescription` không được chứa chuỗi cưỡng bức `scale ts_decay_linear by 1.75x up to 30 days`.

### 1.2. Tích Hợp Nguyên Lý Sub-Universe Scaling WorldQuant BRAIN
- Trong `generation.py`:
  - Bổ sung nguyên lý số 10 vào hằng số `ABSTRACT_MATH_PRIMITIVES` mô tả công thức tính ngưỡng Sub-Universe Sharpe ($0.75 	imes \sqrt{subuniverse\_size / alpha\_universe\_size} 	imes alpha\_sharpe$) và hướng dẫn phòng chống size-bias (tránh `rank(-assets)`, `1 - rank(cap)`).

### 1.3. Hỗ Trợ Ngoại Lệ Nâng Cấp +10% Sharpe Khi Tương Quan Cao
- Trong `LocalCorrelationProxy` (`evaluator.py`):
  - Hỗ trợ lưu trữ và nạp `os_sharpes: dict[str, float]` (Sharpe của các Alpha OS đã nộp).
  - Phương thức `check_candidate_correlation(candidate_pnl, threshold=..., settings=..., candidate_sharpe=None)`:
    - Nếu $\text{max\_corr} > \text{threshold}$ và có `candidate_sharpe`:
      - Nếu `correlated_id` có trong `os_sharpes` và `candidate_sharpe >= 1.10 * os_sharpes[correlated_id]`:
        - Trả về `(True, max_corr, correlated_id)` (chấp thuận dưới dạng nâng cấp hợp lệ).

---

## 2. Tiêu Chuẩn Thiết Kế & Hợp Đồng Dữ Liệu (Design Standards & Contracts)

### 2.1. Dynamic Policy Formatting Helper
```python
def format_fitness_guidance_from_policy(policy: Any | None, settings: Any | None = None) -> str:
    min_fit = getattr(policy, "min_fitness", None) or getattr(settings, "evaluation_min_fitness", 1.0)
    min_sh = getattr(policy, "min_sharpe", None) or getattr(settings, "evaluation_min_sharpe", 1.25)
    return (
        f"WorldQuant Brain calculates Fitness = Sharpe * sqrt(|Annualized Returns| / max(Turnover, 0.125)). "
        "When Turnover < 12.5% (0.125), the turnover denominator is floored at 0.125, providing zero additional fitness gain. "
        f"Focus on optimizing annualized returns and Sharpe to achieve Fitness >= {float(min_fit):.2f} and Sharpe >= {float(min_sh):.2f}."
    )
```

### 2.2. Sub-Universe Scaling Guidance
```python
"10. Sub-Universe Robustness & Anti-Size Bias: WorldQuant BRAIN evaluates signal robustness on liquid sub-universes (e.g. TOP1000 within TOP3000) using the hurdle subuniverse_sharpe >= 0.75 * sqrt(subuniverse_size / alpha_universe_size) * alpha_sharpe. Avoid size-inverting multipliers like rank(-assets) or 1 - rank(cap) that disproportionately shift capital to illiquid micro-caps, and utilize group neutralization to ensure structural profitability transfers cleanly to liquid large-cap subsets."
```

---

## 3. Kế Hoạch Kiểm Thử TDD (TDD Test Plan)

- **Test Case 1**: Kiểm tra `ABSTRACT_MATH_PRIMITIVES` chứa nguyên lý số 10 về Sub-Universe Scaling và không chứa công thức mẫu.
- **Test Case 2**: Kiểm tra `context_compiler.py` không chứa magic numbers `<0.30` hay `5 to 20 days`.
- **Test Case 3**: Kiểm tra `dynamic_diagnostic.py` không chứa lệnh cưỡng bức `scale ts_decay_linear by 1.75x`.
- **Test Case 4**: Kiểm tra `alpha_agent.py` tiêm động ngưỡng `policy.min_fitness` và `policy.min_sharpe`.
- **Test Case 5**: Kiểm tra `LocalCorrelationProxy` chấp thuận Alpha có tương quan $\ge 0.70$ khi $	ext{Sharpe}_{	ext{new}} \ge 1.10 	imes 	ext{Sharpe}_{	ext{old}}$.
