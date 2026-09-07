# Đặc tả Kỹ thuật: Nâng cấp Hệ thống Giám sát & Tracing Langfuse (WorldQuant Brain Observability & Tracing Spec)

- **Trạng thái**: DRAFT / SẴN SÀNG TRIỂN KHAI
- **Ngày cập nhật**: 2026-08-31
- **Mục tiêu**: Phân tích nguyên nhân sự cố mất thông tin, dữ liệu null và không ghi nhận điểm số trong trace `0a73b40b958d8af165f8a12b26f8f7d1`; thiết kế giải pháp tái cấu trúc logic trích xuất quan sát (observation extraction) cho decorator `traced_graph_node`, đảm bảo dữ liệu đầu vào (input), đầu ra (output) và điểm số (Langfuse scores) của từng node trong LangGraph pipeline được ghi nhận đầy đủ, chuẩn xác và trực quan trên Langfuse Dashboard.
- **Tài liệu tham chiếu**:
  - `src/brain_research/application/tracing.py` (hệ thống observability, `LangfuseTracer`, decorator `traced_graph_node`)
  - `src/brain_research/domain/models.py` (cấu trúc `EvaluationDecision`, `CandidateExperiment`, `AlphaCandidate`, `SimulationResult`)
  - `src/brain_research/graph/autonomous.py` (định nghĩa các node trong workflow LangGraph và gán decorator tracing)
  - `src/brain_research/graph/state.py` (định nghĩa trạng thái đồ thị `GraphState` và `GraphStateModel`)
  - `docs/dev_rules/AI_DOCUMENT_RULES.md` (quy chuẩn định dạng và vị trí tài liệu AI)
  - `docs/dev_rules/CLAUDE.md` (quy tắc phát triển Docs-First, TDD và bằng chứng thực thi)
- **Giả định (Assumptions)**:
  - Hệ thống Langfuse đang chạy tại `http://127.0.0.1:3000` (hoặc cấu hình từ xa qua biến môi trường `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`).
  - Toàn bộ các node trong LangGraph pipeline đều nhận và trả về `GraphState` chuẩn; việc trích xuất metadata không được làm thay đổi hoặc gây đột biến (mutate) `GraphState`.
  - Logic trích xuất telemetry phải tuyệt đối an toàn (fail-safe): nếu trích xuất gặp ngoại lệ hoặc thiếu trường dữ liệu, pipeline nghiên cứu alpha phải tiếp tục chạy bình thường mà không bị ngắt quãng.
- **Câu hỏi mở (Open Questions)**:
  - Có nên cấu hình lưu trữ snapshot AST JSON đầy đủ của candidate vào observation metadata của node `expression_agent` và `browser_simulate` cho mục đích deep-debugging hay chỉ lưu chuỗi FASTEXPR?
  - Có cần phân loại observation tags (`span`, `agent`, `gate`) thành taxonomy riêng biệt trên dashboard để lọc các lượt chạy nhanh hơn không?
- **Tác giả / Agent**: DeepSeek Harness (Subagent Observability & Tracing Specialist)
- **Lịch sử thay đổi (Change Log)**:
  - 2026-08-31: Khởi tạo tài liệu đặc tả kỹ thuật phân tích sự cố trace `0a73b40b958d8af165f8a12b26f8f7d1` và thiết kế giải pháp khắc phục triệt để.

---

## 1. Bối cảnh & Phân tích Sự cố Thực tế (Trace `0a73b40b958d8af165f8a12b26f8f7d1`)

Trong quá trình vận hành nghiên cứu alpha tự động, một trace mẫu thực tế (`0a73b40b958d8af165f8a12b26f8f7d1`) đã được kiểm tra trên giao diện giám sát Langfuse. Kết quả cho thấy hệ thống telemetry gặp 3 khiếm khuyết nghiêm trọng làm mất đi hoàn toàn giá trị quan sát của pipeline.

### 1.1 Vấn đề 1: Input của hầu hết mọi node chỉ ghi nhận thông tin nghèo nàn `{"status": ..., "iteration_id": ...}`

