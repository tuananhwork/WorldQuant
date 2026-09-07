# Đặc Tả Kỹ Thuật: Cơ Chế Định Tuyến Đồ Thị (Router) và Khả Năng Chống Chịu Vòng Lặp (Loop Resilience)

**Mã đặc tả:** `WQ-SPEC-GRAPH-RESILIENCE-001`  
**Trạng thái:** APPROVED  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-09-06  
**Mục tiêu:** Đặc tả kỹ thuật toàn diện nhằm phân tích nguyên nhân gốc rễ sự cố sập hệ thống (Pydantic ValidationError: `String should have at most 128 characters` cho `candidate_id`) và vòng lặp vô tận (infinite loop) trong trace `0a73b40b958d8af165f8a12b26f8f7d1`; đồng thời thiết lập giải pháp triệt để: chuẩn hóa định dạng `candidate_id` an toàn có độ dài chặn trên cố định, sửa đổi định tuyến và dọn dẹp trạng thái `research_decision` sau `persist_memory`, khôi phục tính chuẩn xác ngữ nghĩa của trạng thái `RUNNING` / `BLOCKED` trong node `_evaluate`, và tích hợp cơ chế ngắt mạch tự động (Circuit Breaker) chống lặp.  
**Tài liệu tham chiếu:**  
- Codebase: `src/brain_research/graph/autonomous.py`  
- Codebase: `src/brain_research/graph/state.py`  
- Codebase: `src/brain_research/domain/models.py`  
- Regression test: `tests/acceptance/test_autonomous_research_scenarios.py`  
- Regression test: `tests/acceptance/test_autonomous_control_flow_regression.py`  
- Đặc tả liên quan: `docs/specs/worldquant-brain-platform-scope-and-runtime-resilience.md`  
- Quy tắc dự án: `docs/dev_rules/AI_DOCUMENT_RULES.md`  
**Assumption:**  
- Hệ thống nghiên cứu Alpha tự trị (Autonomous Alpha Factory) vận hành trên nền tảng LangGraph Pregel state graph.  
- Trường `candidate_id` trên toàn bộ data model (`AlphaCandidate`, `CandidateExperiment`, `SimulationResult`, `EvaluationDecision`, v.v.) có ràng buộc nghiêm ngặt `min_length=1, max_length=128`.  
- Việc biểu thức alpha không đạt ngưỡng Sharpe / Fitness / Turnover là diễn biến nghiên cứu định lượng bình thường, không phải lỗi hệ thống (blocking system failure).  
**Câu hỏi mở:** Có nên cấu hình số lần duplicate tối đa (`MAX_CONSECUTIVE_DUPLICATES`) qua PolicySnapshot để linh hoạt điều chỉnh giữa môi trường production và testing hay không? (Đề xuất: Mặc định là 3 lần).  
**Tác giả / Agent:** Subagent (Codex / DeepSeek Harness)  
**Lịch sử thay đổi:**  
- 2026-09-06: Khởi tạo đặc tả kỹ thuật chi tiết sau sự cố sụp đổ chu trình nghiên cứu trong trace `0a73b40b958d8af165f8a12b26f8f7d1`.

---

## 1. Bối Cảnh Sự Cố & Phân Tích Nguyên Nhân Gốc Rễ (Root Cause Analysis)

### 1.1. Hiện tượng sự cố (Incident Manifestation)
Trong phiên chạy nghiên cứu tự động (trace ID: `0a73b40b958d8af165f8a12b26f8f7d1` cũng như các kịch bản kiểm thử trong `tests/acceptance/test_autonomous_research_scenarios.py`), hệ thống gặp hiện tượng:
1. Đồ thị nghiên cứu quay cuồng liên tục giữa các node `research_decision` -> `static_validate` -> `dedupe` -> `persist_memory` -> `research_decision` mà không tiến hành thêm bất kỳ cuộc mô phỏng thực tế nào trên môi trường Brain.
2. Danh sách thí nghiệm (`experiments`) bị đóng băng độ dài (không tăng thêm).
3. Sau 8 đến 10 vòng lặp nhanh trong bộ nhớ, toàn bộ tiến trình ứng dụng bị sập hoàn toàn (hard crash) với lỗi ngoại lệ từ tầng lõi dữ liệu Pydantic:
   ```text
   pydantic_core._pydantic_core.ValidationError: 1 validation error for AlphaCandidate
   candidate_id
     String should have at most 128 characters [type=string_too_long, 
     input_value='cand-1-plan-plan-c38-plan-plan-52a-plan-plan-742-jump-plan-b2a...', input_type=str]
   ```

