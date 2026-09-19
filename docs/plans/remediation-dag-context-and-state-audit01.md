# Kế hoạch Triển khai Chi tiết — Khắc phục Khiếm khuyết Truyền dẫn Trạng thái và Dòng Ngữ cảnh DAG LangGraph (Audit Remediation Plan)

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-19  
**Mục tiêu:** Thiết lập lộ trình thực thi chuẩn TDD (Red-Green-Refactor) để khắc phục triệt để 5 khiếm khuyết nghiêm trọng trong DAG LangGraph của WorldQuant Brain theo đặc tả `docs/specs/remediation-dag-context-and-state-audit01.md`: loại bỏ Double-Counting Experiments, khôi phục State Drop hàng đợi ứng viên, xóa bỏ State Shadowing cho quyết định nghiên cứu, triệt tiêu lỗi Timing/Race condition gây false positive `FAILED` (`GRAPH_RETURNED_NON_TERMINAL`), và chuẩn hóa Pydantic Schema Hazards.  
**Nguồn tham chiếu:**
- `docs/specs/remediation-dag-context-and-state-audit01.md`
- `.local/audit/audit_context_report.md`
- `src/brain_research/graph/nodes/persistence_nodes.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/graph/nodes/expression_nodes.py`
- `src/brain_research/application/service.py`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`  
**Assumption:**
- Dự án tuân thủ nghiêm ngặt quy trình Test-Driven Development (TDD): viết test trước (Red), sửa mã tối thiểu để pass (Green), tái cấu trúc và đảm bảo kiểm thử hồi quy (Refactor).
- Bộ test suite `tests/unit/` chạy nhanh và kiểm chứng đầy đủ các ràng buộc logic.
- Không thay đổi chính sách khóa nộp bài tự trị mặc định (`WQB_AUTONOMOUS_SUBMIT_ENABLED=false`).  
**Câu hỏi mở:**
- Sau khi gỡ bỏ chèn dummy experiment, các báo cáo tổng kết vòng lặp (iteration report) có cần hiển thị số lượng ứng viên đã được sinh trong batch nhưng chưa mô phỏng hay không? (Đề xuất lấy từ `len(candidate_queue)`).  
**Người/agent tạo:** Subagent Kỹ thuật DAG Context Lineage & State Propagation  
**Change log:** 2026-09-19 — Khởi tạo kế hoạch hành động TDD chi tiết xử lý 5 khiếm khuyết kiểm toán run-audit-01.

---

## 1. Nguyên tắc Kỹ thuật & Ranh giới Phạm vi (Engineering Principles & Scope Boundaries)

### 1.1. Nguyên tắc cốt lõi
1. **Test-Driven Development (TDD) bắt buộc:**
   - Viết các test case cô lập trong `tests/unit/test_dag_context_and_state_remediation.py` phản ánh chính xác 5 khiếm khuyết kiểm toán.
   - Chạy kiểm chứng để đảm bảo các test này thất bại (Red) trước khi sửa bất kỳ dòng mã nghiệp vụ nào.
   - Chỉ sửa đổi mã tối thiểu cần thiết để chuyển sang Green, sau đó refactor đảm bảo mã sạch và type-safe.
2. **Tính bất biến (Immutability):**
   - Trạng thái đồ thị qua các node luôn được sao chép và cập nhật qua `model_copy(update={...})` hoặc tạo dict mới, không đột biến trực tiếp đối tượng dùng chung.
3. **Thực thi phẫu thuật chính xác (Surgical Execution):**
   - Chỉ tác động chính xác vào 4 tệp tin đã xác định: `persistence_nodes.py`, `decision_nodes.py`, `expression_nodes.py`, `service.py`.
   - Tuyệt đối không thay đổi hợp đồng giao tiếp bên ngoài hoặc cơ chế an toàn submit.
4. **Trung thực về bằng chứng (Evidence-Based):**
   - Mọi kết luận hoàn thành giai đoạn phải kèm theo lệnh chạy, mã thoát (exit code), số lượng test passed, và kết quả ruff/mypy cụ thể.

### 1.2. Phân định Phạm vi
* **Trong phạm vi (In-Scope):**
  - Xóa bỏ logic chèn dummy experiment tại `persistence_nodes.py:750-763`.
  - Bảo toàn danh sách `candidate_queue` tại `decision_nodes.py:128-134` và `505-506`.
  - Bảo toàn `research_decision` không bị xóa thành `None` tại `persistence_nodes.py:728-743`.
  - Bổ sung Terminal State Guard ở cuối `_persist_memory` và cơ chế hòa giải phòng thủ tại `service.py:657-664`.
  - Thay thế dict rỗng `{}` bằng `None` cho `simulation` và `evaluation` tại `expression_nodes.py:1288-1289`.
  - Xây dựng bộ test suite đơn vị mới `tests/unit/test_dag_context_and_state_remediation.py`.
* **Ngoài phạm vi (Out-of-Scope):**
  - Không sửa đổi logic scraping hay prompt của `ResearchAgent`.
  - Không thay đổi logic tính toán tương quan danh mục (portfolio correlation).
  - Không sửa đổi giao diện người dùng Web Dashboard (`ui/`).

---

## 2. Lộ trình Thực thi Chi tiết Theo Giai đoạn (Phased Implementation Roadmap)

```
┌──────────────────────────────────────────────────────────────────────────────────┐
│ Giai đoạn 1: Chuẩn bị & Thiết kế Test Red Suite                                  │
│ (Viết test cô lập 5 bug -> Xác nhận Red)                                         │
└────────────────────────────────────────┬─────────────────────────────────────────┘
                                         │
                                         ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│ Giai đoạn 2: Sửa Schema Hazard & Bảo toàn Queue (Green Phase 1)                  │
