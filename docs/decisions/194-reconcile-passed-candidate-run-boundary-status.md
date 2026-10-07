# Quyết định Kiến trúc 194: Hòa Giải Trạng Thái Biên Chạy Khi Có Ứng Viên Vượt Ngưỡng Đạt Chuẩn (Reconcile Passed Candidate at Run Boundary)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** Lead Quantitative Architect & Runtime Specialist  
**Mục tiêu:** Khắc phục lỗi tại run_boundary (service.py) khi đồ thị kết thúc vòng lặp với ứng viên đã PASS IS (Sharpe >= 1.25, Fitness >= 1.00, ví dụ Sharpe 1.76, Fitness 1.03) nhưng bị đánh dấu oan là FAILED do lỗi GRAPH_RETURNED_NON_TERMINAL; tự động hòa giải trạng thái thành COMPLETED_WITHOUT_SUBMISSION khi autonomous submit bị tắt.  

**Nguồn tham chiếu:**  
- docs/dev_rules/LLM_PROMPT_RULES.md  
- docs/decisions/185-passed-candidate-promotion-priority-and-robustness-pass-rate-parity.md  
- Trace Langfuse: 9c2305bf705470106bdd9595fe0a5b5f / run-14e781ce-270e-427d-a50c-00056ebc226c  

**Phạm vi tác động:**  
- src/brain_research/application/service.py  
- tests/unit/test_run_boundary_passed_candidate_adr194.py  

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong run run-14e781ce-270e-427d-a50c-00056ebc226c:
1. Ứng viên candidate-pkt-befa6389d9f4-3-df02b8-opt-s1v0-p-30to36 đã tối ưu hóa và đạt thành tích xuất sắc: Sharpe 1.76, Fitness 1.03, PnL $5.03M, Passed True (PASS TOÀN DIỆN IS 100%).
2. Quyết định nghiên cứu được xác lập là PROMOTE.
3. Tuy nhiên, khi kết thúc vòng lặp đồ thị LangGraph tại service.py dòng 758:
   - Trạng thái trạng thái đồ thị trả về là RUNNING.
   - service.py kiểm tra thấy chưa đạt max_budget_exps nên rơi xuống _finalize_incomplete_graph với lý do GRAPH_RETURNED_NON_TERMINAL.
   - Hàm này tự động ghi đè status = RunStatus.FAILED, biến một chu kỳ nghiên cứu vừa phát minh ra Alpha Pass IS thành một đợt chạy thất bại!

## 2. Quyết định Kiến trúc (Architectural Decision)

1. Tại service.py (dòng 766+):
   - Kiểm tra nếu trong experiments có bất kỳ ứng viên nào đạt evaluation.passed == True, HOẶC decision là PROMOTE, HOẶC submission_request/decision hợp lệ:
   - Hòa giải trạng thái thành RunStatus.COMPLETED_WITHOUT_SUBMISSION (hoặc COMPLETED nếu đã submit) thay vì FAILED.
   - Ghi nhận thành tích của candidate xuất sắc nhất vào terminal_summary.

## 3. Tiêu chí Nghiệm thu & Kiểm chứng (Acceptance Criteria & Verification)

1. Unit Test TDD: Chứng minh khi result_model có candidate đạt passed == True hoặc decision == PROMOTE, service hòa giải trạng thái thành COMPLETED_WITHOUT_SUBMISSION thay vì FAILED.
2. Linter & Type Checker: uv run ruff check src tests main.py đạt 0 lỗi.