# Quyết định Kiến trúc 104: Hợp Nhất Vector RAG Cho Alpha Refinement, Đồng Bộ Full Catalog Embedding và Triệt Tiêu Điểm Gãy Tra Cứu Ngữ Nghĩa

**Trạng thái:** APPROVED
**Ngày cập nhật:** 2026-09-24
**Tác giả / Agent:** Claude Code Autonomous Research System
**Mục tiêu:** Tái kết nối hệ thống Vector RAG & Hybrid Retrieval vào toàn bộ các vòng lặp Alpha Refinement/Mutation, đồng bộ hóa 4.367 trường dữ liệu vào Local Qdrant Vector DB, loại bỏ ngoại lệ nuốt im lặng và khắc phục triệt để thiên lệch bảng chữ cái (alphabetical bias).
**Nguồn tham chiếu:** Trace `20b574dadfa53ec6d20bc7934c72a85f`, `docs/specs/spec-local-vector-db-datafield-catalog.md`, `docs/decisions/56-local-vector-rag-and-guardrailed-agent-field-selection.md`, `docs/decisions/57-eliminate-catalog-fallback-to-94-seed-fields.md`.
**Phạm vi tác động:** `src/brain_research/adapters/vector_store.py`, `src/brain_research/application/context_compiler.py`, `src/brain_research/agents/alpha_agent.py`, `src/brain_research/cli/commands.py`, `main.py`, `tests/`.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua đợt audit chuyên sâu trên trace tự trị `20b574dadfa53ec6d20bc7934c72a85f` (Run `run-9e0577f5-0977-4bab-9ffa-ef7cbe198a5e`, 18 vòng lặp, 66 backtests), hệ thống phát hiện một loạt điểm nghẽn nghiêm trọng dẫn đến việc mô hình rơi vào trạng thái "mù ngữ nghĩa" (semantic blindness) và bị kẹt trong bẫy tối ưu cục bộ:

1. **Đứt gãy kiến trúc tại Node Refinement:**
   - Khâu sinh mới ban đầu (`generation`) sử dụng Hybrid Search (BM25 + Vector Cosine + RRF) qua `retrieve_semantic_fields()`.
   - Tuy nhiên, trong 90% thời gian chạy thực tế của vòng lặp tự trị (khâu `Alpha Refinement/Mutation`), `alpha_agent.py` lại sử dụng hàm nội bộ cũ `_resolve_thematic_fields()`. Hàm này duyệt danh mục trường từ A $\rightarrow$ Z và cắt lấy `[:50]` trường đầu tiên.
   - Khi giả thuyết nhắm tới tài sản vô hình (R&D, SG&A, Intangibles), do các trường này nằm ở nửa sau bảng chữ cái và không có keyword cứng khớp ở khâu category, toàn bộ danh sách 50 trường cung cấp cho LLM Prompt chỉ toàn các biến thể CapEx vật lý (`anl4_fs_*_nd_capex_*`).

2. **Dữ liệu Vector DB bị thiếu hụt nghiêm trọng (Catalog Under-Indexing):**
   - Bộ sưu tập Qdrant `wq_datafields` tại `.local/qdrant_datafield_catalog` chỉ mới có **101 vector** (seed catalog), trong khi catalog thực tế có tới **4.367 trường**.
   - Hàm `index_catalog_datafields()` chưa được tích hợp tự động vào lifecycle CLI (`main.py catalog sync` hoặc runtime preflight).

3. **Nuốt ngoại lệ âm thầm (`except Exception: pass`):**
   - Tại dòng 1163 của `context_compiler.py`, khi Qdrant gặp lỗi khóa tệp (`.lock`) do tiến trình song song hoặc model timeout, ngoại lệ bị bắt và bỏ qua không ghi nhận bất kỳ cảnh báo nào, làm giáng cấp toàn bộ hệ thống về tìm kiếm từ vựng sơ sài mà không phát ra tín hiệu cảnh báo cho kỹ sư.

4. **Không cưỡng chế loại bỏ trường độc hại (Lack of Hard Field Blacklisting):**
   - Khi Node Analyze và Reflection Directives kết luận rõ ràng: *"Discard physical CapEx guidance fields and replace with explicit intangible capital proxies"*, các trường CapEx vẫn xuất hiện tràn ngập trong prompt tinh chỉnh vì không bị lọc cứng khỏi danh sách `thematic_fields`.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### A. Thống nhất cổng trích xuất ngữ nghĩa (Unified Semantic Gateway)
