# Kế hoạch Triển khai: Hệ thống Sinh Giả thiết Bằng LLM & Hợp đồng Bác bỏ Định lượng (LLM-Driven Hypothesis & Falsifiable Contract)

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-07  
**Mục tiêu:** Thiết lập kế hoạch triển khai chi tiết từng pha theo chu trình TDD (Red - Green - Refactor) nhằm loại bỏ hoàn toàn cơ chế ghép chuỗi template tĩnh, tích hợp LLM suy luận giả thuyết từ bài báo arXiv thực tế, và tự động tạo Hợp đồng Bác bỏ (`HypothesisContract`) đưa trạng thái lên `ACTIVE`.  
**Nguồn tham chiếu:**
- Đặc tả kỹ thuật: `docs/specs/worldquant-brain-llm-driven-hypothesis-and-falsifiable-contract.md`.
- Quyết định kiến trúc: `docs/decisions/worldquant-brain-llm-driven-hypothesis-and-falsifiable-contract.md`.
- Quy tắc kiểm thử TDD: `CLAUDE.md` và `docs/dev_rules/AI_DOCUMENT_RULES.md`.  
**Assumption:**
- Proxy LLM cục bộ hoạt động ổn định trên port 8317.
- Kế hoạch này được chuẩn bị tài liệu trước; việc sửa đổi mã nguồn sẽ được tiến hành ở lượt thực thi tiếp theo sau khi tài liệu được phê duyệt.  
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Agent 3 (Langfuse Audit & Observability Specialist)  
**Change log:** 2026-09-07 — Khởi tạo kế hoạch triển khai chi tiết 4 pha.

---

## 1. Danh mục Tệp tin Tác động (Impacted Surfaces)

| Tệp tin | Loại tác động | Mục tiêu thay đổi |
| :--- | :--- | :--- |
| `src/brain_research/domain/models.py` | Modification | Bổ sung Pydantic model `FalsificationMetricThreshold` và `HypothesisFormulation`. |
| `src/brain_research/application/research.py` | Modification | Cập nhật `ResearchPacketBuilder` tự động tạo contract mặc định nếu chưa có, bảo toàn `falsification_criteria`. |
| `src/brain_research/application/service.py` | Modification | Bỏ việc format câu giả thuyết tĩnh từ `THEME_TEMPLATES`; truyền context bài báo sang `research_agent`. |
| `src/brain_research/graph/autonomous.py` | Modification | Tái cấu trúc `_hypothesis_agent`: gọi LLM sinh giả thuyết từ `research_packet`, gán `status = HypothesisStatus.ACTIVE`. |
| `src/brain_research/application/planner.py` | Modification | Đồng bộ `ResearchPlanner.formulate_hypothesis_from_opportunity` với schema `HypothesisFormulation`. |
| `tests/unit/test_llm_hypothesis_formulation.py` | New File | Bộ test TDD kiểm chứng prompt, schema, criteria và logic kích hoạt `ACTIVE`. |

---

## 2. Các Pha Thực hiện Chi tiết (Phased Execution Plan)

### Pha 1: Định nghĩa Schema & Prompt Tinh chỉnh Giả thuyết (Models & Prompt Engineering)
- **Mục tiêu**: Xây dựng Pydantic schema cho `HypothesisFormulation` và hàm dựng Prompt tổng hợp cơ chế học thuật từ `ResearchPacket`.
- **Nhiệm vụ cụ thể**:
  1. **Bước 1.1 (Viết Unit Test Schema - RED)**:
     - Tạo `tests/unit/test_llm_hypothesis_formulation.py`.
     - Test case: Kiểm tra schema validation của `HypothesisFormulation` và `FalsificationMetricThreshold`.
     - Test case: Kiểm tra hàm xây dựng prompt `build_hypothesis_formulation_prompt(packet, catalog)` trích xuất đúng 3 bài báo arXiv và chỉ số FRED.
     - *Xác nhận*: Test fail đỏ.
  2. **Bước 1.2 (Thực thi Schema & Prompt - GREEN)**:
     - Cập nhật `src/brain_research/domain/models.py`.
     - Xây dựng hàm dựng prompt tại `src/brain_research/application/research.py` hoặc `src/brain_research/agents/hypothesis_agent.py`.
     - *Xác nhận*: Test pass xanh.
- **Dependency**: Không có.
- **Tiêu chí nghiệm thu**: `uv run pytest tests/unit/test_llm_hypothesis_formulation.py -k test_schema -q` pass 100%.
- **Rollback condition**: Khôi phục `models.py` nếu phát sinh xung đột kiểu dữ liệu.

---

