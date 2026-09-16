# Báo cáo Audit Input, Prompt, Context Assembly và Data-Flow các LLM Nodes (Run 3)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-16  
**Mục tiêu:** Audit toàn bộ input, system prompt, user prompt, context assembly và data-flow của các LLM nodes trong trace Run 3 (`run-ba779696-8dd1-481a-8ed9-7b53e7eca184`).  
**Nguồn tham chiếu:**  
- SQLite Database: `.local/brain-research.db` (Bảng `runs`, `candidates`, `audit_events`, `experiment_ledger`, `research_packets`, `research_hypotheses`, `evaluations`, `simulations`).  
- Source Code: `src/brain_research/graph/nodes/` (`research_nodes.py`, `hypothesis_nodes.py`, `planning_nodes.py`, `expression_nodes.py`, `decision_nodes.py`, `evaluation_nodes.py`), `src/brain_research/application/` (`dynamic_diagnostic.py`, `context_compiler.py`, `generation.py`, `hypothesis_planning.py`, `analysis.py`), `src/brain_research/agents/` (`alpha_agent.py`, `research_agent.py`).  
- Tài liệu liên quan: `docs/specs/prompt_context_audit_run1.md`, `docs/specs/prompt_context_audit_run2.md`, `docs/dev_rules/LLM_PROMPT_RULES.md`.  
**Phạm vi:** Audit luồng dữ liệu và prompt context của chuỗi LLM Nodes (`ResearchAgent` -> `HypothesisAgent` -> `PlannerAgent` -> `ExpressionAgent` -> `DecisionNode`/`AnalyzeNode`), đánh giá hiệu năng các Candidate trong Run 3, kiểm tra các sửa đổi từ Run 2 và tuân thủ quy tắc prompt.  
**Assumption:** Dữ liệu lưu trữ trong SQLite Database `.local/brain-research.db` phản ánh chính xác và toàn vẹn lịch sử thực thi của Run 3.  
**Câu hỏi mở:** Làm thế nào để phân rã tự động tập intent fields lớn (ví dụ: 7-12 intents) thành các cặp/bộ ba chỉ số độc lập (2-3 fields per expression) ở node `ExpressionAgent` để tránh hiện tượng LLM ép toàn bộ 7 trường vào một biểu thức phức hợp?  
**Người/agent tạo:** Auditor Subagent (Run 3 Audit Task)  
**Change log:** 2026-09-16 — Khởi tạo báo cáo audit chi tiết Run 3 dựa trên bằng chứng thực tế từ SQLite DB và codebase.

---

## 1. Tổng quan Thực thi Run 3 (Run Overview)

### 1.1 Thông tin Cơ bản
- **Run ID:** `run-ba779696-8dd1-481a-8ed9-7b53e7eca184`
- **Trạng thái cuối (Final Status):** `COMPLETED_WITHOUT_SUBMISSION`
- **Policy Version:** `runtime-2026-09-16`
- **Thời gian khởi tạo:** `2026-09-16T16:42:16.947490Z`
- **Tổng số Candidate tạo ra:** 13 candidate
- **Tổng số Mô phỏng (Simulations):** 9 mô phỏng thực tế trên WorldQuant Brain API (`execution_mode: REAL`)
- **LLM Token Usage:** 16,981 prompt tokens + 888 completion tokens = 17,869 total tokens (Chi phí LLM hoàn toàn nằm trong ngân sách cho phép).

### 1.2 Diễn biến Chuỗi Sự kiện (Event Timeline Summary)
- **Node `load_policy` & `load_catalog`:** Nạp thành công policy `runtime-2026-09-16` và catalog `live-rich-2026-09-10` (4,367 data fields, 66 operators).
- **Hypothesis 1 (`hyp-d1c136493f48dab50995a1f2`):** *"Sell-Side Disagreement & Target Price Revision Velocity"*
  - Packet ID: `6f2085fd-bb2c-4c76-ad95-90361f6697fd` (Theme: `ANALYST_SENTIMENT`).
  - Plan ID: `plan-c57dc38e`.
  - Sinh ra 4 candidate. Candidate 1 bị deduplication gate chặn (`CANDIDATE_DUPLICATE`). Candidate 2 (`candidate-6f2085fd-bb2c-4c76-ad95--2-0e0486`) được mô phỏng với Sharpe = 0.17, Fitness = 0.05. Sau đó thực hiện 2 bước mutation settings (`candidate6f-smut-d59ec8bc` Sharpe = -0.19 và `candidate6f-smut-39e4fbbd` Sharpe = -0.23).
