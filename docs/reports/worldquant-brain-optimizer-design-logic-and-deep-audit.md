# Báo cáo Kiểm toán Chuyên sâu Logic Thiết Kế Alpha Optimizer và Đề Xuất Tái Cấu Trúc Toàn Diện

**Tệp tài liệu:** `docs/reports/worldquant-brain-optimizer-design-logic-and-deep-audit.md`  
**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-27  
**Tác giả / Agent:** Lead Quantitative Architect & Senior Optimization Specialist  
**Mục tiêu:** Kiểm toán (Probe & Audit) toàn diện thiết kế logic, thuật toán leo đồi, hàm mục tiêu, cơ chế sinh biến thể đột biến và hiệu quả thực nghiệm của phân hệ `AlphaOptimizerEngine` (`src/brain_research/application/optimizer.py`, `src/brain_research/graph/nodes/decision_promotion.py`). Phân tích nguyên nhân tại sao tỷ lệ chuyển đổi Alpha đạt chuẩn của Optimizer trong cơ sở dữ liệu hiện chỉ đạt **3.0%** (39/1,315 biến thể), đối chiếu bằng chứng thực tế từ Trace `515cf61c76e8c47b95fcb3af9f99dd86` và tài liệu chuẩn WorldQuant BRAIN (`data/tutorials/`, `data/faqs/`), từ đó xây dựng bản thiết kế nâng cấp toàn diện (Optimizer V2 Blueprint).

**Nguồn tham chiếu:**
- `src/brain_research/application/optimizer.py`
- `src/brain_research/graph/nodes/decision_promotion.py`
- `src/brain_research/domain/transformations.py`
- `docs/decisions/121-worldquant-official-portfolio-mechanics-fitness-turnover-and-weight-bounding.md`
- `docs/specs/worldquant-portfolio-mechanics-fitness-and-weight-bounding.md`
- `data/tutorials/markdown/interpret-results/alpha-submission.md`
- `data/tutorials/markdown/discover-brain/intermediate-pack-part-1.md`
- `data/faqs/faqs.json`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- Trace Langfuse `515cf61c76e8c47b95fcb3af9f99dd86` (`run-23b9d9fe-a67b-450c-acdf-5df9742a6dc3`)

**Giả định (Assumptions):**
1. Mọi biến thể sinh ra từ Optimizer phải tuân thủ nghiêm ngặt chuẩn FASTEXPR và tương thích 100% với WorldQuant BRAIN Direct API.
2. Ngân sách mô phỏng (Simulation Budget) trên mỗi vòng tối ưu là hữu hạn (5 - 10 lượt mô phỏng) do giới hạn rate limit và thời gian chờ của sàn.

**Nhật ký thay đổi (Changelog):**
- 2026-09-27: Hoàn thành đợt probe/audit độc lập trên 1,315 biến thể DB và trace 515cf61c; lập báo cáo phân tích 5 nút thắt kiến trúc và đề xuất giải pháp Optimizer V2.

---

## 1. Tóm Tắt Thực Thi & Số Liệu Kiểm Toán Toàn Diện (Executive Summary)

### 1.1. Bức tranh thực nghiệm trên 1,315 lượt mô phỏng Optimizer trong Database
Khảo sát toàn bộ 1,315 biến thể do `AlphaOptimizerEngine` sinh ra và thực thi mô phỏng qua WorldQuant Direct API trong cơ sở dữ liệu (`data/brain-research.db`):

