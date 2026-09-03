# Prompt triển khai: Integration tests cho datafield → LLM → WorldQuant flow

**Trạng thái:** READY FOR IMPLEMENTATION — chạy cuối cùng
**Ngày cập nhật:** 2026-08-27
**Mục tiêu:** Chứng minh end-to-end contract: catalog → prompt → expression → simulation; raw data không qua LLM boundary.
**Nguồn tham chiếu:** `src/brain_research/application/service.py:123-288`; `src/brain_research/graph/autonomous.py:103-117,414-579`; `src/brain_research/application/generation.py:885-1210`; `src/brain_research/application/llm.py:105-182`; `src/brain_research/adapters/direct_api.py:718-845`; `tests/unit/test_service_loop.py`; `tests/unit/test_direct_api.py`.
**Assumption:** Dùng fake LLM và fake WorldQuant transport; offline, không credential.
**Câu hỏi mở:** Live probe thật cho từng account thực hiện riêng trong runbook, không đưa credential vào test.
**Người/agent tạo:** Codex
**Change log:** 2026-08-27 — tạo brief integration regression suite.

## Kịch bản bắt buộc

1. Fake live catalog có field names, metadata và operators.
2. Capture LLM body; assert exact allowed fields/metadata, hypothesis và feedback.
3. Đặt bait raw numeric panel data; assert không xuất hiện trong LLM body/tracing.
4. Fake WQ transport; assert simulation body chỉ có expression + normalized settings, không có prompt/catalog dump.
5. Fake result; assert metrics/alpha id đi vào state/evaluation/memory.
6. Field ngoài catalog bị reject trước simulation.
7. Real mode catalog failure fail-closed trước generation.
8. Tracing redaction test nếu enabled.
9. Prompt hash ổn định cùng input và đổi khi field metadata/hypothesis đổi.
10. Fallback candidate qua cùng compiler, không bypass strict catalog.

## Phạm vi file

- Tạo `tests/integration/test_datafield_llm_worldquant_flow.py` hoặc vị trí tương đương.
- Fixture chỉ synthetic/fake.
- Nếu phát hiện bug production, sửa tối thiểu và ghi rõ trong kết quả agent.

## Acceptance criteria

- Chạy offline và deterministic.
- Có assertion trực tiếp trên captured LLM body và WQ simulation body.
- Chứng minh raw values không xuất hiện ở LLM/tracing.
- Chứng minh allowlist strict và compiler final gate.
- Unit suite hiện tại vẫn pass.

## Verification

```bash
uv run pytest tests/integration/test_datafield_llm_worldquant_flow.py -q
uv run pytest -n auto -q
uv run ruff check src tests main.py
uv run mypy src/brain_research
```

## Stop/rollback

Dừng nếu test cần gọi service thật, lưu raw account response, hoặc làm yếu allowlist để fixture pass.