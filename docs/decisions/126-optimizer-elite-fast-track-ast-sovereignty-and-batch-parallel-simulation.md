# ADR 126: Cơ Chế Thoát Sớm Khi Đạt Đỉnh (Elite Fast-Track), Bảo Toàn Chủ Quyền AST Cho Biểu Thức Điều Kiện Phức Tạp và Mô Phỏng Song Song Theo Batch

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-27  
**Mục tiêu:** Triển khai đầy đủ 3 trụ cột nâng cấp kiến trúc cho `AlphaOptimizerEngine`: (1) Cơ chế thoát sớm khi đạt đỉnh (Elite Fast-Track Early Exit) theo bộ ngưỡng cấu hình động; (2) Bảo toàn chủ quyền toán học AST cho các biểu thức điều kiện phức tạp (`trade_when`, `if_else`, `bucket`); và (3) Hỗ trợ mô phỏng song song theo batch (Parallel Batch Simulation) để rút ngắn $70\%$ thời gian chờ đợi của mỗi vòng lặp tối ưu hóa.  
**Nguồn tham chiếu:**
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/decisions/124-strict-optimizer-viability-gating-and-mathematical-bounding-foundations.md`
- `docs/decisions/125-optimizer-langfuse-step-hierarchy-and-visual-metric-chips.md`
**Phạm vi tác động:**
- `src/brain_research/config.py`
- `src/brain_research/application/optimizer.py`
- `tests/unit/test_optimizer_elite_fast_track_and_batch_sim.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua đánh giá vận hành thực tế của `AlphaOptimizerEngine`, hệ thống đối mặt với 3 thách thức lớn:

1. **Lãng Phí Thời Gian Khi Alpha Đã Đạt Đỉnh (Diminishing Marginal Returns)**:
   - Khi một biến thể ở đầu Step 1 (ví dụ `s1v1`) đã đạt kết quả xuất sắc ($	ext{Sharpe} \ge 2.50$, $	ext{Fitness} \ge 1.30$, $	ext{Margin} \ge 10	ext{ bps}$ và Pass $100\%$ bài kiểm tra sàn), Optimizer vẫn tiếp tục chạy tuần tự 14 biến thể còn lại. Việc này làm người dùng phải chờ thêm $20 - 30$ phút mà không mang lại thêm giá trị gia tăng kinh tế, đồng thời làm tăng nguy cơ Overfitting dữ liệu In-Sample.

2. **Nguy Cơ Làm Biến Dạng Cấu Trúc Biểu Thức Điều Kiện Phức Tạp**:
   - Khi gặp các biểu thức điều kiện (`trade_when(trigger, alpha_expr, -1)`, `if_else(...)`, `bucket(...)`), việc bóc tách lớp ngoài (`unwrap_outer_groups`) và bọc Bounding thô có thể làm phá vỡ logic kích hoạt chế độ thị trường (Regime-Switching) của LLM.

3. **Nghẽn Cổ Chai Mô Phỏng Tuần Tự (Sequential Simulation Bottleneck)**:
   - Chạy tuần tự 16 biến thể ($1.5 - 2.5$ phút/biến thể) khiến mỗi Step kéo dài tới $25 - 35$ phút.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Cơ Chế Thoát Sớm Khi Đạt Đỉnh (Elite Fast-Track Early Exit)
- Thêm các cấu hình định lượng vào `Settings` (`config.py`):
  - `optimizer_elite_fast_track_enabled: bool = True`
  - `optimizer_elite_sharpe_threshold: float = 2.50`
  - `optimizer_elite_fitness_threshold: float = 1.30`
  - `optimizer_elite_margin_bps_threshold: float = 10.0`
  - `optimizer_elite_max_drawdown_threshold: float = 0.08`
- Khi một biến thể đạt đồng thời:
  1. `eval_res.passed == True` (Vượt qua 100% checks sàn).
  2. $	ext{Sharpe} \ge 	ext{optimizer\_elite\_sharpe\_threshold}$.
  3. $	ext{Fitness} \ge 	ext{optimizer\_elite\_fitness\_threshold}$.
  4. $	ext{Margin} \ge 	ext{optimizer\_elite\_margin\_bps\_threshold} / 10,000$.
- Hệ thống lập tức kích hoạt `ELITE_FAST_TRACK`:
  - Gắn nhãn `status: "ELITE_PEAK_REACHED"`.
  - Kết thúc sớm việc thử nghiệm các biến thể còn lại của Step đó và chuyển thẳng sang Step tiếp theo hoặc kết thúc tối ưu hóa thành công.

### 2.2. Bảo Toàn Chủ Quyền AST Cho Biểu Thức Điều Kiện (AST Sovereignty)
- Trong `generate_optimization_variants()`:
  - Nhận diện các toán tử điều kiện gốc (`trade_when`, `if_else`, `bucket`).
  - Nếu gốc là `trade_when(cond, alpha, exit)`: Bảo toàn cấu trúc điều kiện `cond` và `exit`, chỉ áp dụng Bounding $[-2.5, 2.5]$ và `group_rank` lên nhánh `alpha` bên trong:
    $$	ext{trade\_when}\left(	ext{cond}, 	ext{group\_neutralize}(\min(\max(	ext{alpha}, -2.5), 2.5), 	ext{grp}), 	ext{exit}ight)$$
  - Mọi biến thể sinh ra bắt buộc phải vượt qua `StrictAstPreflightValidator` trước khi đưa vào hàng đợi mô phỏng.

### 2.3. Hỗ Trợ Mô Phỏng Song Song Theo Batch (Parallel Batch Simulation)
- Thêm cấu hình `optimizer_parallel_simulations: int = 4` vào `Settings`.
- Khi `optimizer_parallel_simulations > 1`, Optimizer chia danh sách biến thể thành các batch nhỏ ($3 - 4$ biến thể/batch) và thực thi mô phỏng đồng thời thông qua `ThreadPoolExecutor`.
- Rút ngắn thời gian thực thi của mỗi Step từ **30 phút xuống còn 7–8 phút**.

---

## 3. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria)

1. `tests/unit/test_optimizer_elite_fast_track_and_batch_sim.py` bao phủ:
   - Biến thể đạt Elite Peak kích hoạt `ELITE_FAST_TRACK` và dừng sớm các biến thể còn lại.
   - Biểu thức `trade_when` được bảo toàn nhánh điều kiện và bọc chuẩn hóa đúng vào nhánh alpha bên trong.
   - Batch mô phỏng song song thực thi chính xác và tổng hợp scorecard đầy đủ.
2. Linter `uv run ruff check src tests main.py` vượt qua không lỗi.
3. Test suite unit tests pass 100%.
