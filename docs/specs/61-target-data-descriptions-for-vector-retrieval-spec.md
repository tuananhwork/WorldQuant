# Specification: Target Data Descriptions cho Vector Retrieval và Hybrid Data Field Selection

* **Trạng thái**: Approved
* **Ngày cập nhật**: 2026-09-17
* **Tác giả / Agent**: Prime Agent
* **Tham chiếu**: Decision 61 (`target-data-descriptions-for-vector-retrieval`), Decision 36, Decision 56

---

## 1. Mục tiêu Spec

Tích hợp trường `target_data_descriptions` vào toàn bộ quy trình từ Hypothesis Formulation đến Context Compiler và Vector Retrieval RAG, giúp LLM mô tả bằng ngôn ngữ tự nhiên các biến dữ liệu mục tiêu để tìm kiếm tối ưu trong Qdrant vector database.

---

## 2. Phạm vi thay đổi (Scope of Changes)

### 2.1 Domain Models (`src/brain_research/domain/models.py`)
- Bổ sung `target_data_descriptions: list[str] = Field(default_factory=list, max_length=16)` cho:
  - `HypothesisFormulation`
  - `ResearchHypothesis`
  - `ResearchPacket`
- Cập nhật validator `normalize_provider_shapes` trên `HypothesisFormulation` để xử lý ép kiểu chuỗi/danh sách cho `target_data_descriptions`.

### 2.2 Pipeline Contracts (`src/brain_research/application/pipeline_contracts.py`)
- Cập nhật extraction helper để trích xuất `target_data_descriptions` từ đối tượng giả thuyết hoặc dictionary.

### 2.3 Context Compiler (`src/brain_research/application/context_compiler.py`)
- Cập nhật `retrieve_semantic_fields`:
  - Trích xuất `target_data_descriptions` từ `packet` hoặc tham số đầu vào.
  - Ghép `target_data_descriptions` vào `query_parts` để cấu thành `q_text` gửi tới `search_vector_datafields`.
  - Bổ sung token của `target_data_descriptions` vào tính toán `semantic_scores`.

### 2.4 Graph Nodes (`src/brain_research/graph/nodes/`)
- `hypothesis_formulation.py`:
  - Cập nhật prompt cấu trúc JSON cho LLM để bao gồm trường `target_data_descriptions`.
  - Bảo toàn `target_data_descriptions` khi hòa giải (reconcile) và tạo batch giả thuyết.
- `hypothesis_nodes.py`:
  - Chuyển tiếp `target_data_descriptions` từ packet sang hypothesis và ngược lại.
- `hypothesis_contract.py`:
  - Trích xuất và bảo toàn `target_data_descriptions`.
- `expression_nodes.py`:
  - Cập nhật sao chép packet bao gồm `target_data_descriptions`.

### 2.5 Observability (`src/brain_research/application/tracing.py`)
- Ghi log telemetry bao gồm `target_data_descriptions`.

---

## 3. Tiêu chí nghiệm thu (Acceptance Criteria)

1. **Unit Tests**:
   - `HypothesisFormulation` chấp nhận và chuẩn hóa `target_data_descriptions`.
   - `retrieve_semantic_fields` sử dụng `target_data_descriptions` để tạo chuỗi truy vấn vector và tính điểm tương quan ngữ nghĩa.
   - `hypothesis_formulation` node tạo ra đối tượng có `target_data_descriptions`.
   - Tất cả fast unit test (`uv run pytest tests/unit -m "not slow" -q`) vượt qua.
2. **Type check & Linting**:
   - `uv run ruff check src tests main.py` không có lỗi.
   - `uv run mypy src/brain_research main.py` không có lỗi.