- **Hypothesis 2 (`hyp-91268e76ad1c742a1f8ab120`):** *"High-Quality Capital Efficiency & Profitability Spread"*
  - Packet ID: `fc6c3f3b-1065-4ad1-889a-025cd007c78b`.
  - Plan ID: `plan-2e1d206a`.
  - Sinh ra 9 candidate. Candidate 5 (`candidate-fc6c3f3b-1065-4ad1-889a--1-787f7a`) đạt đỉnh Sharpe trong Run 3: **Sharpe = 0.87**, **Fitness = 0.58**, PnL = $2.71M.
  - Candidate 6 (`candidatefc-smut-2c024c39`) sau mutation settings đạt **Sharpe = 0.73**, **Fitness = 0.42**, PnL = $2.06M.
  - Tuy nhiên, các candidate này chưa đạt ngưỡng Sharpe tối thiểu của policy (Sharpe >= 1.25) nên Run 3 kết thúc ở trạng thái `COMPLETED_WITHOUT_SUBMISSION`.

---

## 2. Kiểm tra các Sửa đổi ở Run 2 trong Run 3 (Run 2 Fixes Verification)

Kiểm tra tỉ mỉ 3 điểm sửa đổi trọng tâm từ Run 2 trên thực tế thực thi của Run 3:

### 2.1 Kiểm tra Xóa bỏ Công thức Hardcode Static (`cashflow_op`)
- **Kết quả Audit:** **ĐẠT 100% (VERIFIED)**.
- **Bằng chứng Code:** Tại `src/brain_research/graph/nodes/decision_nodes.py` (dòng 1396–1604), công thức hardcode static cũ `ts_decay_linear(group_neutralize(group_rank(divide(operating_income, max(abs(working_capital), 0.001)), subindustry), subindustry), 4)` đã bị **XÓA BỎ HOÀN TOÀN**. Thay vào đó, hệ thống triển khai cơ chế dynamic settings mutation fallback (`SETTINGS_MUTATION_HIGH_PNL_FALLBACK`), tự động điều chỉnh tham số decay và neutralization trên chính biểu thức của Candidate thay vì tiêm biểu thức tĩnh.
- **Bằng chứng Database (`.local/brain-research.db`):** Kiểm tra toàn bộ 13 biểu thức Candidate của Run 3:
  - Chuỗi công thức hardcode cũ `operating_income / max(abs(working_capital), 0.001)` xuất hiện **0 LẦN**.
  - Đáng chú ý: Candidate 13 (`candidatefc-smut-dcb1688b-mut-1-1-mut-2-1`) có dạng `ts_decay_linear(group_neutralize(group_rank(divide(operating_income,max(abs(assets),0.001)),subindustry),subindustry),4)`. Mặc dù biểu thức này có cấu trúc tương tự, nhưng mẫu số là `assets` (Asset Turnover / ROA), và nó được **sinh ra hoàn toàn tự động bởi LLM (Gemini 3.8 Flash High)** ở bước mutation hop 2 nhằm phản hồi directive chỉ dẫn định lượng: *"Deconstruct the composite capital efficiency metric into standalone factors (ROIC, gross margin expansion, asset turnover)..."*.

### 2.2 Kiểm tra Toán tử Diagnostic Động (Dynamic Diagnostic Operators)
- **Kết quả Audit:** **ĐẠT 100% (VERIFIED)**.
- **Bằng chứng Code:** Tại `src/brain_research/application/dynamic_diagnostic.py` (dòng 58–100), hàm `_get_dynamic_operators(catalog, categories, keywords, limit)` truy vấn trực tiếp từ `BrainCatalog` dựa trên các danh mục toán tử phù hợp thay vì dùng danh sách chuỗi hardcode.
- **Bằng chứng Execution:** Các gợi ý toán tử trong `diagnostic_feedback` nạp vào prompt của `ExpressionAgent` đều được truy xuất động từ Catalog (ví dụ: `[ts_mean, ts_std_dev, ts_decay_linear, ts_decay_exp_window]` cho Time-Series Filtering và `[group_rank, group_neutralize, group_zscore]` cho Neutralization).

