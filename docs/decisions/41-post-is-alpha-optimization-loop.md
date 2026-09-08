# Quyết định Kiến trúc 41: Chu Trình Tối Ưu Hóa Alpha Hậu Đánh Giá In-Sample (Post-IS Alpha Optimization Loop)

**Trạng thái:** APPROVED  
**Ngày quyết định:** 2026-09-08  
**Mục tiêu:** Nâng cấp hệ thống Autonomous Alpha Research từ cơ chế "chớm pass là submit ngay" sang mô hình "khai thác tối đa & leo đồi Pareto (Pareto Hill-Climbing Optimization)" để mọi alpha gửi lên WorldQuant Brain đều là phiên bản tối ưu nhất về Sharpe, Fitness, Turnover và độ bền vững.  
**Tác giả:** AI Quant Architecture Lead & Core Agent Team  

---

## 1. Bối cảnh & Điểm Nghẽn (Context & Problem Statement)

Trong kiến trúc nghiên cứu Alpha trước đây:
1. **Quy trình chớm đạt (Satisficing Bottleneck)**: Khi một biểu thức vượt qua ngưỡng In-Sample (IS) cơ bản (`Sharpe >= 1.25`, `Fitness >= 1.0`, `Turnover <= 0.70`), hệ thống lập tức chuyển sang các bước phê duyệt và tiến hành gửi bài (`browser_submit`).
2. **Lãng phí tiềm năng giả thuyết (Under-Exploitation)**: Một ý tưởng kinh tế tốt có thể đạt Sharpe ban đầu 1.28 với Fitness 1.05. Nếu chỉ dừng lại ở đó, alpha chỉ ở mức chất lượng trung bình. Trong thực tế, chỉ cần tinh chỉnh nhỏ về độ trễ làm mượt (`ts_decay_linear` vs `ts_decay_exp_window`), cấp độ trung hòa nhóm (`subindustry` vs `sector`), hoặc chuẩn hóa biến động (`ts_std_dev`), Sharpe hoàn toàn có thể tăng lên **1.8 - 2.5+** và Fitness vượt **2.0+**.
3. **Giá trị phân bổ danh mục & Quota Submit**: WorldQuant Brain giới hạn quota submit hàng ngày và phân bổ trọng số thưởng/vốn cao gấp nhiều lần cho các alpha thuộc biên Pareto tối ưu (Sharpe cao, Fitness cao, Turnover thấp). Gửi 1 Alpha tinh hoa giá trị hơn nhiều việc gửi 10 Alphas chỉ vừa chớm chạm chuẩn tối thiểu.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

Thiết lập module **`AlphaOptimizerEngine`** và tích hợp node **`optimize`** vào LangGraph workflow state machine sau bước In-Sample Evaluation Passed:

1. **Kích hoạt Chu Trình Tối Ưu Hóa Cục Bộ (Post-IS Optimization Loop)**:
   - Khi `current.evaluation.passed == True`, thay vì chuyển thẳng sang `robustness_agent` hoặc `promotion_agent`, hệ thống chuyển hướng vào node `optimize_agent`.
   - Lưu trữ ứng viên ban đầu làm `incumbent_best` cùng bộ metrics gốc.

2. **Chiến lược Đột Biến & Tinh Chỉnh Đa Hướng (Mutation & Fine-Tuning Strategies)**:
   - **Parameter Sweep (Lookback & Decay Grid)**: Quét các khoảng cửa sổ thời gian $d \in [d - 2, d - 1, d + 1, d + 2, d + 4]$ cho các toán tử chuỗi thời gian (`ts_decay_linear`, `ts_mean`, `ts_rank`, `ts_std_dev`).
   - **Operator Precision Swap**: Thử nghiệm các toán tử chuẩn hóa tương đương hoặc cao cấp hơn (`rank` $\leftrightarrow$ `group_zscore` $\leftrightarrow$ `group_rank` $\leftrightarrow$ `group_scale`).
   - **Group Neutralization Granularity**: Tinh chỉnh mức độ trung hòa nhóm (`group_neutralize(expr, subindustry)` vs `sector` vs `market`).
   - **Dynamic Risk & Volume Normalization**: Thử nghiệm nhân tỷ trọng thanh khoản `multiply(expr, ts_rank(volume, 5))` hoặc chuẩn hóa biến động `divide(expr, ts_std_dev(returns, 20))`.

3. **Hàm Đánh Giá Đa Mục Tiêu Pareto (Composite Pareto Fitness Function)**:
   - Đánh giá chất lượng tổng thể của biến thể dựa trên công thức định lượng:
     $$\text{Composite Score} = \frac{\text{Sharpe} \times \sqrt{\max(\text{Fitness}, 0.1)}}{1.0 + 0.5 \times \text{Turnover}}$$
   - Một biến thể được xem là vượt trội (Dominant) nếu:
     - Thỏa mãn toàn bộ điều kiện cứng IS (`Sharpe >= 1.25`, `Fitness >= 1.0`, `Turnover <= 0.70`, `Sub-universe Sharpe >= 1.0`).
     - Có $\text{Composite Score} > \text{Composite Score}_{\text{incumbent}} \times (1 + \epsilon)$ (với $\epsilon = 0.02$).

4. **Kiểm Soát Rủi Ro Overfitting & Giới Hạn Ngân Sách (Safety & Anti-Overfitting)**:
   - **Budget Cap**: Giới hạn tối đa 3–5 iterations cho mỗi alpha được tối ưu.
   - **Early Stopping**: Dừng ngay khi không tìm thấy biến thể nào cải thiện $\Delta \text{Sharpe} \ge 0.02$ sau 2 bước liên tiếp hoặc khi biến thể mới bắt đầu làm suy giảm Train/Test gap.
   - **Final Plateau Validation**: Bản ứng viên tinh hoa cuối cùng bắt buộc phải vượt qua `robustness_agent` (kiểm tra vùng phẳng tham số Plateau, DSR) và `promotion_agent` (kiểm tra tương quan danh mục Correlation $< 0.70$) trước khi được phép submit.

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **Khả Năng Tối Ưu Hóa Minh Chứng Bằng Số Liệu (Empirical Improvement Proof)**:
   - Khi chạy qua pipeline optimizer, candidate tinh hoa được chọn phải có $\text{Composite Score}$ và $\text{Sharpe}$ cao hơn hoặc bằng candidate gốc ban đầu.
2. **Bảo Toàn Ranh Giới An Toàn (Safety Guarantees)**:
   - Mọi biến thể sinh ra trong quá trình optimize phải được kiểm tra cú pháp AST (`validate`), không phát sinh lỗi Runtime hoặc rò rỉ Look-ahead.
   - Vòng lặp optimize bắt buộc phải kết thúc đúng hạn (không chạy vô hạn, tôn trọng `max_optimization_steps`).
3. **Tích Hợp Mượt Mà Trong LangGraph (Zero Workflow Regression)**:
   - Toàn bộ đồ thị trạng thái LangGraph vận hành trơn tru: `evaluate -> optimize -> robustness -> promotion -> submit_preflight -> browser_submit`.
4. **100% Test Suite & Strict Typing Pass**: Toàn bộ unit tests mới và cũ đều pass, ruff và mypy không có cảnh báo.