# Specification: Local Vector DB và Embedding Pipeline cho WorldQuant Catalog Datafields

- **Trạng thái:** APPROVED / IN_PROGRESS
- **Tác giả:** AI Assistant
- **Ngày tạo:** 2026-09-13
- **Mô tả:** Định nghĩa và thiết kế adapter `vector_store.py` lưu trữ vector embedding của toàn bộ danh mục datafields WorldQuant BRAIN bằng Qdrant Client và model `BAAI/bge-small-en-v1.5`.

## 1. Mục tiêu và Phạm vi (Scope)
- Xây dựng mô đun `src/brain_research/adapters/vector_store.py` để index và truy xuất ngữ nghĩa (semantic search) cho các trường dữ liệu (datafields) trong WorldQuant catalog.
- Sử dụng mô hình `BAAI/bge-small-en-v1.5` (384 dimensions) tối ưu hóa cho CPU inference trên phần phần cứng Intel i7-13700H (20 threads) / 30GB RAM.
- Lưu trữ dữ liệu vector bằng `qdrant-client` ở chế độ local disk persistence tại thư mục `.local/qdrant_datafield_catalog`.
- Hỗ trợ index ~4.367 trường dữ liệu mặc định từ `catalog_snapshot.json` hoặc `BrainCatalog`.
- Hỗ trợ truy vấn ngữ nghĩa theo các từ khóa tài chính định lượng như: "capital efficiency", "news sentiment score", "analyst revision", "volume liquidity".

## 2. Thiết kế Mô đun & Giao diện (Interface & Contracts)
File: `src/brain_research/adapters/vector_store.py`

### 2.1. Các Hàm Chính
1. `get_vector_store_client(path: str = ".local/qdrant_datafield_catalog") -> QdrantClient`:
   - Khởi tạo và trả về đối tượng `QdrantClient` kết nối tới thư mục lưu trữ cục bộ `path`.
2. `get_embedding_model(model_name: str = "BAAI/bge-small-en-v1.5") -> SentenceTransformer`:
   - Khởi tạo và trả về mô hình `SentenceTransformer(model_name)`.
3. `index_catalog_datafields(catalog=None, collection_name: str = "wq_datafields", client=None, model=None) -> int`:
   - Lấy danh sách datafields từ `catalog` (nếu `None`, nạp mặc định từ `BrainDirectApiAdapter.read_catalog()` / `catalog_snapshot.json`).
   - Tạo biểu diễn văn bản cho từng trường theo định dạng:
     `f"Field: {name} | Category: {category} | Description: {description} | Role: {field_role} | Type: {data_type}"`
   - Tạo collection Qdrant `collection_name` với vector size=384, distance=COSINE (recreate collection nếu đã tồn tại).
   - Lưu trữ metadata payload gồm: `name`, `category`, `data_type`, `is_event`, `coverage`, `delay`, `region`, `universe`.
   - Trả về số lượng trường đã index.
4. `search_vector_datafields(query: str, top_k: int = 50, collection_name: str = "wq_datafields", client=None, model=None) -> list[dict[str, Any]]`:
   - Mã hóa `query` thành vector 384 dimensions.
   - Tìm kiếm `top_k` trường gần nhất trong Qdrant collection `collection_name`.
   - Trả về danh sách kết quả chứa `id`, `score`, `payload` và các thông tin metadata của field.

## 3. Giả định & Phụ thuộc (Assumptions & Dependencies)
- Phụ thuộc gói: `qdrant-client`, `sentence-transformers`, `torch`.
- Thư mục lưu dữ liệu cục bộ: `.local/qdrant_datafield_catalog`.
- Catalog mặc định nạp từ `.local/artifacts/catalog_snapshot.json` hoặc qua adapter `BrainDirectApiAdapter`.

## 4. Chấp nhận & Kiểm thử (Acceptance Criteria)
- Đạt 100% pass trên bộ test unit: `uv run pytest tests/unit/test_vector_store.py -q`.
- Kiểm thử index thành công toàn bộ danh mục datafields (~4.367 fields).
- Đạt độ chính xác semantic search trên các truy vấn mẫu:
  - "capital efficiency" -> trả về các field liên quan đến capex, ROIC, capital expenditure...
  - "news sentiment score" -> trả về tin tức sentiment / news fields.
  - "analyst revision" -> trả về các field ước tính nhà phân tích (analyst estimates / earnings revisions).
  - "volume liquidity" -> trả về các field khối lượng giao dịch / thanh khoản (turnover, volume, liquidity).

## 5. Rủi ro & Phương án xử lý (Risks & Mitigations)
- **Rủi ro:** HuggingFace Hub network call bị nghẽn hoặc slow download khi khởi tạo mô hình lần đầu.
  - **Khắc phục:** `SentenceTransformer` tự động cache weights ở `~/.cache/huggingface/hub/`.
- **Rủi ro:** Thư mục `.local/qdrant_datafield_catalog` bị khóa process.
  - **Khắc phục:** Sử dụng file locking hoặc temporary path trong unit test.
