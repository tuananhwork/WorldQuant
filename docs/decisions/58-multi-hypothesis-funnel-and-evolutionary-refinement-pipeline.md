# Decision Record: 58-multi-hypothesis-funnel-and-evolutionary-refinement-pipeline

- **Status**: APPROVED
- **Update Date**: 2026-09-13
- **Author/Agent**: Prime Agent / WorldQuant Brain Architect
- **Scope**: Research Engine, Hypothesis Agent, Autonomous LangGraph Workflow, State Model, Alpha Agent, Experiment Planner
- **Target Component**: `src/brain_research/graph/state.py`, `src/brain_research/graph/autonomous.py`, `src/brain_research/application/planner.py`, `src/brain_research/agents/hypothesis_agent.py`

---

## 1. Bối Cảnh & Vấn Đề (Context & Problem)

Hiện tại, quy trình tự động của hệ thống `brain_research` hoạt động theo luồng tuyến tính 1-1-1 cho mỗi vòng lặp:
1. `research_agent` nạp **1 Research Packet** (nội dung nghiên cứu).
2. `hypothesis_agent` định hình **1 Active Hypothesis** duy nhất.
3. `expression_agent` sinh **1 Batch Candidate Alphas** (mặc định 4 candidate công thức) cho giả thuyết đó.

Hạn chế của luồng tuyến tính này:
- **Bỏ lỡ không gian ý tưởng**: Một bài báo/tài liệu nghiên cứu tài chính (Research Packet) thường có nhiều góc nhìn kinh tế khác nhau (Value, Momentum, Growth, Analyst Sentiment, Volatility). Việc chỉ tạo 1 giả thuyết làm lãng phí dữ liệu đã crawl.
- **Thiếu vòng lặp tiến hóa đột phá**: Các candidate alphas vượt qua ngưỡng Sharpe/Fitness threshold chưa được tự động chuyển sang luồng Đột phá (Mutation search, AST Crossover lai tạo F1) một cách triệt để để tìm kiếm đỉnh Sharpe cao hơn.

---

## 2. Quyết Định Đã Thừa Nhận (Decision Statement)

Quyết định triển khai **Kiến Trúc Phễu Nghiên Cứu Đa Giả Thuyết & Vòng Lặp Tiến Hóa Đột Phá (Multi-Hypothesis Funnel & Evolutionary Refinement Pipeline)**:

### 2.1 Luồng Phễu Đa Tầng (Multi-Stage Funnel Flow)
1. **Broad Hypothesis Generation ($1 	ext{ Packet} ightarrow N 	ext{ Hypotheses}$)**:
   - `hypothesis_agent` khi phân tích 1 `ResearchPacket` sẽ sinh ra một tập hợp $N$ giả thuyết đa dạng ($N \in [3, 6]$) đại diện cho các góc nhìn kinh tế khác nhau.
   - Giả thuyết chính được dùng ngay cho iteration hiện tại; các giả thuyết còn lại được đưa vào `hypothesis_queue` trong `GraphStateModel` để tiêu thụ ở các iteration tiếp theo trước khi cần ingest tài liệu mới.
2. **Multi-Candidate Generation ($1 	ext{ Hypothesis} ightarrow M 	ext{ Alphas}$)**:
   - `expression_agent` sinh ra $M$ candidate alphas ($M \in [4, 6]$, điều khiển bởi `research_max_candidates`).
3. **Bộ Lọc Local Siêu Tốc (Fast Local Gate - CPU Filtering)**:
   - Tất cả $N 	imes M$ candidate alphas phải đi qua bộ lọc local không tốn cost simulation:
     - `StrictAstPreflightValidator`: Kiểm tra cú pháp AST, số lượng đối số, lookback horizon dương, giới hạn hàm lồng nhau.
     - `ExpressionFeasibilityGate`: Kiểm tra tương thích đơn vị và danh mục catalog.
     - `semantic_signature`: Khấu trừ các biểu thức trùng lặp ngữ nghĩa (semantic deduplication) cross-run và intra-run.
   - Chỉ giữ lại $K$ candidates hợp lệ và độc nhất để đẩy vào Simulation.
4. **Vòng Lặp Đột Phá & Tiến Hóa (Evolutionary Mutation Loop)**:
   - Khi một candidate vượt qua ngưỡng Policy Evaluation ($	ext{Sharpe} \ge 1.25, 	ext{Fitness} \ge 1.0$), candidate đó lập tức được đánh dấu là `Parent Alpha`.
   - Chuyển `workflow_mode` sang `exploitation`, kích hoạt `ExperimentPlanner` chạy các kiểu thử nghiệm đột phá:
     - `MUTATION`: Biến đổi operator, cửa sổ time-series, smoothing.
     - `CROSSOVER`: Lai ghép cây AST giữa 2 parent alphas thành công.
     - `NEUTRALIZATION` & `SMOOTHING`: Tối ưu hóa turnover và trung hòa rủi ro.

---

## 3. Cập Nhật Cấu Trúc Trạng Thái (State Contract Changes)

- Thêm thuộc tính `hypothesis_queue: list[dict[str, Any]]` vào `GraphStateModel` và `GraphState` TypedDict trong `src/brain_research/graph/state.py`.
- Cho phép `hypothesis_agent` rút giả thuyết từ `hypothesis_queue` khi queue không rỗng trước khi nạp packet mới.

---

## 4. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. `GraphStateModel` có thuộc tính `hypothesis_queue` và serialization/deserialization hoạt động 100% chính xác.
2. `_hypothesis_agent` hỗ trợ sinh danh sách $N$ hypotheses khi phân tích packet mới và đẩy phần còn lại vào `hypothesis_queue`.
3. Khi `hypothesis_queue` có dữ liệu, các vòng lặp tiếp theo sẽ lấy giả thuyết tiếp theo từ `hypothesis_queue` mà không gọi lại LLM ingest tài liệu mới.
4. `StrictAstPreflightValidator` và `semantic_signature` lọc triệt để các candidate lỗi syntax/duplicate trước khi chuyển sang simulation.
5. Khi candidate đạt Sharpe/Fitness threshold, `_analyze_node` và `_hypothesis_agent` chuyển chế độ sang `exploitation`, gọi `ASTGeneticEngine`/`MCTSMutationEngine` để tiến hóa candidate thắng cuộc.
6. Toàn bộ test suite unit/integration vượt 100% không có lỗi regression.

---

## 5. Rủi Ro & Cơ Chế Hoàn Tác (Risks & Rollback Plan)

- **Rủi ro**: Hàng đợi `hypothesis_queue` tồn đọng giả thuyết cũ không còn phù hợp với dữ liệu mới.
- **Biện pháp**: Đặt thời gian sống (TTL) hoặc giới hạn kích thước tối đa cho `hypothesis_queue` (tối đa 10 items). Khi có topic nghiên cứu mới hoặc reset run, clear `hypothesis_queue`.
- **Rollback Plan**: Nếu gặp rủi ro trạng thái, cờ `enable_multi_hypothesis_queue` có thể fallback về luồng 1-1-1 truyền thống bằng config.

---

## 6. Lịch Sử Thay Đổi (Change Log)

- **2026-09-13**: Tạo mới Decision Record 58 về Phễu Đa Giả Thuyết & Vòng Lặp Tiến Hóa Đột Phá.
