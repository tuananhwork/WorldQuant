# Kế hoạch Khắc phục Prompt/Context LLM & Data Flow (Iteration 1)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-17  
**Mục tiêu:** Sửa đổi triệt để các lỗi đứt gãy luồng dữ liệu (data-flow disconnection), vi phạm `LLM_PROMPT_RULES.md` (hardcode magic numbers, prescriptive directives), và lệch pha trạng thái (silent queue pop state mismatch) giữa các LLM node (`hypothesis_agent`, `expression_agent`, `generation.py`).  
**Nguồn tham chiếu:**
- `docs/reports/iter1_audit_report.md`
- `docs/specs/prompt_context_audit_run1.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

**Giả định (Assumptions):**
- Giữ nguyên kiến trúc LangGraph và giao thức hợp đồng GraphState.
- Các sửa đổi chỉ tập trung vào luồng dữ liệu context, prompt compiler, và logic điều phối node LLM mà không ảnh hưởng đến API WorldQuant Brain.

**Người/Agent thực hiện:** Implementation Agent

---

## 1. Phạm vi Sửa đổi (Scope)

### 1.1 Khôi phục Luồng `research → hypothesis → generation` tại `hypothesis_nodes.py`
- Lỗi: Khi `ResearchOpportunityEngine` tạo ra seed hypothesis, logic `if opportunity_seed_hypothesis is None` bỏ qua hoàn toàn LLM formulation call. Bài báo nghiên cứu khoa học từ `ResearchPacket` bị văng khỏi context.
- Giải pháp: Đảm bảo `hypothesis_agent` luôn sử dụng cả bài báo học thuật từ `ResearchPacket` lẫn seed opportunity để gọi LLM formulation, tạo ra giả thuyết vừa mang cơ chế kinh tế từ bài báo vừa được grounding theo danh mục trường dữ liệu.

### 1.2 Chuẩn hóa Prompt Tuân thủ `LLM_PROMPT_RULES.md` tại `generation.py` & `expression_nodes.py`
- Lỗi 1 (Magic Numbers): System prompt tại `generation.py` hardcode `target Sharpe >= 1.25`, `target Fitness >= 1.00`, `target Turnover <= 0.70`.
- Giải pháp 1: Tiêm động các ngưỡng từ `policy` (Sharpe, Turnover, Fitness) vào prompt thông qua `EvaluationPolicy`.
- Lỗi 2 (Prescriptive Remediation): System prompt bắt buộc dùng `ts_decay_linear` và `group_neutralize`.
- Giải pháp 2: Xóa bỏ mọi chỉ thị ép buộc tên toán tử cụ thể. Chuyển thành hướng dẫn đánh đổi định lượng tổng quát (objective trade-off cues).

### 1.3 Khắc phục Silent Queue Pop & State Mismatch tại `expression_nodes.py`
- Lỗi: Khi `hypothesis_queue` bị pop ngầm trong vòng lặp recovery của `_expression_agent`, Graph State (`current_hypothesis`, `hypothesis_id`, `plan_id`) không được cập nhật tương ứng, gây lệch pha giữa metadata trace và prompt gửi cho LLM.
- Giải pháp: Khi pop `hypothesis_queue`, phải cập nhật đồng bộ toàn bộ Graph State (`current_hypothesis`, `hypothesis_id`, `plan_id`, `context_snapshot_hash`) để metadata và prompt luôn 100% khớp nhau.

---

## 2. Tiêu chí Chấp nhận (Acceptance Criteria) & Kiểm thử

1. `hypothesis_agent` thực hiện gọi LLM để chuyển hóa `ResearchPacket` thành `CanonicalHypothesisCard`.
2. System prompt trong `generation.py` không chứa magic numbers `1.25`, `1.00`, `0.70` mà sử dụng giá trị động từ `policy`.
3. System prompt không ép buộc bọc `ts_decay_linear` hay `group_neutralize`.
4. Khi `hypothesis_queue` thay đổi, `state["current_hypothesis"]` và metadata liên quan được cập nhật chính xác.
5. Tất cả unit tests liên quan pass 100% (`uv run pytest tests/unit -m "not slow" -q`).

---

## 3. Kế hoạch Hoàn tác (Rollback / Stop Conditions)

Nếu bất kỳ test case nào thất bại hoặc phát sinh lỗi cú pháp graph state, revert các commit tương ứng và giữ trạng thái an toàn của hệ thống.