- **Hiện tượng**:
  Khi mở bất kỳ span hoặc agent observation nào trong trace (ví dụ: `load_catalog`, `hypothesis_agent`, `planner_agent`, `static_validate`, `dedupe`, `browser_simulate`, `evaluate`), trường `Input` hiển thị trên Langfuse UI chỉ chứa:
  ```json
  {
    "status": "RUNNING",
    "iteration_id": "iter-1"
  }
  ```
  Người vận hành không thể xem được node đó đang xử lý biểu thức alpha nào, kiểm tra hypothesis nào, áp dụng bộ tham số mô phỏng gì, hoặc các chỉ số mô phỏng đầu vào của node đánh giá là bao nhiêu.
- **Nguyên nhân gốc rễ (Root Cause)**:
  Tại `src/brain_research/application/tracing.py`, hàm bao bọc `traced_graph_node` (dòng 408–416) thiết lập tham số đầu vào cố định cho decorator:
  ```python
  with LangfuseTracer.trace_node(
      name=name,
      as_type=as_type,
      trace_context=state.get("trace_context"),
      input_data={
          "status": state.get("status"),
          "iteration_id": state.get("iteration_id"),
      },
  ) as obs:
  ```
  Decorator không có bất kỳ logic phân nhánh nào dựa theo tên node (`name`) để bóc tách ngữ cảnh nghiệp vụ đặc thù từ `state`. Do đó, 100% các node trong pipeline đều chỉ ghi nhận duy nhất trạng thái chung và mã iteration.

### 1.2 Vấn đề 2: Output của `evaluate` luôn bị null: `{"status": "BLOCKED", "verdict": null, "sharpe": null, "fitness": null}`

- **Hiện tượng**:
  Tại node cốt lõi `evaluate`, kết quả tóm tắt đầu ra (`Output`) trên Langfuse luôn hiển thị:
  ```json
  {
    "status": "BLOCKED",
    "verdict": null,
    "sharpe": null,
    "fitness": null
  }
  ```
  Các giá trị chỉ số Sharpe, Fitness và Phán quyết (Verdict) đều bị `null`, mặc dù candidate đã hoàn thành mô phỏng với các metrics đầy đủ.
- **Nguyên nhân gốc rễ (Root Cause)**:
  1. Trong `src/brain_research/graph/autonomous.py` (dòng 1554), node `_evaluate` serialize đối tượng quyết định vào trạng thái:
     ```python
     output["evaluation"] = decision.model_dump(mode="json")
     ```
     Trong đó, `decision` là một thể hiện của lớp `EvaluationDecision` (`src/brain_research/domain/models.py`, dòng 517–538).
  2. Kiểm tra cấu trúc lớp `EvaluationDecision`:
     ```python
     class EvaluationDecision(StrictModel):
         candidate_id: str = Field(min_length=1, max_length=128)
         policy_version: str = Field(min_length=1, max_length=128)
         passed: bool
         status: CandidateStatus = CandidateStatus.EVALUATED
         scorecard: dict[str, float] = Field(default_factory=dict)
         provenance: EvidenceProvenance = EvidenceProvenance.UNKNOWN
         metrics_source: str = "unknown"
         fitness_mode: FitnessMode = FitnessMode.UNKNOWN
         metric_sets: dict[str, dict[str, float]] = Field(default_factory=dict)
         train_dataset_id: str | None = None
         test_dataset_id: str | None = None
         rejection_reasons: list[str] = Field(default_factory=list)
         can_invert: bool = False
         inversion_hint: str | None = None
         inverted_expression: str | None = None
         inverted_scorecard: dict[str, float] = Field(default_factory=dict)
         remediation_variants: list[str] = Field(default_factory=list)
         risk_summary: SubUniverseRiskSummary | None = None
     ```
     **Quan sát quan trọng**: `EvaluationDecision` **không hề có** các trường cấp 1 (top-level fields) tên là `verdict`, `sharpe`, hay `fitness`. Thay vào đó:
     - Các chỉ số định lượng được lưu trữ trong từ điển con: `scorecard: dict[str, float]` (ví dụ: `scorecard["sharpe"]`, `scorecard["fitness"]`, `scorecard["turnover"]`).
     - Kết quả đạt hay từ chối được lưu ở trường boolean: `passed: bool`.
     - Lý do từ chối nằm trong: `rejection_reasons: list[str]`.
  3. Tuy nhiên, decorator `traced_graph_node` tại `src/brain_research/application/tracing.py` (dòng 447–451) lại truy xuất sai đường dẫn:
     ```python
     elif name == "evaluate" and result.get("evaluation"):
         eval_res = result["evaluation"]
         output_summary["verdict"] = eval_res.get("verdict")   # Luôn trả về None!
         output_summary["sharpe"] = eval_res.get("sharpe")     # Luôn trả về None!
         output_summary["fitness"] = eval_res.get("fitness")   # Luôn trả về None!
     ```
  4. Mặt khác, khi một alpha không vượt qua ngưỡng đánh giá (`decision.passed == False`), node `_evaluate` cập nhật:
     ```python
     output["status"] = (
         RunStatus.RUNNING.value if decision.passed else RunStatus.BLOCKED.value
     )
     ```
     Kết hợp lại, `output_summary` ghi nhận `status: "BLOCKED"` cùng với 3 trường null, che giấu hoàn toàn nguyên nhân thực sự vì sao candidate bị chặn.

