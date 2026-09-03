# Prompt triển khai: Truyền metadata catalog field có kiểm soát cho LLM

**Trạng thái:** READY FOR IMPLEMENTATION — chạy sau strict-live-catalog-prompt-fields
**Ngày cập nhật:** 2026-08-27
**Mục tiêu:** Cho LLM semantic metadata đủ để chọn field đúng, không truyền raw market data.
**Nguồn tham chiếu:** `src/brain_research/domain/alpha.py:18-65`; `src/brain_research/adapters/browser_use.py:265-301`; `src/brain_research/adapters/direct_api.py`; `src/brain_research/application/generation.py:885-1026`; `src/brain_research/application/llm.py:105-182`.
**Assumption:** Live/fixture API có thể trả shape khác nhau; không đoán metadata thiếu.
**Câu hỏi mở:** Metadata nào ổn định cần xác minh bằng live probe; thiếu thì ghi unknown/TBD.
**Người/agent tạo:** Codex
**Change log:** 2026-08-27 — tạo brief metadata boundary.

## Phạm vi

Bổ sung category, description, data type, recommended operators nếu upstream cung cấp. Không truyền panel values, credentials, cookies hay raw payload dư thừa.

## FACT hiện trạng

- `CatalogField` đã có metadata fields.
- Browser adapter đang gán `category=account`, `description=live catalog field`, làm mất metadata upstream.
- Prompt hiện format chủ yếu tên field.

## Yêu cầu triển khai

1. Chuẩn hóa parser field từ direct API và browser/CDP cho các response shape đã quan sát.
2. Bảo toàn metadata scalar/list an toàn; loại nested payload ngoài contract.
3. Metadata thiếu dùng empty/unknown, không hallucinate.
4. Format compact deterministic, ví dụ `field_name [category=..., type=..., description=..., operators=...]`.
5. Chỉ format field đã strict selector chọn; không dump toàn catalog.
6. Compiler vẫn dùng exact field name làm expression token.
7. Thêm tests rich/missing/malformed metadata và custom catalog.
8. Test prompt không chứa raw numeric series hoặc API object payload.

## Acceptance criteria

- LLM nhận exact field name và metadata compact.
- Field ngoài active catalog không xuất hiện.
- Missing metadata không crash và không bị bịa.
- Prompt bounded; không raw values/secret.
- Existing tests pass.

## Verification

```bash
uv run pytest tests/unit/test_new_capabilities.py tests/unit/test_browser_use_adapter.py tests/unit/test_direct_api.py -q
uv run ruff check src tests
```

## Stop/rollback

Dừng nếu cần endpoint undocumented mới, lưu raw response vào state, hoặc suy diễn semantic field.