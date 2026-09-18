# Báo cáo Kiểm toán Prompt LLM & Lan truyền Ngữ cảnh (Context Propagation) - Run c1254005

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-18  
**Mục tiêu:** Kiểm toán toàn bộ đầu vào (LLM inputs), system prompts, user prompts, cơ chế lan truyền ngữ cảnh (context propagation), và đầu ra (outputs) của tất cả các node LLM trong đợt nghiên cứu `run-c1254005-4ea2-4652-ac5b-2cbe0a40f66f` cùng trạng thái hiện tại của codebase và CSDL SQLite (`.local/brain-research.db`).  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/dev_rules/GIT.md`
- SQLite DB: `.local/brain-research.db`
- Source Code: `src/brain_research/`  
**Assumption:**
- Dữ liệu trace log và bản ghi audit trong CSDL `.local/brain-research.db` phản ánh chính xác hành vi runtime của hệ thống tại thời điểm thực thi run `run-c1254005-4ea2-4652-ac5b-2cbe0a40f66f`.
- Mọi kết luận kiểm toán dựa thuần túy trên bằng chứng định lượng, dữ liệu DB và code thực tế.  
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** LLM Node Prompt & Context Auditor subagent  
**Change log:** 2026-09-18 — Khởi tạo và hoàn thành báo cáo kiểm toán chi tiết prompt & context cho run `run-c1254005-4ea2-4652-ac5b-2cbe0a40f66f`.

---

## 1. Tóm tắt Tổng quan (Executive Summary)

Đợt kiểm toán đã rà soát toàn bộ chuỗi xử lý LLM trong đợt thực thi `run-c1254005-4ea2-4652-ac5b-2cbe0a40f66f` (chủ đề nghiên cứu: `ANALYST_SENTIMENT`, trạng thái kết thúc: `BLOCKED` tại node `expression_agent` do `EXPRESSION_GATE_BLOCKED`). Qua phân tích CSDL SQLite (`.local/brain-research.db`), bảng `audit_events`, `research_packets`, `research_hypotheses`, `candidates`, `experiment_ledger` và mã nguồn tại `src/brain_research/`, hệ thống ghi nhận **6 phát hiện quan trọng (Critical/High Findings)** liên quan đến prompt, context propagation, và gateway blockage.

### Các điểm nghẽn cốt lõi được phát hiện trong run c1254005:
1. **Sao chép Trực tiếp Trích đoạn Bài báo vào Packet (`research_agent`):** Packet 1 (`edf0e877-3bd9-45e3-9dca-815745c0f8a5`) đã sao chép nguyên văn tóm tắt bài báo arXiv dài hơn 200 từ chứa các thông số siêu cụ thể (Russell 2000, Student-t target, GPT-4o mini sentiment, 40-day holding period, Sharpe 2.33) vào trường `hypothesis`, gây nhiễu và làm sai lệch cơ chế kinh tế tổng quát.
2. **Tích tụ Ý định Quá mức (Intent Accumulation) & Gây Tắc nghẽn Gateway (`hypothesis_agent`):** `hypothesis_agent` đã sinh ra 6 giả thuyết liên tiếp với danh sách `required_intents` phình to tới 28 intent (bao gồm các intent không có trường dữ liệu tương ứng trong catalog như `esg_score`, `esg_environmental`, `news_volume`, `sent_buzz`). Khi chuyển sang `expression_agent`, biểu thức chỉ bao phủ 4-5 intent, khiến cổng kiểm tra độ bao phủ (`expression_coverage`) đánh bại 6 giả thuyết liên tiếp và làm run bị dừng ở trạng thái `BLOCKED`.
3. **Mất Kết nối giữa Ngữ cảnh Dữ liệu và Giả thuyết (`expression_agent`):** Tại Giả thuyết 2 (`hyp-4463e0d3f87a687ddcb515c6` - "Sovereign Spread & Currency Regime Spillover Dynamics"), do catalog không có trường chênh lệch trái phiếu chính phủ hay tỷ giá FX, bộ truy xuất trường tĩnh/động đã nạp các trường rủi ro cổ phiếu thông thường (`beta_last_90_days_spy`, `returns`, `cap`). LLM đã sinh biểu thức `group_rank(subtract(subtract(rank(cap),...)))` hoàn toàn mất kết nối với bản chất kinh tế của giả thuyết.
4. **Vi phạm Prescriptive Directives trong Diagnostic Feedback (`analyze` / `evaluation_agent`):** Hệ thống chẩn đoán mô phỏng thất bại tạo ra các câu lệnh khắc phục mang tính chỉ định toán tử cụ thể (`Apply time-series moving average smoothing (e.g. ts_mean(snt_buzz_bfl, 5))` và `Apply sector neutralization 'group_neutralize...'`), vi phạm trực tiếp Quy tắc `LLM_PROMPT_RULES.md` (Mục 2.3).
5. **Hardcode Khái niệm Thời gian & Quy tắc Toán tử trong Prompt (`expression_agent`):** Prompt hệ thống trong `generation.py` vẫn chứa các khối văn bản viết cứng về phân loại lookback window (1-2 days, 5-10 days, 20-60 days) và hướng dẫn cú pháp toán tử rập khuôn.
6. **Thiếu Đa dạng Cấu trúc Đột biến (Mutation Structure Bottleneck):** Các ứng viên đột biến (mutation candidates) của Packet 1 và Packet 2 chỉ thực hiện các phép bọc ngoài cục bộ (`ts_decay_linear`, `group_rank`, `ts_mean`) quanh cùng một công thức gốc, không khai phá các cấu trúc toán học mới.

---

## 2. Phạm vi & Đối tượng Kiểm toán (Audit Scope)

- **Run ID kiểm toán:** `run-c1254005-4ea2-4652-ac5b-2cbe0a40f66f`
- **Cơ sở dữ liệu:** `.local/brain-research.db` (bảng `runs`, `research_packets`, `research_hypotheses`, `candidates`, `experiments`, `audit_events`, `experiment_ledger`, `research_findings`).
- **Mã nguồn các LLM Node kiểm toán:**
  - `src/brain_research/graph/nodes/research_nodes.py` & `src/brain_research/application/research.py`
  - `src/brain_research/graph/nodes/hypothesis_nodes.py` & `src/brain_research/application/pipeline_contracts.py`
  - `src/brain_research/graph/nodes/planning_nodes.py` & `src/brain_research/application/planner.py`
  - `src/brain_research/graph/nodes/expression_nodes.py`, `src/brain_research/application/generation.py` & `src/brain_research/agents/alpha_agent.py`
  - `src/brain_research/graph/nodes/evaluation_nodes.py` & `src/brain_research/application/analysis.py`

---

## 3. Kiểm tra Trạng thái Khắc phục các Phát hiện Cũ (Fix Verification)

| STT | Phát hiện từ các đợt kiểm toán trước | Trạng thái trong Run c1254005 | Ghi chú / Bằng chứng thực tế |
|---|---|---|---|
| 1 | Ghi đè cứng phát biểu giả thuyết LLM bằng phát biểu packet cũ | **ĐÃ KHẮC PHỤC PARTIAL** | Hàm `_hypothesis_statement_consistent` không còn ghi đè phát biểu LLM. Tuy nhiên, xuất hiện lỗi mới: LLM tích tụ quá nhiều intent không thể map với catalog. |
| 2 | Prompt priming & inject công thức mẫu thô từ bài báo vào prompt | **ĐÃ KHẮC PHỤC PARTIAL** | `formula_patterns` từ bài báo không còn bị inject trực tiếp vào prompt sinh biểu thức. Tuy nhiên, tiêu đề và tóm tắt bài báo thô vẫn bị nạp vào `hypothesis` của packet. |
| 3 | Cắt khúc chuỗi mục tiêu `[:50]` tại `planner_agent` | **ĐÃ KHẮC PHỤC** | `planner_agent` sử dụng toàn bộ phát biểu giả thuyết trong `objective` mà không cắt ngắn thô. |
| 4 | Cấm chỉ định lệnh sửa lỗi cưỡng bức (Prescriptive Remediation) | **TÁI XUẤT HIỆN (RE-EMERGED)** | File `analysis.py` vẫn tạo các chỉ thị khắc phục chứa toán tử cụ thể như `ts_mean(snt_buzz_bfl, 5)` và `group_neutralize(...)`. |

---

## 4. Chi tiết Các Phát hiện Kiểm toán Mới trong Run c1254005

### Phát hiện 1: Upstream Context Poisoning - Nhồi Trực tiếp Tóm tắt Thô của Bài báo vào Packet
- **Node / Span Name:** `research_agent` / `ResearchPacketBuilder` (`src/brain_research/application/research.py`, dòng 472-477)
- **Bằng chứng (Evidence):**
  - **CSDL SQLite:** Bảng `research_packets`, Packet ID `edf0e877-3bd9-45e3-9dca-815745c0f8a5`, trường `hypothesis` chứa chuỗi văn bản dài 214 từ trích nguyên văn abstract arXiv:
    > *"Large Language Model-Driven Small-Capitalization Trading: Integrating Financial News Sentiment, Macroeconomic Indicators, and Technical Signals: Large language models can extract richer signals from financial news than fixed sentiment lexicons, and recent work has explored feeding such signals into portfolio construction. We study an uncertainty-aware construction that feeds model-predicted risk -- decomposed into aleatoric and epistemic components -- directly into the covariance matrix of portfolio allocators... Student-t target, a 40-day holding period... Sharpe 2.33 at 100 bps."*
- **Vấn đề / Sự cố (Issue/Problem):** Nội dung gói nghiên cứu (`ResearchPacket`) không được trừu tượng hóa thành cơ chế kinh tế định tính mà giữ nguyên văn bản thô của bài báo khoa học với các tham số quá cụ thể (Student-t, 40-day, Sharpe 2.33).
- **Nguyên nhân gốc (Root Cause):** Trong `research.py` (dòng 472-477), `eff_hypothesis` lấy trực tiếp từ `hypothesis_payload.anomaly_name` hoặc nội dung text của bài báo mà không đi qua bước tổng hợp/khái quát hóa cơ chế kinh tế.
- **Tác động (Impact):** Gây ô nhiễm ngữ cảnh (context poisoning) cho các node hạ nguồn (`hypothesis_agent` và `planner_agent`), làm cho các prompt hạ nguồn bị phình to và định hướng LLM theo các thông số cố định của bài báo thay vì tự do sáng tạo.
- **Hướng khắc phục (Recommended Fix Direction):** Chuẩn hóa `ResearchPacketBuilder` để trích xuất thuần túy cơ chế kinh tế (economic mechanism), bất cân xứng thông tin (anomaly), chiều tác động (direction) và chân trời đầu tư (horizon), loại bỏ các tên mô hình hoặc tham số định lượng cụ thể của bài báo.

---

### Phát hiện 2: Intent Accumulation & Over-constraint Gây Đứt gãy Chuỗi Pipeline (EXPRESSION_GATE_BLOCKED)
- **Node / Span Name:** `hypothesis_agent` / `_hypothesis_agent` (`src/brain_research/graph/nodes/hypothesis_nodes.py`, dòng 580-607 & `src/brain_research/application/pipeline_contracts.py`)
- **Bằng chứng (Evidence):**
  - **CSDL SQLite:** Bảng `research_hypotheses`, Thẻ giả thuyết `hyp-fa48ae014957bf905fe437c0` chứa mảng `required_intents` gồm 28 intent (`est_eps`, `est_sales`, `est_ebitda`, `est_net_income`, `est_recommendation`, `target_price`, `target_price_mean`, `eps_estimate`, `recommendation_mean`, `eps_revisions`, `rating_upgrade_ratio`, `eps_est_revision`, `esg_score`, `esg_environmental`, `esg_social`, `esg_governance`, `sent_buzz`, `sent_sentiment_score`, `news_volume`, `sentiment_score`, `news_count`, `eps`, `min_net_income_guidance`, ...).
  - **Audit Events:** Event #185-#225 ghi nhận 6 sự kiện liên tiếp `EXPRESSION_GATE_BLOCKED_HYPOTHESIS_POPPED_NEXT` và kết thúc bằng `EXPRESSION_GATE_BLOCKED` làm run chuyển sang trạng thái `BLOCKED`.
- **Vấn đề / Sự cố (Issue/Problem):** `hypothesis_agent` tự do kê khai danh sách `required_intents` quá lớn (28 intent). Khi `expression_agent` sinh biểu thức FASTEXPR (thường chỉ kết hợp 2-4 trường dữ liệu), cổng `expression_coverage` phát hiện thiếu 23/28 intent, coi biểu thức là không đáp ứng thẻ giả thuyết (`EXPRESSION_MISSING_INTENT`) và reject toàn bộ 6 giả thuyết liên tiếp.
- **Nguyên nhân gốc (Root Cause):** Prompt của `hypothesis_agent` (dòng 598-601) không giới hạn số lượng `required_intents` tối đa cho một giả thuyết và không ép buộc LLM chỉ được chọn các intent khả thi trên catalog hiện tại. Thêm vào đó, `FieldIntentMapper` gán các proxy gượng ép (ví dụ: gán `esg_social` -> `vwap` với điểm tương đương 0.6).
- **Tác động (Impact):** Làm cho toàn bộ hệ thống rơi vào trạng thái bế tắc (`BLOCKED`), không sinh được bất kỳ alpha candidate nào cho Packet 3 dù đã tốn chi phí gọi LLM.
- **Hướng khắc phục (Recommended Fix Direction):**
  1. Giới hạn số lượng `required_intents` trong thẻ giả thuyết (tối đa 3 - 5 core intents cho một thẻ giả thuyết).
  2. Ràng buộc cứng `hypothesis_agent` chỉ được chọn intent có trong catalog thực tế của vùng/vũ trụ đang chạy, loại bỏ các intent không tồn tại như ESG hay News Volume khi catalog không hỗ trợ.

---

### Phát hiện 3: Disconnected Context - Mất Kết nối giữa Giả thuyết Kinh tế và Trường Dữ liệu Truy xuất
- **Node / Span Name:** `expression_agent` / `_expression_agent` (`src/brain_research/graph/nodes/expression_nodes.py` & `src/brain_research/application/generation.py`)
- **Bằng chứng (Evidence):**
  - **Audit Event #47 (`CANDIDATES_GENERATED`):** Giả thuyết 2 (`hyp-4463e0d3f87a687ddcb515c6`) có chủ đề: *"Sovereign Spread & Currency Regime Spillover Dynamics: Foreign exchange volatility and sovereign yield differentials..."*.
  - **Selected Prompt Fields:** `['exchange', 'market', 'returns', 'forward_price_1080', 'beta_last_30_days_spy', 'beta_last_60_days_spy', 'beta_last_90_days_spy', 'correlation_last_30_days_spy', 'systematic_risk_last_30_days', 'return_assets', 'ebitda', 'assets']`.
  - **Biểu thức do LLM sinh ra:** `group_rank(subtract(subtract(rank(cap),rank(returns)),rank(beta_last_90_days_spy)),exchange)`.
- **Vấn đề / Sự cố (Issue/Problem):** Giả thuyết đặt ra là nghiên cứu chênh lệch trái phiếu chính phủ (sovereign yield differentials) và biến động tỷ giá (FX volatility). Tuy nhiên, catalog dữ liệu không có các trường FX/Sovereign này. Bộ chọn trường động đã nạp danh sách các trường rủi ro cổ phiếu cơ bản (`beta_last_90_days_spy`, `returns`, `cap`). LLM đành phải sinh ra biểu thức quy mô vốn và beta cổ phiếu thuần túy, hoàn toàn không liên quan đến giả thuyết ban đầu.
- **Nguyên nhân gốc (Root Cause):** Khâu kiểm tra tính khả thi của giả thuyết (Hypothesis Feasibility Check) trước khi gửi sang `expression_agent` không phát hiện ra sự thiếu hụt trường dữ liệu phù hợp với chủ đề Sovereign/FX, vẫn cho phép nạp các trường mặc định không liên quan.
- **Tác động (Impact):** Lãng phí tài nguyên mô phỏng cho các biểu thức không phản ánh đúng giả thuyết kinh tế; thông tin phản hồi từ mô phỏng không đóng góp giá trị cho việc kiểm chứng giả thuyết ban đầu.
- **Hướng khắc phục (Recommended Fix Direction):** Bổ sung bước Feasibility Gate tại `hypothesis_agent` / `planner_agent`: Nếu chủ đề giả thuyết yêu cầu nhóm dữ liệu mà catalog hiện tại không hỗ trợ (như FX/Sovereign), hệ thống phải loại bỏ hoặc xoay trục (pivot) giả thuyết ngay từ đầu thay vì nạp trường ngẫu nhiên.

---

### Phát hiện 4: Vi phạm Quy tắc Prompt - Chỉ định Phương thức Sửa lỗi Cưỡng bức trong Diagnostic Feedback
- **Node / Span Name:** `analyze` / `build_simulation_diagnostics` (`src/brain_research/application/analysis.py`, dòng 353, 401, 438, 1417)
- **Bằng chứng (Evidence):**
  - **Mã nguồn:** `src/brain_research/application/analysis.py`:
    - Dòng 353: `f"Apply time-series moving average smoothing (e.g. ts_mean({snt_field}, 5)) "`
    - Dòng 401: `f"Apply time-series smoothing to '{fault_culprit}' or increase lookback window."`
    - Dòng 438: `f"Apply sector neutralization 'group_neutralize({fault_culprit}, subindustry)' "`
  - **Audit Event #38 & #56:** `Actionable prescription: Apply time-series moving average smoothing (e.g. ts_mean(snt_buzz_bfl, 5)) or decay filtering to reduce daily turnover noise.`
- **Vấn đề / Sự cố (Issue/Problem):** Phản hồi chẩn đoán định lượng gửi lại cho LLM chứa các câu lệnh chỉ định toán tử cụ thể (`Apply ts_mean...`, `Apply group_neutralize...`), ép buộc LLM phải sử dụng các hàm toán học nhất định.
- **Nguyên nhân gốc (Root Cause):** Chuỗi định dạng báo cáo chẩn đoán trong `analysis.py` viết cứng các mẫu câu lệnh đề xuất toán tử.
- **Tác động (Impact):** Vi phạm nghiêm trọng Quy tắc `LLM_PROMPT_RULES.md` (Mục 2.3 - Prescriptive Remediation Prohibited). Làm mất tính tự do sáng tạo của LLM, biến LLM thành công cụ chèn hàm theo chỉ thị thay vì tự suy luận cấu trúc toán học tối ưu.
- **Hướng khắc phục (Recommended Fix Direction):** Chuyển đổi toàn bộ báo cáo chẩn đoán sang dạng chỉ số định lượng khách quan và phân tích đánh đổi (trade-offs), ví dụ: *"Turnover quan sát được là 0.87 (ngưỡng tối đa 0.70); biến động tập trung ở thành phần tần số cao X"*, tuyệt đối không đưa tên toán tử cụ thể (`ts_mean`, `group_neutralize`) vào đề xuất.

---

### Phát hiện 5: Hardcode Khái niệm Thời gian & Quy tắc Cú pháp trong System Prompt
- **Node / Span Name:** `expression_agent` / `_build_system_prompt` (`src/brain_research/application/generation.py`, dòng 2755, 2782)
- **Bằng chứng (Evidence):**
  - **Mã nguồn:** `src/brain_research/application/generation.py`:
    - Dòng 2782: `"LOOKBACK HORIZON ALIGNMENT GUIDELINES: Holding Horizon = 1-2 days (Ultra-Short), Holding Horizon = 5-10 days (Short), Holding Horizon = 20-60 days (Medium). Choose temporal parameters from the research horizon and catalog contracts..."`
    - Dòng 2755: `"Group operators require a valid group classification field... 3-argument group operators (such as weighted group statistics) require 3 arguments..."`
- **Vấn đề / Sự cố (Issue/Problem):** System prompt chứa các quy tắc viết cứng về các mốc thời gian lookback (1-2, 5-10, 20-60 days) và hướng dẫn cấu trúc toán tử tĩnh.
- **Nguyên nhân gốc (Root Cause):** Việc đưa văn bản cố định vào chuỗi prompt thay vì trích xuất động từ `EvaluationPolicy` hoặc metadata toán tử của `BrainCatalog`.
- **Tác động (Impact):** Vi phạm Quy tắc `LLM_PROMPT_RULES.md` Mục 3 & 4 (Zero Hardcoded Prescriptive Recipes). Hạn chế không gian tìm kiếm thông số của LLM.
- **Hướng khắc phục (Recommended Fix Direction):** Xóa bỏ các chuỗi hướng dẫn phân mốc cố định; truyền chân trời nắm giữ (`holding_horizon_days`) và các ngưỡng định lượng một cách linh hoạt theo đúng dữ liệu của `EvaluationPolicy` hiện hành.

---

### Phát hiện 6: Đột biến Cục bộ Lặp lại (Local Mutation Bottleneck) Thiếu Tính Đa dạng Cấu trúc
- **Node / Span Name:** `expression_agent` / `AlphaAgent.mutate_expression` (`src/brain_research/agents/alpha_agent.py`)
- **Bằng chứng (Evidence):**
  - **Bảng candidates:** Đối với Packet 1, ứng viên gốc `candidate-edf0e877...` và 4 đột biến kế tiếp:
    1. `group_neutralize(multiply(ts_zscore(sales_estimate_average,20),add(ts_zscore(snt_buzz_bfl,10),rank(analyst_revision_rank_derivative))),sector)`
    2. `ts_decay_linear(group_neutralize(group_rank(multiply(ts_zscore(...),add(...)),subindustry),subindustry),4)`
    3. `group_neutralize(group_rank(ts_decay_linear(multiply(ts_zscore(...),add(...)),10),subindustry),subindustry)`
    4. `ts_decay_linear(group_neutralize(multiply(group_rank(ts_zscore(...)),group_rank(add(...))),subindustry),5)`
    5. `ts_mean(group_neutralize(multiply(group_rank(ts_zscore(...)),group_rank(add(...))),subindustry),5)`
- **Vấn đề / Sự cố (Issue/Problem):** Tất cả 4 bước đột biến chỉ xoay quanh việc bọc các hàm biến đổi ngoài (`ts_decay_linear`, `group_rank`, `ts_mean`) lên cùng một cụm nhân tố `sales_estimate_average * (snt_buzz_bfl + analyst_revision_rank_derivative)`. Khi cụm nhân tố gốc có Sharpe thấp (0.17 - 0.61), việc bọc hàm biến đổi ngoài không thể giúp alpha đạt mốc Sharpe hurdle 1.25.
- **Nguyên nhân gốc (Root Cause):** Hàm đột biến biểu thức (`mutate_expression`) bị rập khuôn vào các phép biến đổi hình thức (wrapper transformations) thay vì tái cấu trúc lại lõi toán học hoặc thay đổi sự kết hợp nhân tố khi tín hiệu gốc yếu.
- **Tác động (Impact):** Tốn 5 chu kỳ mô phỏng lặp lại trên cùng một ý tưởng thất bại mà không đạt được chỉ số mong muốn.
- **Hướng khắc phục (Recommended Fix Direction):** Khi tín hiệu gốc bị đánh giá Sharpe < 0.80, chiến lược đột biến phải kích hoạt cơ chế "Structural Mutation" - cho phép thay đổi cấu trúc lõi hoặc thay thế thành phần nhân tố thay vì chỉ áp dụng các hàm bọc ngoài.

---

## 5. Tổng hợp Bảng Kết quả Kiểm toán theo Node

| Node Name | Tên Span / Function | Loại Lỗi (Issue Type) | Mức độ | Trạng thái Tuân thủ Rule |
|---|---|---|---|---|
| `research_agent` | `ResearchPacketBuilder.build` | Raw Abstract Ingestion / Context Poisoning | High | **NON-COMPLIANT** (Nhồi text thô bài báo) |
| `hypothesis_agent` | `_hypothesis_agent` | Intent Accumulation (28 intents) -> Gate Block | Critical | **NON-COMPLIANT** (Ép intent không có trong catalog) |
| `expression_agent` | `_expression_agent` | Disconnected Context (Hypothesis vs Catalog Fields) | High | **NON-COMPLIANT** (Mất kết nối ngữ cảnh) |
| `expression_agent` | `_build_system_prompt` | Hardcoded Lookback & Syntax Rules | Medium | **NON-COMPLIANT** (Hardcode quy tắc) |
| `analyze` | `build_simulation_diagnostics` | Prescriptive Operator Remediation | High | **NON-COMPLIANT** (Chỉ định toán tử cưỡng bức) |
| `alpha_agent` | `mutate_expression` | Local Mutation Bottleneck | Medium | **NEEDS IMPROVEMENT** (Thiếu đa dạng cấu trúc) |

---

## 6. Kế hoạch Khắc phục Đề xuất (Actionable Remediation Plan)

1. **Khắc phục `hypothesis_agent` (Ưu tiên Cao nhất):**
   - Đặt giới hạn cứng `max_intents = 4` trong `CanonicalHypothesisCard`.
   - Lọc bỏ ngay các intent không thuộc danh mục trường hiện tại của `BrainCatalog` trước khi tạo thẻ giả thuyết.
2. **Khắc phục `analyze` / Diagnostic Engine:**
   - Sửa toàn bộ văn bản trong `build_simulation_diagnostics` (`analysis.py`) để chỉ báo cáo chỉ số định lượng (PnL, Turnover, Sharpe, Drawdown) và nguyên nhân toán học tổng quát; loại bỏ hoàn toàn các cụm từ chỉ định toán tử như `Apply ts_mean...` hay `Apply group_neutralize...`.
3. **Khắc phục `research_agent`:**
   - Chuẩn hóa văn bản tóm tắt bài báo khoa học trong `ResearchPacketBuilder` thành phát biểu cơ chế kinh tế định tính 1-2 câu, loại bỏ các tham số riêng biệt của bài báo.
4. **Khắc phục `expression_agent`:**
   - Xóa bỏ các đoạn văn bản hardcode mốc thời gian lookback trong `generation.py`.
   - Bổ sung bước Feasibility Check tại `planner_agent` để từ chối các giả thuyết yêu cầu nhóm dữ liệu không có trong catalog trước khi chuyển sang sinh biểu thức.