### 1.3 Vấn đề 3: Không có score nào (`sharpe_ratio`, `fitness`, `evaluation_verdict`) được ghi vào trace Langfuse

- **Hiện tượng**:
  Trên giao diện bảng điều khiển Langfuse (Trace Dashboard), mục **Scores** của trace hoàn toàn trống rỗng (không có bất kỳ điểm số nào cho iteration này).
- **Nguyên nhân gốc rễ (Root Cause)**:
  Tồn tại **lỗi kép (double barrier)** ngăn cản việc ghi điểm:
  1. **Lỗi 1 - Điều kiện kích hoạt không bao giờ thỏa mãn**:
     Tại `src/brain_research/application/tracing.py` (dòng 453–470):
     ```python
     if eval_res.get("sharpe") is not None:
         LangfuseTracer.record_score("sharpe_ratio", float(eval_res["sharpe"]), data_type="NUMERIC")
     if eval_res.get("fitness") is not None:
         LangfuseTracer.record_score("fitness", float(eval_res["fitness"]), data_type="NUMERIC")
     if eval_res.get("verdict"):
         LangfuseTracer.record_score("evaluation_verdict", str(eval_res["verdict"]), data_type="CATEGORICAL")
     ```
     Vì `eval_res.get("sharpe")`, `eval_res.get("fitness")` và `eval_res.get("verdict")` đều bằng `None`, tất cả các lệnh gọi `record_score` bị bỏ qua 100%.
  2. **Lỗi 2 - Cơ chế xác định `trace_id` thiếu tính dự phòng (fallback)**:
     Xem xét định nghĩa của `LangfuseTracer.record_score` (`tracing.py`, dòng 364–386):
     ```python
     @classmethod
     def record_score(
         cls,
         name: str,
         value: float | str,
         data_type: str = "NUMERIC",
         metadata: dict[str, Any] | None = None,
     ) -> None:
         client = cls.get_client()
         if client is None:
             return
         try:
             trace_id = client.get_current_trace_id()
             if trace_id:
                 client.create_score(
                     trace_id=trace_id,
                     name=name,
                     value=value,
                     data_type=data_type,
                     metadata=metadata,
                 )
         except Exception:
             pass
     ```
     - `record_score` phụ thuộc hoàn toàn vào `client.get_current_trace_id()`.
     - Trong thực tế thực thi của LangGraph (vốn chạy qua cơ chế invoke callback hoặc thread pool riêng), luồng thực thi có thể không giữ được context của Langfuse SDK.
     - Trong khi đó, `state` luôn mang theo `trace_context` (chứa `trace_id` và `parent_span_id`), và contextvar `_ACTIVE_TRACE_CONTEXT` cũng đang lưu trữ thông tin này.
     - Hàm `record_score` hiện không nhận tham số `trace_id` tường minh, cũng không đọc fallback từ contextvar `_ACTIVE_TRACE_CONTEXT`.
     - Khối `except Exception: pass` nuốt toàn bộ ngoại lệ trong im lặng, khiến việc debug lỗi cấu hình trở nên bất khả thi.

