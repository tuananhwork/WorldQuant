# Đặc tả Kỹ thuật: Phân Hệ Tối Ưu Alpha Pure LLM Diagnostic-Guided và Cơ Chế Thăng Cấp Anti-Deadlock (ADR-122)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-27  
**Tác giả / Agent:** Lead Quantitative Architect & Senior Optimization Specialist  
**Mục tiêu:** Đặc tả kỹ thuật chi tiết cấu trúc, luồng xử lý và hợp đồng dữ liệu cho `AlphaOptimizerEngine`, `optimize_agent` và các biến đổi toán học tương thích với chuẩn Pure LLM của WorldQuant BRAIN.  
**Nguồn tham chiếu:**
- `docs/decisions/122-pure-llm-diagnostic-guided-alpha-optimizer-and-anti-deadlock-promotion.md`
- `docs/reports/worldquant-brain-optimizer-design-logic-and-deep-audit.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

---

## 1. Chi Tiết Thay Đổi Kiến Trúc & Hợp Đồng Dữ Liệu

### 1.1. `src/brain_research/application/optimizer.py`

#### 1. Hàm tính điểm `calculate_composite_fitness_score` (Composite Fitness Score V2)
```python
def calculate_composite_fitness_score(metrics: dict[str, float], passed: bool = False) -> float:
    """Tính điểm đa mục tiêu tối ưu hóa:
    - Thưởng Sharpe và căn bậc hai của Fitness.
    - Thưởng Trade Margin >= 10 bps.
    - Thưởng vượt trội cho biến thể thỏa mãn 100% tiêu chuẩn sàn (passed == True).
    - Không phạt trùng lặp mẫu số Turnover.
    """
    sharpe = float(metrics.get("sharpe", 0.0) or 0.0)
    if sharpe <= 0.0:
        return 0.0
    fitness = max(float(metrics.get("fitness", 0.0) or 0.0), 0.0)
    margin_bps = float(metrics.get("margin", 0.0) or 0.0) * 10000.0
    
    margin_bonus = 1.0 + min(max(margin_bps / 10.0, 0.0), 0.5) if margin_bps > 0 else 0.8
    base_score = sharpe * (fitness ** 0.5) * margin_bonus
    return base_score * 1.5 if passed else base_score
```

#### 2. Sinh Biến Thể Đột Biến Theo Chẩn Đoán Lỗi (`Diagnostic-Aware Variant Generation`)
Hàm `generate_optimization_variants` nhận thêm ngữ cảnh lỗi:
```python
def generate_optimization_variants(
    self, 
    expression: str,
    failing_checks: list[str] | None = None,
    rejection_reasons: list[str] | None = None,
) -> list[str]:
```
- **Loại bỏ**: Hoàn toàn các phép cắt gọt chuỗi phá hủy (`convert_subtractions_to_financial_ratios`, thay thế regex thô).
- **Thứ tự ưu tiên động**:
  - *Nếu có lỗi `CONCENTRATED_WEIGHT`*: Ưu tiên số 1 là các biến thể bọc phân phối đều `min(max(core, -2.5), 2.5)` và `group_neutralize(group_rank(core, grp), grp)`.
  - *Nếu có lỗi `LOW_FITNESS` hoặc `HIGH_TURNOVER`*: Ưu tiên số 1 là lưới tìm kiếm Decay đa chu kỳ ($6, 8, 12, 16$).
  - *Nếu có lỗi `LOW_SUB_UNIVERSE_SHARPE`*: Ưu tiên số 1 là trung hòa theo ngành hẹp `subindustry` hoặc điều kiện `trade_when`.

#### 3. Quy Tắc Thăng Cấp Phá Vỡ Deadlock (`Pass-First Promotion Logic`)
Trong `optimize(...)`:
```python
is_base_unpassed = not initial_evaluation.passed
is_variant_passed = eval_res.passed

if is_base_unpassed and is_variant_passed:
    variant_improved = True  # Ưu tiên tuyệt đối ứng viên đạt chuẩn sàn
elif is_variant_passed and var_score >= (step_best_score * (1.0 + self.min_improvement)):
    variant_improved = True
elif is_base_unpassed and not is_variant_passed and var_score >= (step_best_score * (1.0 + self.min_improvement)):
    variant_improved = True
else:
    variant_improved = False
```

---

### 1.2. `src/brain_research/graph/nodes/decision_promotion.py`

#### Cổng Đồng Bộ Hóa Decay (`Decay Coherence Gate`)
Trước khi thiết lập `req_settings` và gửi lệnh mô phỏng cho từng biến thể:
```python
from brain_research.domain.transformations import _find_smoothing_call

# Phân tích AST của biểu thức biến thể
smooth_call = _find_smoothing_call(var_expr)
if smooth_call is not None:
    # AST đã có toán tử làm mượt thời gian (ts_decay_linear) -> Tắt decay trong settings
    req_settings["decay"] = "0"
else:
    # AST chưa có làm mượt -> Giữ decay mặc định
    req_settings["decay"] = settings.optimized_decay or "4"
```

---

## 2. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

- [x] **Docs-First**: ADR-122 và Spec này được lưu trữ và re-index vào `docs/decisions/README.md`.
- [x] **Anti-Deadlock**: Viết unit test chứng minh biến thể Passed luôn thăng cấp trước Base Unpassed Candidate.
- [x] **Decay Coherence**: Viết unit test chứng minh `decision_promotion.py` tự động gán `decay="0"` khi AST đã có `ts_decay_linear`.
- [x] **Zero Hardcoded Recipe Bias**: Khử hoàn toàn các hàm regex thô sơ; mã nguồn tuân thủ 100% `LLM_PROMPT_RULES.md`.
- [x] **Test & Lint**: Toàn bộ unit test và ruff linting pass 100%.