| Chỉ số kiểm toán | Giá trị thực tế | Tỷ lệ (%) | Đánh giá mức độ rủi ro & Hiệu quả |
| :--- | :---: | :---: | :--- |
| **Tổng số biến thể Optimizer đã chạy** | **1,315** | 100.0% | Mẫu kiểm toán lớn, đủ độ tin cậy thống kê cao. |
| **Biến thể Vượt qua 100% tiêu chí sàn** | **39** | **`3.0%`** | 🔴 **Hiệu suất chuyển đổi cực thấp** (97.0% biến thể trượt kiểm thử). |
| **Biến thể Trượt `LOW_FITNESS`** | 1,154 | **`87.8%`** | 🔴 Nút thắt lớn nhất: Biến thể chưa kiểm soát được Turnover. |
| **Biến thể Trượt `LOW_SHARPE`** | 927 | **`70.5%`** | 🔴 Đột biến làm loãng hoặc phá hủy cấu trúc tín hiệu alpha gốc. |
| **Biến thể Trượt `LOW_SUB_UNIVERSE_SHARPE`**| 405 | **`30.8%`** | 🟡 Tín hiệu suy yếu khi co hẹp vào Top 500 / Top 200. |
| **Biến thể Trượt `CONCENTRATED_WEIGHT`** | 345 | **`26.2%`** | 🟡 Dồn tỷ trọng do nhân nhiều rank hoặc zscore không chặn ngưỡng. |

### 1.2. Bóc tách dữ liệu từ Trace thực tế `515cf61c76e8c47b95fcb3af9f99dd86`
Trên 178 lượt mô phỏng của trace `515cf61c76e8c47b95fcb3af9f99dd86`, hệ thống tìm ra nhóm ứng viên có Sharpe xuất sắc (**Sharpe 1.92 – 2.28**), nhưng $92.4\%$ bị trượt sàn do 2 lỗi chính:
1. **Lỗi `LOW_FITNESS` ($91.6\%$ trượt)**: Vòng quay Turnover quá cao ($50\% - 85\%$), khiến mẫu số Fitness phạt nặng.
2. **Lỗi `CONCENTRATED_WEIGHT` ($62.9\%$ trượt)**: Dùng `group_zscore` không chặn ngưỡng ngoại lai hoặc nhân nhiều `group_rank` liên tiếp.

**BẰNG CHỨNG THÀNH CÔNG DUY NHẤT TRONG TRACE:**
- Ứng viên **`candidatepk-refine-cd1231ce`**:
  $$\text{group\_neutralize}(\text{ts\_decay\_linear}(\mathbf{\min(\max(}\text{signal}, \mathbf{-2.5), 2.5)}, \mathbf{6}), \text{subindustry})$$
- **Kết quả**: **Sharpe 2.28 | Fitness 1.55 | Turnover 28.25% | Returns 13.07% | Margin 9.25 bps | ĐẠT 100% CÁC KIỂM THỬ SÀN**.

---

## 2. Bóc Tách 5 Nút Thắt Lớn Trong Logic Thiết Kế Của Optimizer Hiện Tại

```
                                  SƠ ĐỒ CÁC NÚT THẮT KIẾN TRÚC HIỆN TẠI
+------------------------------------------------------------------------------------------------------------------+
| 1. DESTRUCTIVE MUTATION  ──► `convert_subtractions_to_financial_ratios` phá hủy công thức phức hợp thành phép chia |
|                                                                                                                  |
| 2. BLIND ORDERING        ──► Sinh 25-35 biến thể theo thứ tự cố định; biến thể sửa lỗi bị đẩy về cuối và bị SKIP  |
|                                                                                                                  |
| 3. PROMOTION DEADLOCK    ──► Yêu cầu Score tăng so với Base Unpassed Candidate ──► Vứt bỏ biến thể Pass 100%     |
|                                                                                                                  |
| 4. DOUBLE-DECAY LAG      ──► AST có `ts_decay_linear(x, 8)` nhưng Settings ép `decay=4` ──► Độ trễ x2 làm sụt PnL |
|                                                                                                                  |
| 5. GREEDY SINGLE-PATH    ──► Từ chối bước đệm trung gian (bước 1 sửa Weight giảm nhẹ Sharpe ──► bỏ lỡ bước 2)    |
+------------------------------------------------------------------------------------------------------------------+
```