---

## 2. Phạm vi (Scope) & Nguyên tắc Thiết kế

### 2.1 Phạm vi thay đổi (Bounded Scope)
- **Tập tin trọng tâm**:
  - `src/brain_research/application/tracing.py`:
    - Bổ sung các hàm trích xuất dữ liệu an toàn `_extract_node_input_summary(name, state)` và `_extract_node_output_summary(name, result)`.
    - Cải tiến `LangfuseTracer.record_score` để hỗ trợ tham số `trace_id` tường minh và cơ chế fallback 3 cấp.
    - Cập nhật decorator `traced_graph_node` sử dụng các hàm trích xuất trên.
- **Tập tin kiểm thử**:
  - `tests/unit/test_tracing.py`: Thêm các test case kiểm chứng bóc tách dữ liệu input/output của từng node và kiểm tra việc ghi score thành công lên mock Langfuse client.

### 2.2 Nguyên tắc thiết kế (Design Principles)
1. **Tuyệt đối an toàn (Fail-Safe Observability)**: Tracing chỉ là lớp quan sát phụ trợ; không bao giờ được phép làm gián đoạn pipeline tính toán hay thay đổi dữ liệu của `GraphState`. Mọi thao tác trích xuất đều phải bọc trong khối bảo vệ với giá trị mặc định an toàn.
2. **Ngữ cảnh giàu ý nghĩa (High Semantic Value)**: Input và Output của mỗi node phải phản ánh đúng dữ liệu nghiệp vụ quan trọng nhất (expression, hypothesis statement, simulation metrics, catalog stats) thay vì chỉ trạng thái chung.
3. **Hiệu năng & Tiết kiệm tải (Lightweight & Low Overhead)**: Không serialize toàn bộ catalog (hàng ngàn fields/operators) hoặc raw series pnl lớn vào trace payload. Chỉ trích xuất các metadata cô đọng (counts, identifiers, metrics summary).
4. **Tương thích ngược 100%**: Giữ nguyên signature hiện tại của decorator `traced_graph_node(name, as_type)` để không làm thay đổi các vị trí gọi trong `autonomous.py`.

---

## 3. Thiết kế Kỹ thuật Chi tiết (Detailed Technical Specification)

### 3.1 Nâng cấp `LangfuseTracer.record_score`

Cập nhật phương thức `record_score` tại `src/brain_research/application/tracing.py` để hỗ trợ xác định `trace_id` qua 3 cấp độ ưu tiên:
1. **Cấp 1**: Tham số `trace_id` truyền trực tiếp từ caller (ví dụ lấy từ `state["trace_context"]["trace_id"]` hoặc `obs.trace_id`).
2. **Cấp 2**: Gọi `client.get_current_trace_id()` từ Langfuse SDK context.
3. **Cấp 3**: Truy xuất từ contextvar `_ACTIVE_TRACE_CONTEXT.get()` (hỗ trợ cả dạng `dict` và đối tượng có thuộc tính `trace_id`).

```python
@classmethod
def record_score(
    cls,
    name: str,
    value: float | str | bool,
    data_type: str = "NUMERIC",
    metadata: dict[str, Any] | None = None,
    trace_id: str | None = None,
    observation_id: str | None = None,
) -> None:
    """Record an evaluation metric/score on the active trace with multi-tier trace_id resolution."""
    client = cls.get_client()
    if client is None:
        return

    # Multi-tier trace_id resolution
    target_trace_id = trace_id or None
    if not target_trace_id:
        try:
            target_trace_id = client.get_current_trace_id()
        except Exception:
            target_trace_id = None

    if not target_trace_id:
        ctx = _ACTIVE_TRACE_CONTEXT.get()
        if isinstance(ctx, dict):
            target_trace_id = ctx.get("trace_id")
        elif ctx is not None:
            target_trace_id = getattr(ctx, "trace_id", None)

    if not target_trace_id:
        return

    try:
        # Langfuse SDK create_score accepts NUMERIC, CATEGORICAL, BOOLEAN
        client.create_score(
            trace_id=str(target_trace_id),
            observation_id=str(observation_id) if observation_id else None,
            name=name,
            value=value,
            data_type=data_type,
            metadata=metadata,
        )
    except Exception:
        pass
```

