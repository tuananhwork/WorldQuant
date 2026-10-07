# Quyết định Kiến trúc 192: Đồng Bộ Cấu Hình Mô Phỏng Giữa Optimizer và Robustness (Synchronize Robustness Simulation Settings with Optimizer)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** Lead Quantitative Architect & Runtime Specialist  
**Mục tiêu:** Đồng bộ hóa thiết lập mô phỏng (simulation settings) khi đưa ứng viên từ optimize_agent sang robustness_agent; kế thừa chính xác truncation=0.05 và decay=0 của ứng viên tối ưu, triệt tiêu hoàn toàn lỗi CONCENTRATED_WEIGHT và hiện tượng làm mượt kép (Double Decay) làm sụp đổ 100% cấu hình kiểm định độ bền vững.  

**Nguồn tham chiếu:**  
- docs/dev_rules/LLM_PROMPT_RULES.md  
- docs/decisions/08-single-point-smoothing-and-neutralization-hygiene.md  
- docs/decisions/185-passed-candidate-promotion-priority-and-robustness-pass-rate-parity.md  
- docs/decisions/186-activate-alpha-optimizer-for-is-passed-candidates.md  
- Trace Langfuse: ad6cfca7c478bf220beb0fc859764e66  

**Phạm vi tác động:**  
- src/brain_research/graph/nodes/decision_promotion.py  
- tests/unit/test_robustness_settings_sync_adr192.py  

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong trace ad6cfca7c478bf220beb0fc859764e66:
1. Ứng viên sau khi tối ưu hóa qua optimize_agent (candidate-pkt-ae9f31e847ef-1-9c04c7-opt-s1v0) đạt thành tích xuất sắc: Sharpe 1.62, Fitness 0.95, Drawdown 5.94%, PnL $6.33M.
2. Thành tích này đạt được là nhờ cấu hình mô phỏng tối ưu của Optimizer: decay=0, truncation=0.05, neutralization=SUBINDUSTRY, pasteurization=ON.
3. Tuy nhiên, khi chuyển sang robustness_agent, mã nguồn tại dòng 443 của decision_promotion.py lại lấy:
   settings = current.simulation_settings (cấu hình mặc định ban đầu: truncation=0.08, decay=5 hoặc 10).
4. Hậu quả kép nghiêm trọng:
   - Lỗi CONCENTRATED_WEIGHT: Do truncation bị nới lỏng từ 0.05 lên 0.08.
   - Lỗi DOUBLE DECAY (Làm mượt kép): Biểu thức đã có ts_decay_linear trong AST, nhưng sàn lại áp thêm decay=5 hoặc 10 làm trễ tín hiệu, khiến toàn bộ 6 cấu hình kiểm định độ bền vững đều fail (Pass Rate 0%, Sharpe sụt về 0.15 - 0.60).
   - Toàn bộ 11 phút kiểm định bị lãng phí vô ích và alpha bị chặn không thể nộp.

## 2. Quyết định Kiến trúc (Architectural Decision)

1. Khi candidate được tối ưu hóa thành công bởi optimizer_agent (hoặc mang theo settings trong simulation/candidate), robustness_agent BẮT BUỘC ưu tiên sử dụng cấu hình mô phỏng thực tế của ứng viên đó (effective_settings):
   - Lấy settings từ best_simulation.settings hoặc current.simulation.settings thay vì fallback về current.simulation_settings mặc định cũ.
   - Nếu biểu thức candidate đã chứa ts_decay_linear ở tầng AST, cưỡng chế decay=0 ở simulation settings để tránh Double Decay.
   - Bảo toàn truncation tối ưu (ví dụ 0.05) để bảo vệ rào chắn CONCENTRATED_WEIGHT của sàn WorldQuant Brain.

## 3. Tiêu chí Nghiệm thu & Kiểm chứng (Acceptance Criteria & Verification)

1. Unit Test TDD: Chứng minh khi robustness_agent chạy trên candidate có simulation settings tối ưu (decay=0, truncation=0.05), các SimulationRequest của robustness kế thừa đúng 100% settings này.
2. Linter & Type Checker: uv run ruff check src tests main.py đạt 0 lỗi.