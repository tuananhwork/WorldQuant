# Kế Hoạch Triển Khai: Khai Tử Optimizer Ghép Chuỗi Cơ Học & Nâng Cấp Pure LLM Quantitative Refinement

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-10-02  
**Tác giả:** Lead Quantitative Validation Engineer & System Architect  
**Mục tiêu:** Khai tử toàn bộ logic mã Python cơ học tự bọc vỏ chuỗi (`min/max 2.5`, `ts_decay_linear`, `group_neutralize`) trong `PostISAlphaOptimizer`; chuyển giao toàn quyền tối ưu hóa định lượng cho LLM thông qua `llm:AlphaRefinementResponse` với đầy đủ phản hồi chẩn đoán lỗi nền tảng (`LOW_SUB_UNIVERSE_SHARPE`, `UNITS`, `CONCENTRATED_WEIGHT`).  
**Nguồn tham chiếu:** ADR-158, ADR-161, Báo cáo kiểm toán Trace `b496d88a0b3a7ebf5f48382e9d54b806`.  
**Phạm vi tác động:** `src/brain_research/application/optimizer.py`, `src/brain_research/agents/alpha/modeler.py`, `src/brain_research/graph/nodes/decision_promotion.py`, `tests/unit/test_deep_ast_optimizer_and_prompt_hygiene.py`.

---

## 1. Bối cảnh & Điểm Nghẽn Kỹ Thuật

Kiểm toán Trace `b496d88a0b3a7ebf5f48382e9d54b806` chỉ ra sự phụ thuộc sai lầm vào bộ Optimizer cơ học:
1. **Can thiệp cơ học vi phạm nguyên tắc Pure LLM**:
   - Trong `src/brain_research/application/optimizer.py`, hàm `generate_optimization_variants` tạo 12 biến thể bằng cách lấy biểu thức của LLM rồi dùng code Python ghép nối chuỗi cố định:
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

## 2. Phạm vi Công việc (Scope of Work)

1. **Khai tử Logic Ghép Chuỗi trong `AlphaOptimizerEngine`**:
   - Loại bỏ hoàn toàn cơ chế `f"min(max({core_expr}, -2.5), 2.5)"` và `f"ts_decay_linear(...)"` cơ học trong `src/brain_research/application/optimizer.py`.
2. **Nâng cấp `_optimize_agent` thành LLM-Driven Quantitative Optimization**:
   - Trong `src/brain_research/graph/nodes/decision_promotion.py`:
     - Khi một Alpha đạt ngưỡng tiềm năng (Sharpe >= 1.0) nhưng còn lỗi vi phạm sàn WorldQuant:
     - Gửi toàn bộ gói chẩn đoán định lượng khách quan (Quantitative Diagnostic Packet) cho `AlphaModeler`:
       - Giá trị và ngưỡng của `LOW_SUB_UNIVERSE_SHARPE`.
       - Chi tiết cảnh báo `UNITS` và nhân tử gây lỗi.
       - Tỷ lệ sụt giảm PnL và nồng độ trọng số (`CONCENTRATED_WEIGHT`).
3. **Cung cấp Toàn quyền cho `llm:AlphaRefinementResponse`**:
   - Prompt của Modeler được nâng cấp năng lực:
     - Cho phép LLM tự do tái cấu trúc nhân tử bên trong: thay thế biến thưa bằng biến có độ phủ dày trên toàn bộ TOP3000.
     - Tự chuẩn hóa đơn vị để triệt tiêu cảnh báo `UNITS`.
     - Tự tích hợp toán tử làm mịn (`ts_decay_linear`) và trung hòa (`group_neutralize`) một cách tự nhiên trong cấu trúc cây AST mà không cần Python can thiệp.
   - Sinh ra batch gồm 4-6 biến thể tinh chỉnh toán học đa dạng.
4. **Đánh giá Pareto Độc lập**:
   - Toàn bộ các biến thể do LLM sinh ra được mô phỏng và xếp hạng Pareto theo `calculate_composite_fitness_score` để chọn ra biến thể xuất sắc nhất.
5. **Kiểm thử Toàn diện**:
   - Viết unit tests kiểm tra:
     - 100% các biến thể tối ưu hóa đều có nguồn gốc từ LLM.
     - Hàm `generate_optimization_variants` không còn sinh ra các chuỗi bọc vỏ cơ học.

---

## 3. Tiêu chí Nghiệm thu (Acceptance Criteria)

- [x] Triệt tiêu 100% code Python ghép chuỗi bọc vỏ trong `optimizer.py`.
- [x] Mọi đề xuất tối ưu hóa biểu thức đều do LLM suy luận từ phản hồi chẩn đoán định lượng.
- [x] LLM tự sửa được lỗi `UNITS` và `LOW_SUB_UNIVERSE_SHARPE` mà không cần code cứng can thiệp.
- [x] Toàn bộ unit tests cho `optimizer.py` và `decision_promotion.py` đạt 100% pass.
