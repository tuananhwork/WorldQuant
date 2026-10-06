# Kế Hoạch Triển Khai: Tìm Kiếm Datafields Ngữ Nghĩa Thuần Vector (Pure Vector-Semantic Field Retrieval - VFR)

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-10-02  
**Tác giả:** Lead Quantitative Validation Engineer & System Architect  
**Mục tiêu:** Thay thế hoàn toàn cơ chế nhồi nhét hạn ngạch cứng (Stratified Quotas 20-25 fields) và so khớp chuỗi BM25 thô sơ bằng cơ chế **Pure Vector-Semantic Field Retrieval (VFR)**: yêu cầu LLM Hypothesis sinh ra các mô tả biến số cần tìm riêng biệt (`target_field_descriptions`), sau đó bắn vector search độc lập từng mô tả vào Qdrant để thu về đúng 4 đến 6 trường tinh hoa nhất khớp 100% với giả thuyết.  
**Nguồn tham chiếu:** ADR-158, Báo cáo kiểm toán Trace `b496d88a0b3a7ebf5f48382e9d54b806`.  
**Phạm vi tác động:** `src/brain_research/adapters/vector_store.py`, `src/brain_research/application/context_compiler.py`, `src/brain_research/graph/nodes/hypothesis_nodes.py`, `src/brain_research/application/generation/formatting.py`, `src/brain_research/application/generation/generator.py`, `tests/unit/test_vector_field_retrieval.py`.

---

## 1. Bối cảnh & Nguyên Nhân Cơ Chế Cũ Kém Hiệu Quả

Kiểm toán Trace `b496d88a0b3a7ebf5f48382e9d54b806` đã làm rõ nguyên nhân gốc rễ vì sao cơ chế chọn datafields cũ thất bại hoàn toàn:
1. **Nén 500 từ thành 1 vector nhòe**:
   - Code cũ trong `context_compiler.py` gộp toàn bộ lời văn giả thuyết, cơ chế kinh tế, chủ đề và danh sách từ khóa thành một đoạn văn 500 từ (`q_text = " ".join(...)`) rồi mới bắn vào Qdrant. Vector của đoạn văn 500 từ bị phân tán, mất hoàn toàn tính đặc thù của từng biến số.
2. **So khớp chuỗi mù quáng (Blind Token Match)**:
   - Thuật toán BM25 và regex so khớp chuỗi thô tìm thấy chữ "turnover" trong giả thuyết thanh khoản và vớ ngay phải trường `inventory_turnover` (hàng tồn kho BCTC quý).
   - Thấy chữ "skew" vớ ngay phải `implied_volatility_mean_skew_1080` (kỳ hạn 3 năm).
3. **Bệnh nhồi nhét hạn ngạch cứng (Stratified Quota Stuffing)**:
   - Code cũ cưỡng bức chia phần trăm để nhồi đủ 20-25 trường cho LLM (ép nhồi 15% BCTC, 20% PV, 50% Alt). Kết quả là một đề tài thanh khoản trong ngày bị nhồi 8 trường BCTC quý và 4 trường quyền chọn 3 năm.
4. **Hệ quả**: LLM Expression Agent bị phân tâm bởi "nồi lẩu thập cẩm" 20 trường lệch pha, buộc phải sinh công thức chắp vá "Frankenstein" (nhân volume ngắn hạn với skew 3 năm).

---

## 2. Thiết Kế Mới: Pure Vector-Semantic Field Retrieval (VFR)

Tận dụng việc **100% catalog datafields (4,367/4,367 trường)** đã được nhúng sẵn trong Qdrant (`data/qdrant_datafield_catalog`) kèm mô tả chuẩn từ WorldQuant:
```
Field: {name} | Category: {category} | Description: {description} | Role: {field_role} | Type: {data_type}
```

### Luồng Hoạt Động Cốt Lõi:
```
[1. HYPOTHESIS AGENT]
  Sinh Giả thuyết kèm mảng "target_field_descriptions" (3 - 5 mục tiêu cụ thể):
  • Slot 1 (Signal Driver)   : "Daily continuous stock trading volume"
  • Slot 2 (Baseline/Scale)  : "Average daily volume in past 20 days"
  • Slot 3 (Regime Filter)   : "30-day option implied volatility skew"
  • Slot 4 (Grouping)        : "Subindustry classification grouping"
                    │
                    ▼
[2. PER-DESCRIPTION VECTOR SEARCH (Qdrant Client)]
  Bắn truy vấn embedding độc lập cho TỪNG description:
  • Filter: is_event == False (Loại bỏ 100% rác News/Social Events)
  • Lấy Top 1 (hoặc Top 2) hit có điểm Cosine cao nhất cho mỗi slot:
    - Query 1 ────► volume                          (Cosine: 0.7987)
    - Query 2 ────► adv20                           (Cosine: 0.7428)
    - Query 3 ────► implied_volatility_mean_skew_30 (Cosine: 0.8741)
    - Query 4 ────► subindustry                     (Cosine: 0.7398)
                    │
                    ▼
[3. EXPRESSION AGENT PROMPT]
  Nhận DUY NHẤT 4 - 6 TRƯỜNG TINH HOA NÀY (Không thừa bất kỳ trường nào):
  - Zero quota stuffing (Loại bỏ 100% trường BCTC quý khỏi đề tài intraday).
  - Khớp chính xác 100% với từng biến mà giả thuyết mong muốn.
```

