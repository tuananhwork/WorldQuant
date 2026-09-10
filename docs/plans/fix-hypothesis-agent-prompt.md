# Kế hoạch sửa prompt và vòng đời hypothesis_agent

**Trạng thái:** PROPOSED
**Ngày cập nhật:** 2026-09-10
**Mục tiêu:** Loại bỏ các điểm lệch prompt và vòng đời phát hiện qua ba Langfuse traces, đồng thời giữ ngữ nghĩa hypothesis nhất quán với research packet và policy đang hoạt động.
**Nguồn tham chiếu:** docs/dev_rules/AI_DOCUMENT_RULES.md; docs/dev_rules/LLM_PROMPT_RULES.md; ba Langfuse trace được nêu trong yêu cầu; src/brain_research/agents/alpha_agent.py.
**Người/agent tạo:** delegated audit agent
**Câu hỏi mở:** Cần xác minh qua integration trace mới liệu pivot workflow riêng đã wiring đầy đủ hay chưa.
**Change log:** 2026-09-10 — Tạo kế hoạch sửa prompt, consistency, idempotency và schema validation theo audit traces.

## Phạm vi
- Chuẩn hóa system prompt HypothesisFormulation và loại bỏ branching ngầm.
- Truyền ngưỡng từ EvaluationPolicy thay cho yêu cầu LLM tự đặt magic numbers.
- Loại bỏ số liệu backtest khỏi paper context trước khi gửi LLM.
- Bảo toàn packet_hypothesis làm cơ sở; chỉ cho phép refine có kiểm tra độ lệch.
- Loại bỏ danh sách archetype bắt buộc khỏi prompt sinh FASTEXPR.
- Bảo đảm hypothesis generation idempotent trong cùng packet.
- Giới hạn SynthesisReflection.tags tối đa sáu phần tử sau parse.

## Giả định
- EvaluationPolicy có thể cung cấp các ngưỡng hiệu lực tại thời điểm xây prompt.
- Research packet là nguồn sự thật ban đầu; pivot hoàn toàn phải đi qua luồng pivot có chủ đích.
- Số liệu hiệu suất trong paper abstract chỉ là context nghiên cứu, không phải policy.
- Validation hậu xử lý có thể truncate tags mà không làm mất thông tin cốt lõi.

## Phụ thuộc
- Context compiler/generation prompt builders.
- HypothesisFormulation và SynthesisReflection models.
- LangGraph state/checkpoint dùng để nhận diện packet đã xử lý.

## Contract và tiêu chí nghiệm thu
1. Prompt HypothesisFormulation dùng một template canonical, không thay đổi giữa chủ đề; chỉ thay đổi dữ liệu động.
2. Falsification thresholds xuất phát từ policy hoặc bị bỏ khỏi output chuẩn; không còn yêu cầu LLM tự chọn số.
3. Paper context được lọc các metric backtest numeric anchors trước khi inject.
4. Với packet có packet_hypothesis, output statement phải giữ cùng cơ chế; đổi cơ chế phải bị từ chối hoặc đánh dấu để luồng pivot xử lý riêng.
5. Prompt FASTEXPR không còn numbered “5 Orthogonal Structural Archetypes”; guidance phải mở.
6. Một packet/hypothesis key chỉ tạo một kết quả hiệu lực trong một execution; retry trả lại kết quả đã có hoặc bỏ qua LLM call.
7. SynthesisReflection.tags sau parse luôn tối đa 6 tags, duy nhất và chuẩn hóa.
8. Ruff và compileall cho alpha_agent.py đều exit code 0.

## Rủi ro
- Truncate context có thể làm mất chi tiết paper; chỉ loại numeric performance, giữ mechanism.
- Strict packet consistency có thể loại một pivot hữu ích; pivot phải được biểu diễn bằng luồng hoặc metadata riêng.
- Idempotency key quá rộng hoặc quá hẹp có thể bỏ qua generation hợp lệ; dùng packet id cùng mode/context.
- Truncate tags làm mất nhãn phụ; giữ sáu tags đầu tiên sau dedupe.

## Điều kiện rollback / dừng
- Dừng nếu policy không có ngưỡng truy xuất được hoặc schema hiện tại không tương thích.
- Rollback nếu compile, tests hoặc trace contract cho thấy mất packet lineage, output không parse được, hoặc retry không còn idempotent.
- Không thay đổi persistence schema trong phạm vi này; migration cần plan riêng.

## Kế hoạch thực hiện
1. Đọc prompt builders và parser hiện hữu, xác định seam nhỏ nhất.
2. Sửa prompt/context và thêm validation/idempotency tại boundary hiện hữu.
3. Chạy ruff và compileall theo acceptance criteria, ghi nhận exit code.
4. Rà soát diff và báo cáo các giới hạn còn lại.
