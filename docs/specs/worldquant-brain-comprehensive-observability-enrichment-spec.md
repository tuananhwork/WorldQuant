# Đặc tả Kỹ thuật: Nâng cấp Toàn diện Hệ thống Giám sát & Sub-Span Telemetry trên Langfuse (Comprehensive Observability & Sub-Span Telemetry Spec)

- **Trạng thái**: APPROVED / SẴN SÀNG TRIỂN KHAI
- **Ngày cập nhật**: 2026-09-08
- **Mục tiêu**: Nâng cấp toàn diện hệ thống observability trên Langfuse:
  1. Bổ sung quan sát chi tiết (enriched observation) tại `research_agent` để theo dõi minh bạch nguồn dữ liệu thu thập (arXiv, SEC, FRED), phân định rõ ràng `REAL_EXTERNAL_CITATION` vs `SYNTHETIC_FALLBACK`, và bắt trọn các tiêu chí bác bỏ, danh mục trường dữ liệu.
  2. Bổ sung các sub-span mới hoàn toàn cho các khâu quan trọng đang bị "gộp đen": `research:fetch_source` (cào dữ liệu), `fastexpr:ast_validation` (phân tích AST cú pháp), `dedupe:check` (kiểm tra trùng lặp & tương quan), `brain_api:post_simulation` & `brain_api:poll_simulation` (gọi API mô phỏng WorldQuant Brain), và `db:checkpoint_save` (lưu trữ trạng thái).
  3. Làm giàu nội dung Input / Output cho các node `planner_agent`, `research_decision`, `analyze` và bổ sung Langfuse Scores định lượng (`max_drawdown`, `margin`).
- **Tài liệu tham chiếu**:
  - `src/brain_research/application/tracing.py` (hệ thống observability, `LangfuseTracer`, decorator `traced_graph_node`)
  - `src/brain_research/agents/research_agent.py` & `src/brain_research/application/research.py` (thu thập và đóng gói dữ liệu nghiên cứu)
  - `src/brain_research/graph/autonomous.py` (định nghĩa các node trong workflow LangGraph)
  - `src/brain_research/adapters/browser.py` & `browser_agent.py` (tương tác trực tiếp với API WorldQuant Brain)
  - `docs/dev_rules/AI_DOCUMENT_RULES.md` & `docs/dev_rules/CLAUDE.md`
- **Giả định (Assumptions)**:
  - Hệ thống Langfuse đang hoạt động bình thường qua cấu hình môi trường (`LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`).
  - Mọi sub-span và enriched telemetry phải tuân thủ nghiêm ngặt tính an toàn (fail-safe) và bất biến (immutability): nếu Langfuse client ngắt kết nối hoặc gặp ngoại lệ, pipeline nghiên cứu alpha phải tiếp tục chạy trơn tru mà không làm gián đoạn luồng công việc.
  - Sub-span phải lồng đúng phân cấp (hierarchy) dưới observation của node cha mà không gây phân mảnh (fragmentation) hoặc tạo trace mồ côi.
- **Tiêu chí chấp nhận (Acceptance Criteria - AC)**:
  - **AC-01 (Research Observation & Sub-spans)**: Node `research_agent` ghi nhận đầy đủ `evidence_quality`, `fallback_reason`, `source_uris`, `target_categories`, `target_field_keywords`, `claims_count`. Mỗi lượt fetch nguồn tạo một sub-span `research:fetch_source` ghi nhận URI, status, latency và kích thước byte.
  - **AC-02 (Planner & Decision Observation)**: Node `planner_agent` ghi nhận `simulation_settings` (universe, delay, neutralization, decay, truncation), target universe/region. Node `research_decision` ghi nhận `decision`, `reason`, `candidate_queue_length`, `consecutive_jump_failures`.
  - **AC-03 (Data Fields & Prompt Telemetry)**: Node `expression_agent` và observation `llm:GeneratedAlphaBatch` ghi nhận danh sách chi tiết các data fields được hệ thống lựa chọn (`selected_prompt_fields`, `prompt_fields_count`) để đưa vào prompt truyền lên LLM.
  - **AC-04 (AST & Dedupe Sub-spans)**: Node `static_validate` tạo sub-span `fastexpr:ast_validation` (đo thời gian AST parse và semantic check); node `dedupe` tạo sub-span `dedupe:check` (fingerprint lookup).
  - **AC-04 (WorldQuant Brain API Sub-spans)**: Adapter mô phỏng tạo sub-spans `brain_api:submit_simulation` và `brain_api:poll_simulation` khi gửi lệnh và thăm dò tiến độ lên API sàn.
  - **AC-05 (Checkpoint Sub-span)**: Node `persist_memory` tạo sub-span `db:checkpoint_save`.
  - **AC-06 (Live Verification & Test Suite)**: 100% fast unit tests và live run nghiên cứu thực tế vượt qua thành công, xuất trace Langfuse có đầy đủ cấu trúc phân cấp spans và generation.
- **Tác giả / Agent**: DeepSeek Harness