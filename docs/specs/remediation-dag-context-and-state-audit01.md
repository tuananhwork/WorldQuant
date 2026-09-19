# Đặc tả Kỹ thuật — Khắc phục Khiếm khuyết Truyền dẫn Trạng thái và Dòng Ngữ cảnh DAG LangGraph (Audit Remediation)

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-19  
**Mục tiêu:** Chuẩn hóa kiến trúc truyền dẫn trạng thái (State Propagation), dòng ngữ cảnh (Context Lineage) và loại bỏ hoàn toàn các lỗi bất đối xứng hợp đồng (Contract Asymmetry), State Drop, State Shadowing, Double-Counting và Schema Hazards trong DAG LangGraph của nền tảng WorldQuant Brain Alpha; khắc phục triệt để các phát hiện kiểm toán từ phiên chạy thực nghiệm `run-audit-01` (Trace ID: `394d91197568d48f5101de61b21b32ab`).  
**Nguồn tham chiếu:**
- `.local/audit/audit_context_report.md`
- `src/brain_research/graph/nodes/persistence_nodes.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/graph/nodes/expression_nodes.py`
- `src/brain_research/graph/nodes/simulation_nodes.py`
- `src/brain_research/graph/state.py`
- `src/brain_research/application/service.py`
- `docs/decisions/01-alpha-operating-policy.md`
- `docs/decisions/58-multi-hypothesis-funnel-and-evolutionary-refinement-pipeline.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`  
**Assumption:**
- Đồ thị nghiên cứu tự trị sử dụng LangGraph v0.2+ kết hợp `GraphStateModel` (Pydantic v2) và checkpoint SQLite/PostgreSQL.
- Quy định ngân sách nghiên cứu được ràng buộc bởi `research_budget.max_total_experiments` và `policy.limits.max_iterations`.
- Chế độ nộp bài tự trị tiếp tục tuân thủ chính sách an toàn mặc định (`WQB_AUTONOMOUS_SUBMIT_ENABLED=false`).  
**Câu hỏi mở:**
- Khi một ứng viên trong `candidate_queue` bị bỏ qua do vòng lặp đạt giới hạn ngân sách, có cần chuyển trạng thái của ứng viên sang `CandidateStatus.UNPROCESSED_BUDGET_EXHAUSTED` để lưu vào `ResearchMemory` phục vụ phân tích hậu kỳ hay không? (Hiện tại đề xuất lưu vào `research_memory.all_candidates` với trạng thái ban đầu).  
**Người/agent tạo:** Subagent Kỹ thuật DAG Context Lineage & State Propagation  
**Change log:** 2026-09-19 — Khởi tạo đặc tả kỹ thuật toàn diện xử lý 5 khiếm khuyết cốt lõi theo báo cáo kiểm toán run-audit-01.

---

## 1. Tổng quan Kiến trúc & Phạm vi Đặc tả (Architecture Overview & Scope)

### 1.1. Bối cảnh Hệ thống
Hệ thống nghiên cứu alpha tự trị WorldQuant Brain vận hành dựa trên đồ thị có hướng (DAG) của LangGraph. Mỗi vòng lặp nghiên cứu thực hiện luân chuyển trạng thái qua các trạm (nodes):
1. `research_agent` -> Tiếp nhận dữ liệu học thuật, sinh `ResearchPacket`.
2. `hypothesis_agent` -> Xây dựng giả thuyết kinh tế và đẩy vào `hypothesis_queue`.
3. `expression_agent` -> Biên dịch giả thuyết thành danh sách ứng viên `candidate_batch` và nạp vào `candidate_queue`.
4. `static_validate` -> Kiểm tra cú pháp AST FASTEXPR và bóc tách ứng viên từ hàng đợi.
5. `deduplicate` -> Kiểm tra trùng lặp ngữ nghĩa (semantic deduplication) và tính toán fingerprint.
6. `browser_simulate` -> Thực thi mô phỏng định lượng (Backtest) trên nền tảng WorldQuant Brain API.
7. `evaluate_candidate` -> Đánh giá các chỉ số (Sharpe, Turnover, Fitness, Margin, Sub-universe concentration).
8. `research_decision` -> Phân tích kết quả, đưa ra quyết định tiến hóa (`MUTATE_CANDIDATE`, `CROSSOVER`, `CONTINUE_HYPOTHESIS`, `MODIFY_HYPOTHESIS`, `PROMOTE`, `ABANDON`).
9. `persist_memory` -> Lưu trữ kinh nghiệm vào bộ nhớ dài hạn `ResearchMemory`, cập nhật trạng thái kết thúc, và chuyển quyền điều hướng cho router `_route_after_persist`.

### 1.2. Vấn đề Phát hiện qua Kiểm toán `run-audit-01`
Báo cáo kiểm toán `.local/audit/audit_context_report.md` đã phát hiện phiên chạy `run-audit-01` thực hiện thành công 10 lượt mô phỏng thực tế (REAL API simulation), tối ưu hóa Sharpe từ 0.82 lên 0.96 và giảm turnover từ 42.6% xuống 10.6%, nhưng kết thúc bị ghi nhận sai lệch là `FAILED` với mã lỗi `GRAPH_RETURNED_NON_TERMINAL` tại node ranh giới `run_boundary`.

