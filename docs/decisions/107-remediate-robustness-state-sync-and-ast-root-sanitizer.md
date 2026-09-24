# Quyết định Kiến trúc 107: Đồng bộ Trạng thái Robustness Alpha, Chuẩn hóa Bóc tách AST Root Decay và Tăng cường Khả năng Phục hồi Lỗi Mạng LLM

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-25  
**Tác giả / Agent:** Lead Orchestrator  
**Mục tiêu:** Mở khóa việc thăng cấp và nộp bài cho các Alpha đã vượt qua kiểm định Robustness thực tế của WorldQuant Brain, sửa lỗi đệ quy phá hủy tham số decay trong `sanitize_ast_root_wrappers`, giải quyết nghẽn mạng do `ReadTimeout` và khắc phục lỗi gọi vector search trong `research_synthesis.py`.  
**Nguồn tham chiếu:**
- `docs/reports/audit-logic-flow-run-a6fd28bf.md`
- `docs/reports/audit-llm-context-run-a6fd28bf.md`
- `docs/plans/2026-09-25-remediation-cycle-2-robustness-state-and-optimizer-decay.md`  
**Phạm vi tác động:**
- `src/brain_research/graph/nodes/decision_promotion.py`
- `src/brain_research/graph/nodes/common.py`
- `src/brain_research/ast/transformations.py`
- `src/brain_research/graph/nodes/expression_nodes.py`
- `src/brain_research/config.py`
- `src/brain_research/application/research_synthesis.py`
- `src/brain_research/application/context_compiler.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Kiểm toán Chu kỳ 2 phát hiện một sự kiện đặc biệt nghiêm trọng:
1. **Đánh trượt oan 2 Alpha đã pass 100% WQ Checks:** Trong Iteration 6 của run `run-a6fd28bf`, `robustness_agent` đã mô phỏng thực tế 2 biến thể đạt chuẩn xuất sắc:
   - `0mXj17J8`: Sharpe 1.30, Fitness 1.11, Turnover 12.8%, PnL +$4.64M USD.
   - `d5bKNO6J`: Sharpe 1.38, Fitness 1.21, Turnover 12.7%, PnL +$4.84M USD.
   Cả 2 đều pass 100% tiêu chí sàn WorldQuant. Tuy nhiên do `_robustness_agent` không cập nhật biến thể pass vào state, `promotion_agent` đọc nhầm evaluation của ứng viên trượt cũ và đánh rớt.
2. **Lỗi đệ quy bóc tách decay:** `sanitize_ast_root_wrappers` bóc tách nhầm các hàm `ts_decay_linear` nội tầng trong biểu thức, lấy giá trị con bên phải đè lên `simulation_settings["decay"]`, phá hủy cấu trúc toán học Modeler chủ đích thiết kế.
3. **Bẫy `PAUSED` do ReadTimeout:** Khi proxy LLM gặp timeout, `expression_nodes.py` gán `status = PAUSED`, làm vòng lặp 1000 vòng dừng đột ngột ở vòng 13.
4. **Lỗi TypeError Vector Search:** `research_synthesis.py` truyền dư `catalog=cat` vào `search_vector_datafields`.

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Đồng bộ biến thể thắng cuộc từ Robustness sang Promotion:**
   - Khi `robustness_report.passed == True`, cập nhật trực tiếp `output["candidate"]`, `output["simulation"]`, `output["evaluation"]` bằng dữ liệu của biến thể đã pass để `promotion_agent` xét duyệt và chuyển tiếp sang nộp bài.
2. **Thu hẹp phạm vi Sanitizer AST chỉ ở Root Spine:**
   - `sanitize_ast_root_wrappers` chỉ bóc tách các toán tử bọc ở đỉnh cao nhất; tuyệt đối không đệ quy vào các biểu thức con bên trong `multiply`, `group_rank`, `signed_power`.
3. **Phân định dứt khoát Lỗi Mạng Tạm Thời khỏi Lệnh Tạm Dừng:**
   - `ReadTimeout` của LLM chỉ đánh dấu lỗi cho riêng candidate/iteration đó (`GENERATION_FAILED` hoặc retry), không gán `status = PAUSED` làm tắt toàn bộ vòng lặp lớn.
   - Nâng `llm_timeout_seconds = 120.0s` và giảm `llm_max_retries = 2` để bảo đảm thời gian suy luận cho `gemini-3.8-flash-high`.
4. **Chuẩn hóa API Vector Datafield & Bộ lọc Price Volume:**
   - Xóa tham số thừa `catalog=cat` tại `research_synthesis.py:512`.
   - Chuẩn hóa hàm `is_price` trong `context_compiler.py` để chỉ nhận trường giá thực sự.

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- Khôi phục trực tiếp dòng chảy từ `robustness_agent` sang `promotion_agent` -> `submit_preflight` -> `browser_submit`.
- Bảo toàn trọn vẹn tham số `decay` do LLM thiết kế để kiểm soát turnover.
- Giúp hệ thống duy trì tính liên tục của vòng lặp 1000 iterations mà không bị dừng oan.
