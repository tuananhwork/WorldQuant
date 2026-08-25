# WorldQuant Brain Alpha Factory

Nền tảng Python/LangGraph cho research workflow của WorldQuant BRAIN. Slice
hiện tại tập trung vào các contract an toàn trước khi kết nối browser thật:

- Pydantic schema cho run, candidate, simulation, evaluation và submission.
- LangGraph state có checkpoint SQLite local hoặc PostgreSQL production.
- SQLAlchemy domain data model cho run/evidence/audit/idempotency.
- Browser adapter protocol; timeout được chuyển thành
  `UNKNOWN_EXTERNAL_RESULT` và không retry mù.
- Submission service với durable `operation_key`, chống duplicate write.

## Chạy local

```bash
uv sync --extra dev
uv run pytest -q
uv run ruff check src tests
uv run mypy src/brain_research
```

Mặc định mọi live browser automation và autonomous submission đều tắt. Các
fixture trong `tests/fixtures/` không đại diện cho kết quả thật của WorldQuant.

## Phạm vi contract

Các tài liệu sản phẩm và kế hoạch nằm trong `docs/prds/` và `docs/plans/`.
Contract implementation nằm trong `docs/specs/`; policy vận hành nằm trong
`docs/decisions/`. Tài liệu API WorldQuant hiện chỉ là read-only discovery,
không phải public hoặc write API contract.
