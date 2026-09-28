# ADR 127: Tinh Gọn Không Gian Tối Ưu Hóa (Adaptive Monotonic Pruning, Subindustry Priority, Capping 12 Biến Thể và Pass-First Step Early Exit)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-28  
**Mục tiêu:** Cắt giảm 80% số lần thử nghiệm dư thừa trong `AlphaOptimizerEngine` (giảm từ 127 simulations xuống ~16–24 simulations mỗi phiên, rút ngắn thời gian từ 1h 24m xuống ~10–15 phút) mà giữ nguyên 100% chất lượng Alpha đầu ra. Áp dụng 4 trụ cột tinh gọn dựa trên hướng dẫn chính thức từ WorldQuant BRAIN: (1) Ưu tiên phân loại `subindustry` và loại bỏ `sector` quá rộng; (2) Lưới Decay thích ứng theo chiều đơn điệu của Turnover; (3) Khóa trần tối đa 12 biến thể ưu tiên cao nhất/Step; và (4) Thoát sớm khi tìm thấy biến thể đạt chuẩn Pass sàn (Pass-First Step Early Exit).  
**Nguồn tham chiếu:**
- `data/tutorials/pages/intermediate-pack-part-2.json`
- `data/tutorials/pages/neut-cons.json`
- `data/tutorials/pages/how-pass-sub-universe-test.json`
- `data/tutorials/pages/list-must-read-posts-how-improve-your-alphas-are-submitted.json`
- `docs/decisions/124-strict-optimizer-viability-gating-and-mathematical-bounding-foundations.md`
- `docs/decisions/125-optimizer-langfuse-step-hierarchy-and-visual-metric-chips.md`
- `docs/decisions/126-optimizer-elite-fast-track-ast-sovereignty-and-batch-parallel-simulation.md`
**Phạm vi tác động:**
- `src/brain_research/config.py`
- `src/brain_research/application/optimizer.py`
- `tests/unit/test_optimizer_adaptive_pruning.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua kiểm toán thực tế trace `7d562d684b79541c6b9d050948473904`:
1. **Khối Lượng Thử Nghiệm Quá Lớn Gây Chờ Đợi Lâu**:
   - Optimizer chạy 3 steps với tổng cộng **127 simulations**, kéo dài **1 giờ 24 phút**.
   - Nguyên nhân: Phương pháp Brute-force tổ hợp toàn phần nhân bản 1 công thức lên 4 nhóm ngành (`subindustry`, `industry`, `sector`, `custom`), quét liên tiếp 9 mốc decay $[2, 4, 5, 6, 8, 10, 12, 16, 20]$, sinh ra hơn $45$ biến thể mỗi Step.
2. **Đi Ngược Khuyến Cáo Của WorldQuant BRAIN**:
   - Theo tài liệu chính thức `neut-cons.json` và `how-pass-sub-universe-test.json`, `sector` (cấp 1) là phân loại quá rộng, không đủ để phòng ngừa rủi ro lệch ngành và dễ làm hỏng Sub-Universe Sharpe trên USA TOP3000. Cấp `subindustry` là chuẩn mực vàng.
   - Theo `intermediate-pack-part-2.json`, `ts_decay_linear` có tính đơn điệu giảm với Turnover. Việc quét các mốc decay nhỏ khi turnover đã cao là hoàn toàn dư thừa.
   - Theo `list-must-read-posts-...`, việc thử nghiệm quá nhiều biến thể vi mô trên cùng một ý tưởng gây ra hiện tượng **Data Snooping Bias / Overfitting**, không mang lại giá trị out-of-sample thực tế.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Ưu Tiên Phân Loại Ngành Cấp 3 (Subindustry Priority Pruning)
- Trong `generate_optimization_variants()`:
  - Chỉ giữ lại tối đa 2 nhóm ngành: `detected_group` (nếu có từ biểu thức gốc) và `subindustry` (hoặc `industry`).
  - **Loại bỏ hoàn toàn nhóm `sector`**. Giúp cắt giảm ngay $50\%$ số biến thể trùng lặp cấu trúc.

### 2.2. Lưới Decay Thích Ứng Đơn Điệu (Adaptive Monotonic Decay Grid)
- Điều chỉnh các mốc decay mục tiêu dựa trên `observed_turnover`:
  - Nếu $	ext{Turnover} > 45\%$: Chọn 3 mốc decay lớn để hãm mạnh $	o [8, 12, 16]$.
  - Nếu $	ext{Turnover} \in [25\%, 45\%]$: Chọn 3 mốc đưa về Dải Vàng $	o [5, 8, 10]$.
  - Nếu $	ext{Turnover} < 15\%$: Chọn 2 mốc nhỏ $	o [2, 4]$.
  - Mặc định: $[4, 6, 8, 12]$.
- Cắt giảm số lượng phép thử decay từ 9 xuống còn 3 mốc trúng đích.

### 2.3. Khóa Trần Biến Thể Tối Đa Mỗi Step (`optimizer_max_variants_per_step = 12`)
- Thêm cấu hình vào `Settings`: `optimizer_max_variants_per_step: int = Field(default=12, ge=4, le=48)`.
- Sau khi sinh và sắp xếp các biến thể theo mức độ ưu tiên chẩn đoán (Diagnostic-Aware Ordering), hệ thống **chỉ lấy đúng 12 biến thể ưu tiên cao nhất**.
- Với batch song song 4 luồng, 12 biến thể được thực thi chính xác trong **3 batches** ($pprox 6 - 7	ext{ phút}$ cho mỗi Step).

### 2.4. Cơ Chế Thoát Sớm Khi Đạt Chuẩn (Pass-First Step Early Exit)
- Thêm cấu hình vào `Settings`:
  - `optimizer_pass_early_exit_enabled: bool = Field(default=True)`
  - `optimizer_pass_early_exit_sharpe: float = Field(default=1.70, ge=1.25)`
  - `optimizer_pass_early_exit_fitness: float = Field(default=1.00, ge=0.5)`
  - `optimizer_pass_early_exit_margin_bps: float = Field(default=5.0, ge=0.0)`
- Khi một biến thể trong batch thỏa mãn:
  1. `eval_res.passed == True` (Zero violations).
  2. $	ext{Sharpe} \ge 	ext{optimizer\_pass\_early\_exit\_sharpe}$.
  3. $	ext{Fitness} \ge 	ext{optimizer\_pass\_early\_exit\_fitness}$.
  4. $	ext{Margin} \ge 	ext{optimizer\_pass\_early\_exit\_margin\_bps} / 10000$.
- Lập tức kích hoạt `PASS_FIRST_EARLY_EXIT`, chốt biến thể làm Winner của Step và **bỏ qua toàn bộ các batch còn lại của Step đó**.

---

## 3. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria)

1. `tests/unit/test_optimizer_adaptive_pruning.py` bao phủ:
   - `generate_optimization_variants()` không sinh biến thể bọc `sector` và giới hạn tối đa `max_variants_per_step = 12`.
   - Lưới decay thích ứng chính xác theo `observed_turnover`.
   - Biến thể đạt chuẩn Pass sàn (Sharpe 1.75, Fitness 1.05, Passed=True) kích hoạt dừng sớm các batch còn lại của Step.
2. Linter `uv run ruff check src tests main.py` vượt qua không lỗi.
3. Toàn bộ test suite unit tests pass 100%.