Quá trình điều tra truy vết phát hiện 5 khiếm khuyết kỹ thuật đan xen:
1. **Lỗi Double-Counting Experiments (`persistence_nodes.py:749-762`):** Tự ý tạo thực nghiệm giả (`dummy_exp`) cho ứng viên mới tạo trước khi mô phỏng, làm nhân đôi số lượng `experiments` (10 mô phỏng bị tính thành 20 experiments).
2. **Lỗi State Drop (`decision_nodes.py:131, 506`):** Xóa trắng hàng đợi `candidate_queue = []` khi phát hiện ứng viên có PnL > $200k hoặc vi phạm phân bổ trọng số, làm bốc hơi toàn bộ các ứng viên chưa kịp mô phỏng.
3. **Lỗi State Shadowing (`persistence_nodes.py:741`):** Cưỡng chế gán `output["research_decision"] = None` trước khi router `_route_after_persist` đọc, biến các nhánh rẽ của router thành dead code.
4. **Lỗi Timing/Race Condition gây False Positive FAILED (`persistence_nodes.py` & `service.py`):** `persist_memory` đánh giá trạng thái hoàn tất trước khi chèn dummy experiment thứ 20, để lại trạng thái `status = RUNNING`. Router thấy đủ 20 nên ngắt về `END`. Tầng `service.py` thấy đồ thị kết thúc với `RUNNING` nên ngộ nhận là sập luồng, cưỡng chế chuyển thành `FAILED`.
5. **Lỗi Pydantic Schema Hazards (`expression_nodes.py:1288-1289`):** Gán dict rỗng `{}` cho các trường mô hình `simulation` và `evaluation`, vi phạm schema Pydantic khi validate `GraphStateModel`.

### 1.3. Ranh giới Phạm vi (Scope Boundaries)
* **Trong phạm vi (In-Scope):**
  - Chỉnh sửa logic cập nhật `experiments` và xác định trạng thái terminal trong `src/brain_research/graph/nodes/persistence_nodes.py`.
  - Chuẩn hóa việc bảo toàn `candidate_queue` trong `src/brain_research/graph/nodes/decision_nodes.py`.
  - Khôi phục việc bảo toàn `research_decision` tại Seam giữa `persist_memory` và `_route_after_persist`.
  - Cải tiến cơ chế phòng vệ hai tầng (Two-Tier Reconciliation) tại `src/brain_research/application/service.py` để loại bỏ dứt điểm false positive `GRAPH_RETURNED_NON_TERMINAL`.
  - Chuẩn hóa giá trị `None` thay vì `{}` cho Pydantic models tại `src/brain_research/graph/nodes/expression_nodes.py` (và rà soát các node khác).
  - Viết bộ unit tests cô lập kiểm chứng từng khiếm khuyết và regression test đồ thị.
* **Ngoài phạm vi (Out-of-Scope):**
  - Không thay đổi các quy tắc an toàn nộp bài WorldQuant Brain (`WQB_AUTONOMOUS_SUBMIT_ENABLED`).
  - Không sửa đổi thuật toán đánh giá chỉ số định lượng trong `evaluation_agent.py`.
  - Không can thiệp vào tầng giao tiếp mạng headless CDP/Chrome adapter.

---

## 2. Chi tiết Kỹ thuật Các Khiếm Khuyết & Giải pháp Kiến trúc (Detailed Bug Analysis & Remediation Architecture)

### 2.1. Khiếm khuyết BUG-01: Double-Counting Experiments tại `persistence_nodes.py`

#### Hiện trạng & Cơ chế Gây lỗi
Tại `src/brain_research/graph/nodes/persistence_nodes.py` (dòng 750-763), đoạn mã sau được thực thi ở cuối hàm `_persist_memory`:
```python
if current.candidate and current.candidate.candidate_id and not current.candidate.candidate_id.startswith("candidate-pending-"):
    if not any(getattr(e, "candidate", None) and e.candidate.candidate_id == current.candidate.candidate_id for e in current.experiments):
        dummy_exp = CandidateExperiment(
            candidate=current.candidate,
            simulation=current.simulation,
            evaluation=current.evaluation,
            experiment_id=f"exp-{uuid.uuid4().hex[:12]}",
            hypothesis_id=current.current_hypothesis.hypothesis_id if current.current_hypothesis else "default-hypothesis",
            rejection_reasons=[current.candidate.status.value],
            lineage=list(current.candidate.lineage),
        )
        current = current.model_copy(update={"experiments": [*current.experiments, dummy_exp]})
        output["experiments"] = [e.model_dump(mode="json") for e in current.experiments]
```
**Hậu quả:**
- Khi một ứng viên mới được sinh ra từ `research_decision` (ví dụ candidate đột biến `cand-opt-...`) hoặc ứng viên mới được pop từ hàng đợi, ứng viên này có trạng thái `CandidateStatus.STATIC_VALID` và chưa từng chạy qua mô phỏng backtest.
- Khối mã trên kiểm tra `candidate_id` chưa nằm trong `experiments` nên lập tức tạo một `dummy_exp` với `rejection_reasons=["STATIC_VALID"]` và chèn vào `current.experiments`.
- Sang vòng lặp tiếp theo, khi ứng viên đó thực sự được mô phỏng (`browser_simulate`) và đánh giá (`evaluate_candidate`), node `evaluate` lại tạo thêm một bản ghi `CandidateExperiment` chính thức nữa.
- Kết quả: Mỗi ứng viên được đếm thành 2 thực nghiệm! Ngân sách `max_total_experiments = 20` bị cạn kiệt chỉ sau 10 lần mô phỏng thực tế. Nghiêm trọng hơn, danh sách `experiments` bị làm bẩn bởi các bản ghi giả không có kết quả mô phỏng hợp lệ.

