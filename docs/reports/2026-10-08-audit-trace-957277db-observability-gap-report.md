# Báo Cáo Kiểm Toán Viễn Trắc & Khoảng Trống Quan Sát: Phân Tích Trace 957277db, Điểm Mù Eval Node và Cơ Chế Self-Correlation

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-08  
**Tác giả / Agent:** Lead Quantitative Architect & Observability Specialist  
**Mục tiêu:** Báo cáo kiểm toán chuyên sâu về Tracing & Metadata của Trace `957277db97de148e88d37f1b2016d2b2` (Run `run-894c5bac-4011-42bd-ae26-cec12d51b811`); phân tích nguyên nhân 100% alpha bị từ chối; bóc tách bản chất thông số score trong eval node; rà soát tình trạng thừa/thiếu thông tin trên toàn bộ các node đồ thị LangGraph; và đánh giá cơ chế tính toán Self-Correlation.  

**Nguồn tham chiếu:**  
- Trace Langfuse: `957277db97de148e88d37f1b2016d2b2` (3,046.7s latency, 35 simulations, 129 observations)  
- Trace Langfuse đối chứng: `3cf0b960bd2b707e3171c9649b095ec4`  
- Cơ sở dữ liệu SQLite: `data/brain-research.db` (Bảng `simulations`, `evaluations`, `candidates`, `known_os_daily_pnl`)  
- Codebase: `src/brain_research/application/tracing.py`, `src/brain_research/graph/nodes/evaluation_nodes.py`, `src/brain_research/graph/nodes/decision_promotion.py`, `src/brain_research/domain/portfolio.py`  

**Assumption:**  
- Toàn bộ kết quả mô phỏng trong trace đều là kết quả thực tế trên sàn WorldQuant Brain (`execution_mode = REAL`, tài khoản cấp độ GOLD).  
- Việc tinh gọn và chuẩn hóa metadata chỉ tác động vào tầng quan sát (Observability/Tracing), hoàn toàn bảo toàn 100% logic nghiệp vụ tính toán lượng hóa và hợp đồng DAG.  

**Câu hỏi mở:** Có nên ghi chuỗi PnL hàng ngày dạng thu gọn (downsampled 100 points) vào metadata của span mô phỏng để vẽ biểu đồ trực tiếp trên Langfuse UI hay không?  
**Change log:** 2026-10-08 — Khởi tạo báo cáo kiểm toán viễn trắc và khoảng trống quan sát cho trace 957277db.  

---

## 1. Tóm Tắt Thực Nghiệm Trace 957277db97de148e88d37f1b2016d2b2

- **Trace Name:** `worldquant:autonomous_run`
- **Run ID:** `run-894c5bac-4011-42bd-ae26-cec12d51b811`
- **Tổng thời gian chạy (Latency):** 3,046.75 giây (~50 phút 46 giây).
- **Tổng số quan sát (Observations):** 129 observations (27 AGENT, 75 SPAN, 27 GENERATION).
- **Tổng số lượt mô phỏng trên sàn (Simulations):** 35 simulations (34 lượt SUCCEEDED, 1 lượt FAILED/PENDING).
- **Tổng số Alpha Candidates được sinh:** 8 candidates chính thức.
- **Kết quả nghiệm thu:** **0 alpha nào được nộp (100% REJECTED)**.

---

## 2. Nguyên Nhân Toàn Bộ Alpha Bị Từ Chối (Rejection Root Cause Analysis)

Qua đối chiếu dữ liệu 35 simulations trong SQLite và 10 spans `evaluate`, tập alpha bị loại được chia thành 2 nhóm rõ rệt:

### Nhóm 1: Alpha cơ bản không đạt ngưỡng hiệu suất In-Sample (29 simulations)
- Chiếm 82.8% tổng số mô phỏng. Toàn bộ các alpha baseline sinh ra ban đầu và các biến thể đột biến chưa hoàn thiện đều vi phạm các tiêu chuẩn chính sách cơ bản:
  - Vi phạm Sharpe: `LOW_SHARPE` / `THRESHOLD_FAILED:sharpe` (Sharpe dao động từ 0.10 đến 1.04 < 1.25).
  - Vi phạm Fitness: `LOW_FITNESS` / `THRESHOLD_FAILED:fitness` (Fitness dao động từ 0.02 đến 0.84 < 1.00).
  - Vi phạm phân lớp phụ: `LOW_SUB_UNIVERSE_SHARPE` (ở 2 candidate đầu tiên).

