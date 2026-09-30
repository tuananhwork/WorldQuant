# Kế hoạch Khắc phục Toàn diện Sau Audit Trace c3eadcbab9a649b42ca2f1391ac381aa

- **Trạng thái:** IN_PROGRESS
- **Ngày cập nhật:** 2026-09-29
- **Tác giả / Agent:** Principal Quantitative Architect & Research Engineer
- **Mục tiêu:** Khắc phục triệt để 5 nhóm lỗi cốt lõi được phát hiện qua đợt audit thực nghiệm trên trace `c3eadcbab9a649b42ca2f1391ac381aa` (Run `run-05ead6e5-b55f-4694-bb54-78262730ffb9`), bao gồm: bùng nổ log/bộ nhớ, lỗi định tuyến tiền kiểm nộp, đứt gãy lưu trữ ứng viên tối ưu, lọt lỗi toán tử sự kiện qua AST validator, lặp lại giả thuyết và khả năng phục hồi mạng.
- **Nguồn tham chiếu:**
  - Audit report trace `c3eadcbab9a649b42ca2f1391ac381aa`
  - Quyết định kiến trúc 134 (`docs/decisions/134-autonomous-harvester-loop-continuation-on-qualified-alpha.md`)
  - Quyết định kiến trúc 136 (`docs/decisions/136-trace-audit-remediation-runtime-hardening-and-routing-integrity.md`)
  - `src/brain_research/application/run_logging.py`
  - `src/brain_research/application/tracing.py`
  - `src/brain_research/graph/nodes/persistence_nodes.py`
  - `src/brain_research/graph/workflow.py`
  - `src/brain_research/graph/nodes/decision_promotion.py`
  - `src/brain_research/application/ast_validator.py`
  - `src/brain_research/graph/nodes/hypothesis_nodes.py`
  - `src/brain_research/adapters/direct_api.py`
- **Phạm vi tác động:**
  - `src/brain_research/application/run_logging.py` & `tracing.py`: Cắt giảm bùng nổ log và memory footprint bằng cách loại bỏ dump raw `catalog` và `research_memory` ở từng node.
  - `src/brain_research/graph/nodes/persistence_nodes.py` & `workflow.py`: Sửa lỗi điều kiện `_route_after_preflight` (`state.get('submission_request') is not None`).
  - `src/brain_research/application/ast_validator.py`: Thêm kiểm tra tương thích kiểu dữ liệu sự kiện (`check_event_operator_compatibility`) chặn các toán tử `ts_*` trên trường sự kiện (`is_event=True` hoặc vector sự kiện).
  - `src/brain_research/graph/nodes/decision_promotion.py` & `service.py`: Đồng bộ ứng viên sau tối ưu vào danh sách thí nghiệm (`experiments`) để lưu trữ đầy đủ vào database (`evaluations`, `candidates`).
  - `src/brain_research/graph/nodes/hypothesis_nodes.py`: Chống lặp giả thuyết (Hypothesis deduplication / anti-stagnation).
  - `src/brain_research/adapters/direct_api.py`: Tăng cường retry backoff khi gặp lỗi DNS/kết nối mạng tạm thời.
- **Giả định:**
  - Không làm gián đoạn tiến trình đang chạy của người dùng.
  - Mã nguồn tuân thủ TDD: viết test trước (Red), sửa code tối thiểu (Green), tái cấu trúc (Refactor).
  - Tuân thủ nghiêm ngặt chuẩn WQB: phân định rõ `SIMULATED` vs `REAL` submission.
- **Dependencies:**
  - `pydantic`, `langgraph`, `httpx`, `pytest`, `ruff`, `mypy`.
- **Tiêu chí nghiệm thu (Acceptance Criteria):**
  1. `_route_after_preflight` trả về `"persist_memory"` (hoặc `"end"`) khi `submission_request` là `None`, ngăn chặn việc gọi nhầm `browser_submit`.
  2. Kích thước log mỗi dòng chuyển node giảm từ ~3.5MB xuống dưới 5KB, loại bỏ việc serialize toàn bộ `catalog` và `research_memory` ở `node_start`/`node_end`.
  3. `StrictAstPreflightValidator` từ chối các biểu thức áp dụng `ts_backfill` hoặc toán tử chuỗi thời gian liên tục lên trường sự kiện (`is_event=True` hoặc vector sự kiện) trước khi gửi mô phỏng API.
  4. Ứng viên sinh ra từ `optimize_agent` được ghi nhận trạng thái `EVALUATED` và đồng bộ vào `evaluations` và `candidates` table.
  5. Giả thuyết mới không bị lặp lại chuỗi statement đã tồn tại trong cùng Run.
  6. Toàn bộ unit tests mới và cũ đều pass (`uv run pytest tests/unit -q`), linter và type check sạch sẽ (`ruff check`, `mypy`).
- **Rủi ro & Biện pháp giảm thiểu:**
  - *Rủi ro:* Cắt giảm log làm mất thông tin debug.
    *Biện pháp:* Giữ nguyên các metadata quan trọng (`candidate_id`, `expression`, `metrics`, `rejection_reasons`, `node`, `status`) và chỉ loại trừ các đối tượng tĩnh/phình to (`catalog`, `raw memory dumps`).
  - *Rủi ro:* Chặn nhầm trường hợp hợp lệ trong AST validator.
    *Biện pháp:* Chỉ chặn đúng các cặp toán tử và kiểu trường không tương thích theo quy chuẩn WorldQuant Brain documentation.
- **Điều kiện dừng / Rollback:**
  - Nếu unit test hồi quy hoặc làm gãy pipeline thực thi, khôi phục lại git commit trước đó.