### Pha 2: Tích hợp Gọi LLM trong `_hypothesis_agent` & Tự động Kích hoạt Hợp đồng Bác bỏ
- **Mục tiêu**: Thay thế khối gán câu tĩnh bằng lời gọi LLM `complete_json`, tự động chuyển trạng thái giả thuyết thành `ACTIVE`.
- **Nhiệm vụ cụ thể**:
  1. **Bước 2.1 (Viết Unit Test LLM Hypothesis Generation - RED)**:
     - Mock LLM Client trả về payload `HypothesisFormulation` chuẩn (chứa statement độc bản và 2 tiêu chí bác bỏ).
     - Kiểm tra `_hypothesis_agent` trả về `current_hypothesis` với:
       * `hypothesis_id` là duy nhất (không phải `hyp-dd5f88dff921`).
       * `statement` trùng khớp với kết quả suy luận của LLM.
       * `status == HypothesisStatus.ACTIVE`.
       * `len(falsification_criteria) >= 2`.
     - *Xác nhận*: Test fail đỏ.
  2. **Bước 2.2 (Thực thi Logic tại `autonomous.py` - GREEN)**:
     - Sửa hàm `_hypothesis_agent` trong `src/brain_research/graph/autonomous.py`:
       * Sử dụng LLM Client từ runtime settings để hoàn thiện structured JSON.
       * Nếu LLM gặp lỗi mạng/timeout, fallback an toàn sang heuristic `extract_economic_hypothesis` nhưng vẫn sinh contract để đảm bảo `has_falsifiable_contract = True`.
     - *Xác nhận*: Test pass xanh.
- **Dependency**: Hoàn thành Pha 1.
- **Tiêu chí nghiệm thu**: `uv run pytest tests/unit/test_llm_hypothesis_formulation.py -k test_hypothesis_agent -q` pass 100%.
- **Rollback condition**: Hoàn tác các sửa đổi trong `autonomous.py` nếu logic đồ thị bị gián đoạn.

---

### Pha 3: Chuẩn hóa Handoff & Loại bỏ Hardcode tại `service.py`
- **Mục tiêu**: Xóa bỏ các đoạn nối chuỗi `THEME_TEMPLATES` cũ tại `service.py`, đảm bảo tính thuần nhất của dữ liệu khi khởi tạo gói nghiên cứu.
- **Nhiệm vụ cụ thể**:
  1. **Bước 3.1 (Sửa đổi `service.py`)**:
     - Tại `AutonomousRunService._build_research_packet`: Không tự động gán câu tĩnh `Find a bounded cross-sectional signal exploiting...`. Để trường `hypothesis` mang giá trị chủ đề nghiên cứu cấp cao hoặc None để `_hypothesis_agent` định hình.
     - Đảm bảo `ResearchPacketBuilder` luôn gắn `contract` mặc định với `falsification_criteria` tối thiểu từ policy limits.
  2. **Bước 3.2 (Kiểm tra Handoff sang `planner_agent` và `expression_agent`)**:
     - Đảm bảo `planner_agent` nhận đúng `current_hypothesis.statement` và `current_hypothesis.target_proxies` mới.
- **Dependency**: Hoàn thành Pha 2.
- **Tiêu chí nghiệm thu**: `uv run pytest tests/unit -m "not slow" -q` đạt 100% không phát sinh lỗi hồi quy.
- **Rollback condition**: Khôi phục `service.py`.

---

### Pha 4: Kiểm toán Thực tế Đầu-Cuối trên Langfuse (End-to-End Live Verification)
- **Mục tiêu**: Chạy một chu trình nghiên cứu thực tế hoàn chỉnh và audit trace trực tiếp từ Langfuse API để đối soát.
- **Nhiệm vụ cụ thể**:
  1. **Bước 4.1 (Thực thi chu trình CLI)**:
     - Chạy: `uv run python main.py run --run-id verify-llm-hypothesis-01`.
  2. **Bước 4.2 (Audit đối soát trên Langfuse API)**:
     - Kéo dữ liệu observation của `hypothesis_agent`:
       * Kiểm tra xem đã xuất hiện span generation `llm:HypothesisFormulation` chưa.
       * Xác nhận `hypothesis_id != "hyp-dd5f88dff921"`.
       * Xác nhận `statement` mang ngữ nghĩa bài báo thật sự.
       * Xác nhận `hypothesis_status: "ACTIVE"`.
- **Dependency**: Hoàn thành Pha 1, 2, 3.
- **Tiêu chí nghiệm thu**: Báo cáo kiểm toán đối soát đạt 100% các tiêu chí trên.

---

## 3. Đánh giá Rủi ro & Biện pháp Giảm thiểu

| Rủi ro tiềm ẩn | Mức độ | Biện pháp giảm thiểu |
| :--- | :---: | :--- |
| LLM Proxy bị quá tải hoặc phản hồi chậm ở bước sinh giả thuyết | Trung bình | Đặt timeout riêng (30s) và giới hạn retry = 2; nếu thất bại, kích hoạt heuristic fallback từ bài báo arXiv thay vì crash workflow. |
| Schema JSON bị sai lệch do LLM sinh thiếu trường | Thấp | Sử dụng `StrictModel` Pydantic với các giá trị mặc định hợp lý cho `expected_direction` và `holding_horizon_days`. |
| Tăng thêm chi phí token cho mỗi chu trình | Thấp | Giới hạn prompt ngữ cảnh của bước giả thuyết trong khoảng 1,500 tokens bằng cách chỉ đưa tiêu đề và tóm tắt tinh giản của bài báo. |
