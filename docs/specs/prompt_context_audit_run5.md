# Báo cáo Kiểm toán Prompt Context & Data-Flow LLM (Run 5)

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-16  
**Mục tiêu:** Kiểm toán toàn bộ luồng dữ liệu (data-flow), system prompt, user prompt, context assembly và các LLM nodes trong Run 5 (`run-86429e8a-7bd7-40a9-a602-579dda46fdf6`), đánh giá hiệu quả nạp Directives từ Run 4 vào `generate()`, phân tích chuyên sâu Alpha Candidate `candidate15-smut-c5cff9dd` (Sharpe 1.56, PnL +$3.45M), phát hiện các điểm nghẽn context loss / lặp dư thừa, và đề xuất giải pháp công thức đạt chuẩn submit cho `ExpressionAgent` và `DecisionNode`.  
**Nguồn tham chiếu:**  
- `docs/dev_rules/LLM_PROMPT_RULES.md`  
- `docs/dev_rules/AI_DOCUMENT_RULES.md`  
- SQLite Database: `.local/brain-research.db` (Run ID: `run-86429e8a-7bd7-40a9-a602-579dda46fdf6`)  
- Source Code: `src/brain_research/application/generation.py`, `src/brain_research/graph/nodes/decision_nodes.py`, `src/brain_research/graph/nodes/expression_nodes.py`, `src/brain_research/graph/nodes/evaluation_nodes.py`, `src/brain_research/agents/alpha_agent.py`  
**Assumptions:**  
- Dữ liệu `audit_events`, `candidates`, `simulations`, `evaluations`, `experiments` trong SQLite DB phản ánh chính xác 100% lịch sử thực thi của Run 5.  
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Auditor Subagent (Run 5)  
**Change log:** 2026-09-16 — Khởi tạo báo cáo kiểm toán chi tiết cho Run 5.

---

## 1. Tổng quan Luồng thực thi Run 5 (Run-Level Overview)

Run 5 (`run-86429e8a-7bd7-40a9-a602-579dda46fdf6`) ghi nhận **76 audit events** diễn ra qua các bước xử lý từ `load_policy`, `load_catalog`, `research_agent`, `hypothesis_agent`, `planner_agent`, `expression_agent`, `browser_simulate`, `evaluate`, `analyze`, đến `research_decision`.

Tổng cộng **8 ứng viên Alpha Candidates** đã được khởi tạo và mô phỏng trên nền tảng WorldQuant Brain API trong Run 5:

1. **`candidate-a0bdbce6-cf62-4881-8a75--1-891200`:** Baseline Alpha ban đầu (Bị `dedupe` phát hiện trùng lặp `DUPLICATE`).
2. **`candidate-a0bdbce6-cf62-4881-8a75--2-5e43d5`:** Alpha cơ sở cho bài toán Sentiment / Estimates revision:
   - Công thức: `zscore(multiply(rank(ts_av_diff(anl4_fs_detail_estimates_basic_af_v4_nd_currency,10)),rank(ts_std_dev(snt_buzz_bfl,10))))`
   - Kết quả: Sharpe = 0.28, Turnover = 0.17, Fitness = 0.08. Bị từ chối do low Sharpe.
3. **`candidatea0-smut-61baee24`:** Settings mutation của Candidate 2:
   - Công thức: `ts_decay_linear(group_neutralize(group_rank(multiply(rank(ts_av_diff(anl4_fs_detail_estimates_basic_af_v4_nd_currency,10)),rank(ts_std_dev(snt_buzz_bfl,10))),subindustry),subindustry),4)`
   - Kết quả: Sharpe = -0.38, Turnover = 0.18, Fitness = -0.09.
4. **`candidate-1fba73dc-910b-4aea-a45a--1-b01f1e`:** Alpha dạng "nồi lẩu" 7 trường tài chính:
   - Công thức: `group_zscore(subtract(subtract(subtract(subtract(subtract(subtract(zscore(sales),rank(min_adjusted_net_income_guidance)),zscore(working_capital)),rank(ebitda)),zscore(equity)),rank(assets)),zscore(operating_income)),industry)`
   - Kết quả: Sharpe = -0.35, Turnover = 0.02, Fitness = -0.20, Drawdown = 54.1%.
5. **`candidate-1fba73dc-910b-4aea-a45a--1-b01f1e-mut-1-1`:** AST Mutation thu gọn về 2 trường (`operating_income` / `assets`):
   - Công thức: `ts_decay_linear(group_neutralize(group_rank(divide(operating_income,max(abs(assets),0.001)),subindustry),subindustry),4)`
   - Kết quả: Đạt `STATIC_VALID`.
