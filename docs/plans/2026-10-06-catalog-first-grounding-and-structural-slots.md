# Kế hoạch Triển khai: Cơ Chế Lựa Chọn Datafields Neo Thực Tế (Catalog-First Grounding) Và 4 Khe Cấu Trúc Chức Năng (ADR-165)

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-10-06  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Thực thi các quyết định kiến trúc tại ADR-165 nhằm chấm dứt triệt để hiện tượng lệch pha giữa Giả thuyết và Trường dữ liệu thực tế trên sàn WorldQuant Brain; đưa vào vận hành 3 trụ cột kỹ thuật:
1. Neo thực thể dữ liệu thực tế vào Giả thuyết (Catalog-First Grounding).
2. Phân loại và ép khuôn dữ liệu theo 4 Khe Cấu Trúc Chức Năng (Structural Functional Slots: Signal, Scale Normalizer, Interaction, Grouping).
3. Mở rộng pool ứng viên Vector Retrieval (VFR `top_k=5`) với bộ lọc an toàn và Semantic Reranking.

**Nguồn tham chiếu:**
- Quyết định kiến trúc: [`docs/decisions/165-catalog-first-grounding-and-structural-slot-datafield-selection.md`](../decisions/165-catalog-first-grounding-and-structural-slot-datafield-selection.md)
- Báo cáo kiểm toán Trace: `7b2190b548b410cca7837cad7147eb58`
- Quy tắc phát triển: `docs/dev_rules/CLAUDE.md`, `docs/dev_rules/LLM_PROMPT_RULES.md`, `docs/dev_rules/AI_DOCUMENT_RULES.md`

**Assumptions:**
- Kho dữ liệu Qdrant vector store (`data/qdrant_datafield_catalog`) chứa đầy đủ 4,367 trường dữ liệu phong phú của WorldQuant Brain với metadata chính xác.
- Mô hình nhúng `BAAI/bge-small-en-v1.5` hoạt động ổn định và sẵn sàng cho batch search `top_k=5`.

**Câu hỏi mở:**
- Có cần giới hạn số lượng Scale Normalizers tối đa là 2 trường trên mỗi prompt hay không để tránh làm loãng không gian biểu thức.

**Change log:**
- 2026-10-06: Khởi tạo kế hoạch thực thi chi tiết gồm 4 giai đoạn kỹ thuật.
- 2026-10-06: Hoàn tất triển khai trọn vẹn 4 giai đoạn kỹ thuật theo ADR-165; kiểm thử 100% PASS.

---

## 1. Phạm vi & Kiến trúc Kỹ thuật (Scope & Architecture)

### 1.1. Luồng dữ liệu mới (New Pipeline Flow)
```
1. research_manager: Chọn theme/opportunity (e.g. QUALITY_PROFITABILITY)
       ↓
2. discover_theme_catalog_anchors: Trích xuất 12-15 anchors thực tế từ Catalog
       ↓
3. hypothesis_agent: Sinh giả thuyết KÈM neo chặt vào danh mục anchors
       ↓
4. retrieve_fields_by_vector_descriptions: VFR top_k=5 pool + Filter an toàn
       ↓
5. organize_structural_field_slots: Phân loại 4 Khe Cấu Trúc
   - Slot 1: Signal (Tử số)
   - Slot 2: Scale Normalizer (Mẫu số USD)
   - Slot 3: Interaction (Khối lượng/Biến động)
   - Slot 4: Grouping (Ngành/Nhóm)
       ↓
6. expression_agent / Alpha Modeler: Viết công thức tuân thủ chuẩn tỷ số thứ nguyên
       ↓
7. browser_simulate: Mô phỏng batch trên WorldQuant Brain
```

---

## 2. Kế hoạch Thực thi Chi tiết (Phased Execution)

### Giai đoạn 1: Xây dựng Bộ Neo Dữ Liệu Thực Tế (Catalog Anchors Discovery)
- **Tập tin tác động**: `src/brain_research/application/context_compiler.py`
- **Nội dung thực hiện**:
  1. Xây dựng hàm `discover_theme_catalog_anchors(catalog, theme, max_anchors=15)`:
     - Lọc các trường trong catalog thuộc danh mục liên quan tới theme (Fundamental, Analyst, Option, Price Volume).
     - Áp dụng các điều kiện: `is_event is False`, `coverage >= 0.65`, không thuộc danh sách blacklist/quarantine.
     - Sắp xếp theo độ bao phủ (coverage) và mức độ tiêu biểu của trường.
     - Trả về danh sách tên trường và mô tả ngắn gọn (e.g. `"cashflow_op (Operating Cash Flow)", "enterprise_value (Enterprise Value)"`).
  2. Cập nhật `src/brain_research/graph/nodes/hypothesis_nodes.py`:
     - Trước khi gọi LLM sinh `ResearchHypothesisBatch`, gọi `discover_theme_catalog_anchors`.
     - Tiêm danh sách anchors vào User Prompt của `hypothesis_agent` kèm chỉ thị bắt buộc neo vào dữ liệu thực tế.