### 1.2. Cơ chế chuỗi phản ứng dây chuyền (The Chain Reaction Mechanism)

Qua kiểm tra trực tiếp mã nguồn tại `src/brain_research/graph/autonomous.py` và `src/brain_research/domain/models.py`, cơ chế gây ra lỗi được xác định qua 6 mắt xích chí mạng:

```
[1. Candidate trượt Sharpe]
        │
        ▼
[_evaluate: gán status=BLOCKED] ──(sai lệch ngữ nghĩa)──┐
        │                                               │
        ▼                                               │
[_route_after_evaluation -> analyze -> research_decision]│
        │                                               │
        ▼                                               │
[detect_stagnation=True (Sharpe ko tăng 3 gen)]          │
        │                                               │
        ▼                                               │
[EXPLORATION_JUMP: candidate_id nối chuỗi -jump-]       │
[Gán status=RUNNING, next_candidate_queued=True]        │
        │                                               │
        ▼                                               │
[static_validate -> dedupe]                             │
        │                                               │
        ▼ (Biểu thức jump đã tồn tại/trùng)             │
[candidate.status = DUPLICATE, next_candidate_queued=False]
        │                                               │
        ▼                                               │
[_route_after_dedupe: nhảy tắt sang persist_memory]    │
        │                                               │
        ▼ (Bỏ qua simulate/evaluate -> experiments KHÔNG tăng)
[persist_memory: KHÔNG xóa research_decision]          │
        │                                               │
        ▼                                               │
[_route_after_persist: thấy research_decision=JUMP]    │
        │                                               │
        └─────────────► [Quay lại research_decision!] ◄─┘
                              │
                              ▼ (Lặp lại vô tận)
               [candidate_id dài thêm 14-20 chars]
                              │
                              ▼ (Vượt ngưỡng 128 chars)
                     [CRASH: Pydantic ValidationError]
```

#### Mắt xích 1: Sai lệch ngữ nghĩa trạng thái tại node `_evaluate`
- **Vị trí mã:** `autonomous.py` dòng 1500-1505 và dòng 1596-1598:
  ```python
  output["status"] = (
      RunStatus.RUNNING.value if decision.passed else RunStatus.BLOCKED.value
  )
  ```
- **Vấn đề:** Trong nghiên cứu định lượng, đa số (>90%) các ý tưởng và biểu thức alpha không đạt chỉ số Sharpe mục tiêu (ví dụ: Sharpe < 1.25, Turnover > 0.7). Đây là kết quả nghiên cứu tự nhiên, hoàn toàn bình thường.
- Tuy nhiên, code lại gán `status = RunStatus.BLOCKED`. Trạng thái `BLOCKED` theo hợp đồng hệ thống là trạng thái dừng khẩn cấp/chặn cứng (như thiếu dữ liệu, lỗi xác thực, trình duyệt không phản hồi). Việc gán nhầm này tạo ra sự giằng co trạng thái (flip-flop): `_evaluate` gán `BLOCKED`, sau đó `_research_decision` gán lại `RUNNING`. Nếu một nhánh nào đó không ghi đè lại `status`, toàn bộ run sẽ bị dừng oan uổng tại `persist_memory`.

#### Mắt xích 2: Nối chuỗi đệ quy không giới hạn khi sinh `candidate_id`
- **Vị trí mã:** `autonomous.py` dòng 1810:
  ```python
  compiled_jump = compiler.compile(
      candidate_id=f"{cand_base.candidate_id if cand_base else 'cand'}-jump-{jump_plan.plan_id[:8]}",
      expression=val.normalized_expression,
      ...
  )
  ```
- Tương tự tại các dòng 1708 (`-rob-`), 1941 (`-cross-`), 1989 (`-opt-`), 2079 (`-plan-`):
  ```python
  candidate_id=f"{current.candidate.candidate_id}-plan-{plan.plan_id[:8]}"
  ```
- **Vấn đề:** Mỗi lần sinh ứng viên phái sinh, hệ thống lấy nguyên chuỗi `candidate_id` của ứng viên trước đó rồi nối thêm hậu tố (`-jump-...`, `-plan-...`). Nếu xảy ra lặp lại, chuỗi này sẽ tăng trưởng tuyến tính $O(N)$ với tốc độ khoảng 14 đến 22 ký tự mỗi chu kỳ.
- Trong khi đó, tại `src/brain_research/domain/models.py` (dòng 272, 286, 384, 469, 520):
  ```python
  candidate_id: str = Field(min_length=1, max_length=128)
  ```
  Ngưỡng chặn cứng là 128 ký tự. Chỉ cần qua 7-8 lần nối chuỗi, độ dài chuỗi chạm ngưỡng 130-150 ký tự, lập tức ném ngoại lệ `ValidationError`.

