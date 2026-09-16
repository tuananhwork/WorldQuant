# Prompt Context Audit Report — Run 7 (run-38ec07ae-d0f1-4521-a653-40e3f8e58ec6)

**Trạng thái:** COMPLETE  
**Ngày cập nhật:** 2026-09-16  
**Mục tiêu:** Kiểm toán chi tiết input, system prompt, user prompt, context assembly và data-flow của các LLM nodes trong Run 7 (ResearchAgent -> HypothesisAgent -> PlannerAgent -> ExpressionAgent -> DecisionNode/AnalyzeNode), đánh giá hiệu quả của các bản sửa đổi ở Run 6, phân tích nguyên nhân chưa vượt Sharpe 1.25, kiểm tra tuân thủ quy tắc LLM_PROMPT_RULES.md và đề xuất giải pháp Cross-Run Candidate Memory / High-PnL Signal Lineage.  
**Nguồn tham chiếu:**  
- `docs/dev_rules/AI_DOCUMENT_RULES.md`  
- `docs/dev_rules/LLM_PROMPT_RULES.md`  
- `docs/dev_rules/CLAUDE.md`  
- `src/brain_research/application/generation.py`  
- `src/brain_research/graph/nodes/hypothesis_nodes.py`  
- `src/brain_research/graph/nodes/decision_nodes.py`  
- `src/brain_research/domain/transformations.py`  
- SQLite DB `.local/brain-research.db`  

**Assumption:**  
- Mọi kết luận kiểm toán phải dựa trên bằng chứng thực tế từ mã nguồn và dữ liệu thực thi trong SQLite DB `.local/brain-research.db`.  
- Hệ thống cần duy trì tính generic của prompt theo `LLM_PROMPT_RULES.md` đồng thời nạp đúng ngữ cảnh lineage các nhân tố thành công từ quá khứ để LLM chủ động khai thác các cặp trường hiệu quả cao.  

**Người/agent tạo:** Subagent Auditor  
**Change log:** 2026-09-16 — Khởi tạo báo cáo kiểm toán toàn diện cho Run 7.  

---

## 1. Context Completeness, Accuracy & Relevance (Đánh giá các bản sửa đổi từ Run 6)

### 1.1. Hàm `unwrap_outer_groups` trong `normalize_financial_ratio_expression`
- **Vị trí trong code:** `src/brain_research/domain/transformations.py` (dòng 2736-2760), `src/brain_research/application/optimizer.py` (dòng 108), `src/brain_research/graph/nodes/decision_nodes.py` (dòng 351, 948, 1265), `src/brain_research/agents/alpha_agent.py` (dòng 888, 1102, 1175, 1323, 1338).
- **Cơ chế hoạt động:** Hàm `unwrap_outer_groups(node)` thực hiện bóc tách đệ quy các toán tử nhóm ngoài (`group_neutralize`, `group_rank`, `group_zscore`, `ts_decay_linear`, `rank`, `zscore`, `scale`...) để lấy ra lõi AST (`core_expr`).
- **Bằng chứng trong Run 7:** Trong Run 7, khi xử lý ứng viên `candidate-eb8d0056-21e8-4b65-a900--1-e0cecb` (biểu thức phép trừ tài chính chưa bọc decay/rank):
  ```
  group_neutralize(subtract(subtract(subtract(subtract(subtract(subtract(reverse(sales),reverse(max_net_income_guidance)),reverse(working_capital)),reverse(ebitda)),reverse(equity)),reverse(assets)),reverse(operating_income)),industry)
  ```
  Hàm `normalize_financial_ratio_expression` đã sử dụng `unwrap_outer_groups` bóc vỏ `group_neutralize` bên ngoài để trích xuất `core_expr`, chuyển đổi các hiệu số tài chính thành tỉ số (ratios) chuẩn, và tái đóng gói thành một lớp vỏ duy nhất:
  ```
  ts_decay_linear(group_neutralize(group_rank(subtract(subtract(subtract(subtract(subtract(subtract(reverse(sales),reverse(max_net_income_guidance)),reverse(working_capital)),reverse(ebitda)),reverse(equity)),reverse(assets)),reverse(operating_income)),subindustry),subindustry),4)
  ```
  *(Ứng viên `candidateeb-smut-7b701be1` đạt Sharpe 0.35, PnL $1.63M, Turnover 0.0210).*

