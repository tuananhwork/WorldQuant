# Quyết định Kiến trúc 66: Đồng Bộ Hóa Xử Lý Batch, Bảo Vệ Toán Tử Khỏi Cách Ly và Nâng Cấp Tính Quan Sát Tracing (Pipeline Batch Synchronization, Operator Quarantine Protection & Tracing Observability)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-21  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Khắc phục triệt để hiện tượng bất đồng bộ dữ liệu giữa các node khi xử lý candidate theo lô (Batch Processing), loại bỏ lỗi cách ly nhầm hàm toán tử (Operator Quarantining Bug), ngăn chặn sinh bản ghi experiment rác trong cơ sở dữ liệu, và nâng cấp tính toàn vẹn quan sát đa ứng viên (Batch Observability) trên Langfuse tracing.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/decisions/62-batch-sim-near-miss-optimization-and-prompt-invariance.md`
- `docs/decisions/65-multi-turn-deep-refinement-and-elite-alpha-exploitation.md`
- Trace thực tế: `worldquant:autonomous_run: ec3e303164e3caae13a6c40e0ac60f25` (`run-4c8ccfe4-9a13-4a45-ac1d-0cca1fbe65e7`)
- `src/brain_research/graph/nodes/evaluation_nodes.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/graph/nodes/common.py`
- `src/brain_research/application/tracing.py`
- `src/brain_research/application/service.py`

