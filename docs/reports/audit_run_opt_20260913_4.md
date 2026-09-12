# Báo Cáo Kiểm Toán Chi Tiết Run `run-opt-20260913-4`

- **Trạng thái**: Hoàn thành (Completed)
- **Ngày cập nhật**: 2026-09-13
- **Tác giả/Agent**: Audit Subagent
- **Mục tiêu**: Kiểm toán độc lập, toàn diện dựa trên dữ liệu bằng chứng thực tế (evidence-based audit) đối với đợt thực thi `run-opt-20260913-4` trên nền tảng WorldQuant Brain Research Platform.
- **Tài liệu tham chiếu**:
  - Cơ sở dữ liệu SQLite: `.local/brain-research.db`
  - Đồ thị luồng LangGraph: `src/brain_research/graph/autonomous.py`
  - Service điều phối: `src/brain_research/application/service.py`
  - Nhật ký sự kiện kiểm toán (`audit_events`) & Tracing logs

---

## 1. Tóm Tắt Tổng Quan (Executive Summary)

Đợt nghiên cứu `run-opt-20260913-4` được khởi tạo ngày 12/09/2026 lúc 19:05:17 UTC với cấu hình tự động (autonomous mode), mục tiêu phát triển các công thức Alpha dựa trên dữ liệu báo cáo tài chính (Cash Flow, Accruals, Earnings Quality) kết hợp tín hiệu giá/khối lượng trên vũ trụ chứng khoán Mỹ (US TOP3000).

