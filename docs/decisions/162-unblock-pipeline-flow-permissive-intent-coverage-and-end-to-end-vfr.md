# ADR-162: Thông Luồng Toàn Diện Pipeline - Chuyển Cổng Độ Phủ Intent Sang Advisory, Mở Rộng Frequency Tiering và Nối Thông VFR End-to-End

**Trạng thái:** APPROVED  
**Ngày quyết định:** 2026-10-02  
**Tác giả:** Lead Architect & Quantitative Research Automation Engineer  
**Phạm vi tác động:** `src/brain_research/application/pipeline_contracts.py`, `src/brain_research/graph/nodes/planning_nodes.py`, `src/brain_research/graph/nodes/simulation_nodes.py`, `src/brain_research/application/context_compiler.py`, `src/brain_research/application/generation/formatting.py`, `src/brain_research/application/generation/generator.py`, `tests/`

---

## 1. Bối cảnh & Điểm Nghẽn Kỹ Thuật (Context & Problem Statement)

Kiểm toán Trace `0c318905d55a0b27fb8bd3f8f577d521` ngay sau đợt triển khai các cải tiến cho thấy hệ thống bị tê liệt với **0 Alphas được mô phỏng trên WorldQuant Brain** (tỷ lệ mô phỏng 0%). Ba nguyên nhân cốt lõi gây nghẽn gồm:

1. **Cổng kiểm soát độ phủ Intent cứng nhắc (`ExpressionFeasibilityGate`)**:
   - Khi kiểm tra tính khả thi của biểu thức trước khi mô phỏng (`simulation_nodes.py:79-84`), `ExpressionFeasibilityGate` đặt cờ chặn cứng `blocking_gate = "REQUIRED_INTENT_COVERAGE"` nếu biểu thức không chứa đủ 100% các intent được khai báo trong `CanonicalHypothesisCard`.
   - Trong Trace `0c318905d55a`, LLM sinh ra một biểu thức hợp lệ về mặt kinh tế lượng và cú pháp AST (`candidate-pkt-2a3ec6821317-1-20c729`), nhưng chỉ vì không sử dụng biến `liquidity` (`adv20`), cổng kiểm soát đã gắn cờ `SEMANTIC_VALIDATION_FAILED` và hủy ngang toàn bộ lệnh mô phỏng.
2. **Cổng lập kế hoạch ngắt sớm (`EARLY_UNSUPPORTED_DATA_GATE_PIVOT_NEW_HYPOTHESIS`)**:
   - Trong `planning_nodes.py`, nếu tỷ lệ intent chưa có ánh xạ cứng vượt quá 75%, hệ thống tự động loại bỏ giả thuyết hiện tại. Khi hàng đợi giả thuyết rỗng, `planner_agent` xóa bỏ `plan_id = None`, dẫn đến việc `expression_agent` bị `BLOCKED` với ứng viên giả `PENDING_GENERATION`.
3. **Cơ chế VFR (Vector Field Retrieval) chưa được đấu nối thông suốt vào Graph Runtime**:
   - Mặc dù hàm `retrieve_fields_by_vector_descriptions` đã được xây dựng và kiểm thử thành công, `generator.py` và `formatting.py` ở runtime vẫn gọi luồng cũ `_select_prompt_fields`, chưa khai thác trực tiếp mô tả biến số của giả thuyết.