#### Giải pháp Kiến trúc
- **Nguyên tắc phân định thẩm quyền (Separation of Concerns):** Chỉ các node kết thúc vòng đời thực nghiệm (bao gồm: `evaluate_candidate` khi mô phỏng xong, hoặc các chốt kiểm tra bác bỏ tường minh như dedup/syntax khi được xác định là thực nghiệm thất bại) mới có thẩm quyền bổ sung vào danh sách `experiments`. Node `persist_memory` là node lưu trữ hạ tầng, **tuyệt đối không được tự ý tạo thêm thực nghiệm giả**.
- **Hành động cụ thể:** Xóa bỏ hoàn toàn khối mã từ dòng 750 đến 763 trong `src/brain_research/graph/nodes/persistence_nodes.py`.
- **Bảo đảm tính toàn vẹn:** Bộ nhớ `ResearchMemory` chỉ tích lũy các thực nghiệm đã hoàn tất thực sự từ `current.experiments`.

---

### 2.2. Khiếm khuyết BUG-03: State Drop Hàng đợi Ứng viên tại `decision_nodes.py`

#### Hiện trạng & Cơ chế Gây lỗi
Tại `src/brain_research/graph/nodes/decision_nodes.py`, ở hai vị trí:
1. Dòng 128-134:
```python
    if is_high_pnl_or_low_turnover and current.candidate:
        ...
        current = current.model_copy(
            update={
                "simulation_settings": new_settings,
                "candidate_queue": [],  # <-- LỖI: Xóa sạch queue!
                "parent_candidate": parent_cand,
            }
        )
```
2. Dòng 505-506:
```python
    output.update({
        "research_decision": ExperimentDecision.MUTATE_CANDIDATE.value,
        "candidate": compiled_smut.model_dump(mode="json"),
        "candidate_id": compiled_smut.candidate_id,
        "candidate_batch": [],
        "candidate_queue": [],  # <-- LỖI: Trả về queue rỗng!
        ...
    })
```
**Hậu quả:**
- Khi một batch gồm nhiều ứng viên (ví dụ 3 đến 5 ứng viên) được sinh ra từ `expression_agent`, chúng được đưa vào `candidate_queue`.
- Ứng viên đầu tiên được lấy ra mô phỏng. Nếu ứng viên này có triển vọng cao (PnL > $200k USD hoặc Sharpe cao hoặc gặp lỗi `CONCENTRATED_WEIGHT`), hệ thống kích hoạt nhánh đột biến tinh chỉnh tham số (`settings_mutation` / `remediation`).
- Tuy nhiên, logic hiện tại lại gán `candidate_queue: []`. Toàn bộ các ứng viên thứ 2, 3, 4 còn lại trong hàng đợi bị xóa sổ ngay lập tức. Toàn bộ chi phí suy luận LLM và việc tạo giả thuyết trước đó bị lãng phí hoàn toàn.

#### Giải pháp Kiến trúc
- **Bảo toàn hàng đợi (Queue Preservation):**
  - Khi tạo ứng viên đột biến ưu tiên (`compiled_smut`), ứng viên này được đặt làm `candidate` hiện hành (`output["candidate"] = compiled_smut.model_dump(mode="json")`), cờ `next_candidate_queued = True` được bật.
  - Các ứng viên chưa mô phỏng còn lại trong `current.candidate_queue` phải được bảo toàn nguyên vẹn trong `output["candidate_queue"]`.
  - Không được ghi đè `candidate_queue: []` tại dòng 131 và dòng 506.
- **Hành động cụ thể:**
  - Tại `decision_nodes.py:128-134`: Loại bỏ `"candidate_queue": []` khỏi lệnh `model_copy(update={...})`.
  - Tại `decision_nodes.py:506`: Thay thế `"candidate_queue": []` bằng:
    ```python
    "candidate_queue": [
        c.model_dump(mode="json") if hasattr(c, "model_dump") else c
        for c in current.candidate_queue
    ]
    ```

---

### 2.3. Khiếm khuyết BUG-04: State Shadowing cho `research_decision` tại `persistence_nodes.py`