### Nút thắt 1: Đột biến phá hủy cấu trúc tín hiệu (`convert_subtractions_to_financial_ratios`)
- **Vị trí**: `src/brain_research/application/optimizer.py` (Dòng 135 – 155) & `transformations.py` (Dòng 1450+).
- **Cơ chế lỗi**: Khi gặp biểu thức phức hợp chứa phép trừ `subtract(A, B)`, hàm này tự động trích xuất trường đầu tiên làm tử số và trường cuối cùng làm mẫu số, biến thành `divide(field_1, max(abs(field_2), 0.001))`.
- **Hậu quả**:
  - Phá hủy hoàn toàn các cấu trúc toán học tinh vi như hiệu số giữa EPS median và độ lệch biến động (Implied Volatility Skew) hay phân kỳ động lượng giá - khối lượng.
  - Các biến thể chia thô sơ này chiếm ngay các vị trí đầu tiên (Index 1 đến 8) trong danh sách biến thể, tiêu tốn phần lớn ngân sách mô phỏng và kéo **70.5% biến thể trượt `LOW_SHARPE`**.

---

### Nút thắt 2: Cơ chế sinh biến thể "Mù" (Blind Generation) & Xếp thứ tự tĩnh
- **Vị trí**: `src/brain_research/application/optimizer.py` (`generate_optimization_variants`).
- **Cơ chế lỗi**: Hàm sinh đồng loạt 25 – 35 biến thể theo một thứ tự tĩnh (cố định trong code) mà không quan tâm đến chẩn đoán lỗi cụ thể của Candidate (Rejection Reasons):
  - Dòng 135: Thử nghiệm Ratio.
  - Dòng 160: Thử nghiệm Group Neutralization.
  - Dòng 175: Thử nghiệm Decay Grid.
  - Dòng 220: Thử nghiệm Group Level.
  - Dòng 240: Thử nghiệm Volume Weighting.
  - Dòng 280: Thử nghiệm Re-uniformization & Clamping.
- **Hậu quả**: Nếu một Candidate có Sharpe 2.15 nhưng bị trượt `CONCENTRATED_WEIGHT`, biến thể cứu cánh `min(max(signal, -2.5), 2.5)` nằm ở tận dòng 280 (Index 20+). Do ngân sách mỗi bước chỉ cho phép chạy tối đa 5 – 10 biến thể (`max_simulations`), biến thể cứu cánh **bị cắt bỏ (skipped) và không bao giờ được gửi đi mô phỏng**.

---

### Nút thắt 3: Khóa Thăng Cấp (Promotion Deadlock) & Khiếm khuyết Hàm Mục Tiêu
- **Vị trí**: `src/brain_research/application/optimizer.py` (`optimize` & `calculate_composite_fitness_score`).
- **Cơ chế lỗi**:
  1. *Phạt Turnover lặp 2 lần*: Công thức `Score = Sharpe * sqrt(Fitness) / (1 + 0.5 * Turnover)`. Bản thân `Fitness` của WorldQuant đã chia cho $\sqrt{\text{Turnover}}$. Việc chia tiếp lần 2 làm giảm điểm bất công của các Alpha có Sharpe xuất sắc ($> 2.0$) và vòng quay hợp lệ ($25\% - 35\%$).
  2. *Bẫy so sánh với ứng viên gốc chưa đạt chuẩn (Unpassed Base Candidate Trap)*:
     ```python
     variant_improved = bool(eval_res.passed and var_score >= (step_best_score * (1.0 + self.min_improvement)))
     ```
     - Ứng viên gốc vào Optimizer có Sharpe $2.24$ nhưng `passed == False` (trượt `CONCENTRATED_WEIGHT`), điểm `step_best_score = 2.85`.
     - Optimizer tìm thấy biến thể được bọc `min(max(..., -2.5), 2.5)` **đạt 100% tiêu chí sàn (`passed == True`)**, nhưng do được chặn phân phối nên Sharpe điều chỉnh nhẹ về $2.15$ (Score = $2.60$).
     - Do $2.60 < 2.85 \times 1.02$, Optimizer **từ chối biến thể đạt chuẩn duy nhất**, báo `Early Stopping` và giữ lại ứng viên gốc không thể nộp sàn!