### Nhóm 2: Alpha tinh hoa đạt Sharpe & Fitness xuất sắc nhưng BỊ LOẠI 100% VÌ `CONCENTRATED_WEIGHT` (6 simulations)
Đây là phát hiện then chốt của đợt kiểm toán. Optimizer đã thành công trong việc tối ưu hóa 6 biến thể đạt các chỉ số tài chính vô cùng ấn tượng:
1. `candidate-pkt-2658c749c033-3-1d825b-opt-s3v2`: **Sharpe = 1.75**, **Fitness = 1.11**, PnL **$7,023,850**, Returns **14.20%**, Margin **8.1 bps**, Turnover **35.03%**.
2. `candidate-pkt-2658c749c033-3-1d825b-opt-s2v3`: **Sharpe = 1.69**, **Fitness = 1.04**, PnL **$6,920,000**, Returns **13.60%**, Turnover **39.79%**.
3. `candidatepk-refine-7ac45113-opt-s1v1`: **Sharpe = 1.67**, **Fitness = 1.07**, PnL **$6,627,931**, Returns **13.40%**, Turnover **32.35%**.
4. `candidatepk-refine-7ac45113-opt-s1v3`: **Sharpe = 1.56**, **Fitness = 1.05**, Returns **13.10%**, Turnover **32.07%**.
5. `candidatepk-refine-7ac45113-opt-s1v2`: **Sharpe = 1.55**, **Fitness = 1.02**, Returns **13.00%**, Turnover **36.79%**.
6. `candidate-pkt-2658c749c033-3-1d825b-opt-s3v2-neut-scale-subindustry`: **Sharpe = 1.71**, **Fitness = 1.03**, Turnover **34.48%**.

**Tất cả 6 ứng viên này đều đạt PASS 6/7 bài kiểm tra khắt khe của sàn WorldQuant Brain:**
- `LOW_SHARPE`: PASS
- `LOW_FITNESS`: PASS
- `LOW_TURNOVER`: PASS
- `HIGH_TURNOVER`: PASS
- `LOW_SUB_UNIVERSE_SHARPE`: PASS
- `MATCHES_COMPETITION`: PASS

**Tuy nhiên, duy nhất một bài kiểm tra bị đánh FAIL: `CONCENTRATED_WEIGHT: FAIL`.**
- *Cơ chế gây lỗi:* Biểu thức chứa lồng ghép `group_neutralize(rank(ts_decay_linear(...)), subindustry)`. Phép `rank` toàn cầu trên TOP3000 khi đưa vào trung lập hóa nhóm ngành nhỏ (`subindustry`) đã gây lệch tâm nghiêm trọng tại các ngành ít cổ phiếu. Đồng thời, thiết lập mô phỏng `decay = 0` và `truncation = 0.05` không đủ độ làm mượt thời gian để triệt tiêu các gai phân bổ tỷ trọng.

---

## 3. Bản Chất Của "Score" Trong Node Eval

Qua kiểm tra mã nguồn `evaluation_nodes.py` và dữ liệu trace, "Score" xuất hiện ở 3 tầng khái niệm:

1. **Điểm Tổng Hợp Đa Mục Tiêu (`compute_candidate_composite_score` tại `evaluation_nodes.py:55-120`):**
   - Công thức nội bộ của hệ thống để xếp hạng các candidate trong một batch:
     $$\text{composite\_score} = \text{pass\_bonus} (10.0) + 0.40 \cdot \text{sharpe} + 0.30 \cdot \text{fitness} + 0.15 \cdot \text{margin} + \text{pnl\_bonus} - \text{turnover\_penalty} - \text{check\_penalty}$$
   - Điểm này được dùng bởi optimizer để đánh giá `improved: true/false` (ví dụ trong span `optimizer:variant`, điểm tăng từ 1.64 lên 2.618).
2. **Điểm Số Viễn Trắc Langfuse (`LangfuseTracer.record_score`):**
   - 184 bản ghi điểm được ghi nhận trên trace: `evaluation_passed` (Boolean 0/1), `evaluation_verdict` (Categorical), `sharpe`, `fitness`, `turnover`, `margin`, `max_drawdown`.
3. **Bảng Chỉ Số Lượng Hóa (`scorecard`):**
   - Từ điển lưu trữ đầy đủ 14+ chỉ số thống kê thô trả về từ WorldQuant Brain API.

---

## 4. Rà Soát Toàn Bộ Các Node — Ma Trận Thừa / Thiếu Thông Tin

### 4.1. Bất thường ở Metadata Gốc (Trace Root Metadata)
- **Tình trạng:** 66 keys metadata.
- **Thừa nghiêm trọng (Leaked Leaf Attributes):** Do cơ chế `langfuse.propagate_attributes` lan truyền ngược, các thuộc tính của biến thể lá cuối cùng bị ghi đè lên Metadata gốc của cả Run:
  `variant_id: candidatepk-refine-0aa0181b-opt-s1v0-decay-5`, `optimizer_step: 2`, `test_index: 2`, `operation_key: sim-opt-run-894c5bac...`.
- **Thiếu:** Thiếu tổng số simulations thực tế (35), số candidate sinh ra (8), và trạng thái kết luận cuối cùng của đợt chạy.

### 4.2. Ma trận chi tiết theo từng Node / Span