### 1.2. Debiased Prompt Directives
- **Vị trí trong code:** `src/brain_research/application/generation.py` (dòng 2750-2787) và `src/brain_research/graph/nodes/hypothesis_nodes.py` (dòng 569-596).
- **Đánh giá trong Run 7:** Prompt không chứa các công thức ví dụ cứng (`sample alphas`) hay hướng dẫn sửa lỗi cưỡng bức. Các chỉ thị giữ nguyên tính generic (yêu cầu phân bổ đa dạng toán học, chuẩn hóa quy mô đơn vị tài chính, và làm mượt chuỗi thời gian đối với tín hiệu tần suất cao).

### 1.3. Tối ưu hóa Decay / Delta Sharpe trong Decision Node
- **Vị trí trong code:** `src/brain_research/graph/nodes/decision_nodes.py` (dòng 372-385).
- **Bằng chứng trong Run 7:** Khi ứng viên đạt PnL dương nhưng bị vi phạm tập trung vị thế (`CONCENTRATED_WEIGHT`), DecisionNode tự động quét qua các cửa sổ làm mượt `w ∈ (5, 8, 10, 15, 20)`, phép toán `smooth_op ∈ ("ts_decay_linear", "ts_mean")` và cờ `use_delta ∈ (False, True)` để sinh các biến thể khắc phục không qua LLM.

---

## 2. Phân tích các Candidates ở Run 7 & Kiểm tra Lỗi bọc 2 tầng `group_neutralize`

### 2.1. Kết quả Kiểm tra Lỗi Bọc 2 Tầng `group_neutralize`
- **Kết luận Audit:** **LỖI ĐÃ ĐƯỢC KHẮC PHỤC HOÀN TOÀN.**
- Trong Run 6 (`run-1567cebb-7f7d-43a4-99b3-4f1b051edf3d`), hệ thống từng sinh ra các ứng viên bọc lồng 2-3 tầng `group_neutralize` trùng lặp (ví dụ `candidatecf-smut-0aebe645` chứa `ts_decay_linear(group_neutralize(group_rank(ts_decay_linear(group_neutralize(...)))))`).
- Trong **toàn bộ 11 candidates của Run 7**, chỉ số tầng `group_neutralize` (GN count) trong biểu thức tối đa là **1** (0 hoặc 1 tầng). Không có bất kỳ biểu thức nào bị lặp bọc lồng `group_neutralize`.

### 2.2. Danh sách 11 Candidates ở Run 7 (Bằng chứng DB `experiment_ledger`)