### Giai đoạn 2: Nâng cấp Vector Field Retrieval Pool (`top_k=5`)
- **Tập tin tác động**: `src/brain_research/application/context_compiler.py`
- **Nội dung thực hiện**:
  1. Trong `retrieve_fields_by_vector_descriptions`:
     - Thay đổi tham số gọi Qdrant từ `top_k=1` sang `top_k=5`.
     - Với mỗi mô tả, duyệt qua 5 ứng viên từ cao xuống thấp điểm cosine similarity:
       - Kiểm tra rào cản `region`, `delay`, `universe`, `min_coverage`, `is_short_horizon_context`.
       - Chọn trường đầu tiên vượt qua toàn bộ rào cản đưa vào danh sách ứng viên.
     - Đảm bảo danh sách `selected` luôn thu thập đủ từ 4 đến 6 trường tinh hoa, triệt tiêu nguy cơ rỗng tập trường.

### Giai đoạn 3: Phân Định 4 Khe Cấu Trúc Chức Năng (Structural Slots)
- **Tập tin tác động**: `src/brain_research/application/generation/formatting.py`, `src/brain_research/application/generation/generator.py`
- **Nội dung thực hiện**:
  1. Trong `formatting.py`:
     - Xây dựng dataclass / helper `StructuralFieldSlots` phân loại các trường được chọn thành 4 nhóm:
       - `signal_fields`: Các trường tài chính, dự báo, bất thường (Tử số).
       - `scale_normalizers`: Các trường đo lường quy mô tài sản (`cap`, `enterprise_value`, `assets`, `sales`, `equity`).
       - `interaction_fields`: Các trường thanh khoản, biến động (`volume`, `adv20`, `sharesout`, `parkinson_volatility`).
       - `grouping_fields`: Các trường phân ngành (`subindustry`, `industry`, `sector`).
  2. Trong `generator.py`:
     - Hiển thị rõ 4 khe cấu trúc trong User Prompt cho LLM Modeler.
     - Bổ sung quy tắc toán học bắt buộc:
       - *"FINANCIAL RATIO CONSISTENCY: Every accounting dollar signal from Slot 1 must be divided by a scale normalizer from Slot 2 before ranking. Do not divide dollar metrics by volume shares."*

### Giai đoạn 4: Kiểm Thử Đơn Vị & Kiểm Chứng TDD
- **Tập tin tạo mới**: `tests/unit/test_catalog_first_grounding_adr165.py`
- **Kiểm tra hồi quy**: Chạy toàn bộ test suite `tests/unit/` bảo đảm không có hồi quy và ruff clean.

---

## 3. Tiêu chí Nghiệm thu & Rào cản An toàn (Acceptance Criteria & Guardrails)

1. `discover_theme_catalog_anchors` hoạt động chuẩn xác với mọi theme tài chính, trả về 12–15 trường có $Coverage \ge 0.65$.
2. Giả thuyết sinh ra từ `hypothesis_agent` chứa các trường bám sát danh sách anchors thực tế.
3. `retrieve_fields_by_vector_descriptions` với `top_k=5` không bao giờ trả về danh sách rỗng khi kho dữ liệu có trường hợp lệ.
4. Prompt của Alpha Modeler hiển thị 4 khe cấu trúc rõ ràng và cấm chia lệch thứ nguyên USD/Shares.
5. 100% unit tests đạt PASS (`exit code 0`).
6. `uv run ruff check src tests main.py` sạch 0 cảnh báo.

---

## 4. Điều kiện Rollback & Dừng khẩn cấp (Rollback & Stop Conditions)

- Nếu việc nạp anchors vào prompt của `hypothesis_agent` làm vượt ngưỡng context token (> 4,000 ký tự), thực hiện rút gọn danh sách anchors xuống Top 10 trường tiêu biểu nhất.
- Nếu Qdrant vector search gặp lỗi bộ nhớ khi chạy batch `top_k=5`, fallback êm dịu về `top_k=3`.
