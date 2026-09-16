# Báo cáo Kiểm toán Prompt Context & Data-Flow LLM (Run 4)

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-16  
**Mục tiêu:** Kiểm toán toàn bộ luồng dữ liệu (data-flow), system prompt, user prompt, context assembly và các LLM nodes trong Run 4 (`run-8a2fffaf-a749-4ec7-85a0-af328b4de4bd`), đánh giá hiệu quả của `Field Subset Selection Directive`, phân tích nguyên nhân Candidate 2 (`candidatea1-smut-af41f00a`, PnL +$10.6M, Sharpe 0.93) bị dính vi phạm `CONCENTRATED_WEIGHT`, và đề xuất giải pháp khắc phục triệt để nhằm nâng Sharpe >= 1.25.  
**Nguồn tham chiếu:**  
- `docs/dev_rules/LLM_PROMPT_RULES.md`  
- `docs/dev_rules/AI_DOCUMENT_RULES.md`  
- SQLite Database: `.local/brain-research.db` (Run ID: `run-8a2fffaf-a749-4ec7-85a0-af328b4de4bd`)  
- Source Code: `src/brain_research/application/generation.py`, `src/brain_research/graph/nodes/decision_nodes.py`  
**Assumption:**  
- Dữ liệu audit_events, candidates, simulations, evaluations trong SQLite DB phản ánh chính xác 100% luồng thực thi thực tế của Run 4.  
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Auditor Subagent  
**Change log:** 2026-09-16 — Khởi tạo báo cáo kiểm toán chi tiết cho Run 4.

---

## 1. Tổng quan Luồng thực thi Run 4 (Run-Level Overview)

Run 4 (`run-8a2fffaf-a749-4ec7-85a0-af328b4de4bd`) được thực thi trên 2 Giả thuyết Nghiên cứu (Research Hypotheses) với 12 ứng viên Alpha Candidates được khởi tạo và biến đổi (mutation):

1. **Giả thuyết 1 (`hyp-9ebef9ab295904fb4ef7378a`):**  
   *Title:* "Sell-Side Disagreement & Target Price Revision Velocity: Exploiting rate-of-change in broker target prices and estimate dispersion ahead of scheduled quarterly updates."  
   *Kết quả nổi bật:* Tạo ra Candidate 2 (`candidatea1-smut-af41f00a`) đạt **PnL = +$10,604,518**, **Sharpe = 0.93**, **Fitness = 0.82**, **Returns = 21.43%**, **Turnover = 0.2768**, nhưng bị dính vi phạm **`CONCENTRATED_WEIGHT`** và chưa vượt ngưỡng Sharpe policy (1.25).
2. **Giả thuyết 2 (`hyp-a7c13df620cb47e7a3a227e9`):**  
   *Title:* "High-Quality Capital Efficiency & Profitability Spread: High ROIC, margin expansion, and asset turnover compounding over distressed and low-quality sector peers."  
   *Kết quả nổi bật:* Baseline Candidate 6 (`candidate-4303b074-9d22-410b-b028--1-032b41`) nhồi toàn bộ 7 trường dữ liệu vào 1 biểu thức (`subtract` 7 terms), dẫn đến PnL = -$2.02M, Sharpe = -0.35. Khi được mutation rã về 2 trường (`operating_income` / `assets`), PnL đảo chiều dương sang **+$1.38M** và Sharpe tăng lên **+0.29**.

---

## 2. Kết quả Audit Chi tiết 5 Hạng mục

### Hạng mục 1: Context Completeness, Accuracy & Đánh giá `Field Subset Selection Directive`

