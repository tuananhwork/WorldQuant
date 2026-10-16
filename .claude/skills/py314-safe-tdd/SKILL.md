---
name: py314-safe-tdd
description: Python 3.14 safe Test-Driven Development (TDD) and segmentation fault prevention for WorldQuant Brain. Make sure to use this skill whenever writing, updating, or debugging unit or integration tests in `tests/`, testing LangGraph checkpointing or state persistence, mocking components, or verifying changes. Prevents fatal Python 3.14 crashes ("Segmentation fault (core dumped)" caused by raw LangGraph SqliteSaver), enforces black-box testing through immutable DTOs, semantic invariant testing over brittle string lengths, and atomic test cleanup per the Max-ADR Precedence Rule.
metadata:
  origin: WorldQuant Brain Testing Rules
---

# Python 3.14 Safe TDD & Zero-Segfault Protocol

Use this skill whenever authoring, updating, or executing tests in `tests/` for the WorldQuant Brain codebase.

This skill protects the test suite from **fatal CPython 3.14 Segmentation Faults** and enforces the repository's canonical **`docs/dev_rules/TESTING_RULES.md`**.

---

## 1. Zero-Segfault Checkpoint Mandate (CRITICAL)

```
                            LANGGRAPH CHECKPOINT TRONG TEST
                                           │
           ┌───────────────────────────────┴───────────────────────────────┐
           ▼                                                               ▼
   [CẤM TIỆT: RAW SQLITESAVER]                                    [ĐƯỢC PHÉP: SAFE PROTOCOL]
   from langgraph.checkpoint.sqlite import SqliteSaver            1. tests/conftest.py: sqlite_saver fixture
   saver = SqliteSaver.from_conn_string(...)                     2. from brain_research.persistence.checkpoint
   ==> CRASH: Segmentation fault (core dumped)                       import sqlite_checkpointer
   (Do extension ormsgpack bị segfault trên Py 3.14)             3. from langgraph.checkpoint.memory import MemorySaver
```

### Tại sao xảy ra lỗi?
LangGraph phiên bản mặc định sử dụng C-extension `ormsgpack` để serialize checkpoint. Trên runtime **CPython 3.14** với thread-pool workload, extension này gây crash ngay lập tức ở tầng OS: `Segmentation fault (core dumped)`.

### Quy tắc an toàn bắt buộc:
1. **Đối với Unit Test thuần túy**: Sử dụng `MemorySaver` từ `langgraph.checkpoint.memory`. Không bao giờ tạo file sqlite nếu chỉ test logic node.
2. **Đối với Acceptance / Integration Test cần persist SQLite**:
   - Sử dụng fixture có sẵn trong `tests/conftest.py`: `def test_something(sqlite_saver): ...`
   - Hoặc khởi tạo qua helper chính thức đã bọc `PickleCheckpointSerializer`:
     ```python
     from brain_research.persistence.checkpoint import sqlite_checkpointer

     with sqlite_checkpointer(str(tmp_path / "checkpoints.sqlite")) as saver:
         graph = build_workflow(checkpointer=saver)
         ...
     ```

---

## 2. Black-Box over White-Box Testing

Tuân thủ nghiêm ngặt nguyên lý kiểm thử hộp đen:
- **Test qua Public Interface và Immutable DTOs**: Luôn gọi qua các facade như `StrategicDecisionService`, `AlphaGenerator`, `ExpressionStabilizer.validate_and_diagnose()`, `GenerationRequest`.
- **Cấm tiệt Mock hàm Private `_*`**: Không bao giờ viết `mocker.patch.object(service, "_internal_calc")`. Nếu phải mock hàm private để test, đó là dấu hiệu thiết kế module bị nông (Shallow Module).
- **Test State Transitions, Not Graph Internals**: Kiểm tra kết quả output của đồ thị hoặc state sau mỗi node, không cố mock các hàm ẩn bên trong LangGraph runtime.

---

## 3. Semantic Invariants vs Brittle Assertions

```
┌──────────────────────────────────────────────┬──────────────────────────────────────────────┐
│       BRITTLE TESTS (CẤM VIẾT)               │       SEMANTIC INVARIANTS (ĐÚNG CHUẨN)       │
├──────────────────────────────────────────────┼──────────────────────────────────────────────┤
│ assert len(prompt) < 10500                   │ assert set(req.datafield_names).issubset(cat)│
│ assert "You are an expert" in prompt         │ assert schema.model_validate(llm_output)     │
│ assert "Sharpe ratio is good" in feedback    │ assert decision.passed is True               │
│ assert result.expression.count("group_rank") == 2 │ assert ast_tree.depth <= 8              │
└──────────────────────────────────────────────┴──────────────────────────────────────────────┘
```

- **Kiểm tra AST & Cấu trúc**: Dùng `ExpressionStabilizer.validate_and_diagnose()` để kiểm tra độ sâu AST, số phép toán nhóm và tính hợp lệ của trường dữ liệu.
- **Kiểm tra Schema JSON**: Dùng `model_validate()` của Pydantic để xác nhận cấu trúc output của LLM thay vì regex string matching.
- **Bất biến toán học**: Kiểm tra `0.0 <= turnover <= 1.0`, `sharpe >= -5.0`, `len(weights) == len(universe)`.

---

## 4. The Max-ADR Precedence Rule & Atomic Test Purge

- Khi có xung đột giữa 2 bài test hoặc giữa test cũ và code mới: **$\max(\text{ADR ID})$ Precedence** áp dụng — Quyết định kiến trúc có số hiệu lớn nhất luôn thắng.
- **Zero-Residue Purge**: Khi một ADR khai tử một khái niệm cũ (ví dụ: FactorTheme, mechanical optimizer, UI API):
  - Tác giả **bắt buộc xóa vĩnh viễn (`git rm`)** các file test dành riêng cho khái niệm đã chết đó.
  - CẤM TIỆT việc viết "tombstone tests" (như `assert not hasattr(obj, "old_concept")`) để giữ lại các file test rác.

---

## 5. Fast TDD Execution Cycle

Trước khi commit bất kỳ thay đổi nào:

```bash
# 1. Chạy nhanh bộ unit test (bỏ qua các test chậm / network live)
uv run pytest tests/unit -m "not slow" -q

# 2. Kiểm tra type annotations bắt buộc
uv run mypy src/brain_research main.py

# 3. Lint check
uv run ruff check src tests main.py
```

---

## Tham Khảo Chi Tiết
- [safe_checkpoint_fixtures.md](references/safe_checkpoint_fixtures.md): Mẫu code các fixture an toàn chống segfault và mock LLM protocol.