**Phạm vi tác động:**
- `src/brain_research/graph/nodes/evaluation_nodes.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/graph/nodes/common.py`
- `src/brain_research/application/tracing.py`
- `src/brain_research/application/service.py`
- `tests/unit/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua audit chuyên sâu toàn diện trace thực tế `worldquant:autonomous_run: ec3e303164e3caae13a6c40e0ac60f25` (Run ID: `run-4c8ccfe4-9a13-4a45-ac1d-0cca1fbe65e7`), hệ thống phát hiện 5 lỗ hổng kiến trúc và bất thường nghiêm trọng:

### 1.1 Lệch Candidate trong Chuỗi Node Simulate -> Evaluate -> Analyze (Batch Desync Bug)
* **Hiện tượng:** Node `browser_simulate` chạy theo lô 4 candidates, `evaluate` đánh giá cả 4 candidates và chọn ứng viên có Sharpe cao nhất (`best_cand`) gán vào `state.candidate` và `state.current_experiment`. Tuy nhiên, node `analyze` (`evaluation_nodes.py:788`) lại lấy `latest_exp = current.experiments[-1]`.
* **Hậu quả:** `experiments[-1]` là candidate nằm ở cuối mảng batch (không nhất thiết là `best_cand`). Trong trace thực tế, Candidate 2 (Sharpe 1.44) vượt qua kiểm thử và được promote/submit, nhưng node `analyze` lại phân tích Candidate 4 (Sharpe 0.95), khiến bản ghi phân tích của Candidate 2 trong DB bị rỗng (`EMPTY`) và chẩn đoán định lượng bị trỏ sai ứng viên.

### 1.2 Nhiễm Độc Vòng Lặp Phản Hồi (Feedback Poisoning in Research Decision)
* **Hiện tượng:** Ở Iteration 2, `evaluate` chọn `candidate-3` (+0.14 Sharpe) làm ứng viên mục tiêu. Node `analyze` lại phân tích `candidate-4` (+0.12 Sharpe) và sinh ra chẩn đoán lỗi cùng danh sách thủ phạm (`diagnostic_culprits`) của `candidate-4`.
* **Hậu quả:** Node `research_decision` tiếp nhận `state.candidate` (`candidate-3`) nhưng sử dụng feedback định lượng của `candidate-4` để chỉ đạo LLM đột biến, làm biến dạng logic tiến hóa công thức.

### 1.3 Cách Ly Nhầm Hàm Toán Tử Toán Học Thành Data Field (Operator Quarantine Bug)
* **Hiện tượng:** Tại `common.py:596`, danh sách `_KNOWN_NON_DATA_IDENTIFIERS` bị thiếu các toán tử chuẩn như `max`, `min`, `trade_when`, `bucket`, `quantile`, `winsorize`, `truncate`. Khi candidate gặp lỗi kiểm tra tỷ trọng (`CONCENTRATED_WEIGHT`), hàm `extract_quarantine_culprits` quét biểu thức `max(abs(open), 0.0001)` và nhận diện token `max` là data field vi phạm.
* **Hậu quả:** Sinh sự kiện `FIELD_QUARANTINED` cho `max`, đưa `max` vào `quarantined_fields`, làm bộ sinh công thức `AlphaGenerator` chặn hoặc loại bỏ các biểu thức chuẩn chứa hàm `max`.

### 1.4 Sinh Bản Ghi Experiment Placeholder Rác trong Database
* **Hiện tượng:** Tại node `dedupe`, khi lưu các candidate hợp lệ qua `persist()`, hàm `_persist` trong `service.py` tạo mặc định `CandidateExperiment` với `metrics={}` và gọi `save_experiment`.
* **Hậu quả:** Tạo ra 8 bản ghi rác trong bảng `experiments` với chỉ số rỗng, gây phân mảnh và sai lệch báo cáo thống kê nghiên cứu.

### 1.5 Mất Tính Quan Sát Đa Ứng Viên và Bất Đồng Bộ Dữ Liệu trên Langfuse Trace
* **Hiện tượng:**
  * Span `analyze`: Input summary hiển thị `candidate-3`, nhưng Output summary lại trả về `candidate-4`.
  * Span `evaluate`: Chỉ hiển thị 1 candidate duy nhất, ẩn toàn bộ metrics của các ứng viên khác trong batch.
  * Span `browser_simulate`: Input summary chỉ ghi nhận 1 candidate, trong khi Output summary báo chạy 4 candidates.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1 Đồng bộ hóa Tuyệt đối Lựa chọn Experiment trong Node `analyze`
* Trong `evaluation_nodes.py`, hàm `_analyze` phải xác định chính xác đối tượng cần phân tích theo thứ tự ưu tiên:
  1. `current.current_experiment` (nếu đã được `evaluate` chỉ định rõ).
  2. Experiment trong `current.experiments` có `candidate_id == current.candidate.candidate_id`.
  3. Experiment cuối cùng `current.experiments[-1]` làm phương án dự phòng.
* Đảm bảo mọi phân tích định lượng, trích xuất nguyên nhân gốc rễ và chẩn đoán phân rã luôn khớp 100% với candidate đang được xử lý tiếp theo trong chu trình.

### 2.2 Bảo Vệ Toàn Diện Toán Tử Khỏi Cơ Chế Cách Ly (Operator Protection)
* Mở rộng tập hợp `_KNOWN_NON_DATA_IDENTIFIERS` bao gồm toàn bộ các toán tử toán học, chuỗi thời gian, nhóm chéo, logic và xử lý phân bổ của WorldQuant Brain (`max`, `min`, `trade_when`, `bucket`, `quantile`, `winsorize`, `truncate`, `densify`, `pasteurize`, `ts_backfill`, `ts_regression`, `ts_decay_exp_window`, `ts_corr`, `ts_cov`, `group_sum`, `group_mean`, `group_median`, `group_std_dev`, ...).
* Trong `extract_quarantine_culprits`, nạp động toàn bộ danh sách `catalog.operators` (nếu catalog được truyền vào) để loại trừ triệt để tất cả tên toán tử hợp lệ, đảm bảo chỉ có dataset data fields thực sự mới có thể bị cách ly.

### 2.3 Loại Bỏ Việc Ghi Bản Ghi Experiment Placeholder
* Trong `AutonomousRunService._persist` (`src/brain_research/application/service.py`), chỉ tạo fallback `CandidateExperiment` và gọi `save_experiment` khi thực sự có dữ liệu mô phỏng (`state.simulation is not None`) hoặc đánh giá (`state.evaluation is not None`).
* Khi lưu trạng thái candidate sơ bộ ở các bước `static_validate` hoặc `dedupe`, chỉ gọi `save_candidate` mà không chèn bản ghi rỗng vào bảng `experiments`.

### 2.4 Chuẩn Hóa và Nâng Cấp Telemetry / Tracing Trực Quan trên Langfuse
* Cập nhật `src/brain_research/application/tracing.py`:
  * **Node `browser_simulate`**: Bổ sung `batch_count` và danh sách `candidate_ids` vào Input summary khi có `candidate_batch`.
  * **Node `evaluate`**: Bổ sung `batch_count` và danh sách `candidate_ids` vào Input summary khi có `simulation_batch`. Trong Output summary, bổ sung `batch_count`, `passing_count`, và `batch_summary` hiển thị vắn tắt Sharpe, Fitness, Rejection Reasons của từng candidate trong batch.
  * **Node `analyze`**: Đồng bộ `candidate_id` và `experiment_id` ở cả Input summary và Output summary khớp với `current_experiment`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

* **Tác động tích cực:**
  * Khắc phục triệt để hiện tượng lệch dữ liệu và feedback nhiễm độc giữa các node.
  * Bảo vệ các hàm toán tử trọng yếu (`max`, `min`, ...) không bị chặn oan uổng, giúp LLM tạo ra các công thức chuẩn xác và an toàn mẫu số.
  * Làm sạch cơ sở dữ liệu `experiments`, loại bỏ hoàn toàn các bản ghi rác.
  * Giao diện Langfuse Trace hiển thị trực quan, minh bạch toàn bộ các ứng viên trong lô mô phỏng và đánh giá.
* **Rủi ro & Biện pháp kiểm soát:**
  * *Rủi ro:* Cần đảm bảo tính tương thích ngược với các hàm gọi `_analyze` ở chế độ single-candidate.
  * *Kiểm soát:* Thứ tự ưu tiên (`current_experiment` -> `candidate.candidate_id` -> `experiments[-1]`) đảm bảo hoạt động hoàn hảo ở cả chế độ đơn lẻ lẫn chế độ batch.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Đồng bộ Candidate trong `_analyze`**: Test kiểm tra batch evaluation chứng minh node `analyze` phân tích chính xác `best_cand` và `state.current_experiment`.
2. **Loại trừ Operator trong `extract_quarantine_culprits`**: Test kiểm tra với biểu thức chứa `max`, `min`, `trade_when`, `quantile` chứng minh các toán tử này không bao giờ xuất hiện trong `quarantined_fields`.
3. **Không tạo Experiment rác**: Test kiểm tra luồng `dedupe` $ightarrow$ `persist` xác nhận chỉ lưu Candidate record, không tạo bản ghi rỗng trong bảng `experiments`.
4. **Độ bao phủ Tracing**: Test kiểm tra `_extract_node_input_summary` và `_extract_node_output_summary` cho `browser_simulate`, `evaluate`, `analyze` trả về đầy đủ metadata batch và ID nhất quán.
5. **Toàn bộ Test Suite**: Vượt qua 100% test suite hiện hành (`uv run pytest tests/unit -m "not slow" -q`), đạt chuẩn lint (`ruff check src tests main.py`) và strict type checking (`mypy src/brain_research main.py`).