#### Mắt xích 3: Nút `_dedupe` nhảy tắt sang `persist_memory`
- **Vị trí mã:** `autonomous.py` dòng 2769-2775:
  ```python
  def _route_after_dedupe(
      state: GraphState,
      force_screening: bool | None = None,
  ) -> Literal["screening_simulate", "browser_simulate", "persist_memory"]:
      current = GraphStateModel.from_state(state)
      if current.candidate.status in {CandidateStatus.DUPLICATE, CandidateStatus.REJECTED_EARLY}:
          return "persist_memory"
  ```
- **Vấn đề:** Khi một biểu thức do jump/mutation sinh ra bị trùng lặp với kho dữ liệu alpha đã thử trước đó (`seen` set, DB hoặc `audit_events`), `_dedupe` đánh dấu `CandidateStatus.DUPLICATE` và router chuyển ngay sang `persist_memory`.
- Vì đi thẳng tới `persist_memory`, candidate không được đưa qua `browser_simulate` và `evaluate`. Hệ quả: mảng `experiments` KHÔNG CÓ THÊM PHẦN TỬ MỚI, biến đếm số lượng thí nghiệm `len(current.experiments)` giữ nguyên!

#### Mắt xích 4: Bẫy định tuyến tại `_route_after_persist` và việc không dọn dẹp `research_decision`
- **Vị trí mã:** `autonomous.py` dòng 2937-2942:
  ```python
  if decision_val in {
      ExperimentDecision.MUTATE_CANDIDATE.value,
      ExperimentDecision.CROSSOVER.value,
      ExperimentDecision.EXPLORATION_JUMP.value,
  }:
      return "research_decision"
  ```
- **Vấn đề:** 
  1. Nút `_persist_memory` chỉ cập nhật kết quả vào memory mà KHÔNG XÓA giá trị `research_decision` đã được thực thi. Trường này vẫn giữ nguyên giá trị `"exploration_jump"` trong state checkpoint.
  2. Router `_route_after_persist` kiểm tra thấy `decision_val == EXPLORATION_JUMP`. Thay vì hiểu rằng quyết định đó đã được thực hiện ở vòng trước, router lại tiếp tục trả về đích đến là `"research_decision"`!
  3. Khi quay lại `_research_decision`, hàm `detect_stagnation(current.experiments, min_generations=3, min_improvement=0.05)` lại được gọi. Do `current.experiments` hoàn toàn không đổi (từ Mắt xích 3), điều kiện trì trệ VẪN LUÔN ĐÚNG!
  4. `_research_decision` lại tiếp tục ra quyết định `EXPLORATION_JUMP`, nối thêm `-jump-` vào `candidate_id`, và chu trình lặp vô tận đóng kín!

---

## 2. Phạm Vi & Hợp Đồng Thay Đổi (Scope & Contracts)

### 2.1. Các thành phần bị ảnh hưởng (Affected Components)
1. **Module Domain & Utilities:**
   - Tạo helper chuẩn hóa định danh candidate: `safe_candidate_id(...)` với độ dài cố định <= 48 ký tự.
2. **Module State Graph (`src/brain_research/graph/state.py`):**
   - Bổ sung bộ đếm phục vụ Circuit Breaker:
     - `consecutive_duplicates: int = 0`
     - `consecutive_jump_failures: int = 0`
3. **Module Workflow Orchestration (`src/brain_research/graph/autonomous.py`):**
   - Node `_evaluate`: Chuẩn hóa gán trạng thái `RunStatus.RUNNING` khi trượt Sharpe; chỉ gán `BLOCKED` khi gặp lỗi hệ thống chặn cứng.
   - Node `_research_decision`: Áp dụng `safe_candidate_id` tại tất cả 5 vị trí sinh candidate phái sinh (`jump`, `plan`, `opt`, `cross`, `rob`).
   - Node `_dedupe`: Cập nhật bộ đếm `consecutive_duplicates`.
   - Node `_persist_memory`: Reset/tiêu thụ `research_decision = None` sau khi hoàn tất lưu trữ.
   - Router `_route_after_dedupe`: Ngắt mạch khi `consecutive_duplicates >= MAX_DUPLICATES`.
   - Router `_route_after_persist`: Loại bỏ bẫy lặp lại `research_decision` khi candidate đã kết thúc và không có candidate mới trong queue.