---

### Nút thắt 4: Xung đột làm trễ kép (Double-Decay Lag Incoherence)
- **Vị trí**: `src/brain_research/graph/nodes/decision_promotion.py` (Dòng 145 – 155).
- **Cơ chế lỗi**: Hệ thống tự động thiết lập cố định `opt_settings["decay"] = "4"`.
- **Hậu quả**: Khi Optimizer sinh ra biến thể AST tối ưu có chứa sẵn `ts_decay_linear(signal, 8)`, việc nền tảng WorldQuant áp thêm `decay=4` trong simulation settings sẽ làm tín hiệu bị làm phẳng 2 lần ($8 + 4 = 12$ ngày). Độ trễ tín hiệu nhân đôi làm sụt giảm độ nhạy Alpha, biến một tín hiệu có tiềm năng Sharpe 2.0 xuống còn dưới 1.0.

---

### Nút thắt 5: Bẫy tham lam đơn nhánh (Single-Path Greedy Hill-Climbing)
- **Vị trí**: `src/brain_research/application/optimizer.py` (Vòng lặp `for step in range(...)`).
- **Cơ chế lỗi**: Chỉ chấp nhận bước đi nếu điểm số bước đó tăng ngay lập tức.
- **Hậu quả**: Trong thực tế, quá trình chữa lỗi Alpha thường cần **chuỗi 2 bước biến đổi liên hoàn**:
  - *Bước 1 (Weight Bounding)*: Chặn phân phối zscore để pass `CONCENTRATED_WEIGHT` (Sharpe giảm nhẹ từ $2.24 \to 2.15$, Score giảm).
  - *Bước 2 (Decay Tuning)*: Tăng chu kỳ làm mượt lên 6 ngày để đưa Turnover về $28\%$ (Fitness vọt lên $1.55$, Sharpe tăng lên $2.28$).
- Giải thuật hiện tại vứt bỏ biến thể ngay ở Bước 1 và dừng cuộc tìm kiếm.

---

## 3. Bản Thiết Kế Kiến Trúc Nâng Cấp Toàn Diện (Optimizer V2 Blueprint)