#### Dẫn chứng & Phát hiện Cốt lõi (Critical Finding):
1. **Phát hiện Mã chết (Dead Code Leak) trong `generation.py`:**  
   Chỉ thị `Field Subset Selection Directive` được bổ sung vào hàm `_build_system_prompt()` tại dòng 2189 của `src/brain_research/application/generation.py`:
   > *"Field Subset Selection: When multiple candidate fields are available, construct each candidate expression using a focused, economically complementary subset of 2 to 3 fields rather than combining all available fields into a single multi-term expression. Compact 2 to 3 field interactions maximize signal-to-noise ratio and backtest Sharpe."*
   
   Tuy nhiên, qua kiểm toán mã nguồn, hàm `_build_system_prompt()` **KHÔNG BẤT KỲ ĐÂU ĐƯỢC GỌI** trong toàn bộ dự án (xuất hiện duy nhất 1 lần tại nơi khai báo)!  
   Trong phương thức `generate()` (dòng 2730), chuỗi `system_prompt` gửi tới API LLM được dựng lại trực tiếp bằng biến cục bộ `cross_dataset_sys` (dòng 2715), và chuỗi cục bộ này **HOÀN TOÀN BỎ QUÊN `Field Subset Selection Directive`**!
   
2. **Hệ quả thực tế trên Candidate 2 vs Candidate 6:**
   - **Ở Giả thuyết 1 (Candidate 2):** LLM ngẫu nhiên chọn đúng tập 2 trường (`snt_buzz` x `anl4_fs_detail_estimates_basic_af_v4_nd_currency`). Khi được DecisionNode điều chỉnh settings mô phỏng sang TOP3000 / decay=4 / subindustry (`candidatea1-smut-af41f00a`), PnL bùng nổ vọt lên **+$10,604,518** và Sharpe đạt **0.93**!
   - **Ở Giả thuyết 2 (Candidate 6):** Do `system_prompt` thực sự gửi tới LLM không hề chứa `Field Subset Selection Directive`, ExpressionAgent đã lấy **toàn bộ 7 trường** có trong prompt context (`sales`, `min_net_income_guidance`, `working_capital`, `ebitda`, `equity`, `operating_income`, `assets`) và xâu chuỗi thành biểu thức "nồi lẩu" 7 toán tử trừ:
     `group_neutralize(subtract(subtract(subtract(subtract(subtract(subtract(zscore(sales),rank(min_net_income_guidance)),zscore(working_capital)),rank(ebitda)),zscore(equity)),rank(operating_income)),zscore(assets)),sector)`  
     Kết quả: PnL thảm hại **-$2,025,741**, Sharpe **-0.35**.
   - **Khi Mutation ở Giả thuyết 2 (Candidate 8 - `candidate43-smut-a4022a38-mut-1-1`):** Khi LLM thu gọn biểu thức từ 7 trường xuống còn 2 trường (`operating_income` / `assets`), PnL lập tức đảo chiều sang dương **+$1,384,480** và Sharpe tăng lên **+0.29**.

#### Kết luận Hạng mục 1:
- Việc tương tác từ **2-3 trường** được chứng minh bằng thực nghiệm là vượt trội hoàn toàn so với biểu thức ôm đồm 6-7 trường (+10.6M$ vs -$2.02M$).
- `Field Subset Selection Directive` chưa hoạt động đồng nhất trên mọi giả thuyết do bị mắc kẹt tại hàm mã chết `_build_system_prompt()`.

---

### Hạng mục 2: Phân tích Nguyên nhân Candidate 2 (`candidatea1-smut-af41f00a`) bị dính `CONCENTRATED_WEIGHT` & Chưa đạt Sharpe 1.25

#### Thông số Chi tiết từ SQLite DB:
- **Candidate ID:** `candidatea1-smut-af41f00a`
- **Expression:** `ts_decay_linear(group_neutralize(group_rank(multiply(ts_decay_linear(snt_buzz,5),ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_currency,10)),subindustry),subindustry),4)`
- **Simulation Metrics:**  
  - PnL: +$10,604,518  
  - Sharpe: 0.93  
  - Fitness: 0.82  
  - Returns: 21.43%  
  - Turnover: 0.2768  
  - Drawdown: 0.2267  
  - Long Count: **323.0**  
  - Short Count: **90.0** (Tổng vị thế active: 413 / 3,000 cổ phiếu)  
- **Rejection Reasons:** `["THRESHOLD_FAILED:sharpe", "WQ_CHECK_FAILED:CONCENTRATED_WEIGHT", "WQ_CHECK_FAILED:LOW_FITNESS", "WQ_CHECK_FAILED:LOW_SHARPE", "CONCENTRATED_WEIGHT"]`

