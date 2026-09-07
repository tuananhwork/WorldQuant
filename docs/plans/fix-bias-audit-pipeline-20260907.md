# Kế hoạch Triển khai Khắc phục Lỗi Pipeline theo Audit 2026-09-07

**Trạng thái:** IN_PROGRESS  
**Ngày tạo:** 2026-09-08  
**Mục tiêu:** Phân chia công việc cho các Subagents để xử lý triệt để các lỗi căn bản được xác định trong báo cáo audit: Feedback sai, Operator Contract thiếu hụt, Exploration Jump lặp motif, và Lệch truyền trạng thái Hypothesis.

---

## 1. Phân chia Phạm vi và Subagents

### Subagent 1: Feedback Integrity & Evaluation Fix
- **Phạm vi file:**
  - `src/brain_research/application/analysis.py`
  - `src/brain_research/agents/evaluation_agent.py`
  - `tests/unit/test_evaluation_metric_sets.py` (hoặc test mới cho analysis)
- **Nhiệm vụ cụ thể:**
  - Sửa logic duyệt check trong `detect_sub_universe_risk`: Chỉ ghi nhận tên check khi `result` là `FAIL` hoặc `FAILED`. Khi check có trạng thái `PASS`, `PASSED`, `OK`, không đưa vào danh sách rủi ro.
  - Sửa `evaluation_agent.py`: Tách biệt phân loại `SUB_UNIVERSE` khỏi `CONCENTRATED_WEIGHT`.
  - Bổ sung unit test khẳng định: `{"name": "CONCENTRATED_WEIGHT", "result": "PASS"}` và `{"name": "LOW_SUB_UNIVERSE_SHARPE", "result": "PASS"}` trả về `has_risk=False`.

### Subagent 2: Operator Contract Enforcement & Exploration Jump Fix
- **Phạm vi file:**
  - `src/brain_research/adapters/direct_api.py`
  - `src/brain_research/domain/transformations.py`
  - `src/brain_research/domain/alpha.py`
  - `src/brain_research/application/planner.py`
  - `src/brain_research/application/generation.py`
  - `tests/unit/test_direct_api.py`, `tests/unit/test_transformations.py`
- **Nhiệm vụ cụ thể:**
  - Trong `direct_api.py`: Khi xây dựng danh sách `CatalogOperator` từ API hoặc snapshot, tự động enrich từ `BRAIN_OPERATORS_CATALOG` trong `brain_research.domain.catalog_data` đối với mọi toán tử thiếu signature hoặc có arity `0..16`.
  - Cập nhật `_is_rich_catalog` kiểm tra cả trường lẫn độ phong phú của chữ ký toán tử.
  - Chuẩn hóa contract của `group_backfill` thành 3 tham số `(x, group, d)` trong prompt (`generation.py`), validator (`alpha.py`), và planner (`planner.py`).
  - Trong `transformations.py:exploration_jump`: Không lấy đơn điệu `available_fields[0]` theo alphabet; áp dụng hashing chọn trường theo chuỗi biểu thức / seed; lọc bỏ toán tử đòi hỏi >= 2 tham số khỏi danh sách toán tử một ngôi; hạn chế lặp motif chuỗi nối tiếp `multiply`.

### Subagent 3: Hypothesis Propagation & Target Proxies Retrieval Fix
- **Phạm vi file:**
  - `src/brain_research/graph/autonomous.py`
  - `src/brain_research/application/context_compiler.py`
  - `tests/unit/test_autonomous_research_lifecycle.py`, `tests/unit/test_context_compiler.py` (hoặc test liên quan)
- **Nhiệm vụ cụ thể:**
  - Trong `_hypothesis_agent` (`autonomous.py`): Trả về `"research_packet": updated_packet.model_dump(mode="json")` trong state update trả về LangGraph.
  - Trong nhánh `decision == ResearchDecision.PIVOT`: Đồng bộ `current_packet` theo `next_hyp` và trả về `research_packet` đã cập nhật.
  - Trong `_generation_agent`: Đảm bảo `current.research_packet` luôn đồng bộ với `current.current_hypothesis` trước khi gọi generator.
  - Trong `context_compiler.py`: Thêm `packet.conditioning` (chứa target proxies) vào query token; loại trừ stopwords tiếng Anh; ngăn chặn các biến thể cùng gốc chiếm trọn danh sách trường đề cử.

---

## 2. Kế hoạch Nghiệm thu (Verification Plan)
- Chạy toàn bộ các unit test liên quan bằng `uv run pytest`.
- Chạy `uv run ruff check src tests`.
- Chạy `uv run mypy src/brain_research`.
