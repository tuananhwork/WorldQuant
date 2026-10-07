# Quyết định Kiến trúc 193: Triệt Tiêu Vòng Lặp Vô Hạn Ghost Robustness Loop Khi Ứng Viên Đã Đạt Chuẩn Robustness (Break Infinite Ghost Robustness Loop and Persist Robust State)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** Lead Quantitative Architect & Runtime Specialist  
**Mục tiêu:** Triệt tiêu hoàn toàn vòng lặp vô hạn (Infinite Ghost Loop: research_agent -> research_manager -> robustness_agent -> persist_memory) sinh ra hàng trăm observations rác mà không có mô phỏng nào; bảo toàn trạng thái robustness_report đã kiểm định của ứng viên, ngăn chặn việc tái phân bổ RUN_ROBUSTNESS cho ứng viên đã ROBUST/FRAGILE, và ngăn chặn router chuyển hướng sang robustness_agent khi candidate là PENDING_GENERATION.  

**Nguồn tham chiếu:**  
- docs/dev_rules/LLM_PROMPT_RULES.md  
- docs/decisions/166-fix-ghost-robustness-loop.md  
- docs/decisions/191-compact-robustness-telemetry-subspans.md  
- docs/decisions/192-synchronize-robustness-simulation-settings-with-optimizer.md  
- Trace Langfuse: de6510be07d1a65828670925dc2b8046  

**Phạm vi tác động:**  
- src/brain_research/application/manager.py  
- src/brain_research/graph/nodes/persistence_nodes.py  
- src/brain_research/graph/nodes/decision_nodes.py  
- tests/unit/test_ghost_robustness_loop_adr193.py  

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong trace de6510be07d1a65828670925dc2b8046:
1. Ứng viên candidatepk-refine-4ee8466e-opt-s1v1 đã đạt Sharpe 1.96, Fitness 1.22 (Pass IS) và vượt qua bài test độ bền vững với trạng thái ROBUST (Passed True, pass_rate 100%).
2. Tuy nhiên, sau khi submit_preflight kết thúc với trạng thái POLICY_DISABLED (do autonomous submit bị tắt theo config an toàn), vòng lặp rơi vào bẫy vô tận:
   - decision_nodes.py xóa trắng robustness_report = None khi chuyển trạng thái sang NEW_HYPOTHESIS.
   - Ở vòng lặp tiếp theo, research_manager thấy experiments[-1] đã Pass IS, nhưng latest_robustness trong state bị None! Do đó research_manager lại liên tục phân bổ RUN_ROBUSTNESS.
   - Khi chuyển sang router _route_after_manager trong persistence_nodes.py, vì candidate trong state là candidate-pending-... với expression='PENDING_GENERATION' (một chuỗi truthy!), router chuyển hướng sang robustness_agent.
   - robustness_agent phát hiện expression=='PENDING_GENERATION' nên bỏ qua (ROBUSTNESS_SKIPPED), rồi chuyển xuống persist_memory.
   - persist_memory thấy không còn candidate nào trong queue nên chuyển về research_agent.
   - Vòng lặp này lặp lại 50 lần liên tiếp (hơn 300 observations rác sinh ra trong vài phút mà KHÔNG CÓ THỬ NGHIỆM HAY MÔ PHỎNG NÀO).

## 2. Quyết định Kiến trúc (Architectural Decision)

1. Tại research_manager.allocate (src/brain_research/application/manager.py):
   - Tra cứu báo cáo robustness từ lịch sử audit trail hoặc memory experiments nếu latest_robustness bị None trong state.
   - Nếu ứng viên đã được kiểm định (ROBUST, FRAGILE, FAILED, hoặc đã chuyển sang giai đoạn promotion/submit), tuyệt đối KHÔNG phân bổ lại RUN_ROBUSTNESS.
2. Tại _route_after_manager (src/brain_research/graph/nodes/persistence_nodes.py):
   - Chỉ chuyển hướng sang robustness_agent khi candidate là ứng viên thực thụ: expression != 'PENDING_GENERATION' và expression không bắt đầu bằng 'PENDING_'.
   - Nếu candidate là ghost/pending, chuyển hướng sang hypothesis_agent để sinh giả thuyết mới thay vì lao vào vòng lặp rỗng.
3. Tại _route_after_persist (src/brain_research/graph/nodes/persistence_nodes.py):
   - Khi iteration hiện tại đã hoàn tất đánh giá và nộp bài (hoặc hoàn tất không nộp bài do policy disabled), kết thúc đợt chạy (END) nếu đã đạt giới hạn iterations yêu cầu.

## 3. Tiêu chí Nghiệm thu & Kiểm chứng (Acceptance Criteria & Verification)

1. Unit Test TDD: Chứng minh khi candidate là ghost/pending ('PENDING_GENERATION'), _route_after_manager không chuyển hướng sang robustness_agent.
2. Unit Test TDD: Chứng minh ResearchManager không phân bổ RUN_ROBUSTNESS khi ứng viên trong experiments đã được kiểm định trước đó.
3. Linter & Type Checker: uv run ruff check src tests main.py đạt 0 lỗi.