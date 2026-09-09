# Quyết định 46: Nâng Cấp Toàn Diện Hệ Thống Giám Sát & Sub-Span Telemetry Trên Langfuse (Comprehensive Observability & Sub-Span Telemetry)

- **Trạng thái**: APPROVED
- **Ngày cập nhật**: 2026-09-08
- **Mục tiêu**: Xóa bỏ các điểm mù quan sát (observability blind spots) trong chu trình nghiên cứu alpha tự động: làm giàu dữ liệu telemetry tại node `research_agent`, `planner_agent`, `research_decision`, `analyze` và thiết lập các sub-span phân cấp đo lường cho các tác vụ then chốt (cào nguồn học thuật arXiv/SEC/FRED, kiểm tra AST FASTEXPR, kiểm tra trùng lặp/tương quan, gọi API mô phỏng sàn WorldQuant Brain và lưu trữ checkpoint).
- **Tài liệu tham chiếu**:
  - `docs/specs/worldquant-brain-comprehensive-observability-enrichment-spec.md`
  - `src/brain_research/application/tracing.py`
  - `src/brain_research/agents/research_agent.py`
  - `src/brain_research/graph/autonomous.py`
  - `src/brain_research/adapters/browser.py`
- **Bối cảnh & Vấn đề**:
  - Trên Langfuse trace, các node như `research_agent`, `planner_agent`, `research_decision` không gọi LLM nên không có generation. Tuy nhiên, nội dung quan sát (observation payload) hiện tại của các node này còn sơ sài, chỉ chứa vài trường cơ bản, không phản ánh được dữ liệu thực tế thu thập từ arXiv/SEC/FRED hay các quyết định điều hướng trạng thái quan trọng.
  - Các tác vụ tốn thời gian và rủi ro cao như tải dữ liệu qua HTTP (`SourceCollector`), gọi API mô phỏng sàn WorldQuant Brain (`browser.simulate`), kiểm tra cú pháp AST (`FASTEXPR`) bị "gộp đen" vào các node lớn mà không có các sub-spans để đo lường độ trễ và tỷ lệ lỗi cụ thể.
- **Quyết định Kỹ thuật (Technical Decisions)**:
  1. **Enrich Input/Output Telemetry**: Cập nhật `_extract_node_input_summary` và `_extract_node_output_summary` trong `tracing.py` để ghi nhận đầy đủ chi tiết:
     - `research_agent`: `evidence_quality`, `fallback_reason`, `source_uris`, `target_categories`, `target_field_keywords`, `claims_count`.
     - `planner_agent`: `simulation_settings` (universe, delay, neutralization, decay, truncation), `target_universe`, `target_region`.
     - `research_decision`: `decision`, `reason`, `candidate_queue_length`, `consecutive_jump_failures`.
     - `expression_agent`: `selected_prompt_fields` (danh sách các trường dữ liệu được tuyển chọn để truyền vào LLM prompt), `prompt_fields_count`.
     - `analyze`: `failure_category`, `diagnostic_severity`, `rejection_reasons`.
  2. **Tạo hàm helper `LangfuseTracer.trace_span`**: Cung cấp context manager chuẩn mực, fail-safe để tạo sub-spans con lồng ghép an toàn dưới observation cha hiện tại.
  3. **Tích hợp Sub-spans thực thi**:
     - Trong `research_agent.py` / `research.py`: Tạo sub-span `research:fetch_source` cho mỗi nguồn dữ liệu được fetch.
     - Trong `autonomous.py` (`_static_validate`): Tạo sub-span `fastexpr:ast_validation`.
     - Trong `autonomous.py` (`_dedupe`): Tạo sub-span `dedupe:check`.
     - Trong `browser.py` / `_browser_simulate`: Tạo sub-spans `brain_api:submit_simulation` và `brain_api:poll_simulation`.
     - Trong `autonomous.py` (`_persist_memory`): Tạo sub-span `db:checkpoint_save`.
  4. **Bổ sung Langfuse Scores**: Thêm các chỉ số `max_drawdown`, `margin` vào hàm ghi nhận score tại node `evaluate`.
- **Hệ quả & Kế hoạch Thực hiện (Consequences)**:
  - Tăng tính minh bạch 100% cho mọi hành động trong pipeline nghiên cứu.
  - Dễ dàng phát hiện nguyên nhân gốc rễ khi cào dữ liệu gặp lỗi mạng hoặc khi API WorldQuant Brain bị nghẽn queue.
  - Hoàn toàn tương thích ngược, không làm chậm pipeline nếu Langfuse không khả dụng.