---

## 3. Thiết Kế Giải Pháp Chi Tiết (Detailed Technical Specification)

### 3.1. Giải pháp 1: Cơ chế sinh `candidate_id` an toàn, chặn cứng độ dài <= 48 ký tự

#### 3.1.1. Nguyên tắc thiết kế
- **Không nối chuỗi đệ quy:** Tuyệt đối không sử dụng mẫu `f"{parent.candidate_id}-{action}-{id}"`.
- **Độ dài chặn trên cố định (Deterministic Bounded Length):** Sử dụng băm ngắn gọn (SHA-256 slice) hoặc UUID slice kết hợp slug gốc thu gọn:
  ```text
  [prefix]-[action]-[root_slug:8]-[hash:8] -> Tổng chiều dài: 4 + 1 + 4 + 1 + 8 + 1 + 8 = 27 ký tự (luôn <= 48 chars).
  ```

#### 3.1.2. Đặc tả hàm `safe_candidate_id`
Được đặt trong `src/brain_research/domain/alpha.py` hoặc `src/brain_research/graph/autonomous.py`:

```python
import hashlib
import re

def safe_candidate_id(
    base_id: str | None = None,
    action: str = "cand",
    extra: str | None = None,
    max_len: int = 48,
) -> str:
    """Sinh candidate_id an toàn với độ dài chặn cứng <= max_len (mặc định 48).
    
    Đảm bảo triệt tiêu hoàn toàn rủi ro vượt quá max_length=128 của Pydantic schema.
    Trích xuất root slug của base_id thay vì cộng dồn chuỗi.
    """
    # 1. Trích xuất root slug sạch (loại bỏ các hậu tố -jump-, -plan-, -opt- trước đó nếu có)
    clean_root = "cand"
    if base_id:
        # Lấy phần đầu tiên trước bất kỳ tag biến thể nào
        clean_root = re.split(r"-(?:jump|plan|opt|rob|cross)", base_id)[0][:12]
        clean_root = re.sub(r"[^a-zA-Z0-9_]", "", clean_root) or "cand"
        
    # 2. Tạo entropy băm duy nhất từ dữ liệu đầu vào
    seed_str = f"{base_id}_{action}_{extra}"
    entropy_hash = hashlib.sha256(seed_str.encode("utf-8")).hexdigest()[:8]
    
    # 3. Chuẩn hóa action tag (tối đa 5 ký tự)
    action_tag = action[:5]
    
    candidate_id = f"{clean_root}-{action_tag}-{entropy_hash}"
    if len(candidate_id) > max_len:
        candidate_id = candidate_id[:max_len]
    return candidate_id
```

#### 3.1.3. Áp dụng chuẩn hóa tại 5 vị trí trong `autonomous.py`
1. **Exploration Jump (dòng 1810):**
   ```python
   # CŨ: candidate_id=f"{cand_base.candidate_id if cand_base else 'cand'}-jump-{jump_plan.plan_id[:8]}"
   # MỚI:
   cand_id = safe_candidate_id(
       base_id=cand_base.candidate_id if cand_base else None,
       action="jump",
       extra=jump_plan.plan_id,
   )
   ```
2. **Planner Refinement (dòng 2079):**
   ```python
   # CŨ: candidate_id=f"{current.candidate.candidate_id}-plan-{plan.plan_id[:8]}"
   # MỚI:
   cand_id = safe_candidate_id(
       base_id=current.candidate.candidate_id,
       action="plan",
       extra=plan.plan_id,
   )
   ```
3. **Local Optimization (dòng 1989):**
   ```python
   # CŨ: candidate_id=f"{current.candidate.candidate_id}-opt-{uuid.uuid4().hex[:8]}"
   # MỚI:
   cand_id = safe_candidate_id(
       base_id=current.candidate.candidate_id,
       action="opt",
       extra=best_transform.transformation_name,
   )
   ```
4. **Crossover Offspring (dòng 1941):**
   ```python
   # CŨ: candidate_id=f"{current.candidate.candidate_id}-cross-{idx+1}-{uuid.uuid4().hex[:6]}"
   # MỚI:
   cand_id = safe_candidate_id(
       base_id=current.candidate.candidate_id,
       action=f"cr{idx+1}",
       extra=primary_expr,
   )
   ```
