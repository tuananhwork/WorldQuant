# 44. Implementation of Catalog Field Expansion & Formula De-biasing (Module 4)

**Trạng thái:** ACCEPTED  
**Ngày cập nhật:** 2026-09-08  
**Tác giả:** Subagent  
**Mục tiêu:** Khử triệt để hiện tượng lặp lại các công thức thiên kiến (`open - close`, `reverse(ts_zscore(returns, ...))`, `sales / equity`), mở rộng không gian tìm kiếm sang toàn bộ 4,367 trường dữ liệu trong BrainCatalog (Analyst estimates, News, Balance Sheet, Cashflow, Options) và đa dạng hóa toán tử FASTEXPR.

---

## 1. Bối cảnh & Vấn đề

Audit mã nguồn và cơ sở dữ liệu SQLite (`.local/brain-research.db`) xác định 4 nguyên nhân cốt lõi gây ra thiên kiến công thức:
1. `src/brain_research/application/manager.py`: `DYNAMIC_THEME_TEMPLATES` chứa danh sách `candidate_fields` tĩnh (`close, open, returns, sales, equity`) cho từng chủ đề đầu tư.
2. `src/brain_research/application/planner.py`: Hàm `formulate_hypothesis_from_opportunity` chèn đuôi `(Utilizing key factors: {fields_str})` vào câu hypothesis, làm thuật toán BM25 gán điểm cao bất thường cho các trường này.
3. `src/brain_research/application/context_compiler.py`: Hàm `retrieve_semantic_fields` phân bổ quota mặc định ép 35% Price/Volume và 35% Fundamental cơ bản, chiếm dụng 70% ngân sách 20 trường và đẩy ra ngoài các trường thay thế.
4. `src/brain_research/application/generation.py`:
   - `_format_compact_experiment_feedback` in nguyên văn chuỗi biểu thức thất bại (`- [FAILED - {reason}]: '{expr}' -> Fix: ...`), khiến LLM sao chép và đột biến lại chính subtree đó.
   - `_catalog_fallback_expressions` hardcode các markers và generator cố định cho `pb`, `pe`, `sales`, `returns`, `close`, `open`.

---

## 2. Giải pháp Thực thi

1. **`src/brain_research/application/manager.py`**:
   - Loại bỏ các danh sách cứng `candidate_fields` khỏi `DYNAMIC_THEME_TEMPLATES`.
   - Bổ sung `target_categories` (vd: `["analyst"]`, `["news"]`, `["fundamental"]`, `["options"]`, `["pv"]`) và `target_keywords` (vd: `["growth", "revision", "margin", "forecast"]`).
   - Cập nhật các hàm liên quan trong `ResearchOpportunityEngine` để trích xuất hoặc tương thích ngược.

2. **`src/brain_research/application/planner.py`**:
   - Trong `formulate_hypothesis_from_opportunity`, loại bỏ đoạn chuỗi ` (Utilizing key factors: {fields_str})`.
   - Giữ câu phát biểu giả thuyết thuần túy về mặt cơ chế kinh tế và chủ đề.

3. **`src/brain_research/application/context_compiler.py`**:
   - Trong `retrieve_semantic_fields`: xóa bỏ hạn ngạch mặc định 35% PV và 35% Fundamental.
   - Khi không có `effective_categories`, phân bổ quota đồng đều/đa dạng qua các danh mục có sẵn trong catalog (Analyst, Fundamental, News, Price Volume, Options, Model, Social Media), bảo đảm ít nhất 50% số trường đến từ các danh mục thay thế (non-price, non-basic).

4. **`src/brain_research/application/generation.py`**:
   - Trong `_format_compact_experiment_feedback`: mask cú pháp raw expression `'{expr}'`. In thông tin ẩn danh theo chủ đề hoặc cấu trúc trừu tượng (vd: `(Prior signal candidate in this theme)`), loại bỏ khả năng LLM sao chép công thức cũ.
   - Trong `_catalog_fallback_expressions`: lấy mẫu động các trường trên nhiều category khác nhau của active catalog, sử dụng tập toán tử phong phú (`group_neutralize`, `ts_decay_linear`, `ts_zscore`, `rank`, `ts_mean`, `group_rank`, `trade_when`).

---

## 3. Tiêu chí Chấp nhận (Acceptance Criteria) & Kế hoạch Kiểm thử

1. Unit test toàn bộ các file sửa đổi pass 100%:
   - `tests/unit/test_context_compiler.py`
   - `tests/unit/test_generation.py`
   - `tests/unit/test_debiasing_generation.py`
   - `tests/unit/test_prompt_debiasing_and_english_standardization.py`
   - `tests/unit/test_planner_dynamic_selection.py`
   - `tests/unit/test_planner_debiasing.py`
   - `tests/unit/test_hierarchical_field_retrieval.py`
2. Không còn `(Utilizing key factors:` trong câu hypothesis được sinh ra.
3. Phản hồi feedback không in lộ nguyên chuỗi công thức `'{expr}'`.
4. Prompt fields phân bổ đa dạng, không bị độc quyền bởi 70% Price/Volume + Fundamental Basic.
