# Kế hoạch Triển khai: Tách Biệt Truy Vấn Ngữ Nghĩa khỏi Blacklist Khử Trùng, Ánh Xạ Phân Loại Danh Mục và Phân Bổ Hạn Ngạch Thích Ứng

- **Trạng thái**: APPROVED
- **Ngày tạo**: 2026-09-09
- **Tài liệu tham chiếu**:
  - Quyết định kiến trúc: `docs/decisions/49-thematic-field-retrieval-and-blacklist-decoupling.md`
  - Báo cáo trace lỗi: `worldquant:autonomous_run: 01345665b4d97c711027ac53b2d4297d`

---

## 1. Phạm vi & Mục tiêu
Khắc phục 4 điểm nghẽn trong cơ chế lựa chọn `selected_prompt_fields`:
1. Tách biệt negative constraints/blacklist khỏi `packet.hypothesis` query.
2. Thiết lập Taxonomy Mapping giữa đề tài nghiên cứu và danh mục Brain Catalog.
3. Chuyển đổi phân bổ hạn ngạch từ cố định 25% Fundamental sang Thematic-Adaptive Quota.
4. Mở rộng bộ stopwords ngăn ngừa rác BM25.

---

## 2. Phân chia Subagent & Phạm vi Độc lập (Non-Overlapping Delegation)

### Subagent 1: `subagent-retrieval-taxonomy-and-stopwords`
- **Phạm vi file**: `src/brain_research/application/context_compiler.py`, `src/brain_research/domain/catalog_data.py`.
- **Nhiệm vụ**:
  - Mở rộng `COMMON_STOPWORDS`.
  - Định nghĩa `THEME_CATEGORY_MAPPING` chuẩn hóa danh mục trừu tượng (`SHORT_INTEREST`, `SENTIMENT`, v.v.) sang danh mục Catalog Brain.
  - Cập nhật hàm `retrieve_semantic_fields` để áp dụng ánh xạ danh mục, hỗ trợ Thematic-Adaptive Quota, và tăng cường kiểm tra `excluded_field_names`.
- **TDD Contract**: Viết test trong `tests/unit/test_thematic_field_retrieval.py` kiểm tra Stopwords, Taxonomy Mapping, và Adaptive Quotas.

### Subagent 2: `subagent-agent-generator-decoupling`
- **Phạm vi file**: `src/brain_research/agents/alpha_agent.py`, `src/brain_research/application/generation.py`.
- **Nhiệm vụ**:
  - Trong `AlphaAgent.generate`: Không nối trực tiếp `negative_constraints` / blacklist vào `packet.hypothesis`. Thay vào đó, truyền riêng `negative_constraints` qua kwargs và trích xuất các field names trong biểu thức bị cấm để truyền vào `excluded_field_names`.
  - Trong `AlphaGenerator.generate`: Nhận `negative_constraints` và inject vào phần system prompt của LLM một cách độc lập; truyền `excluded_field_names` vào `_select_prompt_fields`.
- **TDD Contract**: Viết test trong `tests/unit/test_blacklist_decoupling_and_prompt_fields.py` kiểm tra xem `packet.hypothesis` giữ nguyên không bị ô nhiễm khi có excluded_expressions và các trường bị loại không bị chọn lại vào `selected_prompt_fields`.

---

## 3. Tiêu chuẩn Nghiệm thu & Handoff Evidence
- Chạy `uv run pytest tests/unit/test_thematic_field_retrieval.py tests/unit/test_blacklist_decoupling_and_prompt_fields.py tests/unit/test_context_compiler.py -q`.
- Chạy toàn bộ test suite: `uv run pytest tests/unit -m "not slow" -q`.
- Chạy linter: `uv run ruff check src tests main.py`.