5. **Robustness Variant (dòng 1708):**
   ```python
   # CŨ: candidate_id=f"{current.candidate.candidate_id}-rob-{plan.plan_id[:8]}"
   # MỚI:
   cand_id = safe_candidate_id(
       base_id=current.candidate.candidate_id,
       action="rob",
       extra=plan.plan_id,
   )
   ```

---

### 3.2. Giải pháp 2: Chuẩn hóa ngữ nghĩa trạng thái tại node `_evaluate`

#### 3.2.1. Quy tắc phân định trạng thái
- **Trường hợp Metric Rejection (Trượt tiêu chí Sharpe/Turnover/Fitness):**
  - Trạng thái candidate: `CandidateStatus.EVALUATED`.
  - Quyết định: `EvaluationDecision(passed=False, rejection_reasons=[...])`.
  - Trạng thái đồ thị (`status`): **BẮT BUỘC LÀ `RunStatus.RUNNING.value`**.
  - Lý do: Vòng lặp nghiên cứu vẫn đang diễn ra bình thường để tìm kiếm alpha tốt hơn qua mutation/crossover/jump.
- **Trường hợp Hard Blocker (Chặn cứng hệ thống):**
  - Điều kiện: `current.simulation is None` (không có kết quả trả về từ browser adapter), hoặc lỗi hệ thống nghiêm trọng, xác thực thất bại.
  - Trạng thái đồ thị (`status`): **`RunStatus.BLOCKED.value`**.

#### 3.2.2. Sửa đổi mã nguồn trong `_evaluate` (`autonomous.py`)
1. **Tại phần đánh giá Batch (dòng 1500-1505):**
   ```python
   # CŨ:
   # output["status"] = (
   #     RunStatus.RUNNING.value
   #     if best_dec.passed and not current.static_validation_failed
   #     else RunStatus.BLOCKED.value
   # )
   # MỚI:
   # Nếu có ít nhất một simulation thành công, trạng thái vẫn là RUNNING để tiếp tục nghiên cứu
   output["status"] = RunStatus.RUNNING.value
   ```
2. **Tại phần đánh giá Đơn lẻ (dòng 1596-1598):**
   ```python
   # CŨ:
   # output["status"] = (
   #     RunStatus.RUNNING.value if decision.passed else RunStatus.BLOCKED.value
   # )
   # MỚI:
   # Trượt chỉ số đánh giá không phải là lỗi hệ thống -> giữ nguyên RUNNING
   output["status"] = RunStatus.RUNNING.value
   ```

---

### 3.3. Giải pháp 3: Tiêu thụ và Dọn dẹp trạng thái `research_decision` sau `persist_memory`

#### 3.3.1. Nguyên tắc tiêu thụ trạng thái (State Consumption)
- `research_decision` là một chỉ thị điều hướng một lần (transient routing command). Khi candidate mới đã được biên dịch và đặt cờ `next_candidate_queued = True`, quyết định nghiên cứu đó đã được hiện thực hóa vào candidate mới.
- Khi luồng đi qua `persist_memory`, vòng đời của candidate cũ (hoặc chu kỳ nghiên cứu vừa qua) đã được ghi nhận đầy đủ vào database và bộ nhớ. Tại thời điểm này, `research_decision` phải được **xóa bỏ (`None`)** để ngăn các router phía sau hiểu nhầm rằng cần phải thực hiện lại quyết định cũ đó.

#### 3.3.2. Cập nhật tại `_persist_memory` (`autonomous.py` dòng 3095-3135)
```python
# Trong _persist_memory:
output["research_decision"] = None
```

#### 3.3.3. Tái cấu trúc Router `_route_after_persist` (`autonomous.py` dòng 2866-2945)
Router `_route_after_persist` sẽ chỉ định hướng sang `research_decision` khi thực sự có nhu cầu ra quyết định mới trên candidate đã hoàn tất, đồng thời phòng ngừa bẫy lặp lại khi candidate bị DUPLICATE:

