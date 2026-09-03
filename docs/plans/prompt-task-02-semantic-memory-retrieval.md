# Kế Hoạch & Prompt Triển Khai: Semantic Memory Retrieval & Contextual RAG Cho Alpha Research

**PRD/Spec tham chiếu:** [`docs/prds/worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md), [`docs/specs/worldquant-brain-alpha-data-model.md`](../specs/worldquant-brain-alpha-data-model.md)  
**Trạng thái:** READY_FOR_IMPLEMENTATION  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-08-27  
**Mục tiêu (Target):** Thay thế cơ chế truy xuất bộ nhớ thô sơ hiện tại (chỉ lấy 50 records mới nhất theo thời gian `created_at` và 4 feedback gần nhất) bằng cơ chế truy xuất thông minh theo ngữ nghĩa (Semantic Vector Retrieval / Similarity-based RAG), giúp hệ thống ghi nhớ tri thức dài hạn, tránh hiện tượng "quên" các mẫu hình alpha thành công khi chuyển chủ đề nghiên cứu (Catastrophic Forgetting).  
**Assumptions:** Có thể sử dụng embedding local nhẹ (sentence-transformers / sqlite-vec / chromadb) hoặc vector cosine similarity trên representation text của giả thuyết và biểu thức; không đưa thông tin nhạy cảm vào prompt.  
**Câu hỏi mở:** Có cần lưu embedding của cả AST structure hay chỉ cần embedding của {hypothesis_statement, economic_rationale, expression_tokens}?  
**Tác giả:** AI Architecture Agent  
**Change log:** 2026-08-27 — Khởi tạo task specification chi tiết để bàn giao agent triển khai độc lập.

---

## 📌 Hướng Dẫn & Prompt Cho Agent Lập Trình (Copy phần dưới cho Agent thực hiện)

Bạn là một Senior AI / RAG Engineer. Hãy nâng cấp hệ thống **Research Memory** từ truy xuất theo thời gian đơn giản sang **Semantic Contextual Retrieval** theo các yêu cầu chi tiết dưới đây:

### 1. Mục Tiêu Cụ Thể (Task Target)
- Hiện tại, `DomainStateRepository.load_research_memory(limit=50)` chỉ query 50 bản ghi gần nhất theo `created_at`, và `_build_prior_feedback()` chỉ lấy 4 thí nghiệm gần nhất. Khi agent chuyển từ nghiên cứu theme "Momentum" sang "Volume Dynamics" rồi quay lại "Momentum", toàn bộ bài học đắt giá của "Momentum" trước đó đã bị trôi khỏi context window.
- **Mục tiêu:** Xây dựng một module tìm kiếm ngữ nghĩa (`SemanticMemoryIndex` hoặc `MemoryRetriever`) cho phép:
  - Khi nghiên cứu một chủ đề (Theme) hoặc giả thuyết mới: Truy xuất Top-$K$ thí nghiệm có mức độ tương đồng ngữ nghĩa cao nhất (cả thành công lẫn thất bại).
  - Cung cấp chính xác các bài học, lý do thất bại liên quan nhất đến họ biểu thức đang định xây dựng thay vì lấy bừa 4 thí nghiệm gần nhất theo thời gian.

### 2. Phạm Vi & Các Tệp Cần Thay Đổi
- `src/brain_research/domain/memory.py` (Thêm interface & phương thức `retrieve_relevant_experiments`, `retrieve_relevant_findings`)
- `src/brain_research/application/generation.py` (Cập nhật `_build_prior_feedback` để nhận danh sách contextually relevant experiments thay vì chỉ `reversed(prior_experiments)[:4]`)
- `src/brain_research/persistence/runtime.py` (Bổ sung logic lưu trữ và truy vấn similarity hoặc keyword/BM25/vector embedding trong `DomainStateRepository`)
- `src/brain_research/application/planner.py` (Tích hợp semantic retrieval vào bước lập kế hoạch thực nghiệm)
- `tests/unit/test_semantic_memory_retrieval.py` (Tạo mới bộ test bao phủ)

### 3. Yêu Cầu Kỹ Thuật Chi Tiết
1. **Thiết Kế Cơ Chế Biểu Diễn & Trích Xuất Vector (Vector/Text Representation):**
   - Mỗi `Experiment` hoặc `ResearchFinding` được mô tả bằng một text signature chuẩn:
     ```text
     Theme: {theme} | Fields: {fields_used} | Hypothesis: {statement} | Expression: {normalized_expr} | Outcome: {passed/rejection_reasons}
     ```
   - Hỗ trợ giải pháp phi phụ thuộc nặng (Zero heavy external dependency): Sử dụng hybrid scoring kết hợp:
     - **Jaccard / BM25 similarity** trên tập token của biểu thức + fields + operators.
     - **Semantic Cosine Similarity** (sử dụng lightweight local embedding client hoặc pre-computed hash vectors).

2. **Xây Dựng `MemoryRetriever` (`domain/memory.py`):**
   - Hàm truy vấn chính:
     ```python
     def query_relevant_feedback(
         self,
         current_hypothesis: str,
         target_fields: list[str],
         theme: str,
         top_k: int = 5,
     ) -> list[RelevantMemoryItem]:
         ...
     ```
   - Đảm bảo trả về phân nhóm rõ ràng:
     - **Nhóm Thành Công (Positive Few-shot):** Các alpha đạt Sharpe cao cùng theme/fields để LLM tham khảo cấu trúc.
     - **Nhóm Thất Bại (Negative Constraints):** Các biểu thức bị reject cùng lỗi để cảnh báo LLM tránh lặp lại.

3. **Cập Nhật Feedback Trong Prompt (`generation.py`):**
   - Thay thế hàm `_build_prior_feedback` cũ. Nạp danh sách các thí nghiệm liên quan nhất vào section:
     ```text
     Relevant Historical Experiments for this Signal Theme:
     - [FAILED - High Turnover (0.85)]: 'ts_rank(volume, 5)' -> Reason: Turnover exceeded 0.70. Fix: Use ts_decay_linear.
     - [PASSED - Sharpe 1.65]: 'ts_decay_linear(group_rank(close / open, sector), 10)'
     ```

4. **Kiểm Thử (Unit Tests - `tests/unit/test_semantic_memory_retrieval.py`):**
   - Test truy xuất ngữ cảnh: Đưa vào 10 thí nghiệm của 2 theme khác nhau (5 về Price-Volume, 5 về Fundamental PE/PB). Khi truy vấn với hypothesis về "Price-Volume", kết quả trả về phải chứa toàn bộ các thí nghiệm Price-Volume, không bị lẫn các thí nghiệm Fundamental.
   - Test phân loại Positive / Negative: Đảm bảo trích xuất đúng lý do thất bại tương ứng.
   - Test hiệu năng: Thời gian truy xuất không vượt quá 50ms cho kho 1,000 bản ghi.

### 4. Lệnh Kiểm Tra Bắt Buộc (Verification Commands)
```bash
uv run pytest tests/unit/test_semantic_memory_retrieval.py -q
uv run pytest tests/unit -m "not slow" -q
uv run mypy src/brain_research
uv run ruff check src tests main.py
```
