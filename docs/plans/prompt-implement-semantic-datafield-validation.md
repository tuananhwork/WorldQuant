# Prompt triển khai: Semantic validation cho datafield và look-ahead boundary

**Trạng thái:** READY FOR IMPLEMENTATION — chạy sau hai prompt catalog
**Ngày cập nhật:** 2026-08-27
**Mục tiêu:** Bổ sung validation semantic tối thiểu cho event field, matrix/time-series operator và look-ahead boundary.
**Nguồn tham chiếu:** `src/brain_research/domain/alpha.py:68-90,130-310`; `src/brain_research/domain/models.py:140-165`; `src/brain_research/application/generation.py:950-980`; `tests/unit/test_bugfixes.py`; `tests/unit/test_dataset_field_coverage.py`.
**Assumption:** Chỉ enforce semantic facts có evidence trong catalog/code; metadata thiếu là unknown/review, không coi là safe.
**Câu hỏi mở:** Point-in-time guarantee từng dataset cần live probe nào? TBD — xác minh qua WorldQuant contract.
**Người/agent tạo:** Codex
**Change log:** 2026-08-27 — tạo brief semantic validation.

## Phạm vi

Static expression validation và prompt contract. Không tải raw historical data, không suy đoán timestamp, không đổi metrics evaluation.

## FACT hiện trạng

- Code có `EVENT_TYPE_FIELDS` và `TS_OPERATORS`.
- Prompt cảnh báo một số event field không dùng trong time-series operation.
- Cần bảo đảm compiler áp dụng nhất quán cho LLM, fallback và mutation.

## Yêu cầu triển khai

1. Audit `ExpressionCompiler.validate()`; reject event-type field làm input TS operator với stable rule code.
2. Không áp dụng event rule nếu field chưa được xác nhận event-type.
3. Nếu `CatalogField.data_type` có giá trị, enforce matrix/scalar/event compatibility.
4. Structured validation errors gồm field, operator, rule code, remediation.
5. Mọi candidate từ LLM/fallback/genetic/MCTS đều đi qua cùng compiler trước simulation.
6. Metadata display name/description không trở thành expression token.
7. Tests nested expression, alias, unknown metadata, event field và valid matrix field.
8. Không để metadata bypass research `leakage_checked` gate.

## Acceptance criteria

- Event field trong TS operator bị reject ổn định.
- Matrix field hợp lệ vẫn pass.
- Unknown metadata không reject vô căn cứ nhưng không coi là verified safety.
- Tất cả candidate paths dùng cùng compiler.

## Verification

```bash
uv run pytest tests/unit/test_bugfixes.py tests/unit/test_dataset_field_coverage.py tests/unit/test_transformations.py -q
uv run ruff check src tests
uv run mypy src/brain_research
```

## Stop/rollback

Dừng nếu phải suy diễn delay/frequency/point-in-time từ tên field hoặc làm hỏng field thiếu metadata mà chưa có policy rõ.