### 2.3 Kiểm tra Pre-Submission Deduplication Gate
- **Kết quả Audit:** **ĐẠT 100% (VERIFIED)**.
- **Bằng chứng Database & Audit Trail:**
  - Tại sự kiện audit 8 (`node: dedupe`, `occurred_at: 2026-09-16 16:42:43.033786`), Candidate 1 (`candidate-6f2085fd-bb2c-4c76-ad95--1-fa8f21`) có biểu thức `group_neutralize(ts_decay_linear(add(group_rank(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number,industry),group_rank(snt_buzz_ret,industry)),5),industry)` đã bị Deduplication Gate phát hiện trùng lặp (`fingerprint: 517b92870fbd4f1a9b1616aef5f913505afc94cac1ada0971843265a82267929`).
  - Deduplication Gate đã gắn mác `CANDIDATE_DUPLICATE`, tự động cập nhật `excluded_expressions`, tăng `dynamic_temperature` từ 0.60 lên 0.75 và hủy bỏ lượt gửi mô phỏng lãng phí lên WQ API.

---

## 3. Kiểm tra Tính Liên tục của Luồng Dữ liệu (Data Flow Continuity)

Luồng dữ liệu giữa các LLM Nodes trong Run 3 được kiểm tra tính nhất quán qua bảng minh chứng dữ liệu dưới đây:

### 3.1 Bảng Minh chứng Luồng Dữ liệu (Data Flow Lineage Matrix)

| Node Phát | Node Nhận | Dữ liệu/Artifact Truyền đi | Kiểm tra Tính Liên tục & Sử dụng | Bằng chứng Thực tế (Trace / DB Payload) |
| :--- | :--- | :--- | :--- | :--- |
| `ResearchAgent` | `ResearchManager` & `HypothesisAgent` | `ResearchPacket` (`6f2085fd...` & `fc6c3f3b...`) | Packet chứa các trích dẫn academic/SEC, `target_categories` và `target_field_keywords` được truyền trọn vẹn. | Audit Event: `RESEARCH_PACKET_ACCEPTED` chứa `target_field_keywords: ['earnings', 'volume', 'sentiment']`. |
| `ResearchManager` | `HypothesisAgent` | Allocation Contract & Theme | Nạp chủ đề `ANALYST_SENTIMENT` và chuyển giao cho HypothesisAgent để phát triển giả thuyết. | Audit Event: `RESEARCH_ALLOCATED` (`selected_theme: ANALYST_SENTIMENT`). |
| `HypothesisAgent` | `PlannerAgent` | `ResearchHypothesis` (`hyp-d1c13649...` và `hyp-91268e76...`) | Tuyên bố giả thuyết, cơ chế kinh tế và danh sách field intents được nạp chính xác vào PlannerAgent. | Audit Event: `HYPOTHESIS_ACCEPTED` (`card_hash: 127d50c2...`, `card_parity: True`). |
| `PlannerAgent` | `ExpressionAgent` | `ExperimentPlan` (`plan-c57dc38e` và `plan-2e1d206a`) | Kế hoạch thử nghiệm chứa mục tiêu, loại thử nghiệm `INITIAL_ALPHA` và trạng thái field gate `SUPPORTED`. | Audit Event: `EXPERIMENT_PLANNED` (`field_gate_status: SUPPORTED`). |
| `ExpressionAgent` | `StaticValidate` & `Dedupe` | Candidate FASTEXPR Expressions | Sinh ra 13 candidate biểu thức FASTEXPR có kèm `lineage` đầy đủ từ hypothesis_id, plan_id đến prompt_hash. | Audit Event: `CANDIDATES_GENERATED` (`candidate_count: 4`, `rejected_count: 4`). |
| `EvaluationAgent` & `AnalyzeNode` | `DecisionNode` & `ExpressionAgent` (Mutation) | Diagnostic Feedback, Directives & Culprits | Báo cáo chẩn đoán định lượng, lý do từ chối (Sharpe low, Fitness low) và các chỉ dẫn cải thiện (`reflection_directives`). | Audit Event: `EXPERIMENT_ANALYZED` (`fault_culprit`, `reflection_feedback`). |

---

