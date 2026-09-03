# Prompt triển khai: Privacy boundary và redaction cho LLM tracing

**Trạng thái:** READY FOR IMPLEMENTATION
**Ngày cập nhật:** 2026-08-27
**Mục tiêu:** Kiểm soát prompt/response gửi provider và Langfuse; không ghi credential, raw WQ data hoặc raw browser state.
**Nguồn tham chiếu:** `src/brain_research/application/llm.py:105-182`; `src/brain_research/application/tracing.py:322-361`; `src/brain_research/application/tracing.py:398-476`; `src/brain_research/application/artifacts.py`; `docs/dev_rules/AI_DOCUMENT_RULES.md`.
**Assumption:** Langfuse optional; disabled thì không network/observation side effect.
**Câu hỏi mở:** Có hash expression trong production trace không? Mặc định giữ expression vì cần lineage, nhưng policy phải rõ.
**Người/agent tạo:** Codex
**Change log:** 2026-08-27 — tạo brief LLM privacy.

## FACT hiện trạng

- `complete_json()` gửi full messages tới provider.
- `trace_generation()` ghi full input messages và raw model output.
- Chưa có assertion rõ cho prompt privacy boundary.

## Yêu cầu triển khai

1. Tạo sanitization boundary trước Langfuse; không đổi provider request nếu policy không yêu cầu.
2. Redact API key, Bearer, cookie, password, secret key, private key.
3. Không đưa raw API response, raw panel data hoặc CDP state vào generation trace.
4. Metadata trace tối thiểu: model, response model, prompt version/hash, field count.
5. Full prompt debug phải explicit opt-in, default off.
6. Không log credential qua exception/body/headers.
7. Thêm `tests/unit/test_llm_privacy.py` cho redaction, disabled, opt-in và malformed content.

## Acceptance criteria

- Default trace không có credential/token/cookie pattern.
- Default trace không có raw data values hoặc raw WQ response object.
- Structured JSON response contract không bị phá.
- Langfuse disabled không tạo side effect.
- Existing LLM/tracing tests pass.

## Verification

```bash
uv run pytest tests/unit -q
uv run ruff check src tests main.py
uv run mypy src/brain_research
```

## Stop/rollback

Dừng nếu cần external service mới, ghi secret vào fixture, hoặc làm mất prompt hash/model lineage.