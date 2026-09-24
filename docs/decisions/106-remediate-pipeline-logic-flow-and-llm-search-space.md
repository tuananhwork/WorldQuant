# Quyết định Kiến trúc 106: Tái thiết Kế Luồng Điều phối Logic, Cơ chế Ngắt mạch và Không gian Tìm kiếm LLM

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-25  
**Tác giả / Agent:** Lead Orchestrator  
**Mục tiêu:** Khắc phục triệt để bẫy lặp vô tận (Infinite Refinement Trap), sửa lỗi ghi đè trạng thái PAUSED, phục hồi nhánh tối ưu hóa Near-Pass, bảo đảm tính độc lập của Research giữa các iteration và chuẩn hóa kiến trúc Prompt LLM theo `LLM_PROMPT_RULES.md`.  
**Nguồn tham chiếu:**
- `docs/reports/audit-logic-flow-run-2be99db1.md`
- `docs/reports/audit-llm-context-run-2be99db1.md`
- `docs/plans/2026-09-25-remediation-pipeline-logic-flow-and-llm-search-space.md`  
**Phạm vi tác động:**
- `src/brain_research/graph/nodes/persistence_nodes.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/graph/nodes/simulation_nodes.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/ast/validator.py`
- `src/brain_research/application/service.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua đợt kiểm toán độc lập trên Run thực tế `run-2be99db1` (17 iterations, 67 candidates, 1h16m), hệ thống bộc lộ 6 điểm nghẽn nghiêm trọng:
1. **Infinite Refinement Trap:** Toàn bộ 16 vòng lặp đều bị kẹt cứng ở 1 giả thuyết (`hyp-12fb493c`), 1 cơ hội (`opp-macro_cr-254257`), liên tục sinh biến thể quanh trường `operating_profit_before_depr_amort_min_guidance_qtr`.
2. **Circuit Breaker bị bypass:** Bộ đếm rollback attempts bị gắn theo chuỗi `candidate_id` thay vì `hypothesis_id`, khiến mỗi khi sinh candidate mới có Sharpe cao, trần rollback lại reset về 0, vô hiệu hóa hoàn toàn cơ chế ngắt mạch.
3. **State Overwrite bug:** Khi người vận hành phát lệnh `pause`, `decision_nodes.py` ghi đè cứng `status = RUNNING`, ép hệ thống tiếp tục chạy ngầm và đánh giá lại dữ liệu cũ.
4. **Vùng code chết (Dead Code):** Node `optimize_agent` (Near-Pass Optimization) bị bypass 100% vì `decision_nodes.py` xóa sạch `evaluation` trước khi đánh giá conditional edge.
5. **Đứt gãy Analyze -> Decision:** Kết luận của node `analyze` không được truyền vào cho Strategist LLM, dẫn đến Strategist bị mù trước các cảnh báo về trường dữ liệu guidance thưa thớt.
6. **Xung đột Prompt và AST:** Prompt hardcode mẫu `add(abs(denom), 0.001)` xung đột với luật cấm `ADDITIVE_ACCUMULATION_TRAP` của AST, gây ra 54 vòng lặp SyntaxRepair vô nghĩa tốn 68k tokens.

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Chuẩn hóa State Machine & Router Priority:**
   - Trạng thái dừng (`PAUSED`, `BLOCKED`, `FAILED`) được bảo toàn tuyệt đối, không node nào được phép ghi đè thành `RUNNING`.
   - Tại `_route_after_persist`, kiểm tra quyết định đổi giả thuyết (`NEW_HYPOTHESIS`, `ABANDON`) được ưu tiên thực thi trước kiểm tra `candidate_queue`. Khi đổi giả thuyết, toàn bộ queue cũ sẽ được thanh trừng.
2. **Tái cấu trúc Circuit Breaker:**
   - Bộ đếm `peak_candidate_rollback_attempts` được neo theo `hypothesis_id` hoặc `ast_structural_fingerprint`. Áp đặt trần cứng (Hard Ceiling): tối đa 6 lần rollback cho cùng một giả thuyết. Khi chạm trần, bắt buộc chuyển đổi giả thuyết mới và cấm fallback rút queue cũ.
3. **Mở khóa nhánh Near-Pass Optimization:**
   - Giữ nguyên thông tin `evaluation` và `simulation` trong state khi ra quyết định Near-Pass để `_route_after_research_decision` chuyển ứng viên xuất sắc (Sharpe >= 1.20, PnL > 1M) sang `optimize_agent` tinh chỉnh tham số decay và neutralization.
4. **Đồng bộ Thông tin & Khử Thiên kiến Prompt:**
   - Nối thông tin từ `current.findings` vào prompt của Strategist LLM.
   - Xóa bỏ mọi ví dụ code cụ thể trong prompt theo đúng `LLM_PROMPT_RULES.md`.
   - Cập nhật AST Validator để loại trừ phép bù mẫu số khỏi bẫy cộng dồn.
   - Bổ sung công thức sàn turnover WorldQuant (0.125) vào prompt để định hướng LLM gia tăng tỷ suất sinh lời (|Returns|), vượt rào cản Fitness 1.0.

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Chu trình nghiên cứu giữa các vòng lặp trở nên độc lập và liên tục khai phá các chân trời giả thuyết mới.
  - Loại bỏ hoàn toàn lãng phí token (giảm > 40% token, xóa 54 cuộc gọi sửa cú pháp).
  - Phục hồi khả năng dừng khẩn cấp và tạm dừng êm ái của hệ thống.
  - Tăng đáng kể khả năng tạo ra alpha nộp thành công lên WorldQuant Brain.
- **Rủi ro & Biện pháp phòng vệ:**
  - *Rủi ro:* Đổi giả thuyết quá nhanh làm mất cơ hội tối ưu alpha tiềm năng.
  - *Phòng vệ:* Chỉ đổi giả thuyết sau khi đã khai thác hết hạn ngạch rollback thích ứng (tối đa 5-7 lần tùy điểm Sharpe) và sau khi đã qua nhánh Near-Pass Optimization.

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

- Kiểm thử đơn vị (Unit Tests) cho State Router, Circuit Breaker và Prompt Assembly vượt qua 100%.
- Kiểm thử tích hợp chạy thử 3-5 iterations mô phỏng xác nhận hệ thống đổi hypothesis thành công và pause hoạt động chuẩn xác.
- Runtime Verification thực tế với WorldQuant Brain xác nhận alpha được tối ưu và submit thành công.
