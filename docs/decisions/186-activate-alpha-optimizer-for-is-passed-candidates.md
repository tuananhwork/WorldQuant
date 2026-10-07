# Quyết định Kiến trúc 186: Kích Hoạt Tối Ưu Hóa Chuyên Sâu Cho Ứng Viên Vừa Chạm Ngưỡng Pass IS (Activate Deep Alpha Optimization For IS-Passed Candidates)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Khắc phục triệt để hiện tượng "Optimizer Tê Liệt" (`EARLY_STOPPED` tại Bước 1) phát hiện qua kiểm toán Trace `106b690e1f9f85caf490dd93a046fc1c` (nơi ứng viên `5e807216` vừa mới chạm ngưỡng pass IS với Sharpe 1.72, Fitness 1.05 nhưng `AlphaOptimizer` chỉ tồn tại 2 giây rồi tắt ngấm mà không sinh bất kỳ biến thể tối ưu nào): (1) Phá bỏ bẫy ngắn mạch thừa kế biến thể (`initial_variants short-circuit`): khi các biến thể ban đầu không vượt được điểm số của con gốc, Optimizer không được bỏ cuộc dừng sớm (`break`) mà bắt buộc phải chuyển sang kích hoạt quét không gian tham số và cấu trúc (`generate_optimization_variants`); (2) Kích hoạt cơ chế "Deep Parametric & Structural Sweep" cho các ứng viên vừa chạm ngưỡng pass IS (Sharpe 1.25–1.90, Fitness 1.00–1.20) để khai phá tiềm năng đẩy Sharpe lên đỉnh cao 2.0+ và Fitness lên 1.3+; (3) Bảo đảm tính liên tục của vòng lặp tối ưu qua tối thiểu 3 bước (`max_steps = 3`).  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/180-eliminate-double-modeler-and-preserve-refined-candidates.md`
- `docs/decisions/185-passed-candidate-promotion-priority-and-robustness-pass-rate-parity.md`
- Forensic trace audit `106b690e1f9f85caf490dd93a046fc1c` / Run `run-86fed37e-6875-4cb9-b5e7-87fbfb5251c1`
**Phạm vi tác động:**
- `src/brain_research/application/optimizer.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `tests/unit/test_optimizer_deep_activation_adr186.py`

---

## 1. Bối cảnh & Điểm Gãy Kiểm Toán (Context & Forensic Findings)

### 1.1. Hiện tượng thực tế từ Trace `106b690e1f9f85caf490dd93a046fc1c`
Hệ thống đã sản sinh ra ứng viên xuất sắc `candidatepk-refine-5e807216`:
- Sharpe IS: `1.72` (ngưỡng yêu cầu: `1.25`)
- Fitness IS: `1.05` (ngưỡng yêu cầu: `1.00`)
- Return: `8.64%`, Turnover: `23.09%`
- WorldQuant Brain Checks: `0 lỗi (100% Pass)`

Đây là trạng thái **"vừa chạm ngưỡng pass IS"** — thời điểm lý tưởng nhất để bộ công cụ Optimizer phát huy tối đa sức mạnh nhằm nâng cấp từ một con alpha đạt chuẩn cơ bản thành một **con alpha siêu hạng (Elite Alpha)** với Sharpe $ge 2.0$, Margin $ge 10	ext{ bps}$.

### 1.2. Root Cause: Bẫy Dừng Sớm Tại Bước 1 (`EARLY_STOPPED` Bug)
Khi ứng viên được chuyển vào `optimize_agent`:
1. **Bẫy ngắn mạch ADR-180**:
   - Mã nguồn tại dòng 320 của `optimizer.py` nạp danh sách `initial_variants` (gồm 3 ứng viên anh em cùng mẻ từ bước trước).
   - Vì bản thân ứng viên chính `5e807216` đã là con tốt nhất trong mẻ đó (Score = 3.86), cả 3 ứng viên anh em đều có điểm thấp hơn.
2. **Bẫy từ bỏ vội vã**:
   - Tại dòng 855: khi thấy không có biến thể thừa kế nào vượt điểm của con gốc, biến `step_improved` nhận giá trị `False`.
   - Lệnh `break` được thực thi ngay lập tức tại Step 1!
   - Hệ thống không hề gọi `generate_optimization_variants` để thử nghiệm các biến thể lookback, các biến thể làm mượt `ts_decay_linear` hay trung hòa ngành. Optimizer kết thúc chỉ sau 2 giây mà không tối ưu được bất cứ điều gì.

---

## 2. Quyết định Kiến trúc: Kích Hoạt Tối Ưu Hóa Thực Sự

### 2.1. Phá bỏ Bẫy Ngắn Mạch và Kích Hoạt Sinh Biến Thể Thực Thụ
Khi `step == 1` và các biến thể thừa kế (`initial_variants`) không cải thiện được điểm số:
- **Tuyệt đối KHÔNG được `break` dừng sớm**.
- Chuyển tiếp ngay lập tức sang gọi `generate_optimization_variants` để tự động sinh ra tập biến thể tham số và cấu trúc mới:
  1. **Quét cửa sổ làm mượt (Decay Horizons Sweep)**: Thử nghiệm `ts_decay_linear` với các cửa sổ lân cận (ví dụ: đang là 12 ngày $ightarrow$ thử 8, 10, 14, 16, 20 ngày).
  2. **Quét phân tầng ngành (Neutralization Topology Sweep)**: Thử nghiệm `subindustry` vs `industry`.
  3. **Quét cửa sổ thanh khoản (Volume Window Sweep)**: Thử nghiệm `ts_mean(volume, 5)` vs `ts_mean(volume, 10)` hay `ts_mean(volume, 20)`.
  4. **Tăng cường biên lợi nhuận (Margin Expansion)**: Thử nghiệm `group_zscore` thay thế cho `group_rank` để giữ lại conviction ở vùng đuôi phân phối.

### 2.2. Tiêu Chí Tiếp Tục Vòng Lặp (`Multi-Step Optimization Guarantee`)
- Đảm bảo `AlphaOptimizer` thực hiện đầy đủ số bước cấu hình (`max_steps = 3`).
- Chỉ dừng sớm khi:
  - Ứng viên đã đạt ngưỡng Siêu Hạng (`Elite Fast-Track`: Sharpe $ge 2.50$, Fitness $ge 1.30$, Margin $ge 10	ext{ bps}$).
  - Hoặc sau khi đã thực sự quét biến thể tham số mới mà vẫn không có biến thể nào cải thiện điểm số.

---

## 3. Tác Động Hệ Thống & Tiêu Chí Nghiệm Thu (Acceptance Criteria)

- [ ] Khi ứng viên vừa chạm ngưỡng pass IS đi vào Optimizer, Optimizer không bị `EARLY_STOPPED` ở Bước 1 nếu chưa thử nghiệm biến thể mới.
- [ ] Các biến thể tham số lookback (decay, window, group) được sinh ra và mô phỏng thực tế.
- [ ] Unit tests độc lập trong `tests/unit/test_optimizer_deep_activation_adr186.py` kiểm chứng:
  - Khi `initial_variants` không cải thiện, hệ thống tự động fallback sang `generate_optimization_variants` thay vì thoát.
  - Vòng lặp tối ưu chạy qua các bước tiếp theo.
- [ ] Linter `ruff` đạt 0 lỗi, 0 cảnh báo.
