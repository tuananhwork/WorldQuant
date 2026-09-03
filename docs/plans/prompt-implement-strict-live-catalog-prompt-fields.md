# Prompt triển khai: Strict live-catalog fields cho LLM

**Trạng thái:** READY FOR IMPLEMENTATION
**Ngày cập nhật:** 2026-08-27
**Mục tiêu:** Bảo đảm mọi field trong prompt LLM đều thuộc active WorldQuant catalog; không lẫn static field khi chạy real mode.
**Nguồn tham chiếu:** `src/brain_research/application/generation.py:267-373`; `src/brain_research/application/service.py:123-288`; `src/brain_research/domain/alpha.py:43-65`; `tests/unit/test_new_capabilities.py`; `tests/unit/test_service_loop.py`.
**Assumption:** Catalog đã được đọc trước khi tạo AlphaGenerator; static cluster chỉ là gợi ý, không được vượt active catalog.
**Câu hỏi mở:** Nếu live catalog rất ít field có cho fallback static không? Mặc định task này là không.
**Người/agent tạo:** Codex
**Change log:** 2026-08-27 — tạo brief strict allowlist.

## Phạm vi

Chỉ sửa field selection/prompt contract. Không sửa simulation, submit gate, hoặc thêm raw market data vào prompt.

## FACT hiện trạng

- `_select_prompt_fields()` có nhánh `or topic is not None`, có thể thêm field static ngoài catalog.
- LLM nhận `Allowed fields` trong `AlphaGenerator.generate()`.
- Compiler reject field sai sau đó, nhưng prompt đã không còn catalog-bound.

## Yêu cầu triển khai

1. Refactor `_select_prompt_fields()` để output luôn là strict subset của `active catalog.field_names`.
2. Alias mapping chỉ được dùng khi alias đích có trong active catalog.
3. Xóa mọi bypass kiểu `topic is not None`.
4. Giữ giới hạn prompt và thứ tự deterministic.
5. Không có field match thì trả empty hoặc cơ chế safe hiện có; không chèn `close`/`volume` ngoài catalog.
6. Kiểm tra topic cluster, core fields, token extraction và fallback mapping.
7. Thêm regression tests với custom catalog obfuscated/non-overlapping và topic khác nhau.

## Acceptance criteria

- `set(_select_prompt_fields(catalog, packet, topic=...)) <= catalog.field_names` với mọi catalog hữu hạn.
- Prompt hash deterministic với cùng input.
- Không có raw values, credentials hoặc secrets trong prompt.
- Tests liên quan pass.

## Verification

```bash
uv run pytest tests/unit/test_new_capabilities.py tests/unit/test_service_loop.py -q
uv run ruff check src tests main.py
```

## Stop/rollback

Dừng nếu phải đổi simulation payload, submit flow, hoặc nới allowlist static để test pass.