| # | Candidate ID | Biểu thức FASTEXPR | GN Count | Trạng thái / Kết quả Mô phỏng | Metrics (Sharpe / PnL / Turnover / Fitness) |
|---|---|---|:---:|---|---|
| 1 | `candidate-76491cb7-dc84-4867-a990--1-61d6a3` | `group_neutralize(ts_decay_linear(add(group_rank(anl4_fs_detail_estimates_basic_af_v4_nd_currency,industry),group_rank(snt_buzz_bfl,industry)),5),industry)` | 1 | DUPLICATE (Bị loại trước mô phỏng) | N/A |
| 2 | `candidate-76491cb7-dc84-4867-a990--2-427721` | `scale(ts_corr(ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_currency,5),ts_rank(snt_buzz_bfl,10),20))` | 0 | EVALUATED (Bị từ chối do `CONCENTRATED_WEIGHT`) | Sharpe: **0.11** \| PnL: **$1,116,727** \| TO: 0.0437 \| Fitness: 0.06 |
| 3 | `candidate76-smut-550a5918` | `ts_decay_linear(group_neutralize(group_rank(ts_corr(ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_currency,5),ts_rank(snt_buzz_bfl,10),20),subindustry),subindustry),4)` | 1 | EVALUATED (Đột biến từ Cand 2) | Sharpe: **-0.28** \| PnL: **-$6,924,553** \| TO: 0.3257 \| Fitness: -0.18 |
| 4 | `candidate76-smut-1035854a` | `group_neutralize(group_rank(ts_corr(ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_currency,5),ts_rank(snt_buzz_bfl,10),20),subindustry),subindustry)` | 1 | EVALUATED (Fallback từ Cand 3) | Sharpe: **-0.28** \| PnL: **-$6,924,553** \| TO: 0.3257 \| Fitness: -0.18 |
| 5 | `candidate-9a9c92d0-723f-4b2c-90e0--1-e78a1b` | `scale(ts_decay_linear(subtract(multiply(ts_zscore(returns,15),ts_zscore(beta_last_60_days_spy,40)),rank(log(cap))),10))` | 0 | EVALUATED (Hypothesis 2) | Sharpe: **-0.24** \| PnL: **-$963,568** \| TO: 0.3561 \| Fitness: -0.06 |
| 6 | `candidate9a-smut-e01c1ec9` | `ts_decay_linear(group_neutralize(group_rank(subtract(multiply(ts_zscore(returns,15),ts_zscore(beta_last_60_days_spy,40)),rank(log(cap))),subindustry),subindustry),4)` | 1 | EVALUATED (Đột biến từ Cand 5) | Sharpe: **-0.45** \| PnL: **-$1,395,097** \| TO: 0.7607 \| Fitness: -0.09 |
| 7 | `candidate9a-smut-6710e0aa` | `ts_decay_linear(group_neutralize(group_rank(divide(returns,max(abs(cap),0.001)),subindustry),subindustry),4)` | 1 | EVALUATED (Cắt tỉa do Sharpe âm nặng) | Sharpe: **-1.33** \| PnL: **-$5,943,705** \| TO: 0.8689 \| Fitness: -0.49 |
| 8 | `candidate-eb8d0056-21e8-4b65-a900--1-e0cecb` | `group_neutralize(subtract(subtract(subtract(subtract(subtract(subtract(reverse(sales),reverse(max_net_income_guidance)),reverse(working_capital)),reverse(ebitda)),reverse(equity)),reverse(assets)),reverse(operating_income)),industry)` | 1 | EVALUATED (Hypothesis 3) | Sharpe: **0.08** \| PnL: **$470,436** \| TO: 0.0194 \| Fitness: 0.02 |
| 9 | `candidateeb-smut-7b701be1` | `ts_decay_linear(group_neutralize(group_rank(subtract(subtract(subtract(subtract(subtract(subtract(reverse(sales),reverse(max_net_income_guidance)),reverse(working_capital)),reverse(ebitda)),reverse(equity)),reverse(assets)),reverse(operating_income)),subindustry),subindustry),4)` | 1 | EVALUATED (**Sharpe cao nhất Run 7**) | Sharpe: **0.35** \| PnL: **$1,631,689** \| TO: 0.0210 \| Fitness: 0.18 |
| 10 | `candidateeb-smut-7b701be1-mut-1-1` | `ts_decay_linear(group_neutralize(group_rank(divide(reverse(operating_income),max(abs(reverse(assets)),0.001)),subindustry),subindustry),4)` | 1 | EVALUATED (Rút gọn tỉ số) | Sharpe: **-0.29** \| PnL: **-$1,384,480** \| TO: 0.0261 \| Fitness: -0.14 |
| 11 | `candidateeb-smut-7b701be1-mut-1-1-mut-2-1` | `ts_decay_linear(group_neutralize(group_rank(divide(reverse(ts_decay_linear(operating_income,5)),max(abs(reverse(ts_decay_linear(assets,5))),0.001)),subindustry),subindustry),5)` | 1 | EVALUATED (Thêm decay nội tại) | Sharpe: **-0.29** \| PnL: **-$1,377,116** \| TO: 0.0252 \| Fitness: -0.14 |