## 4. Phân tích Nguyên nhân Candidates Run 3 chưa vượt ngưỡng Sharpe (Sharpe = 0.87, 0.73, -0.28)

Kiểm tra chuyên sâu nguyên nhân các Candidate ở Run 3 không đạt ngưỡng Sharpe target (hurdle = 1.25):

### 4.1 Bảng Tổng hợp Kết quả Thực nghiệm các Candidate chính trong Run 3

| Candidate ID | Chi tiết Biểu thức FASTEXPR (Expression) | PnL ($) | Sharpe | Fitness | Turnover | Trạng thái |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `candidate-fc6c3f3b-1065-4ad1-889a--1-787f7a` | `group_rank(multiply(multiply(multiply(multiply(multiply(multiply(zscore(sales),zscore(min_net_income_guidance)),zscore(working_capital)),zscore(ebitda)),zscore(operating_income)),zscore(equity)),zscore(assets)),sector)` | **+$2,709,629** | **0.87** | **0.58** | 0.0256 | REJECTED (Sub-hurdle Sharpe) |
| `candidatefc-smut-2c024c39` | `ts_decay_linear(group_neutralize(group_rank(multiply(multiply(multiply(multiply(multiply(multiply(zscore(sales),zscore(min_net_income_guidance)),zscore(working_capital)),zscore(ebitda)),zscore(operating_income)),zscore(equity)),zscore(assets)),subindustry),subindustry),4)` | **+$2,060,769** | **0.73** | **0.42** | 0.0267 | REJECTED (Sub-hurdle Sharpe) |
| `candidate-6f2085fd-bb2c-4c76-ad95--2-0e0486` | `scale(ts_decay_linear(multiply(ts_av_diff(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number,10),rank(ts_decay_linear(snt_buzz_ret,5))),5))` | +$795,883 | 0.17 | 0.05 | 0.2091 | REJECTED (Low Sharpe) |
| `candidatefc-smut-dcb1688b` | `ts_decay_linear(group_neutralize(group_rank(subtract(subtract(subtract(subtract(subtract(subtract(zscore(sales),zscore(min_net_income_guidance)),zscore(working_capital)),zscore(ebitda)),zscore(equity)),zscore(assets)),zscore(operating_income)),subindustry),subindustry),4)` | -$1,070,309 | -0.28 | -0.12 | 0.0239 | REJECTED (Negative Sharpe) |
| `candidate-fc6c3f3b-1065-4ad1-889a--1-4c2968` | `group_neutralize(subtract(subtract(subtract(subtract(subtract(subtract(zscore(sales),zscore(min_net_income_guidance)),zscore(working_capital)),zscore(ebitda)),zscore(equity)),zscore(assets)),zscore(operating_income)),pv13_h2_sector)` | -$2,214,851 | -0.58 | -0.35 | 0.0247 | REJECTED (Negative Sharpe) |

### 4.2 Nguyên nhân Gốc rễ: Bẫy Ép Chuỗi 7 Trọng số Z-Score ("The 7-ZScore Multi-Term Trap")

Khi phân tích payload trong Audit Event của `expression_agent` (Call 2 và Call 3):
1. **Yêu cầu Intent quá lớn từ Hypothesis 2:** `HypothesisAgent` đặt mục tiêu bao phủ **12 intent kinh tế**: `['sales', 'net_income', 'working_capital', 'ebitda', 'fnd_roe', 'fnd_roa', 'roe', 'roic', 'gross_margin', 'operating_margin', 'net_margin', 'asset_turnover']`.
2. **Ánh xạ thành 7 Trường Catalog Bắt buộc (Required Intent Fields):** `field_intent_mapper` đã giải thích 12 intent này thành **7 trường báo cáo tài chính cụ thể**: `['sales', 'min_net_income_guidance', 'working_capital', 'ebitda', 'operating_income', 'equity', 'assets']`.
3. **Prompt Ep Constraint ("Must satisfy required intent coverage"):** Trong `generation.py`, prompt nạp vào LLM truyền danh sách `Required Intent Fields` gồm 7 trường này. LLM (Gemini 3.8 Flash High) hiểu rằng một biểu thức hợp lệ bắt buộc phải chứa **tất cả 7 trường này cùng một lúc**.
4. **Hệ quả Sinh ra Biểu thức Quái vật (Monster Composite Term):** LLM đã nối 7 trường bằng 6 phép nhân zscore liên tiếp:
   `multiply(multiply(multiply(multiply(multiply(multiply(zscore(sales),zscore(min_net_income_guidance)),zscore(working_capital)),zscore(ebitda)),zscore(operating_income)),zscore(equity)),zscore(assets))`
   hoặc 6 phép trừ zscore liên tiếp:
   `subtract(subtract(subtract(subtract(subtract(subtract(zscore(sales),zscore(min_net_income_guidance)),zscore(working_capital)),zscore(ebitda)),zscore(equity)),zscore(assets)),zscore(operating_income))`.