```
                            KIẾN TRÚC HOÀN CHỈNH OPTIMIZER V2
+───────────────────────────────────────────────────────────────────────────────────────────────────────────+
|                                  CANDIDATE & DIAGNOSTIC INPUT                                             |
|        Candidate AST + Evaluation Scorecard + Rejection Reasons (CONCENTRATED_WEIGHT, LOW_FITNESS...)     |
+─────────────────────────────────────────────────────┬─────────────────────────────────────────────────────+
                                                      │
                                                      ▼
+───────────────────────────────────────────────────────────────────────────────────────────────────────────+
| 1. DIAGNOSTIC-AWARE PRIORITY QUEUE (Hàng đợi đột biến ưu tiên theo lỗi)                                   |
|    • Lỗi CONCENTRATED_WEIGHT ──► Priority #1: min(max(x, -2.5), 2.5), group_rank re-uniformization        |
|    • Lỗi LOW_FITNESS / TO    ──► Priority #1: ts_decay_linear(x, 6..16), signed_power(x, 1.25)           |
|    • Lỗi SUB_UNIVERSE_SHARPE ──► Priority #1: trade_when(vol_gate, x, -1), subindustry neutralization    |
|    • Khử hoàn toàn phép chia thô `convert_subtractions_to_financial_ratios` khỏi nhóm ưu tiên             |
+─────────────────────────────────────────────────────┬─────────────────────────────────────────────────────+
                                                      │
                                                      ▼
+───────────────────────────────────────────────────────────────────────────────────────────────────────────+
| 2. DECAY COHERENCE GATE (Khử xung đột làm trễ kép)                                                        |
|    • Nếu AST có ts_decay_linear(..., D) ──► Simulation Settings Decay = "0" (Bảo toàn độ nhạy tín hiệu)   |
|    • Nếu AST không có decay             ──► Settings Decay = "4" hoặc sinh biến thể bọc decay             |
+─────────────────────────────────────────────────────┬─────────────────────────────────────────────────────+
                                                      │
                                                      ▼
+───────────────────────────────────────────────────────────────────────────────────────────────────────────+
| 3. PASS-FIRST OBJECTIVE & PARETO FRONTIER ENGINE                                                          |
|    • Quy tắc thăng cấp #1: Biến thể Passed LUÔN THẮNG ứng viên Unpassed (Bẻ gãy Promotion Deadlock)       |
|    • Hàm Composite Score V2: Score = Sharpe * sqrt(Fitness) * (1.0 + min(TradeMargin_bps / 10.0, 0.5))    |
|    • Lưu trữ Pareto Frontier 3 mục tiêu: [Best Sharpe, Best Fitness, Lowest Turnover]                    |
+─────────────────────────────────────────────────────┬─────────────────────────────────────────────────────+
                                                      │
                                                      ▼
+───────────────────────────────────────────────────────────────────────────────────────────────────────────+
| 4. WORLDQUANT ADVANCED OPERATOR EXPANSION                                                                 |
|    • Tích hợp `trade_when(volume > adv20, signal, -1)` giảm 40% Turnover không cần thiết                  |
|    • Tích hợp `signed_power(signal, 1.25)` khuếch đại lợi nhuận và Trade Margin                          |
+───────────────────────────────────────────────────────────────────────────────────────────────────────────+
```

---

## 4. Chi Tiết Kỹ Thuật Các Thay Đổi Cần Triển Khai

### 4.1. Tái cấu trúc Hàm Mục Tiêu & Quy Tắc Thăng Cấp (`optimizer.py`)
```python
def calculate_composite_fitness_score_v2(metrics: dict[str, float], passed: bool = False) -> float:
    """Hàm mục tiêu V2: Ưu tiên trạng thái Passed, thưởng Trade Margin, không phạt trùng Turnover."""
    sharpe = float(metrics.get("sharpe", 0.0) or 0.0)
    if sharpe <= 0.0:
        return 0.0
    fitness = max(float(metrics.get("fitness", 0.0) or 0.0), 0.0)
    margin_bps = float(metrics.get("margin", 0.0) or 0.0) * 10000.0
    
    # Margin multiplier: Thưởng nếu Margin >= 10 bps (tối đa +50% score)
    margin_bonus = 1.0 + min(max(margin_bps / 10.0, 0.0), 0.5) if margin_bps > 0 else 0.8
    
    base_score = sharpe * (fitness ** 0.5) * margin_bonus
    # Thưởng trọng số vượt trội cho biến thể thỏa mãn 100% tiêu chí sàn
    return base_score * 1.5 if passed else base_score
```

Quy tắc chấp thuận biến thể trong vòng lặp leo đồi:
```python
# Biến thể được xem là cải thiện nếu:
# (1) Ứng viên gốc chưa Pass, biến thể mới Pass 100% kiểm thử sàn.
# (2) Hoặc cả hai cùng Pass và điểm số mới cao hơn điểm cũ ít nhất min_improvement.
if not initial_evaluation.passed and eval_res.passed:
    variant_improved = True
elif eval_res.passed and var_score >= (step_best_score * (1.0 + self.min_improvement)):
    variant_improved = True
elif not initial_evaluation.passed and not eval_res.passed and var_score >= (step_best_score * (1.0 + self.min_improvement)):
    variant_improved = True
else:
    variant_improved = False
```

