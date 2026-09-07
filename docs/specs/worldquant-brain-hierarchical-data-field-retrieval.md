# Đặc tả Kỹ thuật: Phễu Lọc Phân Cấp và Truy Xuất Lai Ghép cho Data Fields

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-08  
**Tác giả:** WorldQuant Brain Alpha Engineering Agent  
**Tham chiếu:** `docs/decisions/36-hierarchical-vector-hybrid-data-field-retrieval.md`

---

## 1. Mục tiêu (Objective)
Xây dựng cơ chế lọc phân cấp (Region, Universe, Delay, Dataset, Category) kết hợp truy xuất lai ghép (Vector Cosine Similarity / Semantic Score + BM25 Lexical Score) để lựa chọn 10–25 trường dữ liệu tối ưu nhất từ danh mục lên tới 100.000+ trường, loại trừ 100% rủi ro chọn nhầm thị trường hoặc lệch delay khi mô phỏng trên WorldQuant BRAIN.

---

## 2. Hợp đồng Dữ liệu (Data Contracts)

### 2.1. Cập nhật Model `CatalogField` (`src/brain_research/domain/alpha.py`)
Bổ sung các thuộc tính phân cấp:
```python
class CatalogField(StrictModel):
    name: str
    category: str
    description: str = ""
    data_type: str = "unknown"
    recommended_operators: list[str] = Field(default_factory=list)
    dataset_id: str | None = None
    subcategory: str | None = None
    region: str | None = None
    universe: str | None = None
    delay: int | None = None
    coverage: float | None = None
    date_coverage: float | None = None
    is_licensed: bool = True
```

### 2.2. Cập nhật Model `ActiveHypothesisModel` (`src/brain_research/graph/autonomous.py`)
Bổ sung trường sinh keywords có cấu trúc:
```python
class ActiveHypothesisModel(BaseModel):
    statement: str
    mechanism: str
    expected_direction: str
    falsification_criteria: list[str]
    target_categories: list[str] = Field(
        default_factory=list,
        description="Top 2-3 relevant dataset categories: e.g. ['ANALYST_ESTIMATES', 'SHORT_INTEREST', 'FUNDAMENTAL']"
    )
    target_field_keywords: list[str] = Field(
        default_factory=list,
        description="5-8 concrete financial keywords/proxies: e.g. ['eps_forecast', 'analyst_dispersion', 'target_price']"
    )
```

### 2.3. Chữ ký Hàm `retrieve_semantic_fields` (`src/brain_research/application/context_compiler.py`)
```python
def retrieve_semantic_fields(
    catalog: BrainCatalog | Any,
    packet: ResearchPacket,
    topic: str | None = None,
    *,
    min_fields: int = 10,
    max_fields: int = 25,
    region: str | None = None,
    delay: int | None = None,
    universe: str | None = None,
    min_coverage: float = 0.30,
    target_keywords: list[str] | None = None,
    target_categories: list[str] | None = None,
) -> list[str]:
```

---

## 3. Quy trình Thực thi (Execution Pipeline)

1. **Lọc Cứng (Hard Gate):**
   - Loại bỏ trường có `field.region` không khớp `region` (hoặc không phải `GLO` / rỗng).
   - Loại bỏ trường có `field.delay` khác `delay` (nếu được cấu hình).
   - Loại bỏ trường có `field.coverage < min_coverage` (nếu có thông tin coverage).
   - Loại bỏ trường có `is_licensed == False`.
2. **Xếp Hạng Lai Ghép (Hybrid Semantic & Lexical Ranking):**
   - Tạo tập truy vấn từ `packet.hypothesis`, `packet.mechanism`, `packet.conditioning`, và `target_keywords`.
   - Tính điểm ngữ nghĩa (Cosine / Semantic overlap + BM25).
   - Thưởng điểm nếu trường thuộc `target_categories` hoặc `TOPIC_CLUSTERS`.
3. **Phân Bổ và Khử Trùng (Stem Deduplication & Quota Guarantee):**
   - Đảm bảo 2 trường `CLASSIFICATION` (`subindustry`, `sector`).
   - Đảm bảo các trường `PRICE_VOLUME` cơ sở.
   - Khử trùng lặp theo `_metric_stem` (tối đa 1 trường/họ ở Pass 1, tối đa 2 ở Pass 2).
   - Trả về Top 10–25 trường.

---

## 4. Tiêu chí Chấp nhận (Acceptance Criteria)
- 100% trường được chọn thỏa mãn đúng `region` và `delay`.
- Biến `target_field_keywords` do LLM sinh ra được sử dụng để định hướng truy xuất.
- Tất cả unit tests liên quan pass sạch sẽ.