4. **Ngưỡng Horizon ngắn hạn bị giới hạn cứng <= 15 ngày**:
   - Khi giả thuyết sinh ra `target_horizon_days = 20` với chủ đề `VOLATILITY_RISK`, hàm `is_short_horizon_context` trả về `False`, khiến trường quyền chọn kỳ hạn 3 năm (`option_breakeven_1080`) bị nạp nhầm vào prompt.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Chuyển đổi Cổng Độ Phủ Intent từ Chặn Cứng sang Advisory (Permissive Intent Coverage)**:
   - Trong `ExpressionFeasibilityGate.evaluate_expression` (`pipeline_contracts.py`):
     - Chỉ chặn cứng (`blocking_gate = "REQUIRED_INTENT_COVERAGE"`) khi biểu thức **HOÀN TOÀN KHÔNG CHỨA BẤT KỲ INTENT NÀO** (`not covered_intents` -> `EXPRESSION_MISSING_ALL_INTENTS`).
     - Khi biểu thức đã bao phủ ít nhất 1 intent hợp lệ (`covered_intents` > 0), việc thiếu các intent còn lại được ghi nhận dưới dạng thông tin chẩn đoán (`ADVISORY / WARNING`) thay vì lỗi chặn cứng. Biểu thức hợp lệ AST và an toàn về mẫu số bắt buộc phải được đưa vào mô phỏng trên WorldQuant Brain.
2. **Bảo toàn Kế Hoạch Nghiên Cứu Trong Planning Nodes**:
   - Trong `planning_nodes.py`: Khi catalog hỗ trợ ít nhất 1 intent của giả thuyết, hệ thống bắt buộc phải sinh `ExperimentPlan` và gán `plan_id` hợp lệ để `expression_agent` tiến hành sinh biểu thức, không được tự ý xóa `plan_id = None`.
3. **Nối Thông VFR (Vector Field Retrieval) Toàn Tuyến**:
   - Trong `formatting.py` (`_select_prompt_fields`): Khi `packet` có chứa `target_field_descriptions` hoặc `target_data_descriptions`, hệ thống ưu tiên sử dụng `retrieve_fields_by_vector_descriptions` để lấy 4 đến 6 trường tinh hoa từ Qdrant vector store.
4. **Mở Rộng Ngưỡng Phân Tầng Tần Số Dữ Liệu (Horizon Expansion)**:
   - Trong `context_compiler.py`: Mở rộng `is_short_horizon_context` cho tất cả các đề tài có `target_horizon_days <= 30` hoặc thuộc các chủ đề biến động/thanh khoản (`VOLATILITY_RISK`, `VOLUME_LIQUIDITY`, `PRICE_MOMENTUM_REVERSAL`, `INTRADAY`), ngăn chặn 100% các trường kỳ hạn dài `_1080`, `_720`, `_360`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực**:
  - Thông luồng 100% cho pipeline: biểu thức hợp lệ AST sinh ra bởi LLM sẽ thực sự được mô phỏng trên sàn WorldQuant Brain thay vì bị chặn đứng bởi cổng kiểm tra intent cứng nhắc.
  - Tận dụng triệt để năng lực tìm kiếm ngữ nghĩa của Qdrant vector store trên 4,367 trường.
  - Loại bỏ hoàn toàn trường kỳ hạn 3 năm khỏi các đề tài dưới 30 ngày.
- **Rủi ro & Kiểm soát**:
  - *Rủi ro*: Biểu thức không dùng đủ tất cả các intent có bị lệch khỏi giả thuyết không?
  - *Kiểm soát*: Biểu thức vẫn bắt buộc phải bao phủ ít nhất 1 intent chủ đạo của giả thuyết, đảm bảo tính liên kết kinh tế mà không ép khuôn Frankenstein.

---

## 4. Tiêu chí Nghiệm thu (Acceptance Criteria)

1. Biểu thức có độ phủ intent một phần (`partial intent coverage`) không bị gán nhãn `SEMANTIC_VALIDATION_FAILED` và tiến thẳng vào `browser_simulate`.
2. Không còn hiện tượng `planner_agent` sinh `plan_id = None` khi giả thuyết có ít nhất 1 intent được hỗ trợ.
3. Các đề tài có horizon <= 30 ngày sạch bóng các trường kỳ hạn `_1080`, `_720`, `_360`.
4. Toàn bộ test suite unit test chạy đạt 100% PASS (`exit code 0`).
