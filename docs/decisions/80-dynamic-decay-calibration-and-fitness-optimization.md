# Quyết định Kiến trúc 80: Chẩn đoán Điểm nghẽn Fitness & Chỉ dẫn Hiệu chuẩn Decay Thuần LLM (Pure-LLM Decay Calibration & Fitness Optimization)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-23  
**Tác giả / Agent:** Quantitative Risk & Portfolio Intelligence Auditor  
**Mục tiêu:** Xây dựng cơ chế chẩn đoán điểm nghẽn Fitness và cung cấp dữ liệu định lượng (Pure-LLM Diagnostic Feedback) cho các Alpha đạt Sharpe cao ($Sharpe \ge 1.25$) nhưng bị loại do Fitness thấp ($Fitness \in [0.70, 0.99]$) vì Turnover cao ($Turnover > 5.0\%$), hướng dẫn LLM Modeler tự suy luận và hiệu chuẩn chu kỳ làm mượt (`ts_decay_linear`) để nâng Fitness vượt chuẩn $\ge 1.00$, tuyệt đối không dùng rule-based regex string replacement.  
**Nguồn tham chiếu:**
- Audit Report Trace `c11ec7ff418bca39b026bcbdea048d58` (Run `run-cf1559d6-0c3a-46cf-9087-f332375a6e3d`, Iterations 16 & 17)
- `docs/decisions/64-eliminate-rulebased-remediation-and-enable-full-llm-formula-decisions.md`
- `docs/decisions/76-eliminate-offline-formula-fallbacks-and-enforce-fail-closed-pure-llm.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `src/brain_research/application/analysis.py`
- `src/brain_research/application/dynamic_diagnostic.py`
- `src/brain_research/agents/alpha_agent.py`
**Phạm vi tác động:** `src/brain_research/application/`, `src/brain_research/agents/`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong đợt kiểm toán Trace `c11ec7ff418bca39b026bcbdea048d58`, tại Iteration 16 và 17, hệ thống sinh ra 2 ứng viên cực kỳ tiềm năng:
- `candidatepk-refine-3cbdd005` (`O0NGGzq7`, Iteration 17): In-Sample Sharpe = **1.38**, Sub-Universe Sharpe = **1.28**, Turnover = **7.24%** $\longrightarrow$ Fitness = **0.92** (Trượt chuẩn WQB $\ge 1.00$).
- `candidatepk-refine-087f7134` (`qMxNNgqZ`, Iteration 16): In-Sample Sharpe = **1.37**, Sub-Universe Sharpe = **1.28**, Turnover = **6.93%** $\longrightarrow$ Fitness = **0.92**.

Cả hai ứng viên đều sử dụng `ts_decay_linear(..., 8)` với cửa sổ trượt ngắn (8 ngày). Nếu tăng cửa sổ decay lên 15–20 ngày hoặc bổ sung trung hòa ngành, Turnover sẽ giảm xuống ~3.5%–4.0% và đưa Fitness vượt mức 1.15.

Tuy nhiên:
1. **Thiếu chẩn đoán định lượng nguyên nhân trượt:** Hệ thống cũ không chỉ ra cho LLM biết rằng Sharpe đã đạt chuẩn xuất sắc và điểm nghẽn duy nhất nằm ở Turnover làm xói mòn Fitness.
2. **Không dùng rule-based regex sửa chuỗi trong Python:** Bất kỳ hàm can thiệp thay thế chuỗi regex (như ép `ts_decay_linear(..., 15)`) đều vi phạm nguyên tắc **100% Pure LLM Alpha Generation** của Quyết định 64 & 76.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Chuẩn đoán Định lượng Điểm nghẽn Near-Miss Fitness (Near-Miss Fitness Diagnosis)**:
   - Trong `src/brain_research/application/analysis.py` và `dynamic_diagnostic.py`:  
     Khi $Sharpe \ge 1.25$, $Fitness \in [0.70, 0.99]$, và $Turnover > 0.05$, hệ thống gắn nhãn chẩn đoán:
     - `fault_culprit = "NEAR_MISS_FITNESS_TURNOVER_CHURN"`
     - `root_cause_attribution = "Alpha achieves high Sharpe (>= 1.25) but misses Fitness (< 1.00) due to elevated turnover."`
     - `actionable_prescription = "Observed Sharpe is excellent, but Fitness is dragged down by turnover. Increase ts_decay_linear lookback smoothing window (e.g. 15-20 days) or apply group neutralization to suppress churn and elevate Fitness."`
2. **Truyền dẫn Ngữ cảnh Tinh chỉnh cho LLM Modeler (Pure-LLM Decay Calibration)**:
   - Trong `src/brain_research/agents/alpha_agent.py` (`_build_refinement_prompt`):
     Khi gặp điều kiện Near-Miss Fitness, tự động thiết lập `directive_str = "NEAR_MISS_FITNESS_DECAY_CALIBRATION"` và tiêm chỉ thị:
     `"HIGH_SHARPE_FITNESS_BOTTLENECK: Alpha has excellent Sharpe ({is_sharpe:.2f} >= 1.25) but misses Fitness ({is_fitness:.2f} < 1.00) due to elevated turnover ({is_turnover:.2%}). Increase smoothing decay window (e.g. ts_decay_linear to 15-20 days) or apply group neutralization to suppress churn and elevate Fitness above 1.00."`
3. **100% Thuần LLM trong Quá trình Tái Cấu trúc Công thức**:
   - LLM Modeler nhận diện điểm nghẽn, tự phân tích cấu trúc toán học của biểu thức và tự quyết định nâng tham số chu kỳ decay hoặc bổ sung toán tử lọc nhiễu mà không bị can thiệp bởi mã nguồn tĩnh.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:** Đảm bảo 100% tuân thủ Pure LLM, trao cho LLM nhận thức sâu sắc về sự đánh đổi giữa Turnover và Fitness, giúp LLM tự cứu vãn các Alpha tiệm cận một cách thông minh và linh hoạt.
- **Rủi ro & Biện pháp kiểm soát:**
  - *LLM tăng decay quá mức:* Hệ thống cung cấp khoảng gợi ý hợp lý (15–20 ngày) trong prompt chẩn đoán mà không ép buộc con số cố định.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **AC-1:** Chẩn đoán phát hiện chính xác `NEAR_MISS_FITNESS_TURNOVER_CHURN` khi Sharpe $\ge 1.25$, Fitness $\in [0.70, 0.99]$, Turnover $> 0.05$.
2. **AC-2:** Prompt tinh chỉnh chứa chỉ thị chẩn đoán `HIGH_SHARPE_FITNESS_BOTTLENECK` với các số liệu thực tế chính xác.
3. **AC-3:** Không có hàm regex thay thế chuỗi tĩnh trong Python.
4. **AC-4:** Unit tests chẩn đoán và prompt tinh chỉnh đạt 100% pass rate.
