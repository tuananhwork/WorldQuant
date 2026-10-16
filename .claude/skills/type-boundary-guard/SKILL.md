---
name: type-boundary-guard
description: Type boundary discipline and hallucination prevention for WorldQuant Brain codebase. Make sure to use this skill whenever writing, modifying, or reviewing Python code in `src/brain_research/` or `main.py`, dealing with LangGraph `GraphState` (TypedDict) vs domain entities (Pydantic BaseModel), accessing attributes like `candidate.expression` or `candidate.candidate_id`, handling Optional/None candidate states, or running type checks. Prevents fatal runtime errors such as `AttributeError: 'X' object has no attribute 'get'` and enforces mandatory `uv run mypy src/brain_research main.py` verification.
metadata:
  origin: WorldQuant Brain Codebase Rules
---

# Type Boundary Guard: Pydantic vs TypedDict & Hallucination Defense

Use this skill when reading, writing, refactoring, or reviewing Python code in `src/brain_research/` and `main.py`.

This skill prevents the single most common and destructive class of runtime errors in this codebase: **`AttributeError: 'X' object has no attribute 'get'`** and **`NoneType has no attribute 'expression'`**.

---

## The 4 Cardinal Rules

```
                      BẢNG PHÂN ĐỊNH BIÊN GIỚI KIỂU DỮ LIỆU
                                        │
           ┌────────────────────────────┴────────────────────────────┐
           ▼                                                         ▼
  [LANGGRAPH GRAPHSTATE]                                    [DOMAIN & DTO ENTITIES]
  • Kiểu: TypedDict (total=False)                           • Kiểu: Pydantic BaseModel / StrictModel
  • Ví dụ: state: GraphState                                • Ví dụ: candidate: AlphaCandidate
  • Truy xuất: state.get("key") hoặc state["key"]           • Truy xuất: candidate.expression, model_dump()
  • CẤM: state.candidate (LỖI runtime!)                     • CẤM: candidate.get(...) (CRASH LẬP TỨC!)
```

### Rule 1: NEVER call `.get(...)` on Pydantic Models (CRITICAL)
- **Entities**: `AlphaCandidate`, `ResearchPacket`, `ResearchHypothesis`, `SimulationResult`, `SubmissionRecord`, `GenerationRequest`, và mọi model kế thừa `BaseModel` / `StrictModel` / `StrictContractModel`.
- **Sai**:
  ```python
  expr = candidate.get("expression")          # CRASH: AttributeError: 'AlphaCandidate' object has no attribute 'get'
  cid = hypothesis.get("hypothesis_id")       # CRASH: AttributeError
  ```
- **Đúng**:
  ```python
  expr = candidate.expression                 # Truy cập trực tiếp qua attribute
  cid = hypothesis.hypothesis_id
  data_dict = candidate.model_dump()          # Hoặc chuyển đổi sang dict nếu thực sự cần dict
  ```

### Rule 2: NEVER use dot-notation on `GraphState`
- `GraphState` trong `src/brain_research/graph/state.py` là **`TypedDict`**, không phải class hay Pydantic model.
- **Sai**:
  ```python
  cand = state.candidate                      # CRASH: AttributeError: 'dict' object has no attribute 'candidate'
  run_id = state.run_id                       # CRASH: AttributeError
  ```
- **Đúng**:
  ```python
  cand_raw = state.get("candidate")           # Lấy dict thô từ state
  run_id = state["run_id"]
  # Nếu cần làm việc với domain model, deserialize tường minh:
  candidate = AlphaCandidate.model_validate(cand_raw) if cand_raw else None
  ```

### Rule 3: Enforce Null Safety on Optional Candidates
- Thuộc tính `candidate`, `simulation`, `evaluation` trong state hoặc argument thường xuyên là `Optional` (`AlphaCandidate | None`).
- **Sai**:
  ```python
  return {"candidate_id": candidate.candidate_id}  # CRASH nếu candidate is None!
  ```
- **Đúng**:
  ```python
  if candidate is not None:
      cid = candidate.candidate_id
  else:
      cid = None
  ```

### Rule 4: Verify Before Import (Anti-Hallucination Mandate)
- **Tuyệt đối không suy đoán** tên method, thuộc tính hoặc tham số hàm.
- Trước khi sử dụng bất kỳ trường nào của model hoặc method của service, **bắt buộc dùng `read` hoặc `grep` kiểm tra định nghĩa gốc trong file nguồn**.

---

## State Transition Checklist for Graph Nodes

Khi viết hoặc sửa một node trong `src/brain_research/graph/nodes/`:

```
   [GraphState (TypedDict)]
             │
             │ 1. state.get("candidate") -> dict thô
             ▼
   [Deserialize to Pydantic]
   candidate = AlphaCandidate.model_validate(cand_dict)
             │
             │ 2. candidate.expression -> attribute access (CẤM .get)
             ▼
   [Delegate to Application Service]
   result = await service.process(candidate)
             │
             │ 3. result.model_dump() -> serialize lại dict
             ▼
   [Return State Update (Dict)]
   return {"candidate": result.model_dump()}
```

---

## Mandatory Pre-Completion Verification

Trước khi kết luận bất kỳ task sửa mã nguồn nào, Agent **bắt buộc chạy 2 lệnh sau**:

```bash
# 1. Type check nghiêm ngặt toàn diện (bắt 100% lỗi attribute access và None safety)
uv run mypy src/brain_research main.py

# 2. Lint check phát hiện code smell và import thừa
uv run ruff check src tests main.py
```

Nếu mypy hoặc ruff báo lỗi, Agent **phải sửa triệt để** trước khi báo cáo hoàn thành.

---

## Tham Khảo Chi Tiết
- [type_matrix.md](references/type_matrix.md): Ma trận đầy đủ các Model và State kèm cú pháp truy cập hợp lệ.
