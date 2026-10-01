# Kế hoạch Khắc phục Triệt để Lỗi Ngắt Chạy Trước Bước Simulate (EARLY_UNSUPPORTED_DATA_GATE_NO_FALLBACK)

- **Trạng thái:** PROPOSED
- **Ngày cập nhật:** 2026-09-30
- **Tác giả / Agent:** Principal Quantitative Architect & Research Engineer
- **Mục tiêu:** Khắc phục triệt để lỗi ngắt sớm toàn bộ phiên chạy trước bước simulate (`status: BLOCKED`, `experiment_count: 0`) được phát hiện qua phân tích thực tế 2 Trace mới nhất:
  - Trace 1: `ad6b796aea4e7fb84a80837b7697444e` (`run-0ea4380b-c5d5-4769-8d3e-54ffbf83d634`)
  - Trace 2: `52bffb299494747ed9e06aa3b366dd3d` (`run-f53c587b-abb7-4cdd-94cd-d27303fc57c2`)
- **Nguyên nhân gốc rễ đã xác định chính xác từ Trace:**
  1. Trong `planning_nodes.py:182-192`, điều kiện `is_unsupported` kiểm tra quá khắt khe: chỉ cần **1 intent phụ** không có trường trực tiếp trong catalog, `intent_map.status` bị gán là `UNSUPPORTED`, và nhánh `elif intent_map.status == IntentMapStatus.UNSUPPORTED and total_intents_count > 0: is_unsupported = True` lập tức phán quyết cả giả thuyết là `UNSUPPORTED`, bỏ qua việc giả thuyết vẫn có 2-3 intents chính hợp lệ.
  2. Tại dòng 250-268 trong `planning_nodes.py`, khi `is_unsupported = True` và hàng đợi `hypothesis_queue` cạn: `planner_agent` phát sinh sự kiện `EARLY_UNSUPPORTED_DATA_GATE_NO_FALLBACK`, gán cứng `output["status"] = RunStatus.BLOCKED.value` và kết thúc ngay tại `iteration-1`.
  3. Khi nhận `status: BLOCKED`, `expression_agent` chỉ trả về candidate rỗng `PENDING_GENERATION`, sau đó nhảy cóc qua `static_validate`, `dedupe` và dừng vĩnh viễn tại `persist_memory` mà không bao giờ thực hiện mô phỏng.
- **Nguồn tham chiếu:**
  - Trace ID: `ad6b796aea4e7fb84a80837b7697444e`, `52bffb299494747ed9e06aa3b366dd3d`
  - `src/brain_research/graph/nodes/planning_nodes.py`
  - `src/brain_research/graph/nodes/expression_nodes.py`
  - `src/brain_research/application/pipeline_contracts.py`
- **Giải pháp:**
  1. Sửa điều kiện `is_unsupported` trong `planning_nodes.py`: Một giả thuyết chỉ bị coi là unsupported khi **100% intents không map được** hoặc không có bất kỳ binding nào đạt `DIRECT` hay `APPROVED_PROXY`. Nếu vẫn có ít nhất 1 intent hợp lệ, giả thuyết vẫn được phép tiếp tục lập kế hoạch (`is_unsupported = False`).
  2. Xóa bỏ việc gán `status = BLOCKED` khi queue cạn: Nếu thực sự 100% intents không map được và queue cạn, chuyển trạng thái sang `NEW_HYPOTHESIS` và giữ `status = RUNNING` để pipeline quay về `research_agent` sinh đề tài mới thay vì dừng run.
  3. Trong `expression_nodes.py:315`: Đồng bộ logic tương tự, chỉ pop hoặc đổi hypothesis khi toàn bộ các intent đều không thể map.
