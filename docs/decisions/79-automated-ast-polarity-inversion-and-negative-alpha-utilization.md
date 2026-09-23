# Quyết định Kiến trúc 79: Cơ chế Tự động Đảo Cực AST Tín hiệu Định lượng (Automated AST Polarity Inversion) & Tận dụng Tín hiệu Sharpe Âm Sâu

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-23  
**Tác giả / Agent:** Quantitative Architecture & Alpha Strategy Team  
**Mục tiêu:** Xây dựng cơ chế tự động hóa phân tích và biến đổi đảo cực (Polarity Inversion) đối với các Alpha có giá trị In-Sample Sharpe âm sâu ($Sharpe \le -1.00$), sinh ra biến thể AST đảo ngược toán học hợp lệ (`subtract(B, A)`, `multiply(E, -1)`, `1 - rank(E)`) và tự động xếp vào hàng đợi mô phỏng thực tế trên nền tảng WorldQuant Brain.  
**Nguồn tham chiếu:**
- Audit Report Trace `c11ec7ff418bca39b026bcbdea048d58` (Run `run-cf1559d6-0c3a-46cf-9087-f332375a6e3d`)
- `src/brain_research/domain/evaluation.py`
- `src/brain_research/application/evaluator.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/graph/nodes/simulation_nodes.py`
- `src/brain_research/agents/alpha_agent.py`
**Phạm vi tác động:** `src/brain_research/domain/`, `src/brain_research/application/`, `src/brain_research/graph/nodes/`, `src/brain_research/agents/`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong đợt kiểm toán thực thi Trace `c11ec7ff418bca39b026bcbdea048d58`, hệ thống đã sản sinh ra 12 ứng viên có Sharpe âm, trong đó có 4 ứng viên đạt mức âm cực kỳ sâu:
- `candidate-pkt-37b85653ac0a-fb-1-ba5a84` (`1YXpnm6Q`): **Sharpe = -2.08**, **Fitness = -0.80**, Turnover = 40.94%
  Công thức: `subtract(rank(implied_volatility_put_30), rank(implied_volatility_call_30))`
- `candidate-pkt-37b85653ac0a-fb-3-f7826b` (`npdNOONq`): **Sharpe = -1.49**, **Fitness = -0.88**, Turnover = 40.49%
  Công thức: `subtract(zscore(implied_volatility_put_30), zscore(implied_volatility_call_30))`
- `candidatepk-rank-375788d9` (`xA3NmY0p`): **Sharpe = -1.22**, **Fitness = -0.43**
- `candidate-pkt-37b85653ac0a-fb-2-249403` (`1YXpnnzM`): **Sharpe = -1.10**, **Fitness = -0.35**

Trong tài chính định lượng, độ lớn tuyệt đối của Sharpe ($|Sharpe| \ge 1.0$) biểu thị năng lực dự báo thống kê (Information Ratio) mạnh mẽ. Việc Sharpe đạt **-2.08** xuất phát từ việc bán chênh lệch biến động ngầm (Option Implied Volatility Skew) bị ngược chiều Long/Short. Nếu đảo ngược toán học: `subtract(rank(implied_volatility_call_30), rank(implied_volatility_put_30))`, Alpha sẽ đạt **Sharpe $\approx +2.08$** và **Fitness $\approx +0.80$ đến $+1.10$**.