### 3.2 Chuẩn hóa Logic Trích xuất cho Node `evaluate`

Trong decorator `traced_graph_node`, khi xử lý node `evaluate`:
1. Trích xuất an toàn từ điển con `scorecard` từ `result["evaluation"]`.
2. Đọc các chỉ số định lượng:
   - `sharpe = scorecard.get("sharpe")`
   - `fitness = scorecard.get("fitness")`
   - `turnover = scorecard.get("turnover")`
3. Đọc kết quả thẩm định:
   - `passed = eval_dict.get("passed")`
   - Xác định `verdict`: `"PASSED"` nếu `passed is True`, `"REJECTED"` nếu `passed is False`, ngược lại `None`.
   - `rejection_reasons = eval_dict.get("rejection_reasons", [])`
4. Điền vào `output_summary`:
   ```python
   output_summary["passed"] = passed
   output_summary["verdict"] = verdict
   output_summary["sharpe"] = sharpe
   output_summary["fitness"] = fitness
   output_summary["turnover"] = turnover
   output_summary["rejection_reasons"] = rejection_reasons
   ```
5. Kích hoạt `LangfuseTracer.record_score` với `trace_id` rõ ràng:
   ```python
   trace_id = (
       (state.get("trace_context") or {}).get("trace_id")
       or getattr(obs, "trace_id", None)
   )
   obs_id = getattr(obs, "id", None)

   if sharpe is not None:
       LangfuseTracer.record_score(
           name="sharpe_ratio",
           value=float(sharpe),
           data_type="NUMERIC",
           trace_id=trace_id,
           observation_id=obs_id,
       )
   if fitness is not None:
       LangfuseTracer.record_score(
           name="fitness",
           value=float(fitness),
           data_type="NUMERIC",
           trace_id=trace_id,
           observation_id=obs_id,
       )
   if turnover is not None:
       LangfuseTracer.record_score(
           name="turnover",
           value=float(turnover),
           data_type="NUMERIC",
           trace_id=trace_id,
           observation_id=obs_id,
       )
   if verdict is not None:
       LangfuseTracer.record_score(
           name="evaluation_verdict",
           value=str(verdict),
           data_type="CATEGORICAL",
           trace_id=trace_id,
           observation_id=obs_id,
       )
   if passed is not None:
       LangfuseTracer.record_score(
           name="evaluation_passed",
           value=bool(passed),
           data_type="BOOLEAN",
           trace_id=trace_id,
           observation_id=obs_id,
       )
   ```

### 3.3 Mở rộng `input_data` và `output_summary` cho Toàn bộ các Node Trọng yếu

Xây dựng 2 hàm chuyên biệt để bóc tách thông tin ngữ cảnh nghiệp vụ:
- `_extract_node_input_summary(name: str, state: GraphState) -> dict[str, Any]`
- `_extract_node_output_summary(name: str, result: GraphState) -> dict[str, Any]`

#### Bảng Hợp đồng Quan sát Tracing (Telemetry Data Contracts):

