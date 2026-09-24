# Kế hoạch Triển khai: Khắc phục Toàn diện Logic Flow, State Machine và Không gian Tìm kiếm LLM

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-25  
**Mục tiêu:** Khắc phục triệt để 6 nhóm lỗi cốt lõi được phát hiện qua 2 báo cáo kiểm toán độc lập `audit-logic-flow-run-2be99db1.md` và `audit-llm-context-run-2be99db1.md`, tái lập khả năng chuyển đổi giả thuyết linh hoạt, giải phóng không gian tìm kiếm của LLM, phục hồi cơ chế tối ưu hóa Near-Pass (`optimize_agent`) và đảm bảo hệ thống sinh ra alpha đủ điều kiện submit lên WorldQuant Brain.  
**Nguồn tham chiếu:**
- `docs/reports/audit-logic-flow-run-2be99db1.md`
- `docs/reports/audit-llm-context-run-2be99db1.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- Quyết định kiến trúc: `docs/decisions/106-remediate-pipeline-logic-flow-and-llm-search-space.md`  
**Assumptions:**
- Hệ thống WorldQuant Brain Direct API hoạt động ổn định và xác thực cookie session hợp lệ.
- LLM Provider (`gemini-3.8-flash-high` qua cli-proxy) phản hồi đúng định dạng JSON contract.
- Việc chia task độc lập theo module cho các subagents implement không gây xung đột code.  
**Câu hỏi mở:**
- Tỷ lệ luân chuyển giữa Khai phá Giả thuyết mới (Exploration) và Tinh chỉnh Alpha Near-Pass (Exploitation) tối ưu là bao nhiêu để đạt 3 alpha submit nhanh nhất?  
**Tác giả / Agent:** Lead Orchestrator  
**Change log:** 2026-09-25 — Khởi tạo kế hoạch remediation dựa trên bằng chứng kiểm toán Run 2be99db1.

---

## 1. Phạm vi & Phân rã Nhiệm vụ (Work Breakdown Structure)

Kế hoạch remediation được chia thành 3 lát cắt độc lập theo module và nguyên nhân gốc rễ, phân công cho 3 subagents triển khai song song:

### Subagent 1: State Machine, Graph Routing & Process Lifecycle
- **Phạm vi file:**
  - `src/brain_research/graph/nodes/persistence_nodes.py`
  - `src/brain_research/graph/nodes/simulation_nodes.py`
  - `src/brain_research/graph/nodes/decision_nodes.py`
  - `src/brain_research/application/service.py`
- **Nhiệm vụ cụ thể:**
  1. **Khử lỗi ghi đè trạng thái PAUSED:** Tại `decision_nodes.py`, không gán `output["status"] = RunStatus.RUNNING.value` nếu trạng thái hiện tại là `PAUSED`, `BLOCKED` hoặc trạng thái kết thúc.
  2. **Vệ sinh dữ liệu khi Pause:** Tại `simulation_nodes.py`, khi gặp `RunPausedError`, xóa sạch `simulation` và `simulation_batch` tồn đọng để tránh `evaluate` chấm điểm lại kết quả cũ.
  3. **Ưu tiên kiểm tra PAUSED tại Router:** Tại `persistence_nodes.py` (`_route_after_simulation` và `_route_after_persist`), đưa kiểm tra `current.status == RunStatus.PAUSED` lên đầu để định tuyến ngay về `persist_memory` -> `END`.
  4. **Kiểm tra Pause tại Service Loop:** Tại `service.py`, kiểm tra `pause_control.is_paused()` trước mỗi iteration để dừng loop êm ái mà không cần đợi timeout API.
  5. **Mở khóa nhánh Near-Pass Optimization (`optimize_agent`):** Tại `decision_nodes.py`, bảo toàn thông tin `evaluation` và `simulation` khi ra quyết định Near-Pass để `_route_after_research_decision` kích hoạt được `optimize_agent`.

### Subagent 2: Circuit Breakers, Queue Hygiene & Hypothesis Diversification
- **Phạm vi file:**
  - `src/brain_research/graph/nodes/decision_nodes.py`
  - `src/brain_research/graph/nodes/persistence_nodes.py`
  - `src/brain_research/domain/research_memory.py`
- **Nhiệm vụ cụ thể:**
  1. **Chuyển đổi khóa đếm Rollback:** Tại `decision_nodes.py`, tính `curr_rollback_attempts` theo `hypothesis_id` hoặc `ast_structural_fingerprint` thay vì chuỗi `candidate_id`.
  2. **Cưỡng bức NEW_HYPOTHESIS khi kịch trần Rollback:** Khi `attempts >= adaptive_ceiling`, bắt buộc trả về `decision = NEW_HYPOTHESIS`, xóa sạch `candidate_queue` cũ và không cho phép fallback rút ứng viên cũ.
  3. **Phá vỡ bẫy lặp vô tận tại Persistence Router:** Tại `persistence_nodes.py` (`_route_after_persist`), đưa kiểm tra `decision_val in (NEW_HYPOTHESIS, MODIFY_HYPOTHESIS, ABANDON)` lên TRƯỚC điều kiện `candidate_queue`. Khi đổi giả thuyết, xả rỗng queue.
  4. **Cơ chế Field Stagnation Quarantine:** Tự động đưa các trường dữ liệu bị lặp thất bại qua 3 thế hệ vào danh sách cách ly (`quarantined_fields`), ép hệ thống khai phá trường mới.

### Subagent 3: Prompt Architecture, Context Synthesis & AST Rules
- **Phạm vi file:**
  - `src/brain_research/agents/alpha_agent.py`
  - `src/brain_research/graph/nodes/decision_nodes.py`
  - `src/brain_research/ast/validator.py`
- **Nhiệm vụ cụ thể:**
  1. **Tuân thủ triệt để LLM_PROMPT_RULES.md:** Xóa bỏ hoàn toàn ví dụ code mẫu `add(abs(denom), 0.001)` tại `alpha_agent.py:2025`. Thay thế bằng chỉ dẫn toán học trừu tượng `max(abs(x), eps)`.
  2. **Giải quyết xung đột AST ADDITIVE_ACCUMULATION_TRAP:** Điều chỉnh `validator.py` để không đếm các toán tử bù mẫu số an toàn vào bẫy cộng dồn, chấm dứt 54 vòng lặp SyntaxRepair vô nghĩa.
  3. **Nối lại luồng thông tin Analyze -> Decision:** Cập nhật chữ ký hàm `reflect_and_decide_strategy` nhận tham số `findings` và truyền `current.findings` từ `decision_nodes.py` vào prompt của Strategist LLM.
  4. **Thu gọn Ngữ cảnh Grouping Fields:** Cắt giảm danh sách 130+ trường `pv13_...` xuống 5-8 trường đại diện, cung cấp siêu dữ liệu kiểu và tần suất cập nhật cho thematic fields.
  5. **Bổ sung quy tắc toán học Fitness:** Đưa công thức sàn turnover 0.125 của WorldQuant Brain vào prompt để hướng dẫn LLM tối ưu hóa tỷ suất sinh lời (|Returns|), vượt ngưỡng Fitness 1.0.

---

## 2. Tiêu chí Nghiệm thu (Acceptance Criteria)

1. **State Machine:** Khi phát lệnh `pause`, hệ thống dừng ngay lập tức ở ranh giới iteration kế tiếp, không bị ghi đè thành RUNNING, không đánh giá lại dữ liệu cũ.
2. **Circuit Breaker:** Một giả thuyết không được phép mutate quá trần quy định (tối đa 5-7 lần). Khi chạm trần, hệ thống bắt buộc chuyển sang giả thuyết mới (`NEW_HYPOTHESIS`) và nạp Research Packet mới.
3. **Queue Flow:** `_route_after_persist` chuyển sang `research_agent` / `hypothesis_agent` đúng lúc, không bị kẹt vĩnh viễn ở `candidate_queue`.
4. **Near-Pass Optimization:** Các ứng viên có Sharpe >= 1.20 hoặc PnL > 1M USD được đưa vào `optimize_agent` để hiệu chỉnh decay/neutralization.
5. **Prompt Purity & Economy:** 0 lượt vi phạm công thức mẫu trong prompt, giảm token gọi LLM ít nhất 40%, 0 lượt lặp ping-pong giữa SyntaxRepair và AST Validator.
6. **Tests:** Toàn bộ test suite unit/integration vượt qua 100% (`uv run pytest tests/unit -m "not slow" -q`).
