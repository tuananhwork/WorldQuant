# Type Boundary Matrix: Safe Access Patterns

Bảng tra cứu toàn diện các lớp dữ liệu trong hệ thống, kiểu dữ liệu nền tảng, và cú pháp truy xuất an toàn để chống lỗi runtime.

---

## 1. Core Models vs Graph State

| Lớp đối tượng | Kiểu nền tảng | Tệp định nghĩa | Cú pháp truy cập HỢP LỆ | Cú pháp SAI (CRASH) |
| :--- | :--- | :--- | :--- | :--- |
| **`GraphState`** | `TypedDict` | `src/brain_research/graph/state.py` | `state.get("key")`<br>`state["key"]` | `state.key`<br>`getattr(state, "key")` |
| **`AlphaCandidate`** | `BaseModel` (Pydantic) | `src/brain_research/domain/models.py` | `candidate.expression`<br>`candidate.candidate_id`<br>`candidate.model_dump()` | `candidate.get("expression")`<br>`candidate["expression"]` |
| **`ResearchPacket`** | `BaseModel` (Pydantic) | `src/brain_research/domain/models.py` | `packet.hypotheses`<br>`packet.market_anomaly` | `packet.get("hypotheses")` |
| **`ResearchHypothesis`**| `BaseModel` (Pydantic) | `src/brain_research/domain/models.py` | `hyp.rationale`<br>`hyp.candidate_expressions` | `hyp.get("rationale")` |
| **`SimulationResult`** | `BaseModel` (Pydantic) | `src/brain_research/domain/models.py` | `sim.sharpe`<br>`sim.fitness`<br>`sim.status` | `sim.get("sharpe")` |
| **`EvaluationDecision`**| `BaseModel` (Pydantic) | `src/brain_research/domain/models.py` | `decision.passed`<br>`decision.rejection_reasons` | `decision.get("passed")` |
| **`GenerationRequest`** | `StrictModel` (Pydantic) | `src/brain_research/application/generation/` | `req.task_name`<br>`req.hypothesis` | `req.get("task_name")` |
| **`BrainCatalog`** | Class Facade | `src/brain_research/domain/alpha.py` | `catalog.find_field(name)`<br>`catalog.all_fields()` | `catalog["field"]` |

---

## 2. Null Safety Patterns Cho Optional Entities

Trong `GraphState`, nhiều trường có thể là `None` ở các giai đoạn đầu của workflow:

```python
# -------------------------------------------------------------------------
# PATTERN CHUẨN KHI LẤY TỪ GRAPHSTATE VÀ KIỂM TRA NULL SAFETY
# -------------------------------------------------------------------------

# 1. Candidate Extraction
raw_candidate = state.get("candidate")
if raw_candidate is not None:
    # Deserialize an toàn sang Pydantic Model
    candidate = AlphaCandidate.model_validate(raw_candidate)
    expression_str = candidate.expression
    cid = candidate.candidate_id
else:
    candidate = None
    expression_str = ""
    cid = None

# 2. Simulation Results Extraction
raw_simulation = state.get("simulation")
if raw_simulation is not None:
    sim_result = SimulationResult.model_validate(raw_simulation)
    sharpe_val = sim_result.sharpe
else:
    sim_result = None
    sharpe_val = None
```

---

## 3. Serialization Chuẩn Khi Trả Về GraphState

Các Node hàm của LangGraph (`@typed_node`) phải trả về một `dict` đại diện cho phần cập nhật của `GraphState`:

```python
# Đúng: Serialize Pydantic về dict trước khi trả về GraphState
return {
    "candidate": candidate.model_dump(),
    "simulation": simulation.model_dump() if simulation else None,
    "status": "EVALUATED",
}

# Sai: Đặt thẳng Pydantic Model vào GraphState (gây lỗi khi checkpoint serializer chạy)
return {
    "candidate": candidate,  # KHÔNG ĐƯỢC LÀM THẾ NÀY
}
```