```python
def _route_after_persist(
    state: GraphState,
) -> str:
    current = GraphStateModel.from_state(state)
    terminal_statuses = {
        RunStatus.PAUSED.value,
        RunStatus.BLOCKED.value,
        RunStatus.NEEDS_REVIEW.value,
        RunStatus.FAILED.value,
        RunStatus.RATE_LIMITED.value,
        RunStatus.AUTH_REQUIRED.value,
        RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
        RunStatus.COMPLETED.value,
    }
    if current.status in terminal_statuses:
        return END

    exps_count = len(current.experiments)
    if current.research_budget and current.research_budget.max_total_experiments > 0:
        max_exps = current.research_budget.max_total_experiments
    elif current.policy.limits.max_iterations > 1:
        max_exps = current.policy.limits.max_iterations
    else:
        max_exps = max(current.policy.limits.max_iterations * 4, 4)

    if exps_count >= max_exps:
        return END

    if _run_budget_expired(current):
        return END

    # Ưu tiên số 1: Nếu có candidate mới đã được xếp hàng -> đi tới static_validate
    if current.next_candidate_queued:
        return "static_validate"

    decision_val = (
        current.research_decision.value
        if isinstance(current.research_decision, ExperimentDecision)
        else current.research_decision
    )

    if decision_val == ExperimentDecision.NEW_HYPOTHESIS.value:
        return "hypothesis_agent"

    if decision_val in {
        ExperimentDecision.PROMOTE.value,
        ExperimentDecision.PORTFOLIO_TEST.value,
        ExperimentDecision.ABANDON.value,
    }:
        return END

    cand_status = current.candidate.status if current.candidate else None
    sim_status = current.simulation.status if current.simulation else None
    
    # Candidate đã hoàn thành vòng đời (được evaluate hoặc failed sim)
    is_cand_evaluated = (
        cand_status in {CandidateStatus.EVALUATED}
        or sim_status == ExternalOperationStatus.FAILED
    )
    
    # Nếu candidate được đánh giá xong, queue trống và chưa có quyết định mới:
    # Đi tới research_decision để lên kế hoạch tiếp theo
    if is_cand_evaluated and not current.candidate_queue and decision_val is None:
        return "research_decision"

    # Nếu candidate bị DUPLICATE hoặc REJECTED_EARLY:
    # Không được quay lại research_decision cũ nếu không còn candidate trong queue
    if cand_status in {CandidateStatus.DUPLICATE, CandidateStatus.REJECTED_EARLY}:
        if current.candidate_queue:
            # Đã được _persist_memory pop candidate tiếp theo và set next_candidate_queued
            return "static_validate"
        # Hàng đợi trống sau khi duplicate -> chuyển sang sinh giả thuyết mới để thoát kẹt
        return "hypothesis_agent"

    if decision_val == ExperimentDecision.MODIFY_HYPOTHESIS.value:
        return "hypothesis_agent"

    if decision_val == ExperimentDecision.CONTINUE_HYPOTHESIS.value:
        return "expression_agent"

    return END
```

---

### 3.4. Giải pháp 4: Cơ Chế Ngắt Mạch Đa Tầng (Multi-Tier Loop Circuit Breaker)

Để bảo vệ tuyệt đối trước bất kỳ tình huống sinh mã lặp nào trong tương lai, hệ thống thiết lập cơ chế Circuit Breaker 2 tầng:

```
                             [Candidate vào Dedupe]
                                       │
                         [Kiểm tra trùng lặp (Dedupe)]
                                  /                                  [Trùng lặp]       [Hợp lệ (Unique)]
                             │                     │
               [consecutive_duplicates += 1]  [consecutive_duplicates = 0]
                             │
            [consecutive_duplicates >= 3 ?]
                     /                               [YES]              [NO]
                   │                  │
         [CIRCUIT BREAKER BẬT]  [Định tuyến bình thường]
                   │
  ┌────────────────┴─────────────────┐
  ▼                                  ▼
[Chuyển sang hypothesis_agent]   [Hoặc dừng an toàn COMPLETED]
```

#### 3.4.1. Tầng 1: Dedupe Circuit Breaker (`consecutive_duplicates`)
- **State Schema:** Thêm trường `consecutive_duplicates: int = 0` vào `GraphState` và `GraphStateModel`.
- **Logic tại `_dedupe` node (`autonomous.py`):**
  - Khi phát hiện candidate là `DUPLICATE`:
    ```python
    new_dup_count = current.consecutive_duplicates + 1
    output["consecutive_duplicates"] = new_dup_count
    ```
  - Khi phát hiện candidate là hợp lệ (`UNIQUE`):
    ```python
    output["consecutive_duplicates"] = 0
    ```
- **Logic tại Router `_route_after_dedupe` (`autonomous.py`):**
  ```python
  def _route_after_dedupe(
      state: GraphState,
      force_screening: bool | None = None,
  ) -> Literal["screening_simulate", "browser_simulate", "hypothesis_agent", "persist_memory"]:
      current = GraphStateModel.from_state(state)
      
      # Circuit Breaker: Nếu trùng lặp liên tiếp >= 3 lần -> Cưỡng chế đổi giả thuyết mới
      if current.consecutive_duplicates >= 3:
          return "hypothesis_agent"
          
      if current.candidate.status in {CandidateStatus.DUPLICATE, CandidateStatus.REJECTED_EARLY}:
          return "persist_memory"
          
      # ... tiếp tục routing bình thường ...
  ```