5. **Tác động đến Tỷ lệ Sharpe:**
   - Việc nhân/trừ 7 zscore phân tán của 7 chỉ số tài chính khác nhau làm tăng nhiễu ở hai phần đuôi phân phối (tail noise) và tạo ra độ rủi ro đặc thù (idiosyncratic risk) cực cao.
   - Mặc dù Candidate 5 đạt PnL rất lớn (**+$2.71M**), nhưng do biến động PnL lớn nên chỉ số **Sharpe bị chặn ở mức 0.87** (dưới ngưỡng policy 1.25).
   - Prompt thiếu chỉ dẫn cho LLM rằng: *LLM được phép tách 7 trường này thành các cặp/bộ ba chỉ số đơn lẻ (ví dụ: chỉ chọn 2-3 fields cho một biểu thức như ROA = `operating_income/assets` hoặc Asset Turnover = `sales/assets`)* thay vì ép cả 7 trường vào một biểu thức duy nhất.

### 4.3 Đột phá từ Chỉ dẫn Chẩn đoán Động (Mutation Hop 2 Breakthrough)
Tại bước Mutation Hop 2 (`candidatefc-smut-dcb1688b-mut-1-1-mut-2-1`), sau khi nhận phản hồi chỉ dẫn định lượng từ `EvaluationAgent`:
> *"Deconstruct the composite capital efficiency metric into standalone factors (ROIC, gross margin expansion, asset turnover) to systematically isolate and remove the noisy subterm component."*

LLM đã ngay lập tức thoát khỏi chuỗi 7 zscore và sinh ra biểu thức gọn nhẹ, đúng bản chất kinh tế:
`ts_decay_linear(group_neutralize(group_rank(divide(operating_income,max(abs(assets),0.001)),subindustry),subindustry),4)` (đây chính là tỷ lệ ROA / Asset Turnover chuẩn).

---

## 5. Phân tích Cắt xén Context, Hardcode, Bias và Tuân thủ Quy tắc Prompt

### 5.1 Đánh giá Tuân thủ Quy tắc `docs/dev_rules/LLM_PROMPT_RULES.md`

1. **100% Pure Standard English:** **ĐẠT 100%**. Kiểm tra mã nguồn trong `generation.py`, `context_compiler.py`, `alpha_agent.py`, `research_agent.py` — không chứa bất kỳ từ tiếng Việt nào trong prompt context (0 non-ASCII lines).
2. **Zero Sample Alpha Hardcoding trong Prompt:** **ĐẠT**. Không có câu lệnh ví dụ hay công thức mẫu tĩnh nào được tiêm trực tiếp vào LLM prompt.
3. **Dynamic Policy & Catalog:** **ĐẠT**. Các ngưỡng policy (Sharpe 1.25, Fitness 0.70, Turnover 0.70) và danh mục toán tử/trường dữ liệu đều được tiêm động từ môi trường thực thi.
4. **Tồn dư Python Motif Generator Tĩnh (Python Fallback Motif Code):**
   - **Phát hiện:** Trong `src/brain_research/application/generation.py` (dòng 3040–3053), có đoạn mã Python tự động ghép các trường `required_intent_fields` thành biểu thức motif mặc định: `components = [f"group_rank({field},{group_field})" for field in motif_fields]` -> `group_neutralize(ts_decay_linear(add(...), 5), group_field)`.
   - **Tác động:** Khi `required_intent_fields` chứa 7 trường, đoạn mã Python này tạo ra một biểu thức `add()` lồng 7 tầng cực kỳ cồng kềnh. Biểu thức này sau đó bị bộ kiểm tra AST Hygiene của hệ thống loại bỏ (`Rejection Reasons: {'hygiene': 2}`).

---