---

## 3. Phạm Vi Công Việc Chi Tiết (Scope of Work)

### 3.1. Cập nhật `src/brain_research/graph/nodes/hypothesis_nodes.py`
- Bổ sung vào schema đầu ra của `llm:ResearchHypothesisBatch`:
  - `target_field_descriptions`: Danh sách từ 3 đến 5 câu mô tả tiếng Anh chuẩn xác cho từng biến số cần dùng trong công thức (ví dụ: *"Daily stock trading volume"*, *"Average daily volume in past 20 days"*, *"30-day option implied volatility skew"*).

### 3.2. Cập nhật `src/brain_research/adapters/vector_store.py`
- Tối ưu hóa hàm `search_vector_datafields`:
  - Bổ sung tham số bộ lọc payload `filter_regular: bool = True` để tự động loại bỏ các trường `is_event == True` (loại bỏ tin tức sự kiện nhiễu).
  - Hỗ trợ hàm mới: `batch_search_field_descriptions(descriptions: list[str], top_k: int = 1) -> list[str]` thực hiện embedding và truy vấn đồng thời cho danh sách descriptions, trả về danh sách các trường tinh hoa duy nhất.

### 3.3. Tái cấu trúc `src/brain_research/application/context_compiler.py`
- Khai tử toàn bộ logic:
  - Xóa bỏ việc ghép 500 từ thành 1 chuỗi `q_text = " ".join(...)`.
  - Xóa bỏ công thức tính điểm RRF kết hợp BM25 token matching thô sơ.
  - Xóa bỏ toàn bộ logic phân bổ hạn ngạch phần trăm `Stratified Quotas` (20-25 fields).
- Thay thế bằng hàm tinh gọn: `retrieve_fields_by_vector_descriptions`:
  - Nhận danh sách `target_field_descriptions` từ packet/hypothesis.
  - Gọi `batch_search_field_descriptions`.
  - Tự động bổ sung 1 trường grouping mặc định (`subindustry` hoặc `industry`) nếu trong kết quả chưa có trường phân loại.
  - Kết quả trả về danh sách từ **4 đến 6 trường**.

### 3.4. Cập nhật `generator.py` & `formatting.py`
- Đơn giản hóa `generator.py`: Chỉ nạp đúng 4-6 trường tinh hoa này vào Prompt của Expression Agent.
- Không còn nhồi nhét danh mục 20-25 trường cồng kềnh.

---

## 4. Kế Hoạch Kiểm Thử TDD (Test-Driven Development)

1. **Test 1: Vector Search theo từng Description (`test_batch_search_field_descriptions`)**:
   - Input: 4 descriptions:
     1. *"Daily stock trading volume"*
     2. *"Average daily volume in past 20 days"*
     3. *"30-day option implied volatility skew"*
     4. *"Subindustry classification grouping"*
   - Assert: Kết quả trả về gồm chính xác: `volume`, `adv20`, `implied_volatility_mean_skew_30`, `subindustry`.
   - Assert: Không có bất kỳ trường nào có hậu tố `_1080` hay trường BCTC quý nào.
2. **Test 2: Context Compiler không còn Quota Stuffing (`test_context_compiler_vfr_field_count`)**:
   - Assert: Danh sách `prompt_fields` có độ dài từ 4 đến 6 trường.
   - Assert: Không còn tồn tại trường BCTC quý trong các giả thuyết thanh khoản/intraday.
3. **Test 3: Toàn bộ Unit Test Suite**:
   - Chạy `uv run pytest tests/unit -m "not slow" -q` đạt 100% pass.

---

## 5. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

- [x] 100% datafields nạp vào prompt đều có nguồn gốc từ Vector Search theo từng description của giả thuyết.
- [x] Số lượng trường nạp cho Expression Agent giảm từ 20-25 trường xuống còn đúng 4-6 trường tinh hoa.
- [x] Triệt tiêu hoàn toàn hiện tượng nhầm lẫn ngữ nghĩa (như "turnover" nhầm sang BCTC quý, "skew" nhầm sang kỳ hạn 3 năm).
- [x] Bộ test suite và linter chạy sạch sẽ (`ruff check`, `mypy`, `pytest` 100% pass).
