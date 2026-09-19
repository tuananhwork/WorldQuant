# Quyết định Kiến trúc 10: Tái cấu trúc Đột biến Biểu thức và Chuẩn hóa Cơ chế Giảm Turnover Chống Tự Tương Quan

**Trạng thái:** APPROVED  
**Ngày quyết định:** 2026-09-05  
**Mục tiêu:** Xóa bỏ hoàn toàn việc ghép chuỗi khuôn mẫu `group_neutralize(ts_decay_linear(...))` trong `alpha_agent.py:mutate_expression`, chuyển hướng khắc phục lỗi đo lường sang LLM Reflection Loop, và làm rõ ranh giới toán học của các toán tử xử lý turnover (`trade_when`, `ts_mean`, `quantile` so với `clip`, `winsorize`).  
**Tác giả:** DeepSeek Harness Supervisor  

---

## 1. Bối cảnh & Vấn đề Thực tế
1. **Bẫy Khuôn đúc 2 nhánh (Two-Branch Canonical Trap)**: 80% alpha sinh ra hội tụ vào công thức `group_neutralize(ts_decay_linear(multiply/add(Branch_1, Branch_2), d), subindustry)`. Mô hình này đạt Sharpe IS cao nhưng dẫn đến tương quan thực tế với danh mục OS lên tới `0.82 - 0.87`, vi phạm ngưỡng WQB (`SELF_CORRELATION > 0.70`).
2. **Nguyên nhân tại mã nguồn**: `alpha_agent.py:mutate_expression` tự động bọc cứng chuỗi `g_op(s_op(expression, ...))` mỗi khi gặp `HIGH_TURNOVER` hoặc `LOW_FITNESS`.
3. **Lệch pha định lượng về toán tử**: Có đề xuất dùng `clip` và `winsorize` để giảm turnover, nhưng về mặt toán học, hai toán tử này là cross-sectional outlier truncation, không có tính trễ thời gian nên không thể giảm turnover của tín hiệu đảo chiều giá hàng ngày.

---

## 2. Quyết định Kiến trúc

1. **Xóa bỏ Ghép chuỗi Tĩnh trong `mutate_expression`**:
   - Khai tử toàn bộ các đoạn mã nối chuỗi `f"{g_op}({s_op}({expression}, ...), {target_group})"`.
   - Khi có `explicit_candidates`: Xác thực qua active catalog và trả về danh sách hợp lệ.
   - Khi không có `explicit_candidates`: Không tự động bọc vỏ; ủy quyền cho `MCTSMutationEngine` hoán vị toán tử tương thích hoặc fail-closed để nhường quyền xử lý cho LLM Reflection.

2. **Chuyển hướng Khắc phục sang LLM Closed-Loop Reflection**:
   - Tại `autonomous.py`, khi candidate fail evaluation, xây dựng reflection prompt mang tính giáo dục và định lượng:
     - Nêu rõ: Turnover vượt ngưỡng (ví dụ `turnover = 0.86 > 0.70`).
     - Khuyến nghị sử dụng các toán tử thời gian phong phú: `ts_mean(x, d)`, `trade_when(condition, alpha, exit)` hoặc điều chỉnh cửa sổ trễ, thay vì chỉ lặp lại `ts_decay_linear`.
     - Cảnh báo: `clip` và `winsorize` chỉ giải quyết ngoại lai phân vị, không dùng độc lập để giảm turnover của tín hiệu đảo chiều.

3. **Kết nối Chặt chẽ với Cơ chế Lọc Trực Giao Hai Tầng**:
   - Candidate phải vượt qua kiểm tra khoảng cách cấu trúc AST (`AST_Similarity <= 0.80`) và tương quan PnL cục bộ (`LocalCorrelationProxy` với `rho < 0.68`) trước khi được đưa vào hàng đợi Submit lên WQB.

---

## 3. Kế hoạch Kiểm chứng & Rollback

- **Kiểm chứng (Verification)**: Cập nhật unit tests trong `tests/unit/test_alpha_pipeline.py`, `tests/unit/test_metric_driven_mutation.py`, `tests/unit/test_phase2_neutrality.py`. Xác nhận không còn template ghép cứng và hệ thống fail closed khi thiếu explicit candidates.
- **Rollback**: Nếu LLM Reflection làm giảm tỷ lệ sinh candidate hợp lệ xuống dưới 50%, kích hoạt fallback AST genetic mutation nhẹ có kiểm soát thông qua `MCTSMutationEngine` mà không dùng chuỗi tĩnh.
