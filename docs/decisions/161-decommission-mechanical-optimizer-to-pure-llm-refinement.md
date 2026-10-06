# Quyết định Kiến trúc 161: Khai Tử Optimizer Ghép Chuỗi Cơ Học & Nâng Cấp Pure LLM Quantitative Refinement

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-02  
**Tác giả / Agent:** Lead Quantitative Validation Engineer & System Architect  
**Mục tiêu:** Khai tử toàn bộ logic mã Python cơ học tự bọc vỏ chuỗi (`min/max 2.5`, `ts_decay_linear`, `group_neutralize`) trong `PostISAlphaOptimizer`; chuyển giao toàn quyền tối ưu hóa định lượng cho LLM thông qua `llm:AlphaRefinementResponse` với đầy đủ phản hồi chẩn đoán lỗi nền tảng (`LOW_SUB_UNIVERSE_SHARPE`, `UNITS`, `CONCENTRATED_WEIGHT`).  
**Nguồn tham chiếu:** ADR-158, Báo cáo kiểm toán Trace `b496d88a0b3a7ebf5f48382e9d54b806`, `docs/plans/2026-10-02-decommission-mechanical-optimizer-to-pure-llm-refinement.md`.  
**Phạm vi tác động:** `src/brain_research/application/optimizer.py`, `src/brain_research/agents/alpha/modeler.py`, `src/brain_research/graph/nodes/decision_promotion.py`, `src/brain_research/graph/autonomous.py`, `tests/`.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Kiểm toán Trace `b496d88a0b3a7ebf5f48382e9d54b806` chỉ ra sự phụ thuộc sai lầm vào bộ Optimizer ghép chuỗi cơ học:
1. **Can thiệp cơ học vi phạm nguyên tắc Pure LLM**:
   - Trong `src/brain_research/application/optimizer.py`, hàm `generate_optimization_variants` tự tạo các biến thể bằng cách lấy biểu thức của LLM rồi dùng code Python ghép nối chuỗi cố định:
     ```python
     clamped_core = f"min(max({core_expr}, -2.5), 2.5)"
     neut_clamped = f"group_neutralize({clamped_core}, {grp})"
     variant = f"ts_decay_linear({neut_clamped}, {decay})"
     ```
   - Đây là sự can thiệp nhân tạo thô bạo, che giấu các khuyết tật biểu thức của LLM ban đầu thay vì để LLM tự thân rèn luyện tạo ra alpha chuẩn mực.
2. **Bất lực trước các lỗi kinh tế lượng sâu**:
   - Khi alpha đạt Sharpe 1.63 nhưng trượt bài kiểm tra `LOW_SUB_UNIVERSE_SHARPE` (do trường quyền chọn bị thiếu dữ liệu trên 1,500 mã nhỏ) và bị cảnh báo thứ nguyên `UNITS` (ở `max(adv20, 100)`):
   - Optimizer cơ học hoàn toàn bất lực vì nó chỉ bọc vỏ ngoài cùng, không thể sửa nhân tử bên trong hay thay thế biến thưa thớt.
   - Tại Step 2, Optimizer dừng sớm (`EARLY_STOPPED`) với 0 cải thiện, bỏ lỡ cơ hội cứu vớt các alpha tiềm năng.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Triệt tiêu 100% Code Ghép Chuỗi Cơ Học trong `AlphaOptimizerEngine`**:
   - Xóa bỏ hoàn toàn tất cả các mẫu ghép chuỗi `min(max(..., -2.5), 2.5)`, `group_neutralize(...)`, `ts_decay_linear(...)`, `trade_when(...)` do code Python tự bọc ngoài.
   - `generate_optimization_variants` chuyển giao toàn quyền sinh biến thể cho `AlphaModeler.refine_candidate_with_llm`.
   - Nếu không có modeler hoặc không có LLM client khả dụng, trả về danh sách rỗng thay vì fallback cơ học.
2. **Nâng cấp Gói Chẩn Đoán Định Lượng Khách Quan (Quantitative Diagnostic Packet)**:
   - Bổ sung `sub_universe_sharpe`, `max_weight`, và `units_warning` vào `scorecard_lookup` và `simulation_scorecard`.
   - Cung cấp chỉ dẫn kinh tế lượng rõ ràng trong `_extract_failed_checks_and_cues`:
     - `SUB_UNIVERSE_SHARPE`: Cảnh báo độ thưa thớt dữ liệu ngoài nhóm vốn hóa lớn, hướng dẫn thay thế biến thưa bằng biến có độ phủ dày (trading volume, price momentum, volatility) hoặc liquidity conditioning.
     - `UNITS`: Cảnh báo không tương thích thứ nguyên hoặc cộng hằng số thô vào trường có đơn vị, hướng dẫn chuẩn hóa thứ nguyên qua rank/z-score/ratios.
     - `CONCENTRATED_WEIGHT`: Hướng dẫn làm đều phân phối qua group_rank/rank.
3. **Cung cấp Toàn quyền Cấu trúc AST cho LLM Modeler**:
   - Cấp quyền cho LLM tự tích hợp `ts_decay_linear` và `group_neutralize` trực tiếp trong cây AST một cách hữu cơ, không cần bọc vỏ cơ học.
   - Nâng cấp số lượng biến thể sinh ra trong mỗi đợt refine lên 4-6 biến thể toán học đa dạng.
4. **Đánh giá Pareto Độc lập**:
   - Giữ nguyên cơ chế leo đồi Pareto dựa trên `calculate_composite_fitness_score` và pass-first promotion để chấm điểm độc lập các biến thể do LLM sinh ra.
5. **Nâng Ngưỡng Viability Trong Node Tối Ưu**:
   - Trong `decision_promotion.py`, cho phép mọi ứng viên tiềm năng đạt `eval_sharpe >= 1.00` được vào vòng refine tối ưu hóa định lượng để khắc phục các lỗi sàn.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực**:
  - Bảo toàn 100% nguyên tắc Pure LLM End-to-End, không còn "mặt nạ" cơ học che giấu khiếm khuyết công thức.
  - LLM có khả năng sửa tận gốc các lỗi kinh tế lượng sâu (`UNITS`, `LOW_SUB_UNIVERSE_SHARPE`, `CONCENTRATED_WEIGHT`) mà code cơ học không thể can thiệp.
  - Tối ưu hóa có khả năng cứu vớt các alpha tiềm năng cao (Sharpe >= 1.6) để biến thành submitted alpha thực thụ trên sàn WorldQuant Brain.
- **Rủi ro & Biện pháp kiểm soát**:
  - *Rủi ro*: LLM có thể sinh công thức cú pháp không hợp lệ?
  - *Kiểm soát*: Toàn bộ ứng viên sinh ra từ LLM vẫn được kiểm tra nghiêm ngặt qua `StrictAstPreflightValidator` và `ExpressionCompiler` trước khi đưa vào mô phỏng.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. Triệt tiêu 100% code ghép chuỗi bọc vỏ trong `optimizer.py`.
2. Mọi đề xuất tối ưu hóa biểu thức đều do LLM suy luận từ phản hồi chẩn đoán định lượng.
3. LLM tự sửa được lỗi `UNITS` và `LOW_SUB_UNIVERSE_SHARPE` mà không cần code cứng can thiệp.
4. Toàn bộ test suite unit tests (bao gồm 34 test cases liên quan đến optimizer) đạt 100% pass.