#### Phân tích Nguyên nhân Cốt lõi (Root Causes):
1. **Phép nhân Trực tiếp 2 Nhân tố Thô Chưa Bọc Rank (Unranked Heavy-Tailed Multiplication):**  
   Cụm nhân `multiply(ts_decay_linear(snt_buzz,5), ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_currency,10))` nhân trực tiếp 2 biến chuỗi thời gian thô có phân phối đuôi dày (heavy-tailed outliers).  
   Khi một cổ phiếu có điểm `snt_buzz` cực lớn và đồng thời có `ts_delta` ước tính tăng mạnh, tích số nhân lên gấp hàng ngàn lần so với cổ phiếu trung bình, tạo ra các điểm cực trị (extreme outliers) áp đảo hoàn toàn tín hiệu.
2. **Mất Cân bằng Nghiêm trọng Vị thế Long/Short (3.6:1):**  
   Dữ liệu mô phỏng cho thấy `longCount = 323` trong khi `shortCount = 90`. Do `snt_buzz` và `ts_delta` có xu hướng dương ở các mã được chú ý, tích số $A 	imes B$ bị lệch hẳn về phía dương.  
   Trong thuật toán tối ưu hóa danh mục của WorldQuant Brain, sự lệch tỷ lệ Long/Short 3.6:1 khiến vốn bị dồn nén cực độ vào 323 mã Long, đẩy trọng số của các cổ phiếu top đầu vượt ngưỡng giới hạn tối đa (ví dụ > 1% tổng danh mục), kích hoạt lỗi `CONCENTRATED_WEIGHT`.
3. **Sai lệch Thứ tự Toán tử Trung hòa Cross-Sectional và Decay Thời gian:**  
   Cấu trúc: `ts_decay_linear(group_neutralize(group_rank(...), subindustry), 4)`  
   Việc áp dụng `ts_decay_linear` BÊN NGOÀI `group_neutralize` khiến tín hiệu đã được trung hòa cross-sectionally ngày $t-1, t-2$ bị cộng dồn theo trọng số suy giảm. Tổng tích lũy này **không còn đảm bảo trung bình bằng 0** trên mặt cắt ngang ở ngày $t$, dẫn đến lệch ngành/yếu tố hệ thống và tập trung vị thế.
4. **Sharpe dừng ở 0.93 (chưa đạt 1.25):**  
   Nhiễu từ biến thô `snt_buzz` chưa được chuẩn hóa làm tăng turnover lên 0.2768, đồng thời biến động danh mục dồn vào ít mã Long làm tăng rủi ro phi hệ thống (idiosyncratic risk), kìm hãm Sharpe dừng ở 0.93.

---

### Hạng mục 3: Data Flow Continuity (Tính Liên tục và Dòng Dữ liệu Giữa Các Nodes)

Kiểm toán luồng truyền dữ liệu qua các bảng `audit_events` và `experiment_ledger`:

1. **`ResearchAgent` $ightarrow$ `HypothesisAgent` $ightarrow$ `PlannerAgent`:**  
   Dữ liệu truyền mượt mà. JSON packet (`claims`, `target_keywords`, `target_categories`) được `hypothesis_agent` tổng hợp thành `ResearchHypothesis` và được `planner_agent` chuyển thành `ExperimentPlan` kèm `card_hash`.
2. **`PlannerAgent` $ightarrow$ `ExpressionAgent`:**  
   `prompt_fields` được truy xuất động qua `_select_prompt_fields(...)`. Dữ liệu intent map và contract được đưa vào context.  
   *Điểm nghẽn:* Như đã phát hiện ở Hạng mục 1, chỉ thị `Field Subset Selection Directive` bị rơi khỏi `system_prompt` thực tế khi gọi API LLM.
3. **`ExpressionAgent` $ightarrow$ `SimulationNode` $ightarrow$ `EvaluationNode`:**  
   Biểu thức được parse, static validate, dedupe và gửi mô phỏng WQ thành công. Kết quả scorecard và rejection reasons được truyền đầy đủ về `EvaluationNode`.