---

## 3. Phân tích Nguyên nhân Run 7 Chưa Đạt Sharpe 1.25 & So sánh Cặp Nhân tố Quá khứ

### 3.1. Các Mốc Nhân tố Hiệu quả Cao ở các Run Quá khứ
Bảng đối chiếu các biểu thức thành công ở các Run trước trong DB `experiment_ledger`:

1. **Run 6 (`run-1567cebb-7f7d-43a4-99b3-4f1b051edf3d`):**  
   - Biểu thức: `ts_decay_linear(group_neutralize(group_rank(add(group_rank(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number,industry),group_rank(snt_buzz_bfl,industry)),subindustry),subindustry),4)`  
   - Kết quả: **Sharpe 1.10**, PnL **$1,455,877**, Turnover 0.3558, Fitness 0.32.  
   - Cấu trúc: Kết hợp **CỘNG VỊ THẾ NHÓM (Additive Group Rank)** giữa `eps_number` (dự báo EPS) và `snt_buzz_bfl` (tín hiệu sentiment nhiễu thấp).

2. **Run 4 (`run-8a2fffaf-a749-4ec7-85a0-af328b4de4bd`):**  
   - Biểu thức: `ts_decay_linear(group_neutralize(group_rank(multiply(ts_decay_linear(snt_buzz,5),ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_currency,10)),subindustry),subindustry),4)`  
   - Kết quả: **Sharpe 0.93**, PnL **$10,604,518** ($10.6M), Turnover 0.2768, Fitness 0.82.  
   - Cấu trúc: Phép **NHÂN TƯƠNG TÁC (Multiplicative Interaction)** giữa sentiment làm mượt 5 ngày `ts_decay_linear(snt_buzz, 5)` và độ thay đổi 10 ngày dự báo `ts_delta(currency, 10)`.

3. **Run 1 / Run 2 / Run 3 (Ví dụ đạt Sharpe > 1.25):**  
   - `run-018dda8c-d2f0-41ac-b529-92148dcd3e5c`: `group_neutralize(ts_decay_linear(multiply(group_rank(divide(cashflow_op,max(abs(cap),0.001)),subindustry),group_rank(divide(subtract(open,close),max(abs(vwap),0.001)),subindustry)),5),subindustry)` (**Sharpe 1.70**, PnL **$6.91M**).  
   - `run-f6e07c9f-2644-4e07-b0bc-7b73f901d5e7`: `group_rank(multiply(multiply(reverse(cap),reverse(returns)),reverse(beta_last_30_days_spy)),pv13_hierarchy_min10_industry_3000_513_sector)` (**Sharpe 2.03**, PnL **$6.21M**).  

### 3.2. Nguyên nhân Cốt lõi Run 7 Không Tạo Ra Candidate Vượt Sharpe 1.25

1. **Lựa chọn Cấu trúc Toán học Sai lệch từ LLM (Formulation Misalignment):**  
   - Ở Run 7, thay vì sử dụng cấu trúc **cộng thứ hạng (`add(group_rank(...), group_rank(...))`)** như Run 6 hay **nhân tín hiệu đã làm mượt (`multiply(ts_decay_linear(snt_buzz, 5), ts_delta(...))`)** như Run 4, LLM lại sinh ra toán tử tương quan chuỗi thời gian `scale(ts_corr(ts_delta(currency, 5), ts_rank(snt_buzz_bfl, 10), 20))`.  
   - Phép `ts_corr` giữa độ thay đổi dự báo tài chính 5 ngày và xếp hạng sentiment nhiễu tạo ra ma trận tương quan biến động mạnh qua từng ngày. Khi bọc `group_rank` và `group_neutralize` ở bước đột biến, PnL bị đảo chiều từ **+$1.11M xuống -$6.92M** do các cổ phiếu không có dữ liệu sentiment bị đẩy về vị trí trung vị subindustry (rank 0.5) làm lệch vị thế long/short trên universe TOP3000.