#### Hiện trạng & Cơ chế Gây lỗi
Tại `src/brain_research/graph/nodes/persistence_nodes.py` (dòng 728-743):
```python
if current.research_decision in {
    ExperimentDecision.PROMOTE,
    ExperimentDecision.PORTFOLIO_TEST,
    ExperimentDecision.ABANDON,
    ExperimentDecision.PROMOTE.value,
    ExperimentDecision.PORTFOLIO_TEST.value,
    ExperimentDecision.ABANDON.value,
}:
    output["research_decision"] = (
        current.research_decision.value
        if isinstance(current.research_decision, ExperimentDecision)
        else current.research_decision
    )
else:
    output["research_decision"] = None  # <-- LỖI: Cưỡng chế xóa thành None!
```
Và ngay sau đó, router `_route_after_persist` (dòng 433-460) được LangGraph gọi để phân nhánh:
```python
decision_val = (
    current.research_decision.value
    if isinstance(current.research_decision, ExperimentDecision)
    else current.research_decision
)

if decision_val == ExperimentDecision.CONTINUE_HYPOTHESIS.value:
    return "expression_agent"

if decision_val == ExperimentDecision.MODIFY_HYPOTHESIS.value:
    ...
    return "hypothesis_agent"

if decision_val == ExperimentDecision.NEW_HYPOTHESIS.value:
    ...
```
**Hậu quả:**
- Do `output["research_decision"] = None` được gán trong `_persist_memory` cho tất cả các quyết định khác ngoài `PROMOTE`, `PORTFOLIO_TEST`, `ABANDON`, giá trị `current.research_decision` trong router luôn là `None` đối với các quyết định tiến hóa (`MUTATE_CANDIDATE`, `CONTINUE_HYPOTHESIS`, `MODIFY_HYPOTHESIS`, `NEW_HYPOTHESIS`).
- Toàn bộ các nhánh rẽ có chủ đích của router bị vô hiệu hóa (dead code), biến router thành một tập hợp các fallback ngẫu nhiên dựa trên cờ trạng thái thứ cấp.

#### Giải pháp Kiến trúc
- **Bảo toàn tính liên tục ngữ nghĩa (Semantic Continuity):** Node `persist_memory` có nhiệm vụ đồng bộ trạng thái vào cơ sở dữ liệu và bộ nhớ, không có quyền hủy bỏ quyết định nghiên cứu do `research_decision` đưa ra trước khi quyết định đó được tiêu thụ bởi các node xử lý tiếp theo.
- **Hành động cụ thể:**
  Sửa đổi đoạn mã tại `persistence_nodes.py:728-743`:
  ```python
  if current.research_decision is not None:
      output["research_decision"] = (
          current.research_decision.value
          if isinstance(current.research_decision, ExperimentDecision)
          else str(current.research_decision)
      )
  else:
      output["research_decision"] = None
  ```
  Giá trị `research_decision` chỉ được reset về `None` khi một chu kỳ nghiên cứu mới được khởi tạo tại `research_agent` hoặc `expression_agent`.

---

### 2.4. Khiếm khuyết BUG-02: Timing/Race Condition gây False Positive FAILED (`GRAPH_RETURNED_NON_TERMINAL`)

#### Hiện trạng & Chuỗi Nhân quả Gây lỗi
1. **Kiểm tra sớm:** Ở đầu hàm `_persist_memory` (dòng 553-568), hệ thống kiểm tra ngân sách với `exps_count = len(current.experiments)`. Tại vòng lặp 10 của `run-audit-01`, `exps_count == 19`. Do $19 < 20$, điều kiện dừng chưa thỏa mãn, biến `status` vẫn giữ giá trị `RunStatus.RUNNING`.
2. **Kiểm tra can_finish:** Tiếp theo (dòng 700-721), điều kiện `can_finish_without_submission` kiểm tra `not current.next_candidate_queued`. Do `research_decision` vừa tạo ứng viên đột biến và bật cờ này lên `True`, điều kiện dừng này tiếp tục trả về `False`. Kết quả: `output["status"] = "RUNNING"`.
3. **Chèn ngầm:** Ngay sau đó, tại dòng 750-763, khối mã dummy exp chèn thêm 1 bản ghi vào `experiments`, nâng tổng số lên 20. Trạng thái `output["status"]` thì **đã bị chốt là RUNNING** và không được tính toán lại!
4. **Router ngắt đột ngột:** LangGraph chuyển sang router `_route_after_persist`. Router đọc `exps_count = len(current.experiments)` (lúc này đã là 20) $\ge 	ext{max\_exps} = 20$, lập tức trả về `END`!
5. **Bất đối xứng hợp đồng:** Router chỉ có quyền điều hướng luồng, không thể sửa đổi state. Đồ thị LangGraph kết thúc và trả về state có `status == "RUNNING"`.
6. **Sập bẫy tại tầng dịch vụ (`service.py:657-664`):**
   ```python
   result_model = GraphStateModel.from_state(result)
   if result_model.status == RunStatus.RUNNING:
       return self._finalize_incomplete_graph(
           result_model,
           reason="GRAPH_RETURNED_NON_TERMINAL",
       )
   ```
   Tầng `service.py` cho rằng đồ thị chưa kết thúc mà đã thoát ra, liền gọi `_finalize_incomplete_graph`, biến phiên chạy hoàn toàn hợp lệ thành `status = FAILED`, `current_node = "run_boundary"`, `terminal_reason = "GRAPH_RETURNED_NON_TERMINAL"`.

