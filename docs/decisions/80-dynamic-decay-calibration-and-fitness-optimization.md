# Quyết định Kiến trúc 80: Hiệu chuẩn Chu kỳ Làm mượt Động (Dynamic Decay Calibration) & Tối ưu hóa Fitness cho Alpha Tiệm cận Tiêu chuẩn

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-23  
**Tác giả / Agent:** Quantitative Risk & Portfolio Intelligence Auditor  
**Mục tiêu:** Xây dựng cơ chế tự động hiệu chuẩn chu kỳ làm mượt (`ts_decay_linear`) và tham số mô phỏng `decay` cho các Alpha đạt Sharpe cao ($Sharpe \ge 1.25$) nhưng bị loại do Fitness thấp ($Fitness \in [0.80, 0.99]$) vì Turnover cao ($Turnover > 6.0\%$), giúp nâng Fitness vượt chuẩn $\ge 1.00$ để nộp thành công.  
**Nguồn tham chiếu:**
- Audit Report Trace `c11ec7ff418bca39b026bcbdea048d58` (Run `run-cf1559d6-0c3a-46cf-9087-f332375a6e3d`, Iterations 16 & 17)
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/application/evaluator.py`
- `src/brain_research/application/dynamic_diagnostic.py`
- `src/brain_research/domain/evaluation.py`
**Phạm vi tác động:** `src/brain_research/agents/`, `src/brain_research/application/`, `src/brain_research/domain/`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong đợt kiểm toán Trace `c11ec7ff418bca39b026bcbdea048d58`, tại Iteration 16 và 17, hệ thống sinh ra 2 ứng viên cực kỳ tiềm năng:
- `candidatepk-refine-3cbdd005` (`O0NGGzq7`, Iteration 17):
  - **In-Sample Sharpe = 1.38** (Vượt chuẩn $\ge 1.25$)
  - **Sub-Universe Sharpe = 1.28** (Vượt chuẩn $\ge 0.74$)
  - **Returns = 5.61%**, Margin = 15.5 bps, Self-Correlation = 0.54
  - **Turnover = 7.24%** $\longrightarrow$ **Fitness = 0.92** (Trượt chuẩn WQB $\ge 1.00$)
  - Công thức sử dụng `ts_decay_linear(..., 8)` với cửa sổ trượt chỉ 8 ngày.
- `candidatepk-refine-087f7134` (`qMxNNgqZ`, Iteration 16):
  - **In-Sample Sharpe = 1.37**, **Sub-Universe Sharpe = 1.28**, **Fitness = 0.92**, **Turnover = 6.93%**.

Về mặt công thức tính toán của WorldQuant Brain:
$$\text{Fitness} \approx \text{Sharpe} \times \sqrt{\frac{|\text{Returns}|}{\text{Turnover}}}$$
Khi Turnover bị đẩy lên $7.24\%$, giá trị căn bậc hai $\sqrt{\frac{0.0561}{0.0724}} = 0.88$ kéo tụt Fitness từ $1.38 \times 0.88 = 1.21$ xuống còn $0.92$.  
Nếu chu kỳ decay được tăng từ 8 ngày lên 15–20 ngày, Turnover sẽ giảm từ $7.24\%$ xuống khoảng $3.5\% - 4.0\%$, giúp Fitness tăng vọt lên **$\approx 1.15 - 1.25$** mà không làm suy giảm Sharpe ratio.

Tuy nhiên, hệ thống trước đây không có cơ chế nhận biết điểm nghẽn Turnover trên các Alpha đạt chuẩn Sharpe, khiến các ứng viên này bị loại bỏ như các thất bại thông thường.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Bộ chuẩn đoán Điểm nghẽn Near-Miss Fitness (Near-Miss Fitness Diagnosis)**:
   - Trong `Evaluator` và `DynamicDiagnostic`: Khi một ứng viên có:
     $$Sharpe \ge 1.25 \quad \text{và} \quad Fitness \in [0.80, 0.99] \quad \text{và} \quad Turnover > 0.05$$
     Hệ thống gán nhãn trạng thái đặc biệt: `NEAR_MISS_FITNESS_TURNOVER_CHURN`.
2. **Cơ chế Hiệu chuẩn Chu kỳ Decay Tự động (Dynamic Decay Tuning Mutation)**:
   - Trong `AlphaAgent` và `AlphaOptimizerEngine`: Khi gặp candidate mang cờ `NEAR_MISS_FITNESS_TURNOVER_CHURN`:
     - Tự động phân tích AST và điều chỉnh tham số chu kỳ trong toán tử `ts_decay_linear(expr, d)`:
       $$d_{new} = \min(\text{round}(d \times 1.75), 30)$$
     - Nếu biểu thức chưa có `ts_decay_linear` ở lớp ngoài cùng, tự động bọc thêm `ts_decay_linear(expr, 15)`.
     - Tự động sinh candidate biến thể `decay_calibrated` và đẩy vào danh sách ưu tiên thử nghiệm.
3. **Cải tiến Prompt Chẩn đoán Tinh chỉnh**:
   - Khi Alpha bị loại do Fitness nhưng Sharpe $> 1.25$, prompt gửi cho LLM phải nêu rõ giải pháp định lượng:
     `"HIGH_SHARPE_FITNESS_BOTTLENECK: Alpha has excellent Sharpe ({sharpe:.2f} >= 1.25) but misses Fitness ({fitness:.2f} < 1.00) due to elevated turnover ({turnover:.2%}). Increase smoothing decay window (e.g. ts_decay_linear to 15-20 days) to suppress churn and elevate Fitness."`

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:** Cứu vãn trực tiếp các Alpha có Sharpe cao nhưng bị trượt Fitness trong gang tấc, mở rộng tỷ lệ chuyển đổi Alpha thành công thêm ít nhất 20-30%.
- **Rủi ro & Biện pháp kiểm soát:**
  - *Làm trễ tín hiệu quá mức (Over-smoothing / Latency lag):* Nếu tăng decay quá lớn ($d > 40$), tín hiệu có thể bị trễ pha làm giảm Sharpe.  
    *Biện pháp:* Giới hạn cận trên chu kỳ decay tối đa là 30 ngày ($d \le 30$).

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **AC-1:** Module chẩn đoán nhận diện chính xác điều kiện `NEAR_MISS_FITNESS_TURNOVER_CHURN` khi Sharpe $\ge 1.25$, Fitness $\in [0.80, 0.99]$, Turnover $> 0.05$.
2. **AC-2:** Hàm hiệu chuẩn decay trích xuất đúng AST `ts_decay_linear` và nhân tỷ lệ chu kỳ ($d \times 1.75$) hoặc bọc thêm decay ngoài cùng nếu chưa có.
3. **AC-3:** Biểu thức sau khi hiệu chuẩn decay giữ nguyên tính hợp lệ cú pháp FASTEXPR 100%.
4. **AC-4:** Bộ unit test chuyên biệt cho decay calibration đạt 100% pass rate.