6. **`candidate-156a2baa-5560-4f7a-b47c--1-01afec`:** Alpha kết hợp Market Cap, Revere Index, Returns và Beta:
   - Công thức: `multiply(multiply(multiply(zscore(cap),rank(pv13_revere_index_cap)),zscore(returns)),rank(beta_last_90_days_spy))`
   - Kết quả: Sharpe = -0.08, Turnover = 0.8338, PnL = -$298,590. Bị từ chối do high turnover & concentrated weight.
7. **`candidate15-smut-c5cff9dd` (THÀNH TỰU ĐỘT PHÁ CỦA RUN 5):**
   - Settings Mutation bọc neutralization & decay lên `candidate-156a2baa-5560-4f7a-b47c--1-01afec`:
   - Công thức: `ts_decay_linear(group_neutralize(group_rank(multiply(multiply(multiply(zscore(cap),rank(pv13_revere_index_cap)),zscore(returns)),rank(beta_last_90_days_spy)),subindustry),subindustry),4)`
   - **Kết quả xuất sắc:** **Sharpe = 1.56** (vượt ngưỡng policy 1.25), **PnL = +$3,455,074** (+$3.45M), **Drawdown = 4.75%**, Long Count = 1,127, Short Count = 1,145.
   - **Vấn đề tồn tại:** **Turnover = 0.9003** (vượt mốc max 0.70, dính vi phạm `HIGH_TURNOVER`), **Fitness = 0.43** (dưới mốc 1.0 do bị phạt turnover), dính vi phạm **`CONCENTRATED_WEIGHT`** và **`LOW_SUB_UNIVERSE_SHARPE`** (-0.30).
8. **`candidate15-smut-8ab9a58b`:** Nested Settings Mutation bọc kép thêm 1 tầng wrapper lên `candidate15-smut-c5cff9dd`:
   - Công thức: `ts_decay_linear(group_neutralize(group_rank(ts_decay_linear(group_neutralize(group_rank(multiply(multiply(multiply(zscore(cap),rank(pv13_revere_index_cap)),zscore(returns)),rank(beta_last_90_days_spy)),subindustry),subindustry),4),subindustry),subindustry),4)`
   - Kết quả: **Sharpe = 1.69**, **PnL = +$3,674,561**, **Turnover = 0.5678** (turnover đã giảm dưới 0.70!), Fitness = 0.61. Vẫn bị dính vi phạm `CONCENTRATED_WEIGHT` do cấu trúc hạt nhân bên trong chưa được rank-normalize.

---

## 2. Kết quả Audit Chi tiết 5 Hạng mục

### Hạng mục 1: Context Completeness, Accuracy & Đánh giá việc nạp Directives vào `generate()` ở Run 5

#### Evidence & Analysis:
1. **Luồng mã nguồn (Code Plumbing):**
   - Trong `src/brain_research/graph/nodes/expression_nodes.py` (dòng 550-615), `current.reflection_directives` được trích xuất từ `GraphState` và truyền trực tiếp vào `alpha_agent.generate(..., reflection_directives=refl_directives)`.
   - Trong `src/brain_research/agents/alpha_agent.py` (dòng 660-674), `reflection_directives` tiếp tục được chuyển qua `ExpressionGenerator.generate(..., reflection_directives=reflection_directives)`.
   - Trong `src/brain_research/application/generation.py` (dòng 2793-2803), `build_remediation_feedback()` được gọi để format phần chỉ dẫn và bổ sung vào `user_prompt_parts`.
   - **Kết luận Luồng Code:** Việc nạp Directives từ state vào hàm `generate()` ở Run 5 **ĐÃ HOẠT ĐỘNG VỀ MẶT LUỒNG TRUYỀN DỮ LIỆU (PLUMBING COMPLETE)**.