#### Giải pháp Kiến trúc Hai Tầng (Two-Tier Reconciliation)

##### Tầng 1: Đảm bảo Tính Nhất quán Trạng thái Cuối Node trong `persist_memory`
- Sau khi loại bỏ dummy experiment (BUG-01), số lượng thực nghiệm phản ánh đúng thực tế.
- Bổ sung một chốt kiểm tra trạng thái toàn diện (Terminal State Finalization Guard) ở **dòng cuối cùng** của `_persist_memory`, sau khi tất cả các cập nhật state cục bộ đã hoàn tất:
  ```python
  # Terminal State Finalization Guard
  final_exps_count = len(current.experiments)
  final_budget_exhausted = (
      (final_exps_count >= max_exps)
      or _run_budget_expired(current)
      or (current.consecutive_duplicates >= 5)
  )

  if final_budget_exhausted:
      status = RunStatus.COMPLETED_WITHOUT_SUBMISSION
      output["status"] = status.value
      output["graph_status"] = status.value
      output["next_candidate_queued"] = False
  ```
- Đồng thời, đồng bộ điều kiện trong router `_route_after_persist`:
  Nếu `current.status in {RunStatus.COMPLETED_WITHOUT_SUBMISSION, RunStatus.COMPLETED_SUBMITTED}` hoặc `final_budget_exhausted`, router trả về `END`.

##### Tầng 2: Phòng thủ Chiều sâu tại Tầng Dịch vụ (`service.py`)
- Cải tiến logic tại `src/brain_research/application/service.py` trước khi gọi `_finalize_incomplete_graph`.
- Nếu `result_model.status == RunStatus.RUNNING`, hệ thống kiểm tra xem đồ thị có thực sự đạt điều kiện hoàn tất ngân sách nghiên cứu hay không:
  ```python
  result_model = GraphStateModel.from_state(result)
  if result_model.status == RunStatus.RUNNING:
      # Kiểm tra phòng vệ: Nếu ngân sách nghiên cứu đã chạm trần hoặc đồ thị đã chạy đủ số vòng
      max_budget_exps = (
          result_model.research_budget.max_total_experiments
          if result_model.research_budget and result_model.research_budget.max_total_experiments > 0
          else max(result_model.policy.limits.max_iterations * 4, 4)
      )
      is_budget_fulfilled = (
          len(result_model.experiments) >= max_budget_exps
          or result_model.consecutive_duplicates >= 5
      )
      if is_budget_fulfilled:
          # Hòa giải trạng thái êm dịu thành COMPLETED_WITHOUT_SUBMISSION
          reconciled = result_model.model_copy(
              update={
                  "status": RunStatus.COMPLETED_WITHOUT_SUBMISSION,
                  "graph_status": RunStatus.COMPLETED_WITHOUT_SUBMISSION.value,
                  "current_node": "persist_memory",
              }
          )
          self._persist(reconciled)
          return reconciled

      return self._finalize_incomplete_graph(
          result_model,
          reason="GRAPH_RETURNED_NON_TERMINAL",
      )
  ```
- Chốt phòng thủ này loại bỏ 100% rủi ro false positive `FAILED` trong mọi trường hợp đồ thị thoát tại node cuối mà trạng thái chưa kịp cập nhật.

---

### 2.5. Khiếm khuyết BUG-05: Pydantic Schema Hazards tại `expression_nodes.py`

#### Hiện trạng & Cơ chế Gây lỗi
Tại `src/brain_research/graph/nodes/expression_nodes.py` (dòng 1288-1289):
```python
output["simulation"] = {}
output["evaluation"] = {}
```
**Hậu quả:**
- Trong `GraphStateModel` (`src/brain_research/graph/state.py`):
  ```python
  simulation: SimulationResult | None = None
  evaluation: EvaluationDecision | None = None
  ```
- Cả `SimulationResult` và `EvaluationDecision` là các Pydantic BaseModel có nhiều trường bắt buộc (như `status`, `metrics`, `rejection_reasons`, ...).
- Khi truyền dict rỗng `{}`, Pydantic cố gắng khởi tạo model từ `{}` và ném ra ngoại lệ `pydantic.ValidationError: Field required`, hoặc nếu trường cho phép partial, nó tạo ra một đối tượng dị tật (malformed model) gây sập ở các node đọc phía sau.

#### Giải pháp Kiến trúc
- Thay thế hoàn toàn `{}` bằng `None` khi reset kết quả mô phỏng và đánh giá cho ứng viên mới lấy ra từ hàng đợi.
- **Hành động cụ thể:**
  Tại `expression_nodes.py:1288-1289`, sửa thành:
  ```python
  output["simulation"] = None
  output["evaluation"] = None
  ```