| Node Name | Input Summary Trích xuất từ `state` | Output Summary Trích xuất từ `result` |
| :--- | :--- | :--- |
| **`load_policy`** | `{"status": ..., "iteration_id": ...}` | `{"status": ..., "policy_version": result.get("policy_version")}` |
| **`load_catalog`** | `{"status": ..., "universe": state.get("simulation_settings", {}).get("universe")}` | `{"status": ..., "catalog_version": catalog.get("catalog_version"), "field_count": len(catalog.get("fields", [])), "operator_count": len(catalog.get("operators", []))}` |
| **`research_agent`** | `{"topic": state.get("research_topic"), "iteration_id": ...}` | `{"status": ..., "packet_id": packet.get("packet_id"), "topic": packet.get("topic"), "source_count": len(packet.get("source_manifest", [])), "has_falsifiable_contract": packet.get("has_falsifiable_contract")}` |
| **`research_manager`** | `{"topic": state.get("research_topic"), "packet_id": packet.get("packet_id")}` | `{"status": ..., "allocation_action": (result.get("research_allocation") or {}).get("action")}` |
| **`hypothesis_agent`** | `{"packet_id": packet.get("packet_id"), "packet_hypothesis": packet.get("hypothesis"), "research_topic": state.get("research_topic")}` | `{"status": ..., "hypothesis_id": hyp.get("hypothesis_id"), "statement": hyp.get("statement"), "hypothesis_status": hyp.get("status"), "contract_complete": hyp.get("has_falsifiable_contract")}` |
| **`planner_agent`** | `{"hypothesis_id": hyp.get("hypothesis_id"), "hypothesis_statement": hyp.get("statement"), "prior_experiments_count": len(state.get("experiments", [])), "research_decision": state.get("research_decision")}` | `{"status": ..., "plan_id": plan.get("plan_id"), "experiment_type": plan.get("experiment_type"), "objective": plan.get("objective")}` |
| **`expression_agent`**| `{"plan_id": plan.get("plan_id"), "experiment_type": plan.get("experiment_type"), "hypothesis_id": hyp.get("hypothesis_id")}` | `{"status": ..., "candidate_id": cand.get("candidate_id"), "expression": cand.get("expression"), "fingerprint": cand.get("fingerprint"), "batch_count": len(result.get("candidate_batch", []))}` |
| **`static_validate`** | `{"candidate_id": cand.get("candidate_id"), "expression": cand.get("expression"), "batch_count": len(state.get("candidate_batch", []))}` | `{"status": ..., "is_valid": not result.get("static_validation_failed"), "valid_count": len(result.get("candidate_batch", [])), "errors": result.get("errors", [])[:5]}` |
| **`dedupe`** | `{"candidate_id": cand.get("candidate_id"), "expression": cand.get("expression"), "fingerprint": cand.get("fingerprint")}` | `{"status": ..., "is_duplicate": cand.get("status") == "DUPLICATE", "fingerprint": cand.get("fingerprint"), "candidate_status": cand.get("status")}` |
| **`screening_simulate`**| `{"candidate_id": cand.get("candidate_id"), "expression": cand.get("expression")}` | `{"status": ..., "screening_status": (result.get("screening_simulation") or {}).get("status")}` |
| **`screening_evaluate`**| `{"screening_status": (state.get("screening_simulation") or {}).get("status")}` | `{"status": ..., "screening_passed": (result.get("screening_evaluation") or {}).get("passed")}` |
| **`browser_simulate`**| `{"candidate_id": cand.get("candidate_id"), "expression": cand.get("expression"), "simulation_settings": state.get("simulation_settings")}` | `{"status": ..., "simulation_status": sim.get("status"), "external_id": sim.get("external_id"), "metrics_summary": {"sharpe": sim_metrics.get("sharpe"), "fitness": sim_metrics.get("fitness"), "turnover": sim_metrics.get("turnover"), "returns": sim_metrics.get("returns"), "margin": sim_metrics.get("margin"), "draw_down": sim_metrics.get("draw_down")}}` |
| **`evaluate`** | `{"candidate_id": cand.get("candidate_id"), "expression": cand.get("expression"), "simulation_status": sim.get("status"), "sim_metrics": sim.get("metrics")}` | `{"status": ..., "passed": eval_res.get("passed"), "verdict": "PASSED" if passed else "REJECTED", "sharpe": scorecard.get("sharpe"), "fitness": scorecard.get("fitness"), "turnover": scorecard.get("turnover"), "rejection_reasons": eval_res.get("rejection_reasons")}` |
| **`analyze`** | `{"candidate_id": cand.get("candidate_id"), "passed": eval_res.get("passed"), "rejection_reasons": eval_res.get("rejection_reasons"), "scorecard": scorecard}` | `{"status": ..., "remediation_variants": (result.get("evaluation") or {}).get("remediation_variants", []), "findings_count": len(result.get("findings", []))}` |
| **`research_decision`**| `{"findings_count": len(state.get("findings", [])), "experiments_count": len(state.get("experiments", []))}` | `{"status": ..., "research_decision": result.get("research_decision")}` |
| **`submit_preflight`**| `{"candidate_id": cand.get("candidate_id"), "evaluation_passed": eval_res.get("passed")}` | `{"status": ..., "preflight_passed": (result.get("submission_request") or {}).get("passed")}` |
| **`browser_submit`** | `{"candidate_id": cand.get("candidate_id"), "submission_request": state.get("submission_request")}` | `{"status": ..., "submission_status": (result.get("submission") or {}).get("status"), "alpha_id": (result.get("submission") or {}).get("alpha_id")}` |
| **`persist_memory`** | `{"run_id": state.get("run_id"), "iteration_id": state.get("iteration_id")}` | `{"status": ..., "persisted": True}` |

