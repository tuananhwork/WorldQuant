# Đặc tả kỹ thuật — Dynamic và Semantic Field Selection cho Generation Prompt

**Trạng thái:** DRAFT  
**Ngày cập nhật:** 2026-09-05  
**Mục tiêu:** Loại bỏ các cụm trường tĩnh (TOPIC_CLUSTERS), regex từ khóa thô sơ và thiên kiến thứ tự lấy mẫu trong `_select_prompt_fields`, chuyển sang cơ chế chọn trường động dựa trên active catalog metadata và độ liên quan ngữ nghĩa.  
**Nguồn tham chiếu:** `src/brain_research/application/generation.py`; `src/brain_research/domain/catalog_data.py`; Audit report residual bias; WQB live catalog.  
**Assumption:** Active BrainCatalog chứa đầy đủ danh sách fields với category, description, type. Nếu chạy trên synthetic/custom catalog nhỏ, hệ thống tự thích ứng phân tầng theo các category thực tế có mặt.  
**Câu hỏi mở:** Có nên cache kết quả TF-IDF/embedding index của catalog description để tối ưu hóa thời gian chạy cho các vòng lặp lặp lại hay không.  
**Người/agent tạo:** DeepSeek Harness Supervisor  
**Change log:** 2026-09-05 — Khởi tạo đặc tả kỹ thuật dynamic field selection.

---

## 1. Bối cảnh và Vấn đề Hiện tại
Hàm `_select_prompt_fields` trong `src/brain_research/application/generation.py` hiện vẫn tồn tại các điểm nghẽn gây bias nghiêm trọng:
1. **Phụ thuộc vào từ điển tĩnh `TOPIC_CLUSTERS`**: Mặc dù catalog live chứa hơn 4.367 trường, hàm chỉ truy xuất quanh quẩn khoảng 88 trường trong `TOPIC_CLUSTERS` (`catalog_data.py`).
2. **Regex từ khóa thô sơ**: Gom hypothesis về chủ đề bằng các chuỗi `any(k in text for k in ["price", "volume", ...])`, dẫn đến phần lớn các bài nghiên cứu bị quy chụp về `price_volume` hoặc `fundamental_ratios`.
3. **Thứ tự lấy mẫu cố định**: Luôn ưu tiên `PRICE_VOLUME` trước, sau đó đến `ANALYST`, `FUNDAMENTAL`, khiến context của LLM bị tràn bởi dữ liệu giá/khối lượng.
4. **Hardcode nhóm phân loại**: Gán cứng `("subindustry", "sector", "industry")` mà không kiểm tra xem active catalog có hỗ trợ hay không.

---

## 2. Thiết kế Kiến trúc Mới

### 2.1. Đọc Metadata trực tiếp từ Active Catalog
* Không phụ thuộc vào `TOPIC_CLUSTERS` hay `FIELD_MAPPINGS` tĩnh của module `catalog_data`.
* Thu thập toàn bộ `catalog.fields`. Mỗi trường được chuẩn hóa `category` dựa trên trường thuộc tính của chính nó.
* Tự động trích xuất các trường phân nhóm (classification fields) dựa trên `field.is_group`, `field.type == "GROUP"` hoặc category `CLASSIFICATION`.

### 2.2. Semantic / Lexical Relevance Scoring
* Trích xuất toàn bộ văn bản ngữ cảnh từ `ResearchPacket`: `hypothesis + claims + formula_patterns`.
* Tính điểm liên quan (Relevance Score) giữa văn bản packet và mô tả trường (`field.description` hoặc `field.name`) bằng phương pháp BM25/TF-IDF nhẹ hoặc token matching có trọng số nghịch đảo tần suất (IDF).
* Top các trường có điểm liên quan cao nhất sẽ được đưa vào danh sách ưu tiên.

### 2.3. Stratified Reservoir Sampling (Lấy mẫu phân tầng ngẫu nhiên đồng đều)
* Gom các trường trong catalog thành các nhóm danh mục thực tế: ví dụ `ANALYST`, `FUNDAMENTAL`, `PRICE_VOLUME`, `NEWS_SENTIMENT`, `MICROSTRUCTURE`, `MODEL`, v.v.
* Với mỗi danh mục có mặt trong catalog, lấy ngẫu nhiên có seed (hoặc lấy top theo điểm liên quan) một lượng trường nhất định (ví dụ 4–6 trường mỗi nhóm).
* Không có danh mục nào được ưu tiên cố định ở đầu danh sách.

### 2.4. Khám phá trường mới (Exploration / Cartography Awareness)
* Khi có `ResearchMemory` hoặc `cartography`, kiểm tra số lần trường đã xuất hiện trong các thử nghiệm trước.
* Ưu tiên đưa vào prompt các trường chưa hoặc ít được thử nghiệm nhằm kích thích LLM tìm kiếm tín hiệu ở những vùng dữ liệu mới.

---

## 3. Hợp đồng Giao diện (Contract)

```python
def _select_prompt_fields(
    catalog: BrainCatalog,
    packet: ResearchPacket,
    *,
    topic: str | None = None,
    memory: Any | None = None,
    max_fields: int = 60,
) -> list[str]:
    """Select dynamic, diverse, and semantically relevant fields strictly from active catalog.
    
    Guarantees:
    1. Returns only fields present in catalog.field_names.
    2. Does not rely on static hardcoded cluster dictionaries.
    3. Stratified across all available categories present in the active catalog.
    4. Deterministic under identical seeds/inputs, but free of fixed category order bias.
    """
```

---

## 4. Tiêu chí Chấp nhận (Acceptance Criteria) & Kiểm thử
1. **Custom Catalog Test**: Khi truyền vào custom catalog chỉ có các trường lạ (`alpha_signal_1`, `custom_ratio`, `esg_metric`), hàm vẫn hoạt động bình thường, không ném lỗi do thiếu các trường cơ bản (`close`, `open`).
2. **Category Balance**: Tập trường được chọn không bị áp đảo bởi `PRICE_VOLUME` (không quá 25% tổng số trường nếu catalog có đa dạng categories).
3. **Semantic Relevance**: Khi hypothesis tập trung vào "earnings surprise and analyst expectations", tập trường trả về phải chứa các trường thuộc nhóm `ANALYST` có mô tả tương ứng.
4. **Fail-closed**: Nếu catalog rỗng, hàm trả về danh sách rỗng `[]`.
