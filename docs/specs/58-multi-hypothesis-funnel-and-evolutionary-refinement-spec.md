# Specification: Multi-Hypothesis Funnel & Evolutionary Refinement Pipeline

- **Status**: APPROVED
- **Update Date**: 2026-09-13
- **Author/Agent**: Prime Agent / WorldQuant Brain Architect
- **Target Components**:
  - `src/brain_research/graph/state.py`
  - `src/brain_research/graph/autonomous.py`
  - `src/brain_research/application/planner.py`
  - `src/brain_research/agents/hypothesis_agent.py`
  - `tests/unit/test_multi_hypothesis_funnel.py`

---

## 1. Mục Tiêu (Objective)

Nâng cấp luồng nghiên cứu tự động của `brain_research` từ luồng 1-1-1 đơn tuyến thành mô hình **Phễu Tiến Hoá Đa Tầng (Multi-stage Funnel Pipeline)**:
1. **Hypothesis Queue**: Sinh ra $N \in [3, 6]$ giả thuyết độc lập kinh tế từ 1 `ResearchPacket`, lưu các giả thuyết rảnh rỗi vào `hypothesis_queue`.
2. **Multi-Candidate Batch**: Sinh ra $M \in [4, 6]$ candidate alphas cho giả thuyết đang kích hoạt.
3. **Strict Local CPU Filter**: Lọc triệt để 100% rác AST, vi phạm arity, vi phạm catalog unit và trùng lặp ngữ nghĩa (`semantic_signature`) ở mức local CPU trước khi gửi sang WorldQuant Simulation.
4. **Evolutionary Refinement**: Tự động chuyển mode sang `exploitation` khi candidate vượt Sharpe/Fitness policy thresholds, kích hoạt `MUTATION` và `CROSSOVER` để đột phá điểm Sharpe.

---

## 2. Chi Tiết Thay Đổi Kiến Trúc & Hợp Đồng Dữ Liệu (Detailed Technical Contracts)

### 2.1 State Model (`src/brain_research/graph/state.py`)
- Cập nhật `GraphStateModel`:
  ```python
  hypothesis_queue: list[dict[str, Any]] = Field(default_factory=list)
  ```
- Cập nhật `GraphState` (TypedDict):
  ```python
  hypothesis_queue: NotRequired[list[dict[str, Any]]]
  ```

### 2.2 Hypothesis Agent Node (`src/brain_research/graph/autonomous.py`)
- Kiểm tra `hypothesis_queue`:
  - Nếu `hypothesis_queue` không rỗng: Rút giả thuyết đầu tiên `next_hyp = hypothesis_queue.index(0)` ra làm `current_hypothesis`, cập nhật `hypothesis_queue = hypothesis_queue[1:]`.
  - Nếu `hypothesis_queue` rỗng và có packet mới: Đã gọi LLM/Engine sinh danh sách $N$ hypotheses (`ResearchHypothesisBatch` / `hypotheses`). Chọn 1 active, đẩy $(N-1)$ hypotheses còn lại vào `hypothesis_queue`.

### 2.3 Expression Agent & Local AST Gate
- Đảm bảo `candidate_queue` tiêu thụ lần lượt $M$ candidates của hypothesis hiện tại.
- Mọi candidate rút từ queue hoặc sinh từ LLM đều phải chạy qua `StrictAstPreflightValidator` và `semantic_signature` check. Nếu vi phạm, ghi nhận event log và chuyển candidate tiếp theo.

### 2.4 Evolutionary Refinement Loop (`_analyze_node` & `ExperimentPlanner`)
- Khi một simulation trả về kết quả đạt `EvaluationStatus.PASSED` (hoặc vượt ngưỡng Sharpe/Fitness policy):
  1. Ghi nhận `current_experiment` là `parent_candidate`.
  2. Đặt `workflow_mode = "exploitation"`.
  3. `ExperimentPlanner.plan_next_experiment()` sẽ tạo kế hoạch tiếp theo là `ExperimentType.MUTATION` hoặc `ExperimentType.CROSSOVER`.
  4. `AlphaAgent.generate()` trong mode `exploitation` sẽ gọi `ASTGeneticEngine` / `MCTSMutationEngine` để đột phá candidate chiến thắng.

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **State Integrity**: `hypothesis_queue` hoạt động hoàn hảo trong serialization và deserialization của `GraphStateModel`.
2. **Queue Consumption**: `_hypothesis_agent` rút thành công các giả thuyết rảnh rỗi từ `hypothesis_queue` qua các iteration nối tiếp mà không cần re-crawl dữ liệu.
3. **Local Filter**: 100% candidate lỗi AST syntax, sai đối số operator, hoặc duplicate ngữ nghĩa bị ngắt ngay tại CPU local node (`EXPRESSION_GATE_BLOCKED` hoặc filtered), không bị gửi nhầm sang Simulation API.
4. **Evolution Loop**: Candidate đạt Sharpe/Fitness threshold được kích hoạt thành công chế độ `exploitation` với `ExperimentType.MUTATION` hoặc `CROSSOVER`.
5. **Testing**: Có bộ unit tests phủ kín các kịch bản trên với tỷ lệ test pass 100%.

---

## 4. Kế Hoạch Phân Công Task (Subagent Delegation Plan)

- **Worker 1 (State & Hypothesis Queue Engineer)**:
  - Cập nhật `GraphStateModel` & `GraphState` với `hypothesis_queue`.
  - Nâng cấp `_hypothesis_agent` trong `autonomous.py` để đẩy/rút `hypothesis_queue`.
  - Viết unit tests cho `hypothesis_queue` logic.

- **Worker 2 (Expression Local Filter & Evolutionary Refinement Engineer)**:
  - Đảm bảo local AST filter (`StrictAstPreflightValidator` & `semantic_signature`) bọc kín `expression_agent`.
  - Kiểm tra và đảm bảo luồng `_analyze_node` $ightarrow$ `ExperimentPlanner` kích hoạt `exploitation` mode (Mutation/Crossover) khi alpha đạt threshold.
  - Viết unit tests cho local filtering và evolutionary refinement loop.

---

## 5. Lịch Sử Thay Đổi (Change Log)

- **2026-09-13**: Tạo spec chi tiết cho Phễu Đa Giả Thuyết & Vòng Lặp Tiến Hóa Đột Phá.