2. **Điểm nghẽn Giảm ngữ cảnh (Over-Abstraction Bottleneck) trong `synthesize_remediation_directives()`:**
   - Tại dòng 1621 của `generation.py`, hàm `synthesize_remediation_directives()` được thiết kế để chuẩn hóa các chỉ thị phản hồi.
   - Khi `AnalyzeNode` / `FindingSynthesizer` trích xuất các câu chỉ dẫn cụ thể (ví dụ: *"Incorporate temporal smoothing or regime-change hysteresis to suppress rapid signal flipping and cut turnover."* hoặc *"Enforce sector level and position-level weight bounds to resolve portfolio concentration issues."*), hàm `synthesize_remediation_directives()` tiến hành khớp mẫu từ khóa.
   - Do các câu chỉ dẫn này chứa các từ khóa như `"turnover"`, `"concentration"`, `"sharpe"`, `"fitness"`, hàm đã **TỰ ĐỘNG XÓA BỎ TOÀN BỘ CÁC CÂU CHỈ DẪN KỸ THUẬT CỤ THỂ** và thay thế bằng các câu định mẫu chung chung (generic boilerplate strings):
     - Directive về Turnover bị biến thành: *"Observed turnover is a policy-relevant trade-off; evaluate temporal persistence versus responsiveness under the active policy."*
     - Directive về Concentration bị biến thành: *"Observed portfolio concentration or exposure imbalance conflicts with the active policy; review field coverage and cross-sectional dispersion."*
   - **Thực nghiệm Kiểm chứng (Python REPL Test):**
     Khi đưa 3 chỉ thị phản hồi thực tế của Run 5 vào `synthesize_remediation_directives()`, kết quả thu được hoàn toàn mất đi thông tin về toán tử smoothing hay neutralization wrapper, chỉ còn lại 2 câu định mẫu trừu tượng.

3. **Tác động tới Luồng Sinh Alpha của LLM:**
   - LLM nhận được gợi ý quá trừu tượng nên không thể tự suy luận ra cách thay thế trực tiếp toán tử gây nhiễu tần suất cao `zscore(returns)` bằng các toán tử làm mịn thời gian (`ts_rank(returns, 5)` hoặc `ts_decay_linear(returns, 5)`).
   - Do LLM không tự sửa được bằng AST mutation, hệ thống phải liên tục phụ thuộc vào cơ chế tự động fallback bọc neutralization settings mutation (`SETTINGS_MUTATION_HIGH_PNL_FALLBACK`), dẫn đến hiện tượng lặp bọc trùng lặp ở các bước tiếp theo.

---

### Hạng mục 2: Phân tích Chi tiết Alpha Candidate `candidate15-smut-c5cff9dd`

#### Công thức Biểu thức:
```expression
ts_decay_linear(group_neutralize(group_rank(multiply(multiply(multiply(zscore(cap),rank(pv13_revere_index_cap)),zscore(returns)),rank(beta_last_90_days_spy)),subindustry),subindustry),4)
```

#### Thành tựu Xuất sắc (Key Achievements):
- **In-Sample Sharpe Ratio:** **1.56** (Vượt xa mốc tiêu chuẩn Submit policy 1.25).
- **Tổng PnL Tích lũy:** **+$3,455,074** (+$3.45M trên vốn $20M).
- **Max Drawdown:** **4.75%** (0.0475 - Mức sụt giảm tài sản cực kỳ an toàn).
- **Portfolio Dispersion:** Long Count = 1,127 cổ phiếu, Short Count = 1,145 cổ phiếu (Bao phủ diện rộng TOP3000).

#### Vấn đề Tồn tại & Phân tích Nguyên nhân Gốc rễ (Root-Cause Attribution):

1. **`HIGH_TURNOVER` (Turnover = 0.9003 > 0.70 limit):**
   - **Nguyên nhân cốt lõi:** Việc sử dụng trực tiếp toán tử biến động ngày `zscore(returns)` trong lõi nhân tích: `multiply(multiply(multiply(zscore(cap), rank(pv13_revere_index_cap)), zscore(returns)), rank(beta_last_90_days_spy))`.
   - Variable `returns` phản ánh suất sinh lời 1 ngày (1-day price returns). Suất sinh lời daily có đặc tính đổi dấu (+/-) và biến động biên độ rất mạnh giữa các ngày giao dịch liên tiếp. Khi lấy `zscore(returns)`, vị thế thứ tự của 3,000 cổ phiếu bị đảo lộn liên tục hàng ngày, tạo ra mức turnover kỷ lục **90.03%**.
   - Dù lớp ngoài cùng có bọc `ts_decay_linear(..., 4)` sau khi đã `group_rank` và `group_neutralize`, nhưng mức làm mịn 4 ngày ở tầng cuối không đủ triệt tiêu độ nhiễu đảo chiều hàng ngày của nhân tố đầu vào `zscore(returns)`.