| Node / Span | Thừa thông tin (Telemetry Bloat) | Thiếu thông tin (Observation Blindspots) |
|---|---|---|
| **`data_cartographer_agent`** | Không thừa (Output chỉ có 21 bytes). | **Thiếu trầm trọng:** Output chỉ có `{"status": "RUNNING"}`. Không hiển thị: `selected_prompt_fields`, `target_categories`, `unresolved_fields`, `theme`. |
| **`expression_agent` & `llm:GeneratedAlphaBatch`** | **Thừa nặng (4.5 KB output, 3.8 KB metadata):** Cùng 1 biểu thức bị lặp lại 4 lần (`expression`, `candidate_expressions`, `candidate_batch`, `expression_coverage`). Nhồi nhét nguyên cả `allocation_contract` (1.6 KB) và 7 danh sách rỗng (`[]`) vào metadata. | Thiếu số lượng toán tử sử dụng (`used_operators_count`), độ sâu AST (`ast_depth`), và lý do loại bỏ các biến thể trong batch. |
| **`simulate_alpha:*`** | Không thừa. | **Thiếu mấu chốt:**<br>1. Không có mảng `checks` sàn (giấu nhẹm `CONCENTRATED_WEIGHT: FAIL`).<br>2. Thiếu `alpha_id` trong metadata (không thể search trên Langfuse theo alpha_id).<br>3. Thiếu link trực tiếp tới WorldQuant Brain. |
| **`evaluate` & `evaluate_alpha:*`** | Không thừa. | **Thiếu:**<br>1. Node AGENT nuốt chửng trường `rejection_reasons` (chỉ thấy chữ REJECTED mà không biết lý do).<br>2. Ghi đè candidate cuối làm mất 3 candidate trước trong batch.<br>3. Thiếu `returns`, `pnl`, `composite_score` trong span output.<br>4. Score `evaluation_verdict` trên Langfuse bị ghi thành `0` thay vì chữ `"REJECTED"`. |
| **`analyze`** | **Thừa cực lớn (8.2 KB payload):** `diagnostic_report` (3.8 KB) lặp lại `diagnostic_summary` và `failure_context`. Trường `failure_category` lưu nguyên biểu thức 267 ký tự thay vì lưu mã lỗi. | Thiếu tóm tắt phương án khắc phục ở tầng cao nhất. |
| **`optimize_agent`** | Không thừa. | Thiếu liên kết dòng dõi: `base_candidate_id`, các phép biến đổi toán tử đã áp dụng (`transformations_applied`), và các check sàn bị fail ở biến thể thắng cuộc. |
| **`robustness_agent`** | Cân đối (đã cải thiện qua ADR-191 & ADR-196). | Thiếu tóm tắt tỷ lệ sụt giảm hiệu năng tối đa (`max_performance_drop_pct`) trong span cha. |
| **`persist_memory` & `db:checkpoint_save`** | Thừa: Hai span chạy nối tiếp nhau ghi log các số đếm `experiment_count` giống hệt nhau. | Không thiếu. |

---

## 5. Đánh Giá Cơ Chế Tính Self-Correlation (Tương Quan Nội Bộ)

1. **Hệ thống có cơ chế tính Self-Correlation:**
   - **Cơ chế Ngoại vi (Platform API):** Khi nộp bài hoặc gọi `GET /alphas/{id}/check`, sàn WorldQuant Brain tính toán `selfCorrelation` đối chiếu với kho alpha đã submit của tài khoản. Trong lúc mô phỏng In-Sample thông thường, sàn luôn trả về `{'name': 'SELF_CORRELATION', 'result': 'PENDING'}`.
   - **Cơ chế Cục bộ Nội bộ (`Local Correlation Guard`):** Được định nghĩa tại `src/brain_research/domain/portfolio.py:339` qua hàm `check_signal_correlation`, tính tương quan Spearman giữa chuỗi PnL/Returns của candidate với kho vector của các alpha đã nộp lưu trong `SignalCorrelationMemory`.
2. **Điểm mù trên Tracing:**
   - Tại node `evaluate`: Trường `self_correlation` luôn hiển thị là **`null`** vì node eval chỉ đọc từ kết quả simulation của sàn (đang là PENDING) mà không tự động gọi hàm `check_signal_correlation` cục bộ.
   - Tại node `submit_preflight` / `browser_submit`: Có trường `self_correlation`, nhưng vì toàn bộ candidate trong các trace vừa qua đều bị chặn trước cổng submit, thông số này trên toàn trace hoàn toàn là **`null`**.

---

## 6. Kiến Nghị Hướng Giải Quyết

Cần ban hành một Quyết định Kiến trúc chuyên biệt (**ADR-198**) nhằm tái cấu trúc toàn diện tầng viễn trắc (Observability & Tracing Architecture):
1. **Khử ô nhiễm Root Trace Metadata:** Ngăn chặn các thuộc tính của candidate lá rò rỉ lên root trace.
2. **Làm giàu Output & Metadata cho Eval Node:** Bổ sung `returns`, `pnl`, `composite_score`, danh sách `checks` sàn, và bảng tổng hợp `batch_summary`.
3. **Cắt tỉa 80% văn tự thừa:** Tối giản hóa payload của `analyze` và `expression_agent`.
4. **Tích hợp Self-Correlation thời gian thực tại Eval Node:** Tự động tính tương quan Spearman cục bộ đối chiếu với `known_os_daily_pnl` ngay khi có chuỗi PnL mô phỏng.