│ (expression_nodes.py + decision_nodes.py -> Test 2 & 5 Green)                    │
└────────────────────────────────────────┬─────────────────────────────────────────┘
                                         │
                                         ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│ Giai đoạn 3: Khắc phục Double-Counting, Shadowing & Timing (Green Phase 2)        │
│ (persistence_nodes.py + service.py -> Test 1, 3 & 4 Green)                       │
└────────────────────────────────────────┬─────────────────────────────────────────┘
                                         │
                                         ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│ Giai đoạn 4: Tái cấu trúc & Kiểm thử Hồi quy Toàn diện                           │
│ (Unit tests, Acceptance tests, Ruff linting, Mypy type-checking)                 │
└────────────────────────────────────────┬─────────────────────────────────────────┘
                                         │
                                         ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│ Giai đoạn 5: Đối chiếu Kiểm toán & Biên tập Minh chứng Bàn giao                  │
│ (Soát lỗi theo audit_context_report.md & tạo handoff record)                     │
└──────────────────────────────────────────────────────────────────────────────────┘
```

---

### Giai đoạn 1: Chuẩn bị & Thiết kế Test Red Suite (Preparation & Red Test Suite)

* **Mục tiêu:** Tạo tệp kiểm thử `tests/unit/test_dag_context_and_state_remediation.py` mô phỏng chính xác các điều kiện gây lỗi để xác nhận các bài kiểm tra thất bại rõ ràng (Red).
* **Các ca kiểm thử cần xây dựng:**
  1. `test_persist_memory_does_not_insert_dummy_candidate_experiment()`:
     - Thiết lập state với một ứng viên mới `candidate` (chưa có trong `experiments`), trạng thái `STATIC_VALID`.
     - Gọi hàm `_persist_memory`.
     - Xác nhận số lượng `output["experiments"]` không bị tăng thêm và không có thực nghiệm nào mang `rejection_reasons=["STATIC_VALID"]`.
  2. `test_research_decision_preserves_candidate_queue_on_pnl_escalation()`:
     - Thiết lập state với ứng viên hiện tại có PnL > $200k và `candidate_queue` chứa 2 ứng viên chưa mô phỏng.
     - Gọi `_research_decision`.
     - Xác nhận `output["candidate_queue"]` vẫn bảo toàn 2 ứng viên này, không bị xóa thành `[]`.
  3. `test_persist_memory_preserves_research_decision_for_router()`:
     - Thiết lập state có `research_decision = ExperimentDecision.CONTINUE_HYPOTHESIS`.
     - Gọi `_persist_memory`.
     - Xác nhận `output["research_decision"] == "CONTINUE_HYPOTHESIS"` (hoặc Enum tương đương), không phải `None`.
  4. `test_run_reaches_budget_terminates_completed_without_submission()`:
     - Thiết lập state với `experiments` đạt ngưỡng `max_total_experiments` (ví dụ 20/20).
     - Chạy qua `_persist_memory` và router `_route_after_persist`.
     - Xác nhận `status` được đặt thành `COMPLETED_WITHOUT_SUBMISSION`, router trả về `END`, và `service.py` không gán lỗi `GRAPH_RETURNED_NON_TERMINAL`.
  5. `test_static_validate_pop_queue_uses_none_for_simulation_and_evaluation()`:
     - Thiết lập state có `candidate_queue` chứa 1 ứng viên, ứng viên trước đó đã hoàn tất.
     - Chạy nhánh pop ứng viên từ queue tại `_static_validate`.
     - Xác nhận `output["simulation"] is None` và `output["evaluation"] is None`.
     - Kiểm tra `GraphStateModel.from_state(output)` thực thi thành công không phát sinh `ValidationError`.
* **Lệnh thực thi:**
  ```bash
  uv run pytest tests/unit/test_dag_context_and_state_remediation.py -q
  ```
* **Tiêu chí nghiệm thu Giai đoạn 1:**
  - File test tồn tại và ít nhất 4/5 test thất bại với lý do chính xác phản ánh khiếm khuyết trong mã hiện hành.

---

### Giai đoạn 2: Sửa Schema Hazard & Bảo toàn Queue (Green Phase 1)

* **Mục tiêu:** Giải quyết 2 lỗi cục bộ độc lập: Schema Hazard trong `expression_nodes.py` và State Drop trong `decision_nodes.py`.
* **Các bước thực hiện:**
  - **Bước 2.1 (Sửa Schema Hazard):**
    - Mở `src/brain_research/graph/nodes/expression_nodes.py`.
    - Tại dòng 1288-1289, thay `output["simulation"] = {}` và `output["evaluation"] = {}` bằng `None`.
  - **Bước 2.2 (Bảo toàn Hàng đợi Ứng viên):**
    - Mở `src/brain_research/graph/nodes/decision_nodes.py`.
    - Tại dòng 131: Xóa bỏ khóa `"candidate_queue": []` trong lệnh `model_copy(update={...})`.
    - Tại dòng 506: Đổi `"candidate_queue": []` thành việc serialize các phần tử hiện có trong `current.candidate_queue`.
* **Kiểm chứng:**
  ```bash
  uv run pytest tests/unit/test_dag_context_and_state_remediation.py -k "queue or schema" -q
  ```
* **Tiêu chí nghiệm thu Giai đoạn 2:**
  - `test_research_decision_preserves_candidate_queue_on_pnl_escalation` -> PASS (Green).
  - `test_static_validate_pop_queue_uses_none_for_simulation_and_evaluation` -> PASS (Green).

---

### Giai đoạn 3: Khắc phục Double-Counting, Shadowing & Timing Race (Green Phase 2)

* **Mục tiêu:** Giải quyết các lỗi liên quan đến quản lý thực nghiệm, bảo toàn quyết định, và chốt trạng thái terminal giữa `persistence_nodes.py` và `service.py`.
* **Các bước thực hiện:**
  - **Bước 3.1 (Loại bỏ Dummy Experiment):**
    - Trong `src/brain_research/graph/nodes/persistence_nodes.py`, xóa bỏ hoàn toàn khối mã chèn `dummy_exp` từ dòng 750 đến 763.
  - **Bước 3.2 (Bảo toàn Research Decision):**
    - Trong `src/brain_research/graph/nodes/persistence_nodes.py`, sửa dòng 728-743 để giữ nguyên `output["research_decision"]` nếu giá trị này khác `None`.
  - **Bước 3.3 (Terminal State Guard ở cuối Persist Memory):**
    - Trong `src/brain_research/graph/nodes/persistence_nodes.py`, đặt kiểm tra điều kiện ngân sách (`len(experiments) >= max_exps` hoặc hết ngân sách) ở cuối hàm `_persist_memory`. Nếu chạm ngưỡng, cập nhật `output["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value`, `output["graph_status"] = ...` và `output["next_candidate_queued"] = False`.
    - Đồng bộ router `_route_after_persist` để trả về `END` khi trạng thái đã là terminal.
  - **Bước 3.4 (Hòa giải Trạng thái Phòng thủ tại Service Layer):**
    - Trong `src/brain_research/application/service.py` tại dòng 657-664: Bổ sung kiểm tra an toàn trước khi gọi `_finalize_incomplete_graph`. Nếu đồ thị trả về `RUNNING` nhưng ngân sách thực nghiệm đã cạn, tự động hòa giải trạng thái thành `COMPLETED_WITHOUT_SUBMISSION`.
* **Kiểm chứng:**
  ```bash
  uv run pytest tests/unit/test_dag_context_and_state_remediation.py -q
  ```
* **Tiêu chí nghiệm thu Giai đoạn 3:**
  - Toàn bộ 5/5 test case trong `tests/unit/test_dag_context_and_state_remediation.py` đều PASS (Green).

---

### Giai đoạn 4: Tái cấu trúc & Kiểm thử Hồi quy Toàn diện (Refactor & Full Regression)

* **Mục tiêu:** Đảm bảo mã nguồn sau khi sửa không gây tác dụng phụ (regressions) lên các luồng nghiệp vụ khác, đồng thời tuân thủ chuẩn kiểu dữ liệu và định dạng mã.
* **Các bước thực hiện:**
  1. Chạy toàn bộ unit test suite:
     ```bash
     uv run pytest tests/unit -m "not slow" -q
     ```
  2. Chạy acceptance test đồ thị:
     ```bash
     uv run pytest tests/acceptance/test_autonomous_graph.py -q
     ```
  3. Kiểm tra định dạng và quy tắc linting:
     ```bash
     uv run ruff check src tests main.py
     ```
  4. Kiểm tra kiểu dữ liệu tĩnh nghiêm ngặt:
     ```bash
     uv run mypy src/brain_research main.py
     ```
* **Tiêu chí nghiệm thu Giai đoạn 4:**
  - 100% unit tests và acceptance tests vượt qua mà không cần mock ép buộc.
  - Ruff không báo lỗi (zero warnings/errors).
  - Mypy báo `Success: no issues found`.

---

### Giai đoạn 5: Đối chiếu Kiểm toán & Bàn giao Kỹ thuật (Audit Verification & Handoff)

* **Mục tiêu:** Đối chiếu lại toàn bộ 5 khiếm khuyết trong `.local/audit/audit_context_report.md`, xác nhận đã được khắc phục triệt để và lập biên bản bàn giao kỹ thuật.
* **Bảng Đối chiếu Kết quả:**
  - BUG-01 (Double Counting): Đã loại bỏ khối chèn dummy exp, số lượng thực nghiệm phản ánh đúng số lần mô phỏng.
  - BUG-02 (Race/Timing Condition): Đã thiết lập cơ chế Two-Tier Reconciliation, triệt tiêu false positive `GRAPH_RETURNED_NON_TERMINAL`.
  - BUG-03 (State Drop): Đã bảo toàn `candidate_queue` khi xử lý ứng viên PnL cao / phân bổ.
  - BUG-04 (State Shadowing): Đã bảo toàn `research_decision` qua Seam persist -> router.
  - BUG-05 (Schema Hazard): Đã thay `{}` bằng `None` cho `simulation` và `evaluation`.

---

## 3. Ma trận Phụ thuộc, Đánh giá Rủi ro & Điều kiện Dừng / Rollback (Dependencies, Risks & Rollback Conditions)

### 3.1. Phụ thuộc giữa các Nhiệm vụ
- Giai đoạn 2 và Giai đoạn 3 độc lập về mặt file nhưng phụ thuộc chung vào Giai đoạn 1 (Bộ test Red).
- Giai đoạn 4 chỉ được tiến hành sau khi Giai đoạn 2 và 3 đã Green 100%.
- Giai đoạn 5 chỉ được thực hiện sau khi hoàn tất Giai đoạn 4.

### 3.2. Đánh giá Rủi ro Kỹ thuật & Biện pháp Phòng ngừa (Risk Assessment & Mitigation)
| Rủi ro Kỹ thuật | Xác suất | Mức độ tác động | Biện pháp Phòng ngừa & Khắc phục |
|---|---|---|---|
| **Rủi ro 1: Vòng lặp vô hạn (Infinite Loop)** khi `candidate_queue` liên tục được bổ sung candidate đột biến mà không cạn kiệt | Thấp | Cao | Ngân sách nghiên cứu `max_total_experiments` và `max_iterations` được kiểm tra độc lập tại ranh giới kết thúc; khi chạm trần sẽ cưỡng chế ngắt luồng về `END`. |
| **Rủi ro 2: Router xung đột hướng đi** do `research_decision` được giữ nguyên nhưng `candidate_queue` vẫn còn ứng viên | Trung bình | Trung bình | Duy trì thứ tự ưu tiên nghiêm ngặt trong router: `if current.next_candidate_queued or bool(current.candidate_queue)` luôn được kiểm tra trước `research_decision`. |
| **Rủi ro 3: Phá vỡ các test case cũ** có giả định `CandidateExperiment` được tạo ở `_persist_memory` | Thấp | Thấp | Rà soát toàn bộ `tests/` để cập nhật assertion đúng theo nguyên tắc phân định trách nhiệm miền (Domain Responsibility). |
| **Rủi ro 4: False Negative tại Service Layer** khi điều kiện hòa giải nuốt nhầm lỗi sập thật | Rất thấp | Cao | Service layer chỉ hòa giải khi thỏa mãn đồng thời: `status == RUNNING` VÀ số thực nghiệm đã đạt ngưỡng tối đa hợp lệ (`len(experiments) >= max_budget_exps`). |

### 3.3. Điều kiện Dừng Khẩn cấp (Stop Conditions)
Dừng ngay lập tức quá trình thực thi và hội chẩn kỹ thuật nếu:
1. Có test case nào trong `tests/acceptance/` bị treo hoặc chạy quá 60 giây.
2. Phát hiện bất kỳ thay đổi nào làm kích hoạt cờ submit thật ra môi trường ngoài (`WQB_AUTONOMOUS_SUBMIT_ENABLED=true`).
3. Mypy báo phát sinh lỗi kiểu dữ liệu diện rộng trên các module domain hoặc graph.

### 3.4. Kế hoạch Hoàn nguyên & Rollback (Rollback Plan)
Nếu phát sinh sự cố không thể khắc phục trong vòng 1 vòng lặp:
1. Hoàn nguyên các tệp mã nguồn về trạng thái commit gần nhất:
   ```bash
   git checkout src/brain_research/graph/nodes/persistence_nodes.py
   git checkout src/brain_research/graph/nodes/decision_nodes.py
   git checkout src/brain_research/graph/nodes/expression_nodes.py
   git checkout src/brain_research/application/service.py
   ```
2. Xóa tệp test mới tạo:
   ```bash
   rm -f tests/unit/test_dag_context_and_state_remediation.py
   ```
3. Chạy lại bộ test suite cơ sở để xác nhận hệ thống trở về trạng thái ổn định ban đầu:
   ```bash
   uv run pytest tests/unit -m "not slow" -q
   ```

---

## 4. Minh chứng Bàn giao Kỹ thuật (Handoff Record)

Sau khi hoàn thành, subagent thực thi phải lập biên bản bàn giao với các thông tin sau:
1. **Đường dẫn các tệp đã tạo/chỉnh sửa:**
   - `docs/plans/remediation-dag-context-and-state-audit01.md`
   - `docs/specs/remediation-dag-context-and-state-audit01.md`
   - `tests/unit/test_dag_context_and_state_remediation.py`
   - `src/brain_research/graph/nodes/persistence_nodes.py`
   - `src/brain_research/graph/nodes/decision_nodes.py`
   - `src/brain_research/graph/nodes/expression_nodes.py`
   - `src/brain_research/application/service.py`
2. **Bằng chứng thực nghiệm (Empirical Evidence):**
   - Lệnh thực thi và kết quả của `pytest tests/unit/test_dag_context_and_state_remediation.py`.
   - Kết quả chạy `pytest tests/unit -m "not slow"`.
   - Kết quả ruff check và mypy check.
3. **Trạng thái đối chiếu kiểm toán:** Xác nhận đã giải quyết 100% các mục BUG-01 đến BUG-05 trong `.local/audit/audit_context_report.md`.