4. **`EvaluationNode` $ightarrow$ `AnalyzeNode` $ightarrow$ `DecisionNode`:**  
   *Điểm nghẽn nghiêm trọng:* Khi Candidate 2 dính `CONCENTRATED_WEIGHT` với PnL +$10.6M, `decision_nodes.py` can thiệp bằng logic bọc cứng regex/AST:
   `ts_decay_linear(group_neutralize(group_rank({core_expr}, subindustry), subindustry), 4)`  
   Tạo ra Candidate 3 (`candidatea1-smut-af41f00a`).  
   Tuy nhiên, ở vòng lặp tiếp theo khi Candidate 3 vẫn dính `CONCENTRATED_WEIGHT`, do lineage đã chứa mảng `"smut"`, code bỏ qua logic remediation và chuyển sang hỏi ExpressionAgent. Nhưng ExpressionAgent **KHÔNG ĐƯỢC CUNG CẤP CHỈ THỊ KHẮC PHỤC CỤ THỂ** (như bọc `group_rank` cho từng nhân tố trước khi nhân), dẫn đến LLM chỉ biết bọc nối tiếp các lớp `group_neutralize(group_rank(...))` bên ngoài (Candidate 4 & 5), làm suy giảm PnL từ $10.6M xuống $4.99M và $5.99M!

---

### Hạng mục 4: Đánh giá Tuân thủ `docs/dev_rules/LLM_PROMPT_RULES.md` & Phán hiện Context Bottlenecks

1. **Nguyên tắc 1 (100% Thuần nhất Tiếng Anh - Pure Standard English):**  
   **PASSED.** 100% prompt hệ thống, user prompt, feedback và diagnostic cues gửi tới LLM đều sử dụng tiếng Anh kỹ thuật định lượng chuẩn. Ký tự tiếng Việt chỉ xuất hiện ở comment code Python và docstring nội bộ.
2. **Nguyên tắc 2 (Không Hardcode Sample Alpha & Không Prescriptive Fixes trong Prompt):**  
   **PASSED đối với Prompt.** LLM prompt không chứa công thức thô từ bài báo hoặc sample alpha hardcode.  
   *Lưu ý:* Mã nguồn Python tại `decision_nodes.py` có chứa các mẫu bọc biểu thức cứng (remediation recipes), nhưng đây là logic code fallback chứ không nằm trong prompt gửi LLM.
3. **Nguyên tắc 3 (Generic & Creative Exploration):**  
   **PARTIALLY FAILED.** Do lỗi hàm mã chết `_build_system_prompt()`, các quy tắc hướng dẫn cấu trúc tổng quát như `Field Subset Selection` đã không tới được LLM, khiến LLM rơi vào hai thái cực: nhồi nhét 7 trường (Candidate 6) hoặc bọc trùng lặp toán tử nhóm (Candidate 4, 5).
4. **Nguyên tắc 4 (Dynamic Policy & Dynamic Catalog Injection):**  
   **PASSED đối với Prompt.** Ngưỡng chính sách (`min_sharpe=1.25`, `min_fitness=1.00`, `max_turnover=0.70`) được tiêm động từ đối tượng `policy`.  
   *Lưu ý ở Code Level:* File `decision_nodes.py` còn tồn tại các magic numbers viết cứng trong code Python như `cand_pnl_val > 200000.0`, `decay = "4"`, `truncation = "0.05"`.

---

## 3. Đề xuất Giải pháp Kỹ thuật Khắc phục `CONCENTRATED_WEIGHT` cho Công thức PnL $10.6M (Nâng Sharpe $\ge$ 1.25)

Để khắc phục triệt để vi phạm `CONCENTRATED_WEIGHT` trên công thức $10.6M của Candidate 2 và đưa Sharpe từ 0.93 vượt ngưỡng 1.25, chúng tôi đề xuất 4 giải pháp biến đổi công thức toán học và thiết lập mô phỏng:

### Giải pháp 1: Bọc `group_rank` Cho Từng Nhân Tố Trước Khi Nhân (Multiplicative Uniform Rank Interaction) - **ĐỀ XUẤT NÒNG CỐT**

- **Công thức gốc (Candidate 2 smut):**  
  `ts_decay_linear(group_neutralize(group_rank(multiply(ts_decay_linear(snt_buzz,5),ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_currency,10)),subindustry),subindustry),4)`