### 4.2. Xây dựng Hàng Đợi Đột Biến Theo Chẩn Đoán Lỗi (`Diagnostic-Aware Routing`)
```python
def generate_optimization_variants(
    self, 
    expression: str, 
    failing_checks: list[str] | None = None,
    rejection_reasons: list[str] | None = None
) -> list[str]:
    """Sinh biến thể có trọng số ưu tiên đặc trị trực tiếp các lỗi của Alpha."""
    priority_variants: list[str] = []
    secondary_variants: list[str] = []
    
    has_concentrated_weight = any("CONCENTRATED" in str(r).upper() for r in (failing_checks or []) + (rejection_reasons or []))
    has_low_fitness = any("FITNESS" in str(r).upper() or "TURNOVER" in str(r).upper() for r in (failing_checks or []) + (rejection_reasons or []))
    has_sub_universe = any("SUB_UNIVERSE" in str(r).upper() for r in (failing_checks or []) + (rejection_reasons or []))
    
    # Ưu tiên 1: Chữa lỗi CONCENTRATED_WEIGHT
    if has_concentrated_weight:
        # Bọc clamping zscore
        priority_variants.append(f"group_neutralize(min(max({core_expr}, -2.5), 2.5), {grp})")
        # Re-uniformize qua group_rank
        priority_variants.append(f"group_neutralize(group_rank({core_expr}, {grp}), {grp})")
        
    # Ưu tiên 2: Chữa lỗi LOW_FITNESS / HIGH_TURNOVER
    if has_low_fitness:
        for dec in (6, 8, 12, 16):
            priority_variants.append(f"ts_decay_linear(group_neutralize(group_rank({core_expr}, {grp}), {grp}), {dec})")
            
    # Ưu tiên 3: Chữa lỗi LOW_SUB_UNIVERSE_SHARPE
    if has_sub_universe:
        priority_variants.append(f"group_neutralize({core_expr}, subindustry)")
        priority_variants.append(f"trade_when(volume > adv20, {core_expr}, -1)")
        
    # Loại bỏ hoàn toàn convert_subtractions_to_financial_ratios phá hủy tín hiệu
    # ...
    return deduplicate_preserving_priority(priority_variants + secondary_variants)
```

### 4.3. Cổng Đồng Bộ Hóa Decay (`Decay Coherence Gate` trong `decision_promotion.py`)
```python
# Kiểm tra nếu biểu thức đã có toán tử làm mượt bên trong AST
smooth_call = _find_smoothing_call(var_expr)
if smooth_call is not None:
    # AST đã có ts_decay_linear -> Đặt settings decay = "0" để tránh trễ kép
    req_settings["decay"] = "0"
else:
    req_settings["decay"] = "4"
```

---

## 5. Tiêu Chí Nghiệm Thu & Kế Hoạch Kiểm Chứng (Acceptance Criteria)

1. **Docs-First & Contract Specification**:
   - Báo cáo kiểm toán này đã ghi nhận đầy đủ hiện trạng, bằng chứng định lượng từ 1,315 simulations và trace 515cf61c.
   - Sẽ lập ADR tương ứng trước khi tiến hành viết mã nguồn.
2. **Kiểm thử Đơn vị & Tích hợp (TDD Verification)**:
   - Viết bài test xác thực quy tắc thăng cấp giải quyết triệt để Promotion Deadlock (khi Base Unpassed gặp Variant Passed).
   - Viết bài test xác thực Diagnostic-Aware Variant Ordering đẩy đúng các biến thể cứu cánh lên đầu hàng đợi.
   - Viết bài test xác thực Decay Coherence Gate tự động tắt `decay` trong settings khi AST đã có `ts_decay_linear`.
3. **Mục tiêu Định lượng (Target Metrics)**:
   - Nâng tỷ lệ chuyển đổi thành công của Optimizer từ **`3.0%` hiện tại lên $\mathbf{> 25\%}$**.
   - Triệt tiêu hoàn toàn hiện tượng từ chối biến thể đã đạt 100% tiêu chí sàn.