### Kết Quả Tổng Quan:
- **Trạng thái kết thúc của Run**: `FAILED` (Mã lỗi: `GRAPH_RETURNED_NON_TERMINAL`).
- **Tổng số giả thuyết được khởi tạo**: 3 giả thuyết (`hyp-5874f952...`, `hyp-a5d27412...`, `hyp-92426e1e...`).
- **Tổng số công thức Alpha được tạo**: 21 ứng viên (20 ứng viên được mô phỏng & đánh giá, 1 ứng viên được tạo hợp lệ nhưng chưa mô phỏng do đợt chạy dừng).
- **Tỷ lệ mô phỏng thành công (`REAL` mode)**: 20/20 (100% mô phỏng trực tiếp trên API WorldQuant Brain thành công).
- **Tỷ lệ đạt chuẩn đánh giá (Evaluation Pass Rate)**: 0/20 (0%). Tất cả 20 Alpha đều không vượt qua được rào cản Sharpe ratio >= 1.25 và Fitness >= 0.70/1.00.
- **Chỉ số Sharpe cao nhất đạt được**: **0.85** (Ứng viên #15: `candidate3e-jump-6a17c418-mut-2-1`), Turnover: 26.25%, Fitness: 0.55, Return: 10.8%, PnL: $5,344,055.
- **Số lượng Alpha được gửi trực tiếp (Live Submission)**: **0**. Không có Alpha nào đáp ứng điều kiện để nộp lên nền tảng WorldQuant Brain API trong đợt chạy này.

---

## 2. Kết Quả Kiểm Toán Chi Tiết Theo 7 Tiêu Chí (Detailed Audit Criteria)

### 2.a. Kiểm Tra Node LLM & Prompt Construction / Reflection
1. **Mô hình và Cấu hình Prompt**:
   - Mô hình LLM được sử dụng: `alpha-generation-v2:gemini-3.8-flash-high`.
   - Prompt hash: `a58090b1473d16d61111f7ad54ff3c4b3540056db2e4f3a443a0099cfd0a99d4`.
   - Tiêu thụ ngân sách LLM (Budget Usage): 22,474 prompt tokens, 809 completion tokens, tổng 23,283 tokens (chi phí ước tính 10,930.4 prompt tokens equivalency).
   - Chọn lọc trường dữ liệu động: Động lực học trong prompt chọn 83 trường dữ liệu phù hợp từ danh mục catalog (`selected_prompt_fields`) và loại trừ các trường không thuộc phạm vi (`excluded_field_names`).

2. **Các LLM Node được kích hoạt**:
   - `research_manager`: Định hướng không gian nghiên cứu (`EXPLORE_NEW_HYPOTHESIS` tập trung vào Cash Flow Earnings Quality & Accrual Persistence).
   - `hypothesis_agent`: Tạo 3 luận điểm khoa học có cấu trúc rõ ràng.
   - `planner_agent`: Lập kế hoạch thử nghiệm (`plan-23a6e4e0`, `plan-34e4f321`, `plan-87394fd3`).
   - `expression_agent`: Formulate 4 công thức Alpha ban đầu cho mỗi giả thuyết.
   - `analyze`: Phân tích kết quả mô phỏng, trích xuất nguyên nhân thất bại (fault culprit) và đưa ra gợi ý điều chỉnh định lượng.
   - `research_decision`: Quyết định bước tiếp theo dựa trên phản hồi (tiếp tục hàng chờ queue, đột biến mutation, nhảy khám phá exploration jump, hoặc chuyển đổi giả thuyết pivot).

3. **Thực thi Phản hồi (Reflection Execution)**:
   - Cơ chế phản hồi định lượng (Quantitative Diagnostic Report) hoạt động chính xác. Ví dụ với ứng viên #2, hệ thống chỉ ra chính xác cụm mẫu số chưa qua giới hạn `group_rank(divide(volume, adv20), ...)` gây ra biến động lớn, và kiến nghị bọc mẫu số bằng `max(abs(...), 0.01)`.
   - Đợt chạy đã thực thi thành công 2 lần Jump khám phá (`EXPLORATION_JUMP`) và 2 vòng Đột biến (`MUTATE_CANDIDATE`).

---

### 2.b. Luồng Ngữ Cảnh Giữa Các Node (Inter-Node Context Flow)
- Context được truyền liên tục và nhất quán giữa các node qua `GraphState`:
  - Từ `load_policy` -> `load_catalog` -> `research_agent` -> `research_manager` -> `hypothesis_agent` -> `planner_agent` -> `expression_agent` -> `static_validate` -> `dedupe` -> `browser_simulate` -> `evaluate` -> `analyze` -> `research_decision` -> `persist_memory`.
- Các trường định danh và dấu vết mã hóa (`trace_context`, `card_hash`, `hypothesis_card`, `hypothesis_id`, `field_intent_map`, `expression_coverage`, `failure_context`) truyền đầy đủ qua từng mắt xích.
- Nhật ký kiểm toán lưu trữ chuỗi hash mã hóa liên tục (`previous_hash` và `event_hash`), đảm bảo tính toàn vẹn dữ liệu (auditability & anti-tampering).

---

### 2.c. Mức Độ Sử Dụng Kết Quả Nghiên Cứu Trong Giả Thuyết (Research Utilization)
- Nghiên cứu đầu vào: Gói nghiên cứu `3ea96ac0-a86b-4596-b159-50693936ff6c` tổng hợp từ các nguồn tài liệu học thuật (SEC filings, Sloan 1996 về tính bền vững của dòng tiền kinh doanh so với dồn tích kế toán).
- Cả 3 giả thuyết được tạo đều kết hợp trực tiếp luận điểm này:
  1. **Giả thuyết 1 (`hyp-5874f952...`)**: "Operating Cash Flow Accrual Quality Conditioned on Earnings" - Tách biệt dòng tiền thuần hoạt động kinh doanh khỏi nhiễu vĩ mô và dồn tích vốn lưu động.
  2. **Giả thuyết 2 (`hyp-a5d27412...`)**: "Asset-Normalized Accrual Persistence Arbitrage with Analyst" - Chuẩn hóa dòng tiền trên tổng tài sản để tránh mất ổn định tỷ số và kéo dài thời gian nắm giữ lên 40 ngày nhằm khai thác hiệu ứng PEAD.
  3. **Giả thuyết 3 (`hyp-92426e1e...`)**: "Sector-Neutralized Balance Sheet Accrual Persistence and Pro" - Trung hòa ngành để loại bỏ định kiến cường độ vốn giữa các ngành công nghiệp.
- Mạng lưới trường ý định (`field_intents`): Tích hợp hiệu quả các nhóm trường `operating_cash`, `earnings`, `working_capital`, `profitability`, `volume`, `liquidity`, `sentiment_score`.

---

### 2.d. Tính Liên Tục Của Trạng Thái & Pipeline (State & Pipeline Continuity)
- Quản lý phiên và checkpoint:
  - Chu kỳ chạy thuộc `iteration-1`, số phiên bản state cập nhật đạt 19.
  - Tổng số 152 sự kiện kiểm toán (`audit_events`) được ghi nhận trong cơ sở dữ liệu.
  - Cập nhật bộ nhớ dài hạn: Node `persist_memory` lưu trữ trạng thái chạy sau mỗi thử nghiệm vào `research_memory_snapshots` và cập nhật thông số thích ứng.
- Đồ thị trạng thái theo dõi chính xác danh sách hàng chờ ứng viên (`candidate_queue`), lô thử nghiệm (`candidate_batch`), và nhật ký thí nghiệm (`experiments`).

---

### 2.e. Phân Tích Điểm Nghẽn & Lý Do Thất Bại (Bottlenecks & Failure Analysis)

#### 1. Thống kê hiệu năng mô phỏng:
- **Tổng số công thức được mô phỏng**: 20 công thức (tất cả đều chạy ở chế độ `REAL` kết nối trực tiếp API WorldQuant Brain).
- **Tỷ lệ mô phỏng kỹ thuật thành công**: 20/20 (100%).
- **Tỷ lệ vượt qua tiêu chí đánh giá**: 0/20 (0%).

#### 2. Phân bố chỉ số Alpha:
- **Chỉ số Sharpe**:
  - Dương (> 0): 7 công thức (Sharpe từ 0.04 đến 0.85).
  - Âm (< 0): 13 công thức (Sharpe từ -0.02 đến -1.28).
  - Cao nhất: 0.85 (#15: `candidate3e-jump-6a17c418-mut-2-1`).
- **Chỉ số Fitness**:
  - Cao nhất: 0.55 (#15).
  - Đa số ở mức rất thấp (0.01 đến 0.19) hoặc âm (-0.05 đến -0.70) do tỷ lệ vòng quay vốn (Turnover) lớn so với tỷ suất lợi nhuận thu được.
- **Tỷ lệ vòng quay (Turnover)**:
  - Thấp (< 5%): 9 công thức (0.0123 đến 0.0422).
  - Trung bình (14% - 35%): 11 công thức (0.1438 đến 0.3517).

#### 3. Các lý do từ chối chính (`rejection_reasons`):
- `THRESHOLD_FAILED:sharpe`: Không đạt ngưỡng Sharpe tối thiểu (1.25).
- `THRESHOLD_FAILED:fitness`: Không đạt ngưỡng Fitness tối thiểu (0.70/1.00).
- `WQ_CHECK_FAILED:LOW_SUB_UNIVERSE_SHARPE`: Hiệu năng Alpha bị suy giảm nghiêm trọng khi kiểm tra trên nhóm cổ phiếu thanh khoản cao (Sub-universe large-cap).
- `WQ_CHECK_FAILED:CONCENTRATED_WEIGHT`: Tỷ trọng phân bổ vốn bị tập trung quá mức vào một số ít mã cổ phiếu.

#### 4. Phân tích nguyên nhân gốc rễ của trạng thái `FAILED` (`GRAPH_RETURNED_NON_TERMINAL`):
- **Hiện tượng**: Đợt chạy kết thúc với trạng thái `status = FAILED` thay vì `COMPLETED_WITHOUT_SUBMISSION`.
- **Nguyên nhân kỹ thuật chi tiết**:
  1. Đợt chạy đã thực hiện đủ 20 thử nghiệm (bằng giới hạn tối đa `max_total_experiments` / `reconciled_simulations = 20`).
  2. Tại node `persist_memory`, đồ thị gọi hàm điều hướng `_route_after_persist` trong `src/brain_research/graph/autonomous.py`.
  3. Hàm `_route_after_persist` kiểm tra `reconciled_simulations >= max_exps` (20 >= 20) và trả về `END` để dừng đồ thị LangGraph.
  4. **Điểm lỗi mã nguồn (Bug)**: Trước khi trả về `END`, `_route_after_persist` (và node `persist_memory`) **không** cập nhật `state["status"]` từ `"RUNNING"` thành `RunStatus.COMPLETED_WITHOUT_SUBMISSION` (hoặc `COMPLETED`).
  5. Khi `graph.invoke(...)` hoàn thành và trả về kết quả cho `service.py`, đoạn mã trong `service.py` kiểm tra:
     ```python
     if result_model.status == RunStatus.RUNNING:
         return self._finalize_incomplete_graph(
             result_model,
             reason="GRAPH_RETURNED_NON_TERMINAL",
         )
     ```
  6. Do trạng thái vẫn là `"RUNNING"`, `service.py` hiểu nhầm rằng đồ thị bị ngắt giữa chừng hoặc trả về trạng thái không kết thúc, và đã chuyển cưỡng chế đợt chạy sang trạng thái `FAILED` với mã lỗi `GRAPH_RETURNED_NON_TERMINAL`.

---

### 2.f. Cú Pháp AST & Chất Lượng Công Thức (AST & Expression Quality)
- **Tính hợp lệ cú pháp**: 100% công thức tạo ra đều tuân thủ cú pháp FASTEXPR của WorldQuant Brain, vượt qua kiểm tra tĩnh `static_validate`.
- **Các toán tử được sử dụng**: `group_neutralize`, `group_rank`, `multiply`, `add`, `subtract`, `divide`, `zscore`, `ts_zscore`, `rank`, `max`, `min`.
- **Đánh giá chất lượng công thức**:
  - Đợt đột biến ở Hop 2 (`candidate3e-jump-6a17c418-mut-2-1`) đã cải thiện đáng kể Sharpe từ 0.35 lên 0.85 nhờ kết hợp toán tử chia `divide(..., zscore(adv20))` để điều chỉnh theo thanh khoản.
  - Tuy nhiên, một số công thức ban đầu lạm dụng toán tử `zscore` trên các chuỗi biến động ngắn hạn mà thiếu bộ lọc làm mượt thời gian (`ts_decay_linear` hoặc `ts_mean`), dẫn đến nhiễu tín hiệu và Turnover cao.

---

### 2.g. KIỂM TRA NỘP BÀI THỰC TẾ (LIVE SUBMISSION CHECK)

> **XÁC NHẬN KIỂM TOÁN**: Không có bất kỳ công thức Alpha nào từ đợt chạy `run-opt-20260913-4` được nộp (submit) lên hệ thống WorldQuant Brain API.

- **Số lượng Alpha đủ điều kiện nộp**: 0 / 20.
- **Bảng ghi `submission_operations` trong DB đối với `run-opt-20260913-4`**: 0 bản ghi.
- **Kiểm tra trạng thái Live API**: Tất cả 20 công thức mô phỏng đều bị từ chối ở bước Đánh giá (`evaluate`) do không vượt qua ngưỡng Sharpe (1.25) và Fitness (0.70/1.00). Do đó, cổng bảo vệ an toàn (policy safety gate) đã ngăn chặn chính xác việc gửi bài chưa đạt chuẩn.

---

## 3. Ma Trận Thống Kê Chi Tiết 21 Ứng Viên Alpha (Quantitative Candidate Matrix)

Dưới đây là danh sách toàn bộ 21 ứng viên Alpha thuộc đợt chạy `run-opt-20260913-4`:

| STT | Mã Ứng Viên | Giả Thuyết ID | Sharpe | Fitness | Turnover | Return | PnL ($) | Trạng Thái Đánh Giá | Alpha ID / External ID | Công Thức Alpha |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `candidate-...--1-338596` | `hyp-5874f952` | 0.29 | 0.09 | 1.35% | 1.16% | 575,424 | REJECTED | `npKQRmxx` / `wjKHS8PB...` | `group_neutralize(multiply(zscore(cashflow_efficiency_rank_derivative),zscore(earnings_certainty_rank_derivative)),pv13_h_min20_top3000_sector)` |
| 2 | `candidate-...--2-e7679b` | `hyp-5874f952` | 0.50 | 0.13 | 31.16% | 2.13% | 1,054,058 | REJECTED | `le89ONo2` / `4xlzA27K...` | `group_rank(divide(volume,adv20),pv13_h_min20_top3000_sector)` |
| 3 | `candidate-...--3-7ce74c` | `hyp-5874f952` | 0.04 | 0.01 | 2.26% | 0.28% | 136,252 | REJECTED | `wpYPMKg2` / `3Wmgwwa2...` | `group_neutralize(add(zscore(actual_eps_value_quarterly),zscore(max_operating_cashflow_guidance)),pv13_h_min10_top3000_sector)` |
| 4 | `candidate-...--4-cdcb8b` | `hyp-5874f952` | 0.06 | 0.01 | 22.00% | 0.32% | 159,993 | REJECTED | `WjP06mKN` / `1d90Kwgb...` | `group_neutralize(multiply(zscore(working_capital),zscore(snt_social_value_fast_d1)),pv13_h_min10_top3000_sector)` |
| 5 | `candidate3e-rank-c13b23ef` | `hyp-5874f952` | -1.28 | -0.70 | 3.01% | -3.79% | -1,875,272 | REJECTED | `Vk65gEnM` / `3Bt3Vsas...` | `rank(group_neutralize(multiply(zscore(cashflow_efficiency_rank_derivative),zscore(earnings_certainty_rank_derivative)),pv13_h_min20_top3000_sector))` |
| 6 | `candidate-...--1-5f5f16` | `hyp-a5d27412` | -0.40 | -0.17 | 2.41% | -2.30% | -1,139,378 | REJECTED | `P0Z8dppJ` / `4hFs4C1f...` | `group_neutralize(subtract(rank(max_operating_cashflow_guidance),rank(working_capital)),pv13_h_min10_top3000_sector)` |
| 7 | `candidate-...--2-32071d` | `hyp-a5d27412` | -0.31 | -0.09 | 15.83% | -1.28% | -631,134 | REJECTED | `mLg1MmVX` / `4vs7BTeM...` | `group_neutralize(add(earnings_certainty_rank_derivative,ts_zscore(actual_eps_value_quarterly,40)),pv13_h_min10_top3000_sector)` |
| 8 | `candidate-...--3-197d20` | `hyp-a5d27412` | -0.23 | -0.05 | 15.53% | -0.81% | -401,344 | REJECTED | `j23xbxzW` / `2dPB3yaI...` | `group_neutralize(multiply(rank(cashflow_efficiency_rank_derivative),rank(snt_social_value_fast_d1)),pv13_h_min10_top3000_sector)` |
| 9 | `candidate3e-rank-d302c0ff` | `hyp-a5d27412` | -0.40 | -0.17 | 2.38% | -2.32% | -1,149,970 | REJECTED | `E5vLXj1K` / `2Uo0vyez...` | `rank(group_neutralize(subtract(rank(max_operating_cashflow_guidance),rank(working_capital)),pv13_h_min10_top3000_sector))` |
| 10 | `candidate3e-jump-cc1d03dd` | `hyp-a5d27412` | -0.03 | -0.00 | 2.46% | -0.14% | -69,351 | REJECTED | `A10mK1Ew` / `2rSs8J2G...` | `add(rank(group_neutralize(subtract(rank(max_operating_cashflow_guidance),rank(working_capital)),pv13_h_min10_top3000_sector)),zscore(actual_eps_value_quarterly))` |
| 11 | `candidate3e-jump-...-mut-1-1` | `hyp-a5d27412` | 0.40 | 0.17 | 14.38% | 2.48% | 1,226,430 | REJECTED | `883Y1k07` / `3JxQLjfs...` | `divide(rank(group_neutralize(subtract(rank(max_operating_cashflow_guidance),rank(working_capital)),pv13_h_min10_top3000_sector)),zscore(actual_eps_value_quarterly))` |
| 12 | `candidate3e-jump-...-mut-1-2` | `hyp-a5d27412` | -0.31 | -0.11 | 2.35% | -1.48% | -730,813 | REJECTED | `j23xmg0j` / `1GIC0T65...` | `max(rank(group_neutralize(subtract(rank(max_operating_cashflow_guidance),rank(working_capital)),pv13_h_min10_top3000_sector)),zscore(actual_eps_value_quarterly))` |
| 13 | `candidate3e-jump-...-mut-1-3` | `hyp-a5d27412` | -0.39 | -0.22 | 4.22% | -4.12% | -2,039,558 | REJECTED | `MP1Zm7r9` / `1cUZmuZd...` | `min(rank(group_neutralize(subtract(rank(max_operating_cashflow_guidance),rank(working_capital)),pv13_h_min10_top3000_sector)),zscore(actual_eps_value_quarterly))` |
| 14 | `candidate3e-jump-6a17c418` | `hyp-a5d27412` | 0.35 | 0.19 | 2.86% | 3.70% | 1,829,565 | REJECTED | `1YxPEGJM` / `okRa0alW...` | `add(min(rank(group_neutralize(subtract(rank(max_operating_cashflow_guidance),rank(working_capital)),pv13_h_min10_top3000_sector)),zscore(actual_eps_value_quarterly)),zscore(adv20))` |
| 15 | **`candidate3e-jump-...-mut-2-1`** | `hyp-a5d27412` | **0.85** | **0.55** | 26.25% | **10.80%** | **5,344,055** | REJECTED | `kqVOl9Ag` / `8o9ar81L...` | `divide(min(rank(group_neutralize(subtract(rank(max_operating_cashflow_guidance),rank(working_capital)),pv13_h_min10_top3000_sector)),zscore(actual_eps_value_quarterly)),zscore(adv20))` |
| 16 | `candidate3e-jump-...-mut-2-2` | `hyp-a5d27412` | 0.15 | 0.06 | 3.09% | 1.78% | 880,593 | REJECTED | `Jjx1Lj0n` / `3MG03Pet...` | `max(min(rank(group_neutralize(subtract(rank(max_operating_cashflow_guidance),rank(working_capital)),pv13_h_min10_top3000_sector)),zscore(actual_eps_value_quarterly)),zscore(adv20))` |
| 17 | `candidate3e-jump-...-mut-2-3` | `hyp-a5d27412` | -0.02 | -0.00 | 2.92% | -0.18% | -86,790 | REJECTED | `WjP0m6Jo` / `1vxdHU5w...` | `min(min(rank(group_neutralize(subtract(rank(max_operating_cashflow_guidance),rank(working_capital)),pv13_h_min10_top3000_sector)),zscore(actual_eps_value_quarterly)),zscore(adv20))` |
| 18 | `candidate3e-jump-359d94fc` | `hyp-a5d27412` | -0.36 | -0.16 | 1.23% | -2.38% | -1,176,240 | REJECTED | `RRVKLYZ0` / `2xAfnwfY...` | `add(min(min(rank(group_neutralize(subtract(rank(max_operating_cashflow_guidance),rank(working_capital)),pv13_h_min10_top3000_sector)),zscore(actual_eps_value_quarterly)),zscore(adv20)),zscore(cashflow_efficiency_rank_derivative))` |
| 19 | `candidate-...--1-5326ca` | `hyp-92426e1e` | -0.51 | -0.23 | 1.90% | -2.64% | -1,304,697 | REJECTED | `1YxP57Yk` / `PYlPF2oe...` | `subtract(group_neutralize(cashflow_efficiency_rank_derivative,pv13_hierarchy_min10_industry_3000_sector),group_rank(working_capital,pv13_hierarchy_min10_industry_3000_sector))` |
| 20 | `candidate-...--2-cb5f94` | `hyp-92426e1e` | 0.32 | 0.11 | 35.17% | 3.98% | 1,971,410 | REJECTED | `9qVmQjAV` / `1V34LN6W...` | `multiply(group_neutralize(divide(volume,adv20),pv13_hierarchy_min10_industry_3000_sector),snt_social_value_fast_d1)` |
| 21 | `candidate-...--3-9bc9f4` | `hyp-92426e1e` | N/A | N/A | N/A | N/A | N/A | STATIC_VALID | N/A / N/A | `group_neutralize(subtract(max_operating_cashflow_guidance,actual_eps_value_quarterly),pv13_hierarchy_min10_industry_3000_sector)` |

---

## 4. Phân Tích Nguyên Nhân Gốc Rễ (Root Cause Analysis)

### 1. Nguyên nhân kỹ thuật khiến trạng thái đợt chạy bị đánh dấu `FAILED`:
- **File bị ảnh hưởng**: `src/brain_research/graph/autonomous.py` (hàm `_route_after_persist`) và `src/brain_research/application/service.py` (hàm `_finalize_incomplete_graph`).
- **Mô tả chi tiết**:
  - Khi đợt chạy đạt giới hạn 20 thử nghiệm (`reconciled_simulations >= max_exps`), `_route_after_persist` trả về `END` để dừng LangGraph.
  - Tuy nhiên, `_route_after_persist` **chưa thực hiện chuyển đổi trạng thái** `state["status"]` từ `RunStatus.RUNNING` thành `RunStatus.COMPLETED_WITHOUT_SUBMISSION`.
  - Kết quả là `service.py` phát hiện đồ thị trả về kết quả nhưng trạng thái vẫn là `RUNNING`, buộc hệ thống phải kích hoạt cơ chế phòng vệ `_finalize_incomplete_graph` và ghi nhận mã lỗi `GRAPH_RETURNED_NON_TERMINAL`, dẫn đến trạng thái đợt chạy bị đánh dấu là `FAILED`.

### 2. Phân tích chất lượng nghiên cứu Alpha (Alpha Quality Bottlenecks):
- **Nhiễu tín hiệu tần số cao**: Các công thức ban đầu lạm dụng `zscore` trên dữ liệu báo cáo tài chính mà không áp dụng bộ lọc làm mượt thời gian (như `ts_decay_linear` hoặc `ts_mean`), làm tăng nhiễu và khiến Sharpe giảm sâu.
- **Biến động Sub-universe & Tập trung vốn**: Một số công thức đạt PnL tốt ($5.34M ở #15) nhưng bị từ chối do vi phạm kiểm tra `CONCENTRATED_WEIGHT` và `LOW_SUB_UNIVERSE_SHARPE`. Việc thiếu toán tử trung hòa chuẩn hóa làm tín hiệu tập trung vào cổ phiếu vốn hóa nhỏ.

---

## 5. Đề Xuất Giải Pháp & Sửa Lỗi (Actionable Prescriptions & Proposed Fixes)

### Fix 1: Khắc phục lỗi chuyển đổi trạng thái đồ thị (`GRAPH_RETURNED_NON_TERMINAL`)
Trong file `src/brain_research/graph/autonomous.py`, cập nhật hàm `_route_after_persist` để gán trạng thái `status` thành `RunStatus.COMPLETED_WITHOUT_SUBMISSION` trước khi kết thúc đồ thị khi đạt giới hạn thử nghiệm:

```python
# Cập nhật trong _route_after_persist (hoặc node kết thúc)
if exps_count >= max_exps or reconciled_simulations >= max_exps:
    state["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
    state["graph_status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
    return END
```

### Fix 2: Tăng cường làm mượt thời gian & Kiểm soát vòng quay (Turnover & Sub-universe Smoothing)
Trong prompt điều hướng sinh công thức Alpha (`alpha_agent.py` và `expression_agent`), bổ sung quy tắc cưỡng chế áp dụng toán tử thời gian `ts_decay_linear(..., 10)` hoặc `ts_mean(..., 20)` khi xử lý các trường dữ liệu báo cáo tài chính/Accruals, giúp giảm Turnover và nâng cao chỉ số Sharpe trên Sub-universe.

### Fix 3: Bọc bảo vệ mẫu số trong toán tử chia (Denominator Guarding)
Cưỡng chế việc bọc mẫu số khi dùng toán tử `divide(A, B)` thành `divide(A, max(abs(B), 0.001))` hoặc `divide(A, add(abs(B), 0.001))` để tránh mất ổn định tỷ số.