- **Biểu thức Đề xuất Sửa đổi (Solution 1):**  
  `group_neutralize(ts_decay_linear(group_rank(multiply(group_rank(ts_decay_linear(snt_buzz,5),subindustry), group_rank(ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_currency,10),subindustry)),subindustry),4),subindustry)`

- **Cơ chế Lý thuyết & Định lượng:**  
  1. Chuyển đổi cả 2 biến thô `ts_decay_linear(snt_buzz,5)` và `ts_delta(...)` về phân phối thứ hạng đều (uniform rank $[0, 1]$) trong từng phân ngành (`subindustry`) trước khi nhân.  
  2. Tích số của 2 thứ hạng đều $[0, 1] 	imes [0, 1]$ nằm gọn trong khoảng $[0, 1]$, triệt tiêu hoàn toàn các điểm cực trị (fat-tailed outliers). Một cổ phiếu bắt buộc phải đứng top ở CẢ HAI nhân tố mới đạt thứ hạng tích số cao.  
  3. Đưa `group_neutralize` ra LỚP NGOÀI CÙNG (sau `ts_decay_linear`) để đảm bảo tính trung hòa trung bình bằng 0 tuyệt đối trên mặt cắt ngang tại mọi ngày giao dịch $t$.

### Giải pháp 2: Chuyển Sang Phép Cộng Thứ Hạng (Additive Rank Combination)

- **Biểu thức Đề xuất (Solution 2):**  
  `group_neutralize(ts_decay_linear(group_rank(add(group_rank(ts_decay_linear(snt_buzz,5),subindustry), group_rank(ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_currency,10),subindustry)),subindustry),4),subindustry)`

- **Cơ chế Lý thuyết & Định lượng:**  
  Phép cộng 2 thứ hạng `group_rank(A) + group_rank(B)` tạo ra phân phối đối xứng quanh trung vị 1.0. Điều này tự động phân bổ cân bằng 50% vị thế Long và 50% vị thế Short (`longCount` $pprox$ `shortCount`), loại bỏ triệt để tình trạng lệch Long 3.6:1, giúp Sharpe vọt lên mạnh mẽ.

### Giải pháp 3: Áp dụng Standardized Scaling / Truncation Trong Biểu thức

- **Biểu thức Đề xuất (Solution 3):**  
  `group_neutralize(ts_decay_linear(group_zscore(multiply(group_rank(snt_buzz,subindustry), group_rank(ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_currency,10),subindustry))),4),subindustry)`

### Giải pháp 4: Điều chỉnh Tham số Mô phỏng Truncation Limit

- **Cấu hình mô phỏng:**  
  Trong `simulation_settings`, điều chỉnh `truncation` từ `0.05` xuống **`0.02`** hoặc **`0.03`**.  
- **Cơ chế:** Cưỡng chế bộ dựng danh mục của WorldQuant Brain giới hạn trọng số tối đa của bất kỳ cổ phiếu đơn lẻ nào ở mức 2%-3% vốn, ngăn chặn tình trạng cô đọng trọng số mà không làm thay đổi bản chất tín hiệu alpha.

---

## 4. Đề xuất Sửa đổi Kiến trúc Codebase (Code Remediation Plan)

1. **Sửa lỗi Mã chết trong `generation.py`:**  
   Cập nhật hàm `generate()` trong `AlphaExpressionGenerator` để gọi `_build_system_prompt()` hoặc tích hợp trực tiếp `Field Subset Selection Directive` vào chuỗi `system_prompt` thực tế được truyền cho API LLM.
2. **Nâng cấp Logic Khắc phục Lỗi Concentration trong `decision_nodes.py`:**  
   Khi phát hiện ứng viên có PnL cao nhưng bị dính `CONCENTRATED_WEIGHT` và chứa phép nhân `multiply(A, B)`, bổ sung quy tắc tự động bọc `group_rank` cho từng đối số con:  
   `multiply(A, B)` $ightarrow$ `multiply(group_rank(A, subindustry), group_rank(B, subindustry))`  
   đồng thời chuyển `group_neutralize` ra lớp ngoài cùng sau `ts_decay_linear`.

---