---

## 4. Tiêu chí Nghiệm thu (Acceptance Criteria) & Kế hoạch Kiểm thử

### 4.1 Tiêu chí Nghiệm thu (Acceptance Criteria)

1. **AC-1 (Trích xuất Input chuẩn xác)**:
   - Mọi node chính trong LangGraph pipeline (`load_catalog`, `research_agent`, `hypothesis_agent`, `planner_agent`, `expression_agent`, `static_validate`, `dedupe`, `browser_simulate`, `evaluate`) ghi nhận `input_data` có đầy đủ thông tin nghiệp vụ tương ứng theo bảng Hợp đồng Quan sát.
   - Không còn hiện tượng input chỉ là `{"status": ..., "iteration_id": ...}`.
2. **AC-2 (Khắc phục triệt để Null tại Output của node `evaluate`)**:
   - Khi candidate có kết quả đánh giá (chứa `scorecard`), trường `output` của observation `evaluate` hiển thị đúng:
     - `sharpe`: giá trị float từ `scorecard["sharpe"]` (không bị null nếu scorecard có sharpe).
     - `fitness`: giá trị float từ `scorecard["fitness"]` (không bị null nếu scorecard có fitness).
     - `turnover`: giá trị float từ `scorecard["turnover"]`.
     - `passed`: giá trị boolean (`True` hoặc `False`).
     - `verdict`: `"PASSED"` hoặc `"REJECTED"`.
     - `rejection_reasons`: danh sách các lý do từ chối (ví dụ: `["LOW_SHARPE"]`).
3. **AC-3 (Kích hoạt thành công Langfuse Scores)**:
   - Khi chạy qua node `evaluate`, các metrics sau bắt buộc được gửi tới Langfuse client qua `client.create_score`:
     - `sharpe_ratio` (NUMERIC)
     - `fitness` (NUMERIC)
     - `turnover` (NUMERIC)
     - `evaluation_verdict` (CATEGORICAL)
     - `evaluation_passed` (BOOLEAN)
   - Nếu `client.get_current_trace_id()` trả về `None`, điểm số vẫn được ghi nhận thành công nhờ cơ chế fallback đọc từ `state["trace_context"]["trace_id"]` hoặc `_ACTIVE_TRACE_CONTEXT`.
4. **AC-4 (Độ ổn định & An toàn Tuyệt đối)**:
   - Bất kể `state` đầu vào bị thiếu trường, chứa giá trị `None` hay schema bất thường, decorator không được ném ngoại lệ (không làm crash LangGraph loop).
   - 100% test suite hiện tại và các bài test mới phải pass:
     - `uv run pytest tests/unit/test_tracing.py -q`
     - `uv run ruff check src tests main.py`
     - `uv run mypy src/brain_research/application/tracing.py`

### 4.2 Kế hoạch Kiểm thử Đơn vị (Unit Test Plan)