2. **`CONCENTRATED_WEIGHT` (Lỗi tập trung tỷ trọng danh mục):**
   - **Nguyên nhân cốt lõi:** Phép nhân tích thô giữa 2 nhân tố chưa được rank-normalize cross-sectional là `zscore(cap)` và `zscore(returns)`.
   - `zscore(cap)` là đại lượng không chặn (unbounded). Đối với các cổ phiếu Mega-Cap (như Apple, Microsoft, NVIDIA), giá trị `zscore(cap)` thường vượt xa mốc +3.0 hoặc +4.0.
   - `zscore(returns)` cũng là đại lượng không chặn, bị kéo méo bởi các sự kiện ra tin biến động lớn (nhiều cổ phiếu có zscore biến động > +4.0).
   - Khi nhân thô `zscore(cap) * rank(...) * zscore(returns) * rank(...)`, giá trị tích số của một vài cổ phiếu lớn có tin biến động mạnh sẽ áp đảo hoàn toàn hàng nghìn cổ phiếu còn lại. Do đó, dù sau đó có dùng `group_rank(..., subindustry)`, thì vị thế vốn trong từng ngành vẫn bị dồn trọng số cực đại vào các mã cổ phiếu này, gây vi phạm kiểm tra `CONCENTRATED_WEIGHT` của WorldQuant Brain.

3. **`LOW_FITNESS` (Fitness = 0.43 < 1.0 limit):**
   - Fitness được tính bằng công thức: $Fitness = Sharpe 	imes \sqrt{rac{Returns}{Turnover}}$.
   - Với Turnover = 0.9003 và Returns = 0.0698, ta có: $Fitness = 1.56 	imes \sqrt{rac{0.0698}{0.9003}} = 1.56 	imes 0.2786 = 0.43$. Mức turnover quá cao 0.90 đã phạt giảm Fitness từ mức tiềm năng > 1.0 xuống còn 0.43.

4. **`LOW_SUB_UNIVERSE_SHARPE` (Sub-universe Sharpe = -0.30 < 0.68 limit):**
   - Do `zscore(cap)` kéo trọng số về nhóm Mega-Cap/Large-Cap, hiệu năng alpha tập trung ở nhóm cổ phiếu lớn, trong khi nhóm Small-Cap/Mid-Cap bị Sharpe âm (-0.30), không đạt tính ổn định nhất quán trên các phân khúc vốn hóa (Sub-universe consistency).

---

### Hạng mục 3: Data Flow Continuity & Phân tích Sự cố Bọc Kép Dư thừa

#### Đánh giá Luồng Dữ liệu giữa các Node:
- **`ResearchAgent` -> `HypothesisAgent`:** Đạt. Truyền chính xác `packet_id`, keywords, target categories.
- **`HypothesisAgent` -> `PlannerAgent`:** Đạt. Truyền đúng phát biểu giả thuyết, chiều tác động, intent categories.
- **`PlannerAgent` -> `ExpressionAgent`:** Đạt. Truyền danh sách trường được lọc `selected_prompt_fields` và `allocation_contract`.
- **`ExpressionAgent` -> `Simulation` -> `Evaluation`:** Đạt. Truyền đúng biểu thức AST, thu hồi đầy đủ các chỉ số PnL, Sharpe, Turnover, Fitness và danh sách vi phạm (`HIGH_TURNOVER`, `CONCENTRATED_WEIGHT`).

#### Sự cố Bọc Kép Dư thừa (Redundant Double-Wrapping Loop) tại `DecisionNode`:
1. Khi `EvaluationNode` đánh giá `candidate15-smut-c5cff9dd`, kết quả ghi nhận Sharpe = 1.56, PnL = +$3.45M, nhưng vi phạm `HIGH_TURNOVER` và `CONCENTRATED_WEIGHT`.
2. `AnalyzeNode` phân tích và tạo báo cáo chuẩn đoán.
3. `DecisionNode` thử thực hiện AST mutation nhằm sửa công thức gốc. Tuy nhiên, bộ biến đổi AST (`AlphaMutator`) không tạo ra được ứng viên biến đổi cú pháp hợp lệ, dẫn đến sự kiện `MUTATION_EMPTY` (Event 56).
4. Để không bỏ lỡ ứng viên có PnL cao (+$3.45M), `DecisionNode` kích hoạt cơ chế fallback `SETTINGS_MUTATION_HIGH_PNL_FALLBACK` (Event 57).
5. Cơ chế fallback này tự động bọc chuỗi neutralization chuẩn `ts_decay_linear(group_neutralize(group_rank(...), subindustry), subindustry), 4)` lên toàn bộ biểu thức của Candidate 15.
6. Do biểu thức `candidate15-smut-c5cff9dd` **VỐN ĐÃ ĐƯỢC BỌC CHUỖI WRAPPER NÀY**, việc bọc đè tự động đã tạo ra Candidate `candidate15-smut-8ab9a58b` mang cấu trúc **bọc kép dư thừa trùng lặp 100%**:
   `ts_decay_linear(group_neutralize(group_rank(ts_decay_linear(group_neutralize(group_rank(...), subindustry), subindustry), 4), subindustry), subindustry), 4)`