- Rà soát toàn bộ các node khác trong `src/brain_research/graph/nodes/` để đảm bảo quy tắc: Tất cả các trường Pydantic Model tùy chọn (`Optional[BaseModel]`) khi reset bắt buộc phải gán `None`, tuyệt đối không dùng dict rỗng `{}`.

---

## 3. Hợp đồng Trạng thái & Lược đồ Dữ liệu (State Contracts & Data Schemas)

### 3.1. Ma trận Trạng thái tại các Seam Trọng yếu

| Seam (Ranh giới giữa các Node) | State Keys Cần Bảo Toàn | Giá trị Hợp lệ / Kiểu Dữ liệu | Điều kiện Tiên quyết (Pre-conditions) | Hậu điều kiện (Post-conditions) |
|---|---|---|---|---|
| **Decision -> Persist** | `research_decision`<br>`candidate`<br>`candidate_queue`<br>`next_candidate_queued` | `ExperimentDecision` hoặc string<br>`AlphaCandidate` (dict/model)<br>`list[AlphaCandidate]` (không rỗng nếu còn ứng viên)<br>`bool` | Node `research_decision` đã hoàn tất phân tích số liệu | `candidate_queue` không bị mất mát; ứng viên ưu tiên nằm tại `candidate` |
| **Persist -> Router** | `status`<br>`graph_status`<br>`experiments`<br>`research_decision` | `RunStatus.value`<br>`RunStatus.value`<br>`list[CandidateExperiment]`<br>`ExperimentDecision.value` hoặc None | `_persist_memory` đã thực hiện xong mọi cập nhật | `status` là `COMPLETED_WITHOUT_SUBMISSION` nếu `len(experiments) >= max_exps`; `research_decision` nguyên vẹn |
| **Router -> Next Node / END** | Return value của Router | `"static_validate"` \| `"expression_agent"` \| `"research_agent"` \| `END` | Router đọc trực tiếp `current.status` và `current.experiments` | Router trả về `END` khi và chỉ khi `status` đã là terminal hoặc ngân sách đã cạn |
| **Graph Exit -> Service Runner** | `result.status`<br>`terminal_summary` | `RunStatus.COMPLETED_WITHOUT_SUBMISSION` \| `RunStatus.COMPLETED_SUBMITTED` | Đồ thị LangGraph kết thúc tại `END` | `service.py` ghi nhận thành công, không gọi `_finalize_incomplete_graph` |

### 3.2. Bảng Chuyển Trạng thái Vòng đời Phiên chạy (Run Lifecycle State Transitions)

```
[Khởi tạo Run]
      │
      ▼
   RUNNING  ◄──────────────────────────────────────────────┐
      │                                                    │
      ├─► Có lỗi ngoại lệ nghiêm trọng ────────► FAILED    │
      │                                                    │
      ├─► Đạt điều kiện Submit thành công ─────► COMPLETED_SUBMITTED
      │                                                    │
      └─► Hết ngân sách (exps >= max_exps)                 │
          HOẶC Hết vòng lặp (iter >= max_iter)             │
          HOẶC Không còn ứng viên & queue rỗng             │
          HOẶC Quyết định ABANDON/EXHAUSTED                │
              │                                            │
              ▼                                            │
      COMPLETED_WITHOUT_SUBMISSION                         │
              │                                            │
              ▼                                            │
           Router ──► END                                  │
              │                                            │
              ▼                                            │
      Service Runner ──► [Thoát Sạch Sẽ]                   │
                                                           │
      (Nếu còn ngân sách & còn ứng viên trong queue) ──────┘
```

---

## 4. Chi tiết Thay đổi Mã nguồn Cụ thể (Exact Code Modifications)

### 4.1. File `src/brain_research/graph/nodes/persistence_nodes.py`

#### Thay đổi 1: Loại bỏ chèn dummy experiment (dòng 750-763)
```python
<<<<
        if current.candidate and current.candidate.candidate_id and not current.candidate.candidate_id.startswith("candidate-pending-"):
            if not any(getattr(e, "candidate", None) and e.candidate.candidate_id == current.candidate.candidate_id for e in current.experiments):
                dummy_exp = CandidateExperiment(
                    candidate=current.candidate,
                    simulation=current.simulation,
                    evaluation=current.evaluation,
                    experiment_id=f"exp-{uuid.uuid4().hex[:12]}",
                    hypothesis_id=current.current_hypothesis.hypothesis_id if current.current_hypothesis else "default-hypothesis",
                    rejection_reasons=[current.candidate.status.value],
                    lineage=list(current.candidate.lineage),
                )
                current = current.model_copy(update={"experiments": [*current.experiments, dummy_exp]})
                output["experiments"] = [e.model_dump(mode="json") for e in current.experiments]
====
        # Remediation BUG-01: Tuyệt đối không chèn dummy experiment cho candidate mới tại đây.
        # Danh sách experiments chỉ được cập nhật bởi node evaluate_candidate khi mô phỏng hoàn tất.
>>>>
```