#### 3.4.2. Tầng 2: Stagnation Jump Circuit Breaker (`consecutive_jump_failures`)
- **State Schema:** Thêm trường `consecutive_jump_failures: int = 0` vào `GraphState` và `GraphStateModel`.
- **Logic tại `_research_decision` node (`autonomous.py`):**
  - Trước khi thực hiện `EXPLORATION_JUMP`, kiểm tra:
    ```python
    if current.consecutive_jump_failures >= 2:
        # Nhảy thăm dò 2 lần liên tiếp vẫn không cải thiện -> Từ bỏ giả thuyết hiện tại
        output = _with_event(
            current,
            "research_decision",
            "CIRCUIT_BREAKER_MAX_JUMPS_EXCEEDED",
            reason="FORCE_NEW_HYPOTHESIS_AFTER_STAGNATION_JUMPS",
        )
        output.update({
            "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
            "consecutive_jump_failures": 0,
            "status": RunStatus.RUNNING.value,
        })
        return output
    ```
  - Nếu thực hiện Jump: `output["consecutive_jump_failures"] = current.consecutive_jump_failures + 1`.
  - Nếu candidate sau đó mô phỏng thành công và vượt qua Sharpe: reset `consecutive_jump_failures = 0`.

---

## 4. Hợp Đồng Dữ Liệu Thay Đổi (Data Contract Modifications)

### 4.1. `src/brain_research/graph/state.py`
Bổ sung các trường vào `GraphState` (TypedDict) và `GraphStateModel` (Pydantic model):

```python
class GraphState(TypedDict, total=False):
    # ... các trường hiện có ...
    consecutive_duplicates: int
    consecutive_jump_failures: int

class GraphStateModel(StrictModel):
    # ... các trường hiện có ...
    consecutive_duplicates: int = Field(default=0, ge=0)
    consecutive_jump_failures: int = Field(default=0, ge=0)
```

### 4.2. Bảng tổng hợp thay đổi Logic & State giữa các Node

| Node / Router | Hành vi hiện tại (Gây lỗi) | Hành vi chuẩn hóa (Đặc tả mới) |
|---|---|---|
| **`_evaluate`** | `status = BLOCKED` khi trượt Sharpe | `status = RUNNING` khi trượt Sharpe; chỉ gán `BLOCKED` khi `simulation is None` / hard error |
| **`_research_decision`** | Nối chuỗi vô tận `f"{cand.candidate_id}-jump-{plan_id}"` | Dùng `safe_candidate_id(cand.candidate_id, "jump", plan_id)`, luôn <= 48 chars |
| **`_dedupe`** | Chỉ đánh dấu `DUPLICATE`, không đếm | Cập nhật `consecutive_duplicates += 1` khi trùng, reset về `0` khi unique |
| **`_persist_memory`** | Giữ nguyên `research_decision` cũ | Reset `research_decision = None` sau khi persist |
| **`_route_after_dedupe`** | Luôn nhảy sang `persist_memory` | Nếu `consecutive_duplicates >= 3` -> kích hoạt Circuit Breaker chuyển sang `hypothesis_agent` |
| **`_route_after_persist`** | Thấy decision cũ (`JUMP/MUTATE`) là quay lại `research_decision` | Xóa bỏ bẫy lặp; nếu candidate bị trùng và queue rỗng -> chuyển sang `hypothesis_agent` |

---

## 5. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

- **AC-1 (Độ dài định danh an toàn):** Bất kể số lượng vòng lặp, mutation hay jump, mọi `candidate_id` được sinh ra trong hệ thống đều có độ dài <= 48 ký tự, triệt tiêu 100% nguy cơ vượt quá 128 ký tự.
- **AC-2 (Vượt qua kiểm thử hồi quy):** Chạy toàn bộ test suite `tests/acceptance/test_autonomous_research_scenarios.py` và `tests/acceptance/test_autonomous_control_flow_regression.py` đạt kết quả **PASSED**, không còn xuất hiện lỗi:
  `pydantic_core._pydantic_core.ValidationError: String should have at most 128 characters [type=string_too_long]`.