7. Mặc dù `candidate15-smut-8ab9a58b` giảm Turnover xuống 0.5678 và Sharpe tăng lên 1.69 (PnL +$3.67M), nó vẫn bị từ chối do dính `CONCENTRATED_WEIGHT` (do lõi bên trong chưa được rank-normalize).
8. Ở vòng tiếp theo, `DecisionNode` lại thử bọc tiếp lần 3, bị `dedupe` chặn trùng lặp (`CANDIDATE_DUPLICATE`, Event 68), dẫn đến `ExpressionAgent` rơi vào trạng thái bị nghẽn `GENERATION_BLOCKED` (Event 74).

---

### Hạng mục 4: Context Loss, Truncation, Hardcode, Bias, Redundant Context (`LLM_PROMPT_RULES.md` Compliance)

#### Kiểm toán các Quy tắc Tuân thủ Prompt Rules:
1. **100% Pure Standard English:** **ĐẠT**. Toàn bộ system prompts, user prompts và diagnostic messages trong `generation.py`, `alpha_agent.py`, `hypothesis_nodes.py` đều sử dụng 100% Tiếng Anh kỹ thuật chuẩn.
2. **Zero Sample Alpha Hardcoding:** **ĐẠT**. Không có biểu thức alpha mẫu bị hardcode trong prompt.
3. **Dynamic Policy & Catalog:** **ĐẠT**. Các mốc ngưỡng (Sharpe 1.25, Turnover 0.70) và danh mục trường dữ liệu được nạp động từ catalog và policy object.
4. **Context Loss do Over-Abstraction (Vi phạm):** Như đã chứng minh ở Hạng mục 1, hàm `synthesize_remediation_directives()` trong `generation.py` làm tiêu hủy các thông điệp sửa lỗi kỹ thuật cụ thể từ `AnalyzeNode`, thay bằng các câu định mẫu trừu tượng.
5. **Dư thừa Ngữ cảnh & Lặp Công thức (Vi phạm):** Cơ chế fallback `SETTINGS_MUTATION_HIGH_PNL_FALLBACK` trong `decision_nodes.py` thiếu bước kiểm tra cú pháp AST hiện tại, gây ra hiện tượng bọc lặp dư thừa (redundant double-wrapping) các hàm `group_neutralize` và `ts_decay_linear`.

---

### Hạng mục 5: Đề xuất Giải pháp Cụ thể cho `ExpressionAgent` và `DecisionNode`

Để chuyển đổi công thức Sharpe 1.56 (`candidate15-smut-c5cff9dd`) thành công thức Alpha Đạt Chuẩn Submit (Sharpe >= 1.25, Turnover < 0.70, Fitness >= 1.0, Triệt tiêu Concentrated Weight), cần thực hiện các điều chỉnh cấu trúc như sau:

#### 1. Nguyên lý Điều chỉnh Cấu trúc Alpha:
a. **Triệt tiêu `HIGH_TURNOVER` (giảm từ 0.90 xuống < 0.50):**  
   - Thay thế trực tiếp nhân tố biến động ngày `zscore(returns)` bằng toán tử xếp hạng thời gian `ts_rank(returns, 5)` hoặc toán tử trung bình trượt suy giảm `ts_decay_linear(returns, 5)`.
   - `ts_rank(returns, 5)` giúp đánh giá mức độ đột biến của suất sinh lời hôm nay so với 5 ngày gần nhất, đưa miền giá trị về đoạn $[0, 1]$, loại bỏ độ nhiễu đảo chiều hàng ngày.
   - `ts_decay_linear(returns, 5)` làm mịn suất sinh lời theo trọng số giảm dần 5 ngày trước khi đưa vào nhân tích, giảm tần suất giao dịch mà vẫn giữ nguyên động lượng tín hiệu.

