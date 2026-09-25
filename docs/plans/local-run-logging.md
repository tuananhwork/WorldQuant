# Thiết kế log cục bộ theo lượt nghiên cứu

- Status: Approved for implementation
- Update date: 2026-09-26
- Objective: ghi lại đầy đủ state vào/ra của node và request/response LLM cho mỗi lượt nghiên cứu, độc lập với Langfuse.
- Scope: instrumentation tại `traced_graph_node`, `OpenAICompatibleClient.complete_json`, và vòng đời `trace_iteration`; mỗi iteration có một file trong `logs/` ở repository root.
- References: `src/brain_research/application/tracing.py`, `src/brain_research/application/llm.py`, `src/brain_research/graph/state.py`.
- Assumptions: trace ID Langfuse có thể chưa có hoặc Langfuse bị tắt; file vẫn cần correlation ID cục bộ.
- Decisions: JSONL; filename UTC timestamp + trace ID/correlation ID; ghi append/flush từng event; giữ nội dung nghiệp vụ và prompt raw, redaction credentials only; logs/ gitignored.
- Acceptance criteria: (1) mỗi lượt tạo một file; (2) log node full input và merged output state kể cả exception; (3) log đầy đủ prompt/messages, raw provider response và parsed output; (4) credentials/token/password/cookie được redact; (5) logging failure không làm hỏng research; (6) unit tests bao phủ serialization/redaction/lifecycle/node/LLM.
- Risks: log nhạy cảm, dung lượng lớn, state chứa object không JSON-native; cần serialize an toàn và hạn chế quyền file.
- Rollback/stop conditions: instrumentation không được làm đổi kết quả node/LLM; lỗi ghi file phải fail-open.
- Open questions: retention/rotation sẽ là vận hành thủ công ở phiên bản đầu.
- Author/agent: DeepSeek Harness
- Change log: thống nhất với người dùng, 2026-09-26.