- **AC-3 (Ngữ nghĩa trạng thái chính xác):** Khi một candidate có Sharpe < 1.25 hoặc Turnover > 0.7, node `_evaluate` trả về `status = RUNNING`. Chu trình nghiên cứu tiếp tục diễn ra qua `analyze` và `research_decision` một cách trơn tru.
- **AC-4 (Ngắt mạch khi lặp Duplicate):** Khi giả lập 3 candidate liên tiếp bị phát hiện là `DUPLICATE`, Circuit Breaker tại `_route_after_dedupe` kích hoạt, định tuyến luồng sang `hypothesis_agent` để sinh giả thuyết và chủ đề mới, không cho phép lặp lại chu kỳ cũ.
- **AC-5 (Dọn dẹp quyết định nghiên cứu):** Sau khi hoàn tất `_persist_memory`, trường `research_decision` trong checkpoint được dọn về `None`. Router `_route_after_persist` không bao giờ nhảy ngược lại `research_decision` một cách mù quáng.
- **AC-6 (Bảo toàn độ phủ kiểm thử):** Tỷ lệ kiểm thử tự động của module graph đạt tối thiểu >= 80% độ phủ kiểm thử theo quy định của repository.

---

## 6. Kế Hoạch Triển Khai & Kiểm Chứng (Implementation & Verification Plan)

### 6.1. Trình tự thực hiện (TDD Sequence)
1. **Bước 1 (Red Phase):** Bổ sung test case tái hiện vòng lặp và tràn chuỗi `candidate_id` trong `tests/acceptance/test_autonomous_control_flow_regression.py`.
2. **Bước 2 (Green Phase):**
   - Viết hàm `safe_candidate_id` và thay thế các vị trí nối chuỗi trong `autonomous.py`.
   - Sửa gán trạng thái `RUNNING` trong `_evaluate`.
   - Bổ sung trường đếm `consecutive_duplicates` trong `state.py`.
   - Cập nhật dọn dẹp `research_decision = None` trong `_persist_memory`.
   - Cập nhật logic điều hướng của `_route_after_persist` và `_route_after_dedupe`.
3. **Bước 3 (Refactor & Audit Phase):** Chạy toàn bộ kiểm thử hồi quy, kiểm tra tĩnh `mypy` và linting `ruff`.

### 6.2. Lệnh kiểm chứng cụ thể
```bash
# 1. Chạy các bài test kịch bản nghiên cứu tự động
uv run pytest tests/acceptance/test_autonomous_research_scenarios.py -q

# 2. Chạy toàn bộ test kiểm soát luồng hồi quy
uv run pytest tests/acceptance/test_autonomous_control_flow_regression.py -q

# 3. Kiểm tra kiểm thử vòng đời nghiên cứu
uv run pytest tests/unit/test_autonomous_research_lifecycle.py -q

# 4. Kiểm tra Linting và Type-check
uv run ruff check src/brain_research/graph/ tests/acceptance/
uv run mypy src/brain_research/graph/autonomous.py
```

---

## 7. Rủi Ro & Kế Hoạch Dừng / Phục Hồi (Risks, Mitigation & Rollback Plan)

| Rủi ro tiềm ẩn | Mức độ | Biện pháp giảm thiểu |
|---|:---:|---|
| Thay đổi định dạng `candidate_id` làm mất khả năng truy vết nguồn gốc (lineage) | Thấp | Mọi thông tin phả hệ vẫn được bảo toàn nguyên vẹn trong trường danh sách `candidate.lineage` và `experiments` trail. `candidate_id` chỉ phục vụ định danh ngắn gọn duy nhất. |
| Router chuyển sang `hypothesis_agent` quá sớm khi gặp trùng lặp ngẫu nhiên | Trung bình | Đặt ngưỡng `consecutive_duplicates >= 3`, chỉ kích hoạt khi thuật toán thực sự bị kẹt trong bể ý tưởng cũ. |
| Đổi `status = RUNNING` trong `_evaluate` làm sót lỗi hệ thống thực tế | Thấp | Kiểm tra tường minh `current.simulation is None` hoặc lỗi network trước khi gán `RUNNING`. Các lỗi này vẫn được gán `BLOCKED` đúng chuẩn. |

**Điều kiện dừng và Phục hồi (Rollback Criteria):**  
Nếu sau khi áp dụng giải pháp mà các luồng nghiên cứu bình thường không thể kết thúc tại `COMPLETED` hoặc gặp hiện tượng deadlock ở các node agent phía sau, tiến hành rollback commit về phiên bản trước và kiểm tra lại ma trận điều kiện của `_route_after_persist`.