Tuy nhiên, hệ thống cũ gặp 3 nút thắt kiến trúc:
1. `EvaluationPolicy.allow_auto_inversion` mặc định là `False`.
2. Kiến trúc đảo cực cũ chỉ thực hiện đổi dấu từ điển metrics trong bộ nhớ (`_invert_metrics_dict`) rồi đối soát với danh sách `checks` cũ của WQB (vốn đã bị gắn nhãn `LOW_SHARPE: FAIL`), dẫn đến việc vẫn bị reject mà không tạo candidate AST mới.
3. AlphaAgent và prompt refinement coi Sharpe âm là lỗi thất bại nặng nề (`LOW_SHARPE: CRITICAL`) thay vì nhận diện là cơ hội vàng để đảo cực tín hiệu.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Bộ biến đổi đảo cực toán học AST (AST Polarity Inverter Engine)**:
   - Xây dựng hàm chuẩn hóa và biến đổi đảo cực chuyên biệt `invert_fastexpr_ast(expression: str) -> str`:
     - Nếu dạng `subtract(A, B)` $\longrightarrow$ biến đổi thành `subtract(B, A)`.
     - Nếu dạng `divide(A, B)` và là chỉ số tỷ lệ $\longrightarrow$ biến đổi thành `divide(B, A)` hoặc `subtract(0, divide(A, B))`.
     - Nếu dạng `multiply(E, -1)` $\longrightarrow$ loại bỏ phép nhân âm thành `E`.
     - Nếu dạng `rank(E)` $\longrightarrow$ biến đổi thành `subtract(1, rank(E))` hoặc `multiply(rank(E), -1)`.
     - Dạng tổng quát $E$ $\longrightarrow$ biến đổi thành `multiply(E, -1)` hoặc `-E`.
2. **Kích hoạt tự động xếp hàng Candidate đảo cực trong Graph Execution**:
   - Khi `evaluate` hoặc `analyze` phát hiện candidate hoàn thành mô phỏng có In-Sample Sharpe $\le -0.80$ (hoặc $\le -1.00$):
     - Hệ thống sinh một `AlphaCandidate` mới với lineage tag `['automated_inversion', 'polarity_flip']`.
     - Đưa candidate đảo cực này vào `candidate_queue` của `GraphState` để tự động chạy mô phỏng chính thức trên WorldQuant Brain.
3. **Bổ sung Phản hồi Chẩn đoán Định lượng (Inverse Predictability Feedback)**:
   - Cập nhật `_build_refinement_prompt` và `dynamic_diagnostic.py`: khi Sharpe âm sâu, tiêm nhận định rõ ràng:  
     `"STRONG_INVERSE_PREDICTABILITY: Observed Sharpe is deeply negative ({sharpe:.2f}). The underlying economic driver has strong predictive power with inverted polarity. Apply sign inversion, swap subtraction operands, or reverse ranking."`

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:** Tự động bắt trọn 100% các tín hiệu contrarian/reversal có Sharpe âm sâu, tăng ít nhất 15-25% số lượng Alpha đạt chuẩn nộp từ các ý tưởng khai thác biến động và định giá.
- **Rủi ro & Biện pháp kiểm soát:**
  - *Rủi ro lặp vô tận (Infinite Inversion Loop):* Candidate đảo cực nếu lại bị âm sẽ tiếp tục bị đảo.  
    *Biện pháp:* Đánh dấu lineage `automated_inversion` và chỉ cho phép đảo tối đa 1 lần trên mỗi nhánh phả hệ candidate (`max_inversion_depth = 1`).
  - *Tính hợp lệ cú pháp FASTEXPR:* Mọi biểu thức sau khi đảo cực đều bắt buộc phải đi qua cổng `static_validate` và `fastexpr:ast_validation`.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **AC-1:** Hàm `invert_fastexpr_ast` đảo ngược chính xác tất cả các dạng biểu thức (`subtract(A,B)`, `multiply(E,-1)`, `rank(E)`, biểu thức lồng nhau) và sinh ra FASTEXPR hợp lệ 100%.
2. **AC-2:** Candidate có Sharpe $\le -1.00$ khi đi qua `evaluate`/`analyze` tự động tạo candidate đảo cực và đưa vào `candidate_queue` với lineage tag `automated_inversion`.
3. **AC-3:** Không cho phép đảo cực lặp lại trên candidate đã mang tag `automated_inversion`.
4. **AC-4:** Bộ test unit chuyên biệt cho polarity inversion pass 100% không có cảnh báo/lỗi.
