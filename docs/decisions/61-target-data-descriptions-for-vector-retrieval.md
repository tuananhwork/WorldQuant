# Decision 61: Target Data Descriptions cho Vector Retrieval và Hybrid Data Field Selection

* **Trạng thái**: Approved
* **Ngày cập nhật**: 2026-09-17
* **Tác giả / Agent**: Prime Agent
* **Tham chiếu**: Decision 36 (`hierarchical-vector-hybrid-data-field-retrieval`), Decision 56 (`local-vector-rag-and-guardrailed-agent-field-selection`)

---

## 1. Bối cảnh & Vấn đề

Trong hệ thống nghiên cứu Alpha tự động hiện tại, bước Hypothesis Agent sinh ra giả thuyết kinh tế kèm theo danh sách từ khóa ngắn `target_field_keywords` (ví dụ: `["eps", "analyst_revision"]`).

Tuy nhiên:
1. Cơ sở dữ liệu Vector (`vector_store.py`) index toàn bộ trường dữ liệu của WorldQuant catalog bằng cách ghép chuỗi tên, danh mục và **mô tả chi tiết (Description)** của field: `Field: {name} | Category: {category} | Description: {description} | ...`.
2. Mô hình embedding ngữ nghĩa (`SentenceTransformer / BAAI/bge-small-en-v1.5`) hoạt động hiệu quả nhất khi so sánh các đoạn văn bản mô tả tự nhiên (Dense Sentence Similarity) thay vì danh sách các keyword ngắn lẻ tẻ.
3. Việc thay thế hoàn toàn `target_field_keywords` sẽ làm suy giảm hiệu quả của các cơ chế tìm kiếm BM25 (Lexical Match) và `FieldIntentMapper`.

---

## 2. Quyết định Kiến trúc

Chúng ta bổ sung trường `target_data_descriptions` bên cạnh `target_field_keywords` theo phương án Hybrid:

1. **Cấu trúc Domain Model (`models.py`)**:
   - Bổ sung `target_data_descriptions: list[str] = Field(default_factory=list, max_length=16)` vào `HypothesisFormulation`, `ResearchHypothesis`, và `ResearchPacket`.
   - Tối đa 16 câu mô tả tự nhiên về dữ liệu mong muốn (ví dụ: `["30-day percentage change in analyst consensus EPS estimates"]`).

2. **Truy vấn Vector Retrieval (`context_compiler.py`)**:
   - `retrieve_semantic_fields` sẽ đưa `target_data_descriptions` vào chuỗi `query_parts` cấu thành `q_text` khi gọi `search_vector_datafields`.
   - Tăng trọng số tương quan ngữ nghĩa (Semantic & Dense Vector Embedding similarity) khi tìm kiếm datafield trong catalog.

3. **Hướng dẫn Prompt cho LLM (`hypothesis_formulation.py`)**:
   - Yêu cầu LLM trong bước Hypothesis Agent tạo cả `target_field_keywords` (từ khóa ngắn cho BM25) và `target_data_descriptions` (mô tả ngữ nghĩa dạng câu tự nhiên cho Dense Vector Retrieval).

4. **Bảo toàn khả năng tương thích ngược (Backward Compatibility)**:
   - Các dữ liệu cũ hoặc checkpoint thiếu `target_data_descriptions` sẽ tự động mặc định về danh sách rỗng `[]`, không gây đứt gãy pipeline.

---

## 3. Kết quả mong đợi

- Độ tương đồng cosine giữa truy vấn giả thuyết của LLM và description của catalog datafield tăng đáng kể.
- Cải thiện tỷ lệ tìm đúng trường dữ liệu phù hợp với cơ chế kinh tế của Alpha.
- Không làm ảnh hưởng tới khả năng Lexical Matching hay Intent Mapping hiện có.