Cần bổ sung các unit test sau vào `tests/unit/test_tracing.py`:
1. `test_traced_graph_node_extracts_evaluate_scorecard_and_records_scores`:
   - Tạo mock state chứa `evaluation` theo đúng cấu trúc của `EvaluationDecision` (`scorecard={"sharpe": 1.75, "fitness": 1.2, "turnover": 0.25}`, `passed=True`).
   - Wrap hàm giả lập node `evaluate` bằng `@traced_graph_node("evaluate")`.
   - Kiểm tra `obs.update` nhận được `sharpe=1.75`, `fitness=1.2`, `verdict="PASSED"`, `passed=True`.
   - Kiểm tra mock Langfuse client được gọi `create_score` với các tham số tương ứng.
2. `test_traced_graph_node_extracts_rich_inputs_and_outputs`:
   - Kiểm tra lần lượt các node: `load_catalog`, `hypothesis_agent`, `expression_agent`, `dedupe`, `browser_simulate`.
   - Xác nhận `obs.start_as_current_observation` nhận `input` giàu dữ liệu nghiệp vụ.
   - Xác nhận `obs.update` nhận `output` tóm tắt chuẩn xác.
3. `test_record_score_fallback_resolution`:
   - Test trường hợp `client.get_current_trace_id()` trả về `None`, nhưng truyền `trace_id="explicit-trace-id"` -> `client.create_score` được gọi với `trace_id="explicit-trace-id"`.
   - Test trường hợp `_ACTIVE_TRACE_CONTEXT` có giá trị -> fallback thành công.

---

## 5. Đánh giá Rủi ro & Kế hoạch Rollback (Risks & Rollback Plan)

### 5.1 Rủi ro Tiềm ẩn (Identified Risks)
1. **Rủi ro quá tải kích thước Observation (Payload Bloat)**:
   - *Nguy cơ*: Nếu vô tình đưa các danh sách lớn (như `candidate_batch` hàng trăm biểu thức, hoặc raw `simulation_batch`) vào `output_summary`, dung lượng payload gửi tới Langfuse API có thể vượt ngưỡng cho phép hoặc làm chậm tốc độ mạng.
   - *Biện pháp giảm thiểu*: Chỉ trích xuất các trường tóm tắt (counts, ID, metrics scalar). Tuyệt đối không nhúng mảng raw data vượt quá 5 phần tử hoặc các chuỗi ký tự dài quá 1024 ký tự.
2. **Rủi ro mất tương thích kiểu dữ liệu (Schema Mismatch)**:
   - *Nguy cơ*: Một số node trả về dict thô thay vì Pydantic model đã dump, hoặc các trường có thể bị `None`.
   - *Biện pháp giảm thiểu*: Sử dụng phương thức an toàn `.get()` lồng nhau kèm giá trị fallback mặc định cho mọi truy cập dictionary.
3. **Rủi ro bất đồng bộ Trace ID giữa các luồng LangGraph**:
   - *Nguy cơ*: Khi LangGraph fork hoặc stream các node, contextvar có thể bị tách rời khỏi SDK context.
   - *Biện pháp giảm thiểu*: Cơ chế 3-tier fallback đã thiết kế ở mục 3.1 đảm bảo luôn tìm được `trace_id` thông qua `state["trace_context"]` vốn được checkpoint bền vững.

### 5.2 Kế hoạch Rollback (Rollback Plan)
- Nếu việc nâng cấp telemetry phát sinh ngoại lệ không lường trước làm ảnh hưởng tới luồng nghiên cứu alpha chính:
  1. Toàn bộ logic mới được cô lập trong `src/brain_research/application/tracing.py`. Có thể hoàn nguyên nhanh chóng bằng lệnh:
     `git checkout HEAD~1 -- src/brain_research/application/tracing.py`
  2. Hệ thống vẫn giữ cờ ngắt toàn cục: đặt biến môi trường `LANGFUSE_ENABLED=false` sẽ ngay lập tức vô hiệu hóa hoàn toàn mọi thao tác trace và score mà không cần sửa code hay khởi động lại service.
