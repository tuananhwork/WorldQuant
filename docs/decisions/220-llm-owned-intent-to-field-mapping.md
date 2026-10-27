# Quyết định Kiến trúc 220: LLM Chịu Trách Nhiệm Ánh Xạ Intent → Datafield

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-27  
**Tác giả / Agent:** Claude Code  
**Mục tiêu:** Thay các bảng từ vựng viết cứng (intent → tên field, intent → từ đồng nghĩa, topic → intent mồi) bằng ánh xạ do LLM quyết định và mã chỉ kiểm chứng với catalog.

**Nguồn tham chiếu:** ADR-76, ADR-212, ADR-219; `docs/dev_rules/LLM_PROMPT_RULES.md` (zero sample hardcoding, zero priming).

## 1. Quyết định

1. **`IntentGroundingTask`** (`llm_contracts/intent_grounding/`): với mỗi intent chưa được ground, mã truy hồi một shortlist field từ metadata catalog (trùng token + các field có coverage cao nhất của từng category) và LLM chọn field đo lường intent (hoặc rỗng). `IntentGroundingService` chỉ nhận tên nằm trong shortlist; lỗi LLM hoặc thiếu client → intent không được ground (fail-closed).
2. **Kết quả lưu ở `GraphState.intent_field_hints`** (intent chuẩn hóa → field; danh sách rỗng nghĩa là đã hỏi và không field nào phù hợp) và được `FieldIntentMapper(intent_hints=...)` dùng thay `_approved_proxy_names`.
3. **Cartographer khai báo độ phủ**: `DataCartographyConceptMapping.satisfies_intents` liệt kê intent bắt buộc mà concept đo; `cartography_intent_map` chỉ coi intent được phủ khi LLM khai báo (hoặc tên concept trùng khớp), bỏ bảng `_INTENT_SEMANTIC_TOKENS`.
4. **Intent mồi lấy từ catalog**: `field_role` của các field trong category được cấp phát (hoặc khóa category), không còn `_TOPIC_INTENT_SEEDS`, `_CATALOG_INTENT_FALLBACKS`, `_INTENT_GENERALIZATIONS`, `_INTENT_CATEGORY_KEYWORDS`.
5. Xóa `_approved_proxy_names`, danh sách tên field trong `_field_authoritative` và fallback gán intent lạ cho field bất kỳ.

## 2. Hệ quả

- Hypothesis stage tốn thêm một lời gọi LLM cho các intent mới (có cache trong state).
- Intent trừu tượng không được ground sẽ không có mapping tiền cartography; cartographer (LLM có công cụ) vẫn là nguồn quyết định cuối.
- Chất lượng mapping phụ thuộc shortlist và prompt; cần theo dõi bằng trace `llm:IntentGrounding`.