#### Thay đổi 2: Bảo toàn `research_decision` (dòng 728-743)
```python
<<<<
        if current.research_decision in {
            ExperimentDecision.PROMOTE,
            ExperimentDecision.PORTFOLIO_TEST,
            ExperimentDecision.ABANDON,
            ExperimentDecision.PROMOTE.value,
            ExperimentDecision.PORTFOLIO_TEST.value,
            ExperimentDecision.ABANDON.value,
        }:
            output["research_decision"] = (
                current.research_decision.value
                if isinstance(current.research_decision, ExperimentDecision)
                else current.research_decision
            )
        else:
            output["research_decision"] = None
====
        # Remediation BUG-04: Bảo toàn research_decision cho router _route_after_persist đọc chính xác
        if current.research_decision is not None:
            output["research_decision"] = (
                current.research_decision.value
                if isinstance(current.research_decision, ExperimentDecision)
                else str(current.research_decision)
            )
        else:
            output["research_decision"] = None
>>>>
```

#### Thay đổi 3: Đảm bảo chốt trạng thái Terminal trước khi thoát `_persist_memory`
```python
        # Remediation BUG-02: Terminal State Guard tại ranh giới kết thúc node persist_memory
        final_exps = current.experiments
        final_exps_count = len(final_exps)
        final_budget_exhausted = (
            (final_exps_count >= max_exps)
            or _run_budget_expired(current)
            or (current.consecutive_duplicates >= 5)
        )
        if final_budget_exhausted and status == RunStatus.RUNNING:
            status = RunStatus.COMPLETED_WITHOUT_SUBMISSION
            output["status"] = status.value
            output["graph_status"] = status.value
            output["next_candidate_queued"] = False
```

---

### 4.2. File `src/brain_research/graph/nodes/decision_nodes.py`

#### Thay đổi 1: Không xóa `candidate_queue` tại dòng 131
```python
<<<<
        current = current.model_copy(
            update={
                "simulation_settings": new_settings,
                "candidate_queue": [],
                "parent_candidate": parent_cand,
            }
        )
====
        # Remediation BUG-03: Bảo toàn candidate_queue ban đầu, không xóa trắng khi escalate settings
        current = current.model_copy(
            update={
                "simulation_settings": new_settings,
                "parent_candidate": parent_cand,
            }
        )
>>>>
```

#### Thay đổi 2: Bảo toàn `candidate_queue` tại dòng 506
```python
<<<<
                    output.update({
                        "research_decision": ExperimentDecision.MUTATE_CANDIDATE.value,
                        "candidate": compiled_smut.model_dump(mode="json"),
                        "candidate_id": compiled_smut.candidate_id,
                        "candidate_batch": [],
                        "candidate_queue": [],
                        "simulation": cast(Any, None),
====
                    output.update({
                        "research_decision": ExperimentDecision.MUTATE_CANDIDATE.value,
                        "candidate": compiled_smut.model_dump(mode="json"),
                        "candidate_id": compiled_smut.candidate_id,
                        "candidate_batch": [],
                        "candidate_queue": [
                            c.model_dump(mode="json") if hasattr(c, "model_dump") else c
                            for c in current.candidate_queue
                        ],
                        "simulation": cast(Any, None),
>>>>
```

---

### 4.3. File `src/brain_research/graph/nodes/expression_nodes.py`

#### Thay đổi: Gán `None` thay vì `{}` cho `simulation` và `evaluation` tại dòng 1288-1289
```python
<<<<
        output["next_candidate_queued"] = True
        output["simulation"] = {}
        output["evaluation"] = {}
        return output
====
        output["next_candidate_queued"] = True
        # Remediation BUG-05: Gán None thay vì dict rỗng {} để thỏa mãn Pydantic schema
        output["simulation"] = None
        output["evaluation"] = None
        return output
>>>>
```

---

### 4.4. File `src/brain_research/application/service.py`

#### Thay đổi: Hòa giải trạng thái an toàn chống False Positive FAILED tại dòng 657-664
```python
<<<<
                result_model = GraphStateModel.from_state(result)
                if result_model.status == RunStatus.RUNNING:
                    return self._finalize_incomplete_graph(
                        result_model,
                        reason="GRAPH_RETURNED_NON_TERMINAL",
                    )
====
                result_model = GraphStateModel.from_state(result)
                if result_model.status == RunStatus.RUNNING:
                    # Remediation BUG-02: Kiểm tra phòng vệ xem phiên chạy đã cạn ngân sách thực nghiệm chưa
                    max_budget_exps = (
                        result_model.research_budget.max_total_experiments
                        if result_model.research_budget and result_model.research_budget.max_total_experiments > 0
                        else max(result_model.policy.limits.max_iterations * 4, 4)
                    )
                    if len(result_model.experiments) >= max_budget_exps or result_model.consecutive_duplicates >= 5:
                        reconciled = result_model.model_copy(
                            update={
                                "status": RunStatus.COMPLETED_WITHOUT_SUBMISSION,
                                "graph_status": RunStatus.COMPLETED_WITHOUT_SUBMISSION.value,
                                "current_node": "persist_memory",
                            }
                        )
                        self._persist(reconciled)
                        return reconciled

                    return self._finalize_incomplete_graph(
                        result_model,
                        reason="GRAPH_RETURNED_NON_TERMINAL",
                    )
>>>>
```