- **Loại bỏ cơ chế duyệt chữ cái A-Z:** Thay thế hoàn toàn logic cắt lát bảng chữ cái thô sơ trong `_resolve_thematic_fields()` bằng việc gọi cổng Hybrid Vector Retrieval `retrieve_semantic_fields()`.
- **Truy vấn ngữ cảnh thích ứng (Adaptive Query Fusion):** Khi ở khâu Refinement, query ngữ nghĩa được cấu thành từ:
  $$\text{Query} = \text{Hypothesis Statement} + \text{Reflection Directives} + \text{Economic Diagnosis}$$
  Đảm bảo khi hệ thống yêu cầu đổi hướng kinh tế (ví dụ từ CapEx sang R&D), Vector Search sẽ tự động tìm và trả về các trường liên quan đến R&D và Intangibles.
- **Cưỡng chế Blacklist cứng (Hard Field Blacklisting):** Danh sách `excluded_field_names` và `quarantined_fields` bắt buộc phải được truyền vào `retrieve_semantic_fields` để loại bỏ 100% các trường bị cấm hoặc bị kết luận là nguyên nhân gây nhiễu.

### B. Tự động đồng bộ và nhúng toàn bộ Catalog vào Vector DB
- **Tích hợp vào `main.py catalog sync`:** Mỗi khi thực hiện đồng bộ catalog hoặc chạy với cờ `--operators-only` / full catalog, hệ thống sẽ tự động gọi `index_catalog_datafields()` để vector hóa đầy đủ 4.367 trường dữ liệu bằng mô hình `BAAI/bge-small-en-v1.5`.
- **Preflight Self-Healing:** Trong hàm khởi tạo Vector Store hoặc lệnh `main.py doctor`, nếu phát hiện số lượng vector trong Qdrant $< 500$ trong khi catalog có $> 1.000$ trường, hệ thống tự động kích hoạt batch embedding nền để lấp đầy cơ sở dữ liệu.

### C. Quản lý Qdrant Adapter an toàn & Nâng cấp Khả năng Giám sát (Observability)
- **Singleton Client & Lock Handling:** Tối ưu hóa việc tái sử dụng kết nối `QdrantClient` để tránh xung đột file lock `.lock` trên hệ thống tệp cục bộ.
- **Minh bạch hóa lỗi (No Silent Swallow):** Thay thế `except Exception: pass` bằng log có cấu trúc (`logger.warning`) ghi rõ nguyên nhân fallback cùng số lượng trường tìm kiếm được.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Triệt tiêu 100% hiện tượng "thiên lệch bảng chữ cái" ở khâu Refinement.
  - LLM ở các vòng lặp tự trị có thể tiếp cận toàn bộ 4.367 trường thông qua tìm kiếm ngữ nghĩa chính xác theo mục tiêu phản hồi của vòng lặp trước.
  - Phục hồi khả năng tự sửa sai (self-correction) của hệ thống khi nhận được chỉ thị loại bỏ trường từ Node Analyze.
- **Rủi ro & Biện pháp phòng vệ:**
  - *Thời gian embedding ban đầu:* Việc nhúng 4.367 trường tốn khoảng 15-30 giây trên CPU với `bge-small-en-v1.5`. Biện pháp: Batching 64 items, chỉ index 1 lần và tái sử dụng disk persistence tại `.local/qdrant_datafield_catalog`.
  - *Bộ nhớ Qdrant:* Mô hình 384-dim cho 4.367 vector chiếm chưa tới 20MB RAM/Disk, hoàn toàn an toàn và nhẹ nhàng.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Unit Test:**
   - `tests/unit/test_alpha_agent_refinement_vector.py`: Xác thực rằng `alpha_agent._resolve_thematic_fields` hoặc prompt builder cho Refinement sử dụng Hybrid Vector Search và không bao giờ chứa các trường nằm trong `excluded_field_names`.
   - `tests/unit/test_vector_store_catalog_sync.py`: Xác thực rằng `index_catalog_datafields` lập chỉ mục toàn bộ danh mục trường và `search_vector_datafields` tìm kiếm chính xác các trường R&D khi query về "intangible assets knowledge capital".
2. **Quality Gates:**
   - Toàn bộ test suite unit chạy pass (`uv run pytest tests/unit -m "not slow" -q`).
   - Linting sạch sẽ (`uv run ruff check src tests main.py`).
   - Type-checking nghiêm ngặt (`uv run mypy src/brain_research main.py`).