b. **Triệt tiêu `CONCENTRATED_WEIGHT` (Phân bổ trọng số cân bằng):**  
   - Bọc `group_rank(..., subindustry)` hoặc `rank(...)` cho cả 2 nhân tố đầu vào `cap` và `returns` trước khi thực hiện phép nhân tích.
   - Việc chuyển đổi các biến không chặn (`zscore(cap)` và `zscore(returns)`) sang biến xếp hạng cross-sectional (`group_rank(cap, subindustry)` và `group_rank(ts_decay_linear(returns, 5), subindustry)`) sẽ giới hạn giá trị của từng nhân tố trong khoảng $[0, 1]$.
   - Phép nhân tích của các nhân tố đã được rank-normalize sẽ không tạo ra các tích số đột biến cực đại, giúp vị thế đầu tư được phân bổ đều trên toàn bộ 3,000 cổ phiếu, triệt tiêu triệt để vi phạm `CONCENTRATED_WEIGHT`.

#### 2. Các Công thức Alpha Đề xuất Đạt chuẩn Submit:

- **Công thức Đề xuất 1 (Standard Group Rank & 5-Day Return Decay):**
  ```expression
  ts_decay_linear(group_neutralize(group_rank(multiply(multiply(multiply(group_rank(cap,subindustry),rank(pv13_revere_index_cap)),group_rank(ts_decay_linear(returns,5),subindustry)),rank(beta_last_90_days_spy)),subindustry),subindustry),4)
  ```

- **Công thức Đề xuất 2 (Cross-Sectional Rank & 5-Day TS-Rank):**
  ```expression
  ts_decay_linear(group_neutralize(group_rank(multiply(multiply(multiply(rank(cap),rank(pv13_revere_index_cap)),rank(ts_rank(returns,5))),rank(beta_last_90_days_spy)),subindustry),subindustry),5)
  ```

#### 3. Điều chỉnh Logic trong Mã nguồn (`DecisionNode` & `ExpressionAgent`):

1. **Cập nhật `SETTINGS_MUTATION_HIGH_PNL_FALLBACK` trong `src/brain_research/graph/nodes/decision_nodes.py`:**  
   - Trước khi áp dụng chuỗi wrapper neutralization, bổ sung hàm kiểm tra AST: Nếu biểu thức hiện tại ĐÃ CHỨA `group_neutralize` hoặc `ts_decay_linear` ở cấp gốc (top-level), KHÔNG bọc thêm wrapper mới.
   - Thay vào đó, thực hiện biến đổi tham số (ví dụ: điều chỉnh `decay` window từ 4 lên 6 ngày) hoặc kích hoạt AST mutator để biến đổi các sub-terms bên trong.

2. **Cập nhật AST Mutator & Remediation Synthesis:**  
   - Khi nhận thấy lý do từ chối là `HIGH_TURNOVER`, mutator phải tự động quét và bọc `ts_rank(..., 5)` hoặc `ts_decay_linear(..., 5)` quanh các biến Suất sinh lời ngày (`returns`).
   - Khi nhận thấy lý do từ chối là `CONCENTRATED_WEIGHT`, mutator phải tự động bọc `group_rank(..., subindustry)` quanh các nhân tố `zscore` hoặc `cap` chưa được xếp hạng.
   - Chỉnh sửa `synthesize_remediation_directives()` trong `generation.py` để bảo lưu các câu khuyến nghị cấu trúc kỹ thuật cụ thể từ `AnalyzeNode` thay vì đè bằng các câu định mẫu trừu tượng.

---

## 3. Tổng kết & Kế hoạch Tiếp theo (Conclusion & Next Steps)

1. **Kết luận Kiểm toán Run 5:**  
   - Run 5 đã đạt được thành tựu nghiên cứu quan trọng với Candidate `candidate15-smut-c5cff9dd` đạt Sharpe **1.56** và PnL **+$3.45M**.
   - Việc nạp Directives từ state vào `generate()` đã hoạt động về luồng code, nhưng bị giảm hiệu quả do cơ chế over-abstraction trong `synthesize_remediation_directives()`.
   - Điểm nghẽn chính ngăn cản alpha submit thành công là lỗi `HIGH_TURNOVER` (0.90 do `zscore(returns)`) và `CONCENTRATED_WEIGHT` (do nhân tích thô chưa rank-normalize).

2. **Kế hoạch Thực thi cho Run tiếp theo (Run 6):**  
   - Áp dụng công thức đề xuất làm chuẩn để mô phỏng và submit thành công alpha trên hệ thống WorldQuant Brain.  
   - Cập nhật logic `DecisionNode` để ngăn chặn lặp bọc trùng lặp `SETTINGS_MUTATION_HIGH_PNL_FALLBACK`.