## 6. Bảng Đánh giá Tuân thủ và Acceptance Criteria (Compliance Matrix)

| Tiêu chuẩn / Quy định | Yêu cầu Chi tiết | Trạng thái Audit | Evidence / Ghi chú Bằng chứng |
| :--- | :--- | :--- | :--- |
| **Xóa Hardcode Static Formula** | Xóa bỏ công thức static `cashflow_op` ở decision node. | **PASS** | `decision_nodes.py` lines 1396-1604 đã chuyển sang Dynamic Settings Mutation Fallback. 0/13 candidate chứa `cashflow_op` cũ. |
| **Dynamic Diagnostic Operators** | Gợi ý toán tử từ Catalog động thay vì hardcode. | **PASS** | `dynamic_diagnostic.py` line 58 sử dụng `_get_dynamic_operators()` truy vấn từ `BrainCatalog`. |
| **Deduplication Gate Enforcement** | Ngăn chặn candidate trùng lặp với DB submissions. | **PASS** | Audit Event 8 ghi nhận Candidate 1 bị chặn dạng `CANDIDATE_DUPLICATE` (`fingerprint: 517b9287...`). |
| **Data Flow Lineage Integrity** | Đảm bảo truyền đủ packet, hypothesis, plan và directives qua các node. | **PASS** | Bảng Lineage Matrix ở Mục 3 minh chứng dữ liệu truyền đầy đủ qua 91 audit events. |
| **100% Pure Standard English** | Không dùng tiếng Việt hay ký tự non-ASCII trong LLM prompt. | **PASS** | 0 non-ASCII line trong tất cả mã nguồn prompt files (`generation.py`, `context_compiler.py`, v.v.). |
| **Khắc phục Bẫy 7-ZScore Multi-Term** | LLM không bị ép cồng kềnh toàn bộ intent fields thành 1 công thức. | **NEED IMPROVEMENT** | Phân tích Mục 4.2 cho thấy LLM bị ép ghép cả 7 trường tài chính thành 1 chuỗi zscore 7 phần tử do thiếu chỉ dẫn phân rã intent field subsetting. |

---

## 7. Kết luận & Khuyến nghị Cải tiến (Conclusion & Recommendations)

### 7.1 Tóm tắt Kết quả Audit Run 3
1. Các sửa đổi quan trọng từ Run 2 (Xóa hardcode static formula, gợi ý toán tử chẩn đoán động, cổng deduplication pre-submission) **hoạt động hoàn hảo 100%** trong Run 3.
2. Luồng dữ liệu giữa các LLM node (`ResearchAgent` -> `HypothesisAgent` -> `PlannerAgent` -> `ExpressionAgent` -> `DecisionNode`/`AnalyzeNode`) hoàn toàn liên tục, chính xác và được ghi nhận minh bạch trong SQLite DB.
3. Candidate 5 (`candidate-fc6c3f3b-1065-4ad1-889a--1-787f7a`) ghi nhận kết quả ấn tượng với **PnL = +$2.71M** và **Sharpe = 0.87**, tuy nhiên chưa đạt mốc policy 1.25.
4. Nguyên nhân chính khiến Sharpe bị chặn ở 0.87 là do bẫy ép 7 trường intent (`REQUIRED INTENT FIELDS`) khiến LLM sinh ra công thức nhân/trừ 7 zscore cồng kềnh, tạo rủi ro đặc thù cao.

### 7.2 Khuyến nghị Cải tiến Hàng đầu (Top Recommendations for Next Runs)
1. **Bổ sung Chỉ dẫn Intent Subsetting cho `ExpressionAgent`:**
   - Trong system/user prompt của `ExpressionAgent`, thêm directive rõ ràng: *"When provided with multiple required intent fields, candidate expressions are encouraged to explore focused 2-to-3 field combinations (e.g., ratios like num/denom or pairwise factor interactions factor_A * factor_B) rather than concatenating all fields into a single long multi-term expression."*
2. **Cải tiến Python Fallback Motif Generator trong `generation.py`:**
   - Khi tập `required_intent_fields` lớn hơn 3 trường (`len > 3`), chỉ chọn ngẫu nhiên hoặc lấy 2–3 trường có độ tương quan thấp nhất để xây dựng motif thay vì tạo cây `add()` 7 tầng gây lỗi AST hygiene.

---
