# Kế hoạch sửa observability cho optimize_agent

- Status: Proposed
- Update date: 2026-09-25
- Objective: làm lộ tiến độ từng optimizer step/variant trong Langfuse khi node chứa các external simulation calls dài.
- Scope: tracing trong optimizer; không thay đổi thuật toán chọn variant hay policy routing.
- References:
  - src/brain_research/application/optimizer.py
  - src/brain_research/graph/nodes/decision_promotion.py
  - src/brain_research/application/tracing.py
- Assumptions: active Langfuse observation context có thể được kế thừa từ optimizer node; flush là best-effort.
- Acceptance criteria:
  1. Một optimize_agent dài phải có child observations cho optimizer step/variant.
  2. Mỗi child observation ghi candidate, step, variant index, status, duration/result.
  3. Progress updates không làm hỏng optimizer khi Langfuse unavailable.
  4. Existing optimizer behavior and tests remain unchanged.
- Risks: telemetry overhead; external calls vẫn tuần tự và không được thay đổi trong slice này.
- Rollback/stop conditions: nếu tracing exception làm ảnh hưởng simulation hoặc focused tests fail, bỏ instrumentation mới.
- Open questions: có cần streaming progress event riêng cho UI ngoài Langfuse không.
- Author/agent: DeepSeek Harness
- Change log: initial proposal.
