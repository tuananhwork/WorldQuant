# Quyết định Kiến trúc 213: Khai Tử Ràng Buộc FactorTheme Cứng & Khai Phóng Toàn Diện 100% Không Gian 4,367 Trường Catalog (FactorTheme Purge & Full 4,367 Catalog Liberation)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-13  
**Tác giả / Agent:** AI Agent  
**Mục tiêu:** Xóa bỏ triệt để các rào cản gò bó của 2 Enums theme cố định (`FactorTheme` 7 themes và `InvestmentThemeEnum` 8 themes), chuyển đổi toàn bộ cơ chế định hướng đề tài sang chuỗi tự do (`topic: str`) cho phép LLM tự do sáng tạo mọi ý tưởng lượng hóa không giới hạn; đồng thời khắc phục bẫy sụp đổ Vector Store từ 4,367 trường xuống 101 trường (`vector_store.py:75`) và bẫy `get_catalog_subset` (`catalog_data.py`), mở khóa toàn diện 4,367 trường dữ liệu trên toàn hệ thống.  
**Nguồn tham chiếu:**
- `docs/plans/2026-10-13-complete-purge-of-factortheme-and-full-catalog-liberation.md`
- `docs/decisions/201-complete-purge-of-factor-theme-and-hardcoded-thematic-residue.md`
- `docs/decisions/212-pure-llm-sovereignty-fail-closed-and-diagnostic-reprompt.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
**Phạm vi tác động:**
- `src/brain_research/adapters/vector_store.py`
- `src/brain_research/domain/catalog_data.py`
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `src/brain_research/graph/nodes/hypothesis_contract.py`
- `src/brain_research/application/theme_diversification.py`
- `src/brain_research/application/thematic_research.py`
- `src/brain_research/agents/data_cartographer/agent.py`
- `tests/unit/test_full_catalog_and_topic_liberation_adr213.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Kiểm toán hệ thống phát hiện 3 mâu thuẫn lớn giữa thiết kế Pure LLM và mã nguồn thực tế:
1. **Sự Tồn Tại Song Song Của 2 Enums Theme Cố Định:**
   - Hệ thống vẫn duy trì `FactorTheme` (7 themes) và `InvestmentThemeEnum` (8 themes).
   - Trong `hypothesis_nodes.py:804-809` và `963-966`, hệ thống phát lệnh `MANDATE` ép LLM: *"Formulate a novel, orthogonal hypothesis exploring an alternative economic mechanism under the investment theme '{active_theme.value.upper()}'"*.
   - Trong `theme_diversification.py:18-80`, `THEME_GUIDANCE_CATALOG` đóng khung sẵn các từ khóa cứng (`est_eps`, `short_interest_ratio`, `options_skew`...) khiến LLM bị ép vào các lối mòn quen thuộc.
2. **Bẫy Sụp Đổ Vector Store In-Memory (`vector_store.py:75`):**
   - Khi Qdrant Client gặp khóa tiến trình (`data/qdrant_datafield_catalog/.lock`), nhánh fallback in-memory gọi `catalog=default_catalog()`, nạp chỉ **101 trường** thay vì 4,367 trường!
3. **Bẫy `get_catalog_subset` (`domain/catalog_data.py:1686`):**
   - Hàm chọn trường lọc qua mảng tĩnh `BRAIN_FIELDS_CATALOG` (101 trường), hoàn toàn bỏ quên 4,266 trường còn lại trong snapshot.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Khai Phóng 100% 4,367 Trường Cho Vector Store & Catalog Lookup:**
   - Sửa `vector_store.py:75`: Luôn nạp `resolve_active_catalog()` (4,367 trường) ngay cả khi chạy trên in-memory fallback.
   - Sửa `get_catalog_subset()`: Lấy danh sách trường từ `resolve_active_catalog()` thay vì 101 trường tĩnh.
   - Sửa `_synthesize_fallback_contract()` trong `data_cartographer/agent.py`: Chọn động các trường có độ phủ cao từ catalog thực tế thay vì danh sách 5 trường cố định.
2. **Tự Do Hóa Đề Tài & Ý Tưởng Của LLM:**
   - Chuyển toàn bộ định danh chủ đề nghiên cứu sang chuỗi tự do (`str`): LLM tự do đề xuất tên bất thường thị trường (`anomaly_name`) và cơ chế kinh tế (`economic_mechanism`).
   - Xóa bỏ câu lệnh ép buộc `MANDATE: ... under the investment theme ...` trong prompt của `hypothesis_nodes.py`. Thay bằng hướng dẫn mở khám phá mọi bất đối xứng thông tin, ma sát thị trường hay hành vi nhà đầu tư trên toàn bộ vũ trụ chỉ định.
   - Mở rộng `ThemeBanditEngine` và `THEME_GUIDANCE_CATALOG`: Cho phép tiếp nhận bất kỳ chủ đề tự do nào mà không ép lọc theo các từ khóa cứng.
3. **Bảo Toàn Tương Thích Ngược:**
   - Giữ nguyên các định nghĩa `FactorTheme` và `InvestmentThemeEnum` như các bí danh tương thích ngược (String Enum Aliases) để các code cũ hoặc script báo cáo không bị gãy.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tích cực:** LLM hoàn toàn được giải phóng khỏi 8 chiếc hộp đề tài định sẵn; toàn bộ 4,367 trường dữ liệu trong snapshot và Qdrant được kích hoạt 100% ở mọi chế độ runtime.
- **Rủi ro & Kiểm soát:** Đảm bảo các bài kiểm thử đơn vị hiện có không bị ảnh hưởng nhờ cơ chế alias tương thích ngược.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. `vector_store.py` luôn lập chỉ mục 4,367 trường ngay cả trên in-memory fallback.
2. `get_catalog_subset()` trả về các trường từ tập 4,367 trường snapshot.
3. Prompt trong `hypothesis_nodes.py` không còn chứa lệnh ép buộc theme định sẵn.
4. Test suite mới `tests/unit/test_full_catalog_and_topic_liberation_adr213.py` đạt 100% PASS.
