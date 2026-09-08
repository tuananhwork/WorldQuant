# Đặc Tả Kỹ Thuật: Chu Trình Tối Ưu Hóa Alpha Hậu Đánh Giá In-Sample (Post-IS Alpha Optimization Specification)

**Trạng thái:** DRAFT -> APPROVED  
**Ngày cập nhật:** 2026-09-08  
**Tác giả:** AI Quant Architecture Lead & Core Agent Team  
**Tham chiếu:** `docs/decisions/41-post-is-alpha-optimization-loop.md`  

---

## 1. Mục Tiêu & Phạm Vi (Objective & Scope)

### Mục tiêu:
Nâng cấp kiến trúc nghiên cứu Alpha Autonomous: Khi một Alpha biểu thức vượt qua tất cả các tiêu chí đánh giá In-Sample (`Sharpe >= 1.25`, `Fitness >= 1.0`, `Turnover <= 0.70`, `Sub-universe Sharpe >= 1.0`), thay vì gửi ngay bản thô ban đầu, hệ thống kích hoạt **`AlphaOptimizerEngine`** để thực hiện chu trình tối ưu hóa cục bộ (Local Search / Pareto Hill-Climbing). Bản biểu thức gửi lên WorldQuant Brain (`browser_submit`) bắt buộc phải là bản tối ưu nhất trên biên Pareto.

### Phạm vi triển khai:
1. **`AlphaOptimizerEngine`** trong `src/brain_research/application/optimizer.py` (hoặc `application/optimization.py`).
2. Hàm tính điểm đa mục tiêu **`calculate_composite_fitness_score()`** cân bằng giữa $\text{Sharpe}$, $\text{Fitness}$, và $\text{Turnover}$.
3. Các toán tử sinh biến thể tối ưu có kiểm soát: Lookback/Decay Sweep, Operator Swap, Group Neutralization, Volume/Volatility Normalization.
4. Tích hợp Node **`optimize`** trong đồ thị LangGraph `src/brain_research/graph/autonomous.py` và cập nhật state machine routing.
5. Bảo đảm an toàn: Giới hạn ngân sách (budget cap), dừng sớm (early stopping), kiểm tra AST syntax trước khi simulate, và vượt qua `robustness_agent` trước khi submit.

---

## 2. Thiết Kế Chi Tiết & Hợp Đồng Dữ Liệu (Detailed Design & Data Contracts)

### 2.1. Hàm Điểm Số Đa Mục Tiêu (Composite Fitness Score)

Để so sánh 2 biểu thức alpha, công thức tính điểm chất lượng tổng hợp:
```python
def calculate_composite_fitness_score(metrics: dict[str, float]) -> float:
    sharpe = float(metrics.get("sharpe", 0.0))
    fitness = max(float(metrics.get("fitness", 0.0)), 0.0)
    turnover = max(float(metrics.get("turnover", 0.0)), 0.01)
    # Công thức phạt turnover cao và thưởng Sharpe & Fitness cao
    # Score = Sharpe * sqrt(Fitness) / (1.0 + 0.5 * Turnover)
    score = (sharpe * (fitness ** 0.5)) / (1.0 + 0.5 * turnover)
    return max(score, 0.0)
```

### 2.2. Chiến Lược Sinh Biến Thể Tối Ưu (Optimization Mutation Strategies)

1. **Decay / Lookback Fine-Tuning**:
   - Nếu biểu thức có `ts_decay_linear(expr, d)`: Thử nghiệm $d' \in [\max(2, d-2), \max(2, d-1), d+2, d+4]$.
2. **Group Neutralization Refinement**:
   - Nếu chưa có `group_neutralize`: Thử nghiệm bọc `group_neutralize(expr, subindustry)` hoặc `group_neutralize(expr, sector)`.
   - Nếu đã có: Thử nghiệm chuyển đổi giữa các cấp độ nhóm (`subindustry` $\leftrightarrow$ `sector` $\leftrightarrow$ `industry`).
3. **Operator Precision & Scaling**:
   - Thử nghiệm biến thể toán tử chuẩn hóa tương đương: `rank` $\leftrightarrow$ `group_zscore` $\leftrightarrow$ `group_rank` $\leftrightarrow$ `group_scale`.
4. **Dynamic Liquidity & Volatility Filtering**:
   - Nhân trọng số thanh khoản: `multiply(expr, ts_rank(volume, 5))`.
   - Chia biến động rủi ro: `divide(expr, ts_std_dev(returns, 20))`.

### 2.3. Quy Trình Vận Hành trong `AlphaOptimizerEngine`

```python
class OptimizationResult(StrictModel):
    initial_candidate: AlphaCandidate
    initial_metrics: dict[str, float]
    initial_score: float
    best_candidate: AlphaCandidate
    best_metrics: dict[str, float]
    best_score: float
    improved: bool
    iterations_run: int
    history: list[dict[str, Any]]
```

**Thuật toán Leo Đồi (Hill-Climbing Loop):**
1. Khởi tạo `incumbent = candidate_gốc`, `best_score = calculate_composite_fitness_score(initial_metrics)`.
2. Lặp qua tối đa `max_steps` (mặc định: 3 bước):
   a. Sinh danh sách biến thể hợp lệ (AST syntax valid, không trùng biểu thức cũ).
   b. Chạy mô phỏng `simulate()` và đánh giá `evaluate_simulation()` cho từng biến thể.
   c. Lọc các biến thể vượt qua tiêu chuẩn IS (`eval.passed == True`).
   d. Tính `score` cho các biến thể thỏa mãn.
   e. Nếu tìm thấy biến thể có `score > best_score + 0.02`:
      - Cập nhật `incumbent = variant_mới`, `best_score = score`.
      - Tiếp tục vòng lặp tối ưu trên ứng viên mới này.
   f. Nếu không có biến thể nào vượt trội -> Kích hoạt Early Stopping.
3. Trả về `OptimizationResult` chứa `best_candidate`.

---

## 3. Tích Hợp Graph State Machine

### Luồng Routing Cập Nhật trong `autonomous.py`:
```
[evaluate]
   │
   ├── evaluation.passed == False ──► [analyze] ──► [research_decision] (Pivot/New Hypothesis)
   │
   └── evaluation.passed == True  ──► [optimize_agent]
                                           │
                                           ▼
                                    [robustness_agent]
                                           │
                                           ▼
                                    [promotion_agent]
                                           │
                                           ▼
                                    [submit_preflight] ──► [browser_submit]
```

---

## 4. Kế Hoạch Kiểm Thử (Test Plan)

1. **Unit Tests (`tests/unit/test_alpha_optimizer.py`)**:
   - Kiểm tra `calculate_composite_fitness_score` tính đúng và phạt turnover.
   - Kiểm tra các hàm sinh biến thể của `AlphaOptimizerEngine` tạo biểu thức AST hợp lệ.
   - Kiểm tra cơ chế hill-climbing chọn được candidate có Sharpe/Score cao hơn.
   - Kiểm tra early stopping khi không có cải thiện.
   - Kiểm tra giới hạn `max_steps` không vượt quá ngân sách.
2. **Integration / Simulation Test**:
   - Kiểm tra luồng graph tích hợp node `optimize_agent` nhận một candidate ban đầu (Sharpe 1.30) và xuất ra candidate tối ưu (Sharpe 1.70+), chuyển giao trơn tru sang `robustness_agent` và `promotion_agent`.
3. **Regression & Safety Tests**:
   - Toàn bộ 905+ tests cũ tiếp tục pass 100%.
   - `ruff` và `mypy` không có lỗi.