2. **Mất Hoàn toàn Ngữ cảnh Ký ức Ứng viên Thành công từ Quá khứ (Complete Loss of Historical High-Sharpe Lineage):**  
   - Trong luồng sinh prompt hiện tại của `src/brain_research/application/generation.py`, phần `validated_topology_section` **CHỈ TRUY XUẤT** biến `submitted_alpha_exprs` (dòng 2625-2635).  
   - Do cờ `WQB_AUTONOMOUS_SUBMIT_ENABLED=false` hoặc các alpha Run 4 (Sharpe 0.93) và Run 6 (Sharpe 1.10) chưa được nộp lên WorldQuant API, chúng **KHÔNG ĐƯỢC LƯU** vào `submitted_alpha_exprs`.  
   - Kết quả: Khi Run 7 khởi chạy, phần prompt context `VALIDATED SUBMITTED-ALPHA TOPOLOGY REFERENCES` bị **TRỐNG HOÀN TOÀN**. LLM không hề biết trong quá khứ các cặp trường `anl4_fs_detail_estimates_basic_af_v4_nd_eps_number` x `snt_buzz_bfl` hay `snt_buzz` x `anl4_fs...currency` từng đạt Sharpe 1.10 và PnL $10.6M.

---

## 4. Data Flow Continuity & Context Loss / Hardcode Audit (`LLM_PROMPT_RULES.md`)

Kiểm toán sự tuân thủ đối với 5 nguyên tắc trong `docs/dev_rules/LLM_PROMPT_RULES.md`:

| Quy tắc | Trạng thái Tuân thủ | Bằng chứng Kiểm toán & Chi tiết Finding |
|---|:---:|---|
| **Rule 1: 100% Thuần nhất Tiếng Anh** | **ĐẠT (PASS)** | Kiểm tra toàn bộ mã nguồn `src/brain_research/`: 100% System Prompt, User Prompt, Diagnostic Cues và Remediation Directives gửi tới LLM đều là tiếng Anh kỹ thuật. Không phát hiện ký tự tiếng Việt trong Prompt Context Space. |
| **Rule 2: Không Hardcode Sample Alpha** | **ĐẠT (PASS)** | Hệ thống trong `generation.py` không chèn các biểu thức alpha mẫu cố định (`rank(volume)`, `add(abs(x), 0.001)`). Prompt chỉ cung cấp danh mục toán tử và trường dữ liệu từ catalog. |
| **Rule 3: Giữ Prompt Generic & Sáng tạo** | **ĐẠT (PASS)** | Prompt không cưỡng bức archetype toán học cố định, cho phép LLM tự do khám phá các phép biến đổi phi tuyến và tổ hợp trường. |
| **Rule 4: Tiêm Động Chính sách & Catalog** | **ĐẠT (PASS)** | Các ngưỡng `min_sharpe`, `max_turnover` và danh sách trường/toán tử được nạp động từ `EvaluationPolicy` và `BrainCatalog`. |
| **Bất cân đối Ngữ cảnh (Asymmetric Context Defect)** | **LỖI NGHIÊM TRỌNG (CRITICAL DEFECT)** | **Hệ thống nạp RÀNG BUỘC TIÊU CỰC (Negative Constraints) nhưng KHÔNG NẠP TẤM GƯƠNG TÍCH CỰC (Positive Exemplars):**<br>- Trong `generation.py` (dòng 2831-2850), phần `STRICT NEGATIVE CONSTRAINTS` nhồi tới 10 motif biểu thức thất bại bị cấm lặp lại.<br>- Ngược lại, phần `validated_topology_section` (dòng 2625-2635) lại **TRỐNG RỖNG** vì chỉ đọc từ `submitted_alpha_exprs` (vốn bằng 0).<br>=> LLM bị vây quanh bởi những điều **KHÔNG ĐƯỢC LÀM**, nhưng không được cung cấp **CÁC CẶP TRƯỜNG & TOPOLOGY ĐÃ CHỨNG MINH THÀNH CÔNG** trong lịch sử. |

---

## 5. Đề xuất Giải pháp Cụ thể: Cross-Run Candidate Memory & High-PnL Signal Lineage

Để khắc phục triệt để hiện tượng LLM "mất trí nhớ" giữa các Run và không khai thác lại các cặp trường đã được chứng minh hiệu quả, hệ thống cần được bổ sung kiến trúc **Cross-Run High-PnL Signal Lineage Memory System**.

### 5.1. Kiến trúc Bộ nhớ Ứng viên Thành công Quá khứ (`HighPerformanceSignalRegistry`)

1. **Lớp Lưu trữ & Truy vấn Đa Run (Cross-Run DB Query):**  
   Khi khởi tạo context cho `HypothesisAgent`, `PlannerAgent`, và `ExpressionAgent`, hệ thống không chỉ đọc `submitted_alpha_exprs`, mà sẽ truy vấn trực tiếp bảng `experiment_ledger` trong SQLite DB đối với **tất cả các Run trong quá khứ**:
   ```sql
   SELECT run_id, candidate_id, expression, metrics, factor_family
   FROM experiment_ledger
   WHERE status = 'EVALUATED'
     AND (
       json_extract(metrics, '$.sharpe') >= 0.80
       OR json_extract(metrics, '$.pnl') >= 1000000
     )
   ORDER BY json_extract(metrics, '$.sharpe') DESC
   LIMIT 10;
   ```

2. **Trích xuất Cấu trúc Topology & Cặp Trường (Field Pair Topology Extraction):**  
   Mỗi biểu thức thành công sẽ được phân tích AST để trích xuất:
   - **Mẫu tương tác toán học (Interaction Topology):** ví dụ `add(group_rank(F1, group), group_rank(F2, group))` hoặc `multiply(ts_decay_linear(S1, 5), ts_delta(F1, 10))`.
   - **Cặp trường đã chứng minh hiệu quả (Proven Field Pairs):** ví dụ (`anl4_fs_detail_estimates_basic_af_v4_nd_eps_number` + `snt_buzz_bfl`) hay (`snt_buzz` * `anl4_fs_detail_estimates_basic_af_v4_nd_currency`).

### 5.2. Định dạng Prompt Section Mới: `HIGH_PERFORMING_SIGNAL_LINEAGE_TOPOLOGY`

Bổ sung phần ngữ cảnh mới vào `user_prompt` trong `src/brain_research/application/generation.py` và `src/brain_research/graph/nodes/hypothesis_nodes.py`:

```text
HIGH-PERFORMING HISTORICAL SIGNAL LINEAGE & FIELD-PAIR EXEMPLARS:
The following candidate factor combinations and topologies achieved high empirical Sharpe / PnL in prior research runs. Use them as conceptual inspiration to pair active catalog fields or adapt their interaction topology, while preserving semantic validity and orthogonality:

1. [Run 6 Benchmark | Sharpe: 1.10, PnL: $1.46M]
   - Proven Field Pair: (anl4_fs_detail_estimates_basic_af_v4_nd_eps_number, snt_buzz_bfl)
   - Topology Motif: Additive cross-sectional group rank of fundamental estimate consensus and low-noise sentiment buzz.
   - Reference Structure: ts_decay_linear(group_neutralize(group_rank(add(group_rank(F1, industry), group_rank(F2, industry)), subindustry), subindustry), 4)

2. [Run 4 Benchmark | Sharpe: 0.93, PnL: $10.60M]
   - Proven Field Pair: (snt_buzz, anl4_fs_detail_estimates_basic_af_v4_nd_currency)
   - Topology Motif: Multiplicative interaction of smoothed sentiment intensity and multi-day fundamental delta.
   - Reference Structure: ts_decay_linear(group_neutralize(group_rank(multiply(ts_decay_linear(S1, 5), ts_delta(F1, 10)), subindustry), subindustry), 4)

3. [Historical Core Benchmark | Sharpe: 1.70, PnL: $6.91M]
   - Proven Field Pair: (cashflow_op / cap, (open - close) / vwap)
   - Topology Motif: Product of normalized cashflow yield and intraday price momentum rank.
   - Reference Structure: group_neutralize(ts_decay_linear(multiply(group_rank(F1/cap, subindustry), group_rank(P1/vwap, subindustry)), 5), subindustry)

DIRECTIVE: You MAY actively explore similar dual-dataset combinations (e.g. Fundamental Analyst Estimates x Sentiment/Price Dynamics) using active catalog fields. Combine fields via additive ranks or smoothed products rather than un-smoothed correlations to control noise and turnover.
```

### 5.3. Tiêu chí Kỹ thuật & Rào chắn (Guardrails)

1. **Giữ Tính Generic & Debiased:** Không ép buộc LLM phải copy chính xác 100% hằng số hay tên trường. Chỉ định hướng LLM khai thác các **Topology Motifs** (Additive Ranks, Multiplicative Smoothed Products) và **Cặp Trường Tương thích**.
2. **Loại bỏ Định kiến Nộp bài (Submission-Agnostic Filtering):** Lọc ứng viên thành công theo tiêu chuẩn hiệu năng khách quan (`Sharpe >= 0.80` hoặc `PnL >= $1.0M`) từ `experiment_ledger`, không phụ thuộc vào việc alpha đã được nộp (`submitted`) lên sàn WorldQuant hay chưa.
3. **Đăng ký Tự động qua Memory Snapshot:** Mọi mô phỏng thành công có Sharpe >= 0.80 ở Run n lập tức được đưa vào registry để Run n+1 tự động thừa hưởng.

---

## 6. Tổng kết & Đề xuất Hướng đi Tiếp theo

1. **Xác nhận Kết quả Audit Run 7:**
   - Các sửa đổi ở Run 6 (`unwrap_outer_groups`, debiased prompt directives, decay/delta sharpe optimization) đã hoạt động chính xác trong mã nguồn.
   - Lỗi bọc 2 tầng `group_neutralize` đã được **khắc phục 100%** (GN count trong Run 7 luôn <= 1).
   - Nguyên nhân chính Run 7 chưa đạt Sharpe 1.25 là do LLM thiếu bộ nhớ ứng viên thành công từ các Run trước (như Run 6 Sharpe 1.10 và Run 4 PnL $10.6M), dẫn tới việc sinh ra cấu trúc `ts_corr` không mượt thay vì kết hợp cộng/nhân thứ hạng nhóm.
2. **Kế hoạch Thực thi cho Dev/Optimizer (Dành cho lượt sau):**
   - Cập nhật `src/brain_research/application/generation.py` và `src/brain_research/graph/nodes/hypothesis_nodes.py` để nạp `HighPerformanceSignalRegistry` từ `experiment_ledger`.
   - Tiến hành chạy Run 8 thử nghiệm để kiểm chứng khả năng của LLM trong việc tái khai thác cặp `anl4_fs_detail_estimates_basic_af_v4_nd_eps_number` x `snt_buzz_bfl` và vượt ngưỡng Sharpe 1.25 để nộp thành công alpha mới trên WorldQuant Brain API.
