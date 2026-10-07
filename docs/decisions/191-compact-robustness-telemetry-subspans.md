# Quyết định Kiến trúc 191: Bổ Sung Sub-Spans Cô Đọng Quan Sát Kiểm Định Độ Bền Vững (Compact Robustness Telemetry Sub-Spans)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** Lead Quantitative Architect & Observability Specialist  
**Mục tiêu:** Bổ sung các span con cô đọng thông tin (robustness:test:{idx}_{config_name}) bên trong node robustness_agent trên giao diện Langfuse UI mà không làm ô nhiễm (spam) trace, giúp người dùng theo dõi tiến trình thời gian thực của các bài kiểm định tham số (chạy từ 5 đến 15 phút) trên sàn WorldQuant Brain.  

**Nguồn tham chiếu:**  
- docs/dev_rules/LLM_PROMPT_RULES.md  
- docs/decisions/46-comprehensive-observability-enrichment-and-subspan-telemetry.md  
- docs/decisions/185-passed-candidate-promotion-priority-and-robustness-pass-rate-parity.md  
- Trace Langfuse: ad6cfca7c478bf220beb0fc859764e66 (Observation b8426a85f756be40)  

**Phạm vi tác động:**  
- src/brain_research/graph/nodes/decision_promotion.py  
- src/brain_research/application/robustness.py  
- tests/unit/test_robustness_subspan_telemetry_adr191.py  

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong trace ad6cfca7c478bf220beb0fc859764e66, observation b8426a85f756be40 (robustness_agent) chạy suốt 11 phút 02 giây (662.4 giây) để thực thi 6 bài mô phỏng kiểm định độ nhạy tham số (thay đổi lookback decay và neutralization sector).
Tuy nhiên, trên Langfuse UI, toàn bộ 11 phút chỉ hiển thị duy nhất 1 thanh span rỗng robustness_agent.
Người dùng hoàn toàn không thấy được tiến độ thời gian thực (đang test cấu hình nào, bài số mấy trong tổng số bao nhiêu bài, kết quả từng bài ra sao).
Người dùng yêu cầu: 'nhưng trên UI langfuse không nhìn thấy quá trình của robus. hãy bổ sung các span con cô đọng thông tin, không bổ sung tràn lan gây rác UI'.

## 2. Quyết định Kiến trúc (Architectural Decision)

1. Tên span cô đọng chuẩn mực: robustness:test:{idx}_{config_name}
2. Input Payload tối giản: test_index, total_tests, candidate_id, expression, settings.
3. Output Payload cô đọng: status, passed, sharpe, fitness, turnover, returns, rejection_reasons.
4. Anti-Spam: Chỉ sinh đúng 1 span con cho mỗi bài test mô phỏng thực tế (tối đa bằng configurations_tested), không sinh span lồng nhau vô nghĩa.

## 3. Tiêu chí Nghiệm thu & Kiểm chứng (Acceptance Criteria & Verification)

1. Unit Test TDD: Kiểm tra trace_span được gọi đúng tên danh pháp robustness:test:* khi robustness_agent chạy.
2. Linter & Type Checker: uv run ruff check src tests main.py đạt 0 lỗi.