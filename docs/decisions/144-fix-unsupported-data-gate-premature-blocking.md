# Quyết định Kiến trúc 144: Khắc Phục Triệt Để Lỗi Ngắt Sớm Toàn Phiên Chạy Trước Bước Simulate (EARLY_UNSUPPORTED_DATA_GATE_NO_FALLBACK)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-30  
**Tác giả / Agent:** Principal Quantitative Architect & Research Engineer  
**Mục tiêu:** Khắc phục triệt để lỗi ngắt sớm toàn bộ phiên chạy trước bước simulate (`status: BLOCKED`, `experiment_count: 0`) phát hiện qua kiểm toán thực tế 2 Trace mới nhất:
- Trace 1: `ad6b796aea4e7fb84a80837b7697444e` (`run-0ea4380b-c5d5-4769-8d3e-54ffbf83d634`)
- Trace 2: `52bffb299494747ed9e06aa3b366dd3d` (`run-f53c587b-abb7-4cdd-94cd-d27303fc57c2`)

**Nguồn tham chiếu:**
- `docs/plans/2026-09-30-fix-unsupported-data-gate-premature-blocking.md`
- `tests/unit/test_unsupported_data_gate_adr144.py`

**Phạm vi tác động:**
- `src/brain_research/graph/nodes/planning_nodes.py`
- `src/brain_research/graph/nodes/expression_nodes.py`
- `tests/unit/test_unsupported_data_gate_adr144.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Khi người dùng chạy vòng lặp nghiên cứu tự hành (`iteration-1`), hệ thống liên tục dừng ngay lập tức tại `planner_agent` / `expression_agent` trước khi bước chân vào mô phỏng (`browser_simulate`), trả về `final_status: BLOCKED` và `experiment_count: 0`.
Kiểm toán dữ liệu JSON chi tiết của 2 Trace `ad6b796a` và `52bffb29` xác định chính xác cơ chế gây lỗi:
1. `hypothesis_agent` sinh giả thuyết chứa các thuật ngữ phức tạp (như `dark pool volume share`, `option-implied tail skew`). Khi qua `FieldIntentMapper.map`, 1-2 intent phụ không có trường catalog khớp tuyệt đối, khiến `intent_map.status` bị gán là `UNSUPPORTED`.
2. Trong `planning_nodes.py:187`, nhánh `elif intent_map.status == IntentMapStatus.UNSUPPORTED and total_intents_count > 0: is_unsupported = True` lập tức phán quyết cả giả thuyết là `UNSUPPORTED`, bất chấp việc giả thuyết vẫn có các intent chính khả thi.
3. Khi hàng đợi `hypothesis_queue` cạn, `planner_agent` phát sinh sự kiện `EARLY_UNSUPPORTED_DATA_GATE_NO_FALLBACK`, gán cứng `status = RunStatus.BLOCKED.value` và kết thúc sớm run.
4. `expression_agent` nhận `status: BLOCKED`, trả về ứng viên rỗng `PENDING_GENERATION` với `field_gate_status: PARTIAL`, sau đó nhảy cóc qua `static_validate`, `dedupe` và dừng vĩnh viễn tại `persist_memory`.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Chuẩn Hóa Đánh Giá Tính Khả Thi trong `planner_agent` (`planning_nodes.py`):**
   - Giả thuyết chỉ bị coi là `is_unsupported = True` khi **100% intents không map được** hoặc **không có bất kỳ intent nào đạt `MappingKind.DIRECT` hay `MappingKind.APPROVED_PROXY`**.
   - Nếu vẫn còn ít nhất 1 intent hợp lệ được catalog hỗ trợ, giả thuyết hoàn toàn khả thi và tiếp tục được lập kế hoạch mô phỏng (`is_unsupported = False`).
   - Xóa bỏ điều kiện ép cứng `elif intent_map.status == IntentMapStatus.UNSUPPORTED and total_intents_count > 0: is_unsupported = True`.
2. **Loại Bỏ Hoàn Toàn Trạng Thái BLOCKED Toàn Phiên Chạy Khi Queue Cạn:**
   - Nếu thực sự 100% intents đều unsupported VÀ `hypothesis_queue` cạn:
     Tuyệt đối không gán `output["status"] = RunStatus.BLOCKED.value`.
     Thay vào đó, gán `output["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value`, giữ `output["status"] = RunStatus.RUNNING.value` để pipeline quay về `research_agent` sinh đề tài mới.
3. **Đồng Bộ Kiểm Tra Tại `expression_nodes.py`:**
   - Trong `expression_nodes.py` dòng 315: Chỉ kích hoạt cơ chế unsupported khi tất cả các intent trong `active_intent_map` đều không map được.

---

## 3. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

- Bộ test suite `tests/unit/test_unsupported_data_gate_adr144.py` đạt 100% PASS.
- `uv run ruff check src tests main.py` đạt chuẩn.
- `uv run python -m compileall -q src tests main.py` biên dịch thành công 100%.
