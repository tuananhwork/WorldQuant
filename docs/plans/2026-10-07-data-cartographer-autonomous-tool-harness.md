# Kế hoạch Triển khai: Thiết lập Môi trường Tự hành Khám phá Trường Dữ liệu DataCartographer (Autonomous DataCartographer Tool Harness)

**Trạng thái:** DRAFT  
**Ngày tạo:** 2026-10-07  
**Tác giả:** Lead Quantitative Systems Architect  
**Mục tiêu:** Chuyển đổi căn bản kiến trúc lựa chọn trường dữ liệu từ cơ chế thụ động (Passive Heuristics RAG) sang cơ chế chủ động (Autonomous ReAct Tool-Calling Harness) với ngân sách LLM không giới hạn; trao quyền tuyệt đối cho LLM tự tra cứu, tự kiểm tra và tự chốt bản đồ trường dữ liệu khớp 100% với Giả thuyết kinh tế.  
**Tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/181-data-cartographer-autonomous-tool-harness.md`
**Phạm vi tác động:**
- `src/brain_research/agents/data_cartographer/` (Package mới)
- `src/brain_research/application/data_cartography.py`
- `src/brain_research/graph/nodes/cartography_nodes.py`
- `src/brain_research/graph/autonomous.py`
- `src/brain_research/graph/state.py`
- `tests/unit/test_data_cartographer_harness.py`

---

## 1. Mục tiêu Cốt lõi & Nguyên tắc Thiết kế (Design Principles)

1. **100% Pure LLM Reasoning & ReAct Loop**:
   - LLM tự quyết định gọi tool nào (Semantic Search, Exact BM25, Dataset Explorer hay Specs Inspector).
   - Không áp đặt số lượng trường cứng nhắc từ code Python.
2. **Unbounded Budget Policy (Không giới hạn ngân sách)**:
   - Cho phép LLM gọi tool qua nhiều rounds (tối đa 6 rounds bảo vệ chống lặp vô tận) để tìm kiếm bằng được các biến số ưng ý nhất.
3. **Data Cartography Contract Chuẩn mực**:
   - Mọi khái niệm kinh tế trong giả thuyết đều phải có danh sách trường tương ứng (`mapped_concepts`) kèm lời giải thích định lượng (`rationale`).
4. **Zero Sample Alpha & 100% Tiếng Anh Kỹ thuật**:
   - Tuân thủ tuyệt đối quy định trong `LLM_PROMPT_RULES.md`.

---

## 2. Các Giai đoạn Thực Hiện (Phased Rollout)

### Giai đoạn 1: Xây dựng Bộ Công Cụ Định Lượng (Tools Engine)
- Triển khai 4 tools độc lập tại `src/brain_research/agents/data_cartographer/tools.py`:
  1. `find_fields_by_semantic_concept`: Tìm kiếm ngữ nghĩa qua Vector Store Qdrant.
  2. `search_fields_by_exact_terms`: Tìm kiếm từ khóa chính xác qua SQLite FTS5 / BM25.
  3. `explore_dataset_catalog`: Duyệt kho trường theo `dataset_id` từ `BrainCatalog`.
  4. `inspect_field_specs`: Trả về chi tiết kỹ thuật (`coverage`, `delay`, `data_type`, `unit`, `nature`).
- Viết unit tests kiểm chứng hoạt động độc lập của cả 4 tools.

### Giai đoạn 2: Xây dựng DataCartographerAgent & Output Contract
- Xây dựng model Pydantic `DataCartographyContract` tại `src/brain_research/domain/models.py`.
- Xây dựng agent loop ReAct tại `src/brain_research/agents/data_cartographer/agent.py`.
- Tích hợp system prompt định hướng chuyên gia lượng hóa tại `src/brain_research/agents/data_cartographer/prompts.py`.

### Giai đoạn 3: Tích hợp Node vào Đồ thị LangGraph (Autonomous Workflow)
- Tạo node `_data_cartographer_agent` tại `src/brain_research/graph/nodes/cartography_nodes.py`.
- Chèn node vào luồng giữa `hypothesis_agent` và `planner_agent` / `expression_agent`:
  `hypothesis_agent` $ightarrow$ `data_cartographer_agent` $ightarrow$ `planner_agent` $ightarrow$ `expression_agent`.
- Truyền hợp đồng trường đã chốt (`final_selected_fields`) làm nguồn sự thật duy nhất vào `selected_prompt_fields` của `expression_agent`.

### Giai đoạn 4: Dọn dẹp Code Heuristic Di Sản & Kiểm toán Toàn Diện
- Gỡ bỏ các đoạn mã cắt cụt trường ngầm, lọc A-Z di sản trong `context_compiler.py` và `fields.py`.
- Chạy full test suite `uv run pytest` và kiểm toán linter `uv run ruff check`.
- Khởi chạy một run thực nghiệm để kiểm chứng độ khớp 100% giữa giả thuyết và trường dữ liệu.

---

## 3. Tiêu chí Nghiệm thu (Acceptance Criteria)

- [ ] Cả 4 tools hoạt động độc lập và có unit test pass 100%.
- [ ] Agent tự động gọi tool và trả về đúng schema `DataCartographyContract`.
- [ ] 100% khái niệm kinh tế trong `target_atomic_concepts` của giả thuyết đều được ánh xạ trong `mapped_concepts`.
- [ ] Linter `ruff` đạt 0 lỗi, 0 cảnh báo.
- [ ] Bằng chứng kiểm toán thực tế trên Langfuse Trace xác nhận LLM tự động gọi tool và tìm ra đúng các trường Volume, Skew, Revisions.
