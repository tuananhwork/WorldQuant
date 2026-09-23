# Quyết định Kiến trúc 79: Phản hồi Chẩn đoán Đảo Cực Thuần LLM (Pure-LLM Cognitive Polarity Inversion) & Tận dụng Tín hiệu Sharpe Âm Sâu

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-23  
**Tác giả / Agent:** Quantitative Architecture & Alpha Strategy Team  
**Mục tiêu:** Xây dựng cơ chế chẩn đoán định lượng và phản hồi thông minh (Pure-LLM Cognitive Polarity Inversion) đối với các Alpha có giá trị In-Sample Sharpe âm sâu ($Sharpe \le -0.80$), nhận diện năng lực dự báo nghịch đảo (Inverse Predictability) và chỉ dẫn LLM Strategist & Modeler thực hiện tái cấu trúc toán học đảo cực (`subtract(B, A)`, `multiply(E, -1)`, `1 - rank(E)`) hoàn toàn thông qua tư duy suy luận của mô hình ngôn ngữ (Pure LLM Reasoning), tuyệt đối không dùng rule-based hardcoded string manipulation.  
**Nguồn tham chiếu:**
- Audit Report Trace `c11ec7ff418bca39b026bcbdea048d58` (Run `run-cf1559d6-0c3a-46cf-9087-f332375a6e3d`)
- `docs/decisions/64-eliminate-rulebased-remediation-and-enable-full-llm-formula-decisions.md`
- `docs/decisions/76-eliminate-offline-formula-fallbacks-and-enforce-fail-closed-pure-llm.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `src/brain_research/application/analysis.py`
- `src/brain_research/application/dynamic_diagnostic.py`
- `src/brain_research/agents/alpha_agent.py`
**Phạm vi tác động:** `src/brain_research/application/`, `src/brain_research/agents/`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong đợt kiểm toán thực thi Trace `c11ec7ff418bca39b026bcbdea048d58`, hệ thống đã sản sinh ra 12 ứng viên có Sharpe âm, trong đó có 4 ứng viên đạt mức âm cực kỳ sâu:
- `candidate-pkt-37b85653ac0a-fb-1-ba5a84`: **Sharpe = -2.08**, **Fitness = -0.80**, Turnover = 40.94%  
  Công thức: `subtract(rank(implied_volatility_put_30), rank(implied_volatility_call_30))`
- `candidate-pkt-37b85653ac0a-fb-3-f7826b`: **Sharpe = -1.49**, **Fitness = -0.88**, Turnover = 40.49%  
  Công thức: `subtract(zscore(implied_volatility_put_30), zscore(implied_volatility_call_30))`

Trong tài chính định lượng, độ lớn tuyệt đối của Sharpe ($|Sharpe| \ge 1.0$) biểu thị năng lực dự báo thống kê (Information Ratio) mạnh mẽ. Việc Sharpe đạt **-2.08** xuất phát từ việc bán chênh lệch biến động ngầm (Option Implied Volatility Skew) bị ngược chiều Long/Short.

Tuy nhiên, hệ thống cũ có 2 vấn đề lớn:
1. **Thiếu phản hồi chẩn đoán về tính nghịch đảo tín hiệu:** `AlphaAgent` chỉ báo cáo lỗi thất bại chung `LOW_SHARPE: CRITICAL` mà không phân tích tính dự báo ngược chiều (Inverse Predictability).
2. **Nguy cơ vi phạm Pure LLM nếu hardcode biến đổi chuỗi trong Python:** Bất kỳ hàm Python nào tự động can thiệp sửa chuỗi/toán tử (như regex swap, string manipulation) đều vi phạm nguyên tắc cốt lõi **100% Pure LLM Alpha Generation** của Quyết định 64 & 76.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Chuẩn đoán Định lượng Tính Nghịch đảo Tín hiệu (Inverse Predictability Telemetry)**:
   - Trong `src/brain_research/application/analysis.py` và `dynamic_diagnostic.py`:  
     Khi candidate hoàn thành mô phỏng có Sharpe $\le -0.80$, hệ thống gắn nhãn chẩn đoán `STRONG_INVERSE_PREDICTABILITY`:
     - `fault_culprit = "STRONG_INVERSE_PREDICTABILITY"`
     - `root_cause_attribution = "Observed Sharpe is strongly negative, exhibiting high inverse predictability."`
     - `actionable_prescription = "Observed Sharpe indicates strong negative predictive power. Apply mathematical polarity inversion (e.g. swap subtraction operands, multiply by -1, or reverse ranking) to capture positive alpha."`
2. **Truyền dẫn Ngữ cảnh Tinh chỉnh cho LLM Modeler (Pure-LLM Cognitive Inversion)**:
   - Trong `src/brain_research/agents/alpha_agent.py` (`_build_refinement_prompt`):
     Khi `is_sharpe <= -0.80`, tự động thiết lập `directive_str = "INVERSE_PREDICTABILITY_POLARITY_INVERSION"` và tiêm chỉ thị:
     `"STRONG_INVERSE_PREDICTABILITY: Observed In-Sample Sharpe is deeply negative ({is_sharpe:.2f}). The underlying economic driver has strong predictive power with inverted polarity. Apply mathematical polarity inversion (e.g. swap subtraction operands subtract(A, B) -> subtract(B, A), multiply by -1, or reverse ranking) to capture positive alpha."`
3. **Tuyệt đối Không Dùng Hardcode/Regex String Mutation trong Mã Nguồn**:
   - Mọi biến đổi toán học và biểu thức đảo cực đều được sinh ra 100% từ suy luận của LLM thông qua hợp đồng `refine_with_strategic_directive` hoặc `refine_candidate_with_llm`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:** Giữ vững 100% tính thuần khiết Pure LLM của hệ thống, trao cho LLM đầy đủ dữ liệu định lượng để tự suy luận và biến đổi công thức đảo cực một cách linh hoạt, sáng tạo.
- **Rủi ro & Biện pháp kiểm soát:**
  - *LLM sinh biểu thức không hợp lệ cú pháp:* Bắt buộc kiểm duyệt qua `fastexpr:ast_validation` trước khi chấp nhận.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **AC-1:** Chẩn đoán phát hiện chính xác `STRONG_INVERSE_PREDICTABILITY` khi Sharpe $\le -0.80$.
2. **AC-2:** Prompt tinh chỉnh chứa chỉ thị chẩn đoán đảo cực rõ ràng `STRONG_INVERSE_PREDICTABILITY`.
3. **AC-3:** Không có bất kỳ hàm regex hay rule-based string mutation nào can thiệp sửa biểu thức trong Python.
4. **AC-4:** Unit tests chẩn đoán và prompt tinh chỉnh đạt 100% pass rate.