---

## 5. Tiêu chí Nghiệm thu Kỹ thuật (Technical Acceptance Criteria)

Mọi mã nguồn triển khai theo đặc tả này bắt buộc phải vượt qua các tiêu chí nghiệm thu sau:

- **AC-01 (Zero Dummy Experiments):** Sau khi hoàn thành N lượt mô phỏng thực tế, tổng số thực nghiệm trong `state.experiments` và `research_memory.experiments` phải bằng chính xác N. Tuyệt đối không tồn tại thực nghiệm có `rejection_reasons=["STATIC_VALID"]`.
- **AC-02 (Queue Preservation on Escalation):** Khi một ứng viên trong batch kích hoạt nhánh đột biến do PnL > $200k USD hoặc lỗi phân bổ trọng số, độ dài của `state.candidate_queue` phải được bảo toàn (không bị xóa về 0), đảm bảo các ứng viên chưa mô phỏng tiếp tục được xử lý ở các vòng lặp sau.
- **AC-03 (Decision Lineage & Shadowing Prevention):** Khi `research_decision` đưa ra bất kỳ quyết định nào (`MUTATE_CANDIDATE`, `CONTINUE_HYPOTHESIS`, `MODIFY_HYPOTHESIS`, `NEW_HYPOTHESIS`), giá trị này được giữ nguyên qua node `persist_memory` và router `_route_after_persist` nhận đúng giá trị chuỗi/enum để điều hướng sang node tương ứng.
- **AC-04 (Zero False Positive FAILED):** Khi phiên nghiên cứu đạt trần ngân sách thực nghiệm (`len(experiments) >= max_total_experiments`), trạng thái cuối cùng của phiên chạy phải là `status = COMPLETED_WITHOUT_SUBMISSION`, không có lỗi `GRAPH_RETURNED_NON_TERMINAL` trong `errors` hoặc `terminal_summary`.
- **AC-05 (Schema Compliance):** Lệnh `GraphStateModel.from_state(output)` thực thi trơn tru mà không có `ValidationError` khi pop ứng viên từ queue tại `expression_nodes.py`. Trường `simulation` và `evaluation` là `None`.
- **AC-06 (Fast Unit Tests Pass):** Toàn bộ test suite `pytest tests/unit -m "not slow"` vượt qua 100% với thời gian thực thi dưới 30 giây.
- **AC-07 (Static Checks):** Mã nguồn vượt qua 100% kiểm tra linting (`ruff check src tests main.py`) và type checking (`mypy src/brain_research main.py`).

---

## 6. Phân tích Rủi ro & Chiến lược Rollback (Risk Assessment & Rollback Strategy)

### 6.1. Ma trận Rủi ro Kỹ thuật

| Rủi ro Kỹ thuật | Xác suất | Tác động | Biện pháp Phòng ngừa & Giảm thiểu |
|---|---|---|---|
| **R1: Vòng lặp vô hạn (Infinite Loop)** do `candidate_queue` không bao giờ rỗng khi liên tục mutate | Thấp | Cao | Cơ chế `max_iterations` và `max_total_experiments` luôn hoạt động như chốt ngắt cứng độc lập với độ dài queue. |
| **R2: Xung đột Router** khi `research_decision` được giữ nguyên nhưng queue vẫn còn ứng viên | Trung bình | Trung bình | Thứ tự ưu tiên trong router: `if current.next_candidate_queued or bool(current.candidate_queue)` luôn được kiểm tra trước khi đọc `research_decision`. |
| **R3: Hồi quy các test suite cũ** kiểm tra logic mock fixture | Thấp | Thấp | Chạy toàn bộ test suite hiện có để xác định các mock test kỳ vọng `dummy_exp` (nếu có) và cập nhật kỳ vọng test cho đúng chuẩn domain. |

### 6.2. Điều kiện Dừng & Chiến lược Rollback (Stop & Rollback Conditions)
- **Điều kiện Dừng Khẩn cấp (Stop Conditions):**
  - Bất kỳ test nào trong `tests/acceptance/test_autonomous_graph.py` bị treo (timeout > 60s).
  - Xuất hiện hiện tượng gửi request submission khi `WQB_AUTONOMOUS_SUBMIT_ENABLED=false`.
- **Chiến lược Rollback:**
  - Nếu bản sửa đổi gây lỗi hồi quy không thể xử lý trong 1 lượt lặp: Dùng `git checkout` để hoàn nguyên các file `persistence_nodes.py`, `decision_nodes.py`, `expression_nodes.py`, `service.py` về commit gốc trước khi áp dụng đặc tả này.
