# Báo cáo Kiểm toán Prompt và Ngữ cảnh LLM (Iteration 3)

**Trạng thái:** ACTIVE / AUDIT_REPORT  
**Ngày cập nhật:** 2026-09-17  
**Mục tiêu:** Báo cáo kiểm toán chuyên sâu về chất lượng prompt, luồng ngữ cảnh (context flow), ranh giới ngôn ngữ, và khả năng sáng tạo / pivot của các node call LLM trong lượt chạy research loop `run-ccd67f62-248d-468b-89cc-bde1d36f557f` (Trace ID: `4f8f714dbce57a53a3f1a2a5d78bee7a`).  
**Nguồn tham chiếu:**
- Quy tắc thiết kế prompt: `docs/dev_rules/LLM_PROMPT_RULES.md`
- Quy tắc tài liệu: `docs/dev_rules/AI_DOCUMENT_RULES.md`
- Trace Detail File: `.local/trace_iter3_4f8f714d.json`
- Database kiểm chứng: `.local/brain-research.db`
- Quyết định chuẩn hóa prompt: `docs/decisions/worldquant-brain-prompt-debiasing-and-english-standardization.md`

**Assumption:**
- Dữ liệu trace trong `.local/trace_iter3_4f8f714d.json` phản ánh chính xác 100% các cuộc gọi LLM (17 lượt GENERATION) thực tế diễn ra trong lượt chạy.
- Auditor thực hiện nhiệm vụ kiểm toán độc lập và lập tài liệu kỹ thuật theo `docs/dev_rules/`, tuyệt đối không chỉnh sửa source code ứng dụng trong lượt audit này.

**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Prime Audit Agent  
**Change log:** 2026-09-17 — Khởi tạo báo cáo kiểm toán chi tiết cho lượt chạy Iteration 3.

---

## 1. Tóm tắt Tổng quan lượt chạy (Trace Summary)

- **Run ID:** `run-ccd67f62-248d-468b-89cc-bde1d36f557f`
- **Trace ID:** `4f8f714dbce57a53a3f1a2a5d78bee7a`
- **Kết quả lượt chạy:** `COMPLETED_WITHOUT_SUBMISSION` (Thực hiện 2 iteration, sinh 4 batch alpha, 11 mô phỏng thực tế WQ API, 0 alpha đạt ngưỡng phê duyệt).
- **Tổng số lượt gọi LLM (GENERATION nodes):** 17 lượt gọi, gồm:
  - 2 lượt `llm:HypothesisFormulation` (Node giả thuyết)
  - 4 lượt `llm:GeneratedAlphaBatch` (Node sinh biểu thức alpha)
  - 11 lượt `llm:SynthesisReflection` (Node tổng hợp & phản hồi rút kinh nghiệm)
- **Mô hình LLM sử dụng:** `gemini-3.8-flash-high`

---

## 2. Chi tiết Đánh giá 8 Câu hỏi Kiểm toán Bắt buộc

### Câu hỏi 1: Có context nào conflict, mâu thuẫn hoặc instruction chồng chéo không?

#### Phát hiện 1.1: Mâu thuẫn về chỉ thị Time-Series Smoothing trong Prompt Sinh Alpha
- **Node/Span:** `llm:GeneratedAlphaBatch` (Span IDs: `17b67b325a012f2a`, `533e2e1fc7fcdb1b`, `819b3a2cb730b7ee`, `61371863a0dc35c1`)
- **Input/Prompt thực tế:** Trong System Prompt của Alpha Generation chứa đồng thời 2 dòng chỉ thị:
  1. Line A: *"Return Factor Smoothing & Turnover Control: High-frequency price return inputs should be smoothed with rolling time-series operators over multi-day lookback horizons..."*
  2. Line B: *"Ensure signal persistence and turnover align with the economic horizon. Rely on structural persistence, regime triggers, long-window statistics, or simulation-level portfolio decay rather than forcing redundant time-series smoothing."*
- **Evidence từ Trace:** Prompt xuất hiện 2 câu chỉ thị trái ngược hoàn toàn: một bên bắt buộc smoothing bằng time-series operators, một bên cấm ép buộc smoothing thừa thãi.
- **Vấn đề:** Instruction bị chồng chéo và mâu thuẫn trực tiếp (Direct Contradiction).
- **Root Cause:** Quá trình lắp ghép prompt (Prompt Assembly) ghép nhiều khối template từ các phiên bản khác nhau mà không qua bộ lọc de-duplication / conflict resolver.
- **Impact:** LLM bị bối rối trong việc chọn có nên bọc `ts_decay_linear` hay không, dẫn đến việc sinh công thức thiếu nhất quán.
- **Hướng xử lý đề xuất:** Chuẩn hóa khối Dynamic Hygiene Constraints, chỉ giữ lại câu chỉ thị mang tính generic theo `LLM_PROMPT_RULES.md` (để simulation feedback quyết định việc smoothing).

#### Phát hiện 1.2: Mâu thuẫn giữa Opportunity Allocation Contract và Mapped Allowed Fields
- **Node/Span:** `llm:GeneratedAlphaBatch` (User Prompt)
- **Input/Prompt thực tế:**
  - Mục `IMMUTABLE OPPORTUNITY ALLOCATION CONTRACT` ghi: `Candidate fields: analyst_revision_rank_derivative, anl4_adjusted_netincome_ft, anl4_bvps_flag, adj_net_income_stddev, anl4_fs_basic_splt_v4_nd_div_estimate...`
  - Nhưng ngay dưới đó, mục `SEMANTIC INTENT CONTRACT` và `Allowed fields` lại ghi: `Allowed fields: sales_estimate_count_2, snt_buzz_ret`.
- **Evidence từ Trace:** `IMMUTABLE OPPORTUNITY ALLOCATION CONTRACT` đưa ra 11 trường khác nhau, nhưng `Allowed fields` lại giới hạn đúng 2 trường.
- **Vấn đề:** Khung hợp đồng cơ hội cung cấp danh sách trường mâu thuẫn với danh sách trường được phép sử dụng.
- **Root Cause:** Hàm compiler lấy danh sách trường từ Allocation Contract thô ban đầu chèn vào prompt, trong khi bộ catalog retriever lại lọc ra 2 trường khả thi theo intent mapping.
- **Impact:** LLM nhận được tin hiệu nhiễu về các trường khả dụng, có thể cố tình gọi các trường nằm ngoài `Allowed fields` làm gãy bước AST validation.
- **Hướng xử lý đề xuất:** Đồng bộ hóa khối Allocation Contract để chỉ hiển thị các trường đã qua bộ lọc catalog resolver.

---

### Câu hỏi 2: Context có đủ và đúng với mục đích của node không?

#### Phát hiện 2.1: Thiếu trường phân loại nhóm (Group Classification Fields) trong Prompt Sinh Alpha
- **Node/Span:** `llm:GeneratedAlphaBatch` (User Prompt)
- **Input/Prompt thực tế:** Prompt liên tục yêu cầu LLM:
  - *"Multi-Factor Product Normalization: wrap each constituent factor in group_rank(factor, group)..."*
  - Educational feedback: *"Candidate evaluation identified portfolio weight concentration... apply subindustry cross-sectional neutralization wrappers..."*
  - Tuy nhiên danh sách `Allowed fields` chỉ bao gồm: `sales_estimate_count_2`, `snt_buzz_ret` (hoặc `snt_buzz`). KHÔNG có bất kỳ trường group nào như `subindustry`, `industry`, `sector`.
- **Evidence từ Trace:** Prompt cho phép các toán tử `group_neutralize(x, group)`, `group_rank(x, group)` nhưng danh sách `Allowed fields` không hề có `subindustry`.
- **Vấn đề:** Context không đủ trường phân loại nhóm để thực hiện chỉ thị được yêu cầu.
- **Root Cause:** Catalog retrieval chỉ lọc trường dữ liệu ma trận (matrix fields) theo intent mà quên bổ sung các trường thuộc tính nhóm cố định (group classification attributes) vào danh sách `Allowed fields`.
- **Impact:** LLM phải tự đoán biến `subindustry` (dẫn đến thành công may rủi) hoặc bị hạn chế không thể dùng các toán tử nhóm.
- **Hướng xử lý đề xuất:** Tự động đưa các trường nhóm chuẩn (`subindustry`, `industry`, `sector`) vào `Allowed fields` khi catalog cho phép các toán tử Group.

#### Phát hiện 2.2: Thiếu Intent cốt lõi `analyst_estimates` trong System Prompt ở Gen 0
- **Node/Span:** `llm:HypothesisFormulation` (Generation 0 - Span `646c407bbcd9783f`)
- **Input/Prompt thực tế:** System prompt liệt kê: `CATALOG-BACKED CONCEPTUAL INTENTS: sentiment_score, bid_ask_spread, capitalization_factor, financial_factor, sentiment_factor, technical_factor.`
- **Evidence từ Trace:** Danh sách intent trên hoàn toàn vắng mặt `analyst_estimates` mặc dù chủ đề nghiên cứu được giao ở User Prompt là `ANALYST_SENTIMENT` / `Analyst Consensus Revisions`.
- **Vấn đề:** Missing Intent Context.
- **Root Cause:** Fallback static intent list (`_CATALOG_INTENT_FALLBACKS`) trong `hypothesis_formulation.py` ở thời điểm Gen 0 chưa nạp đầy đủ các intent từ catalog động.
- **Impact:** LLM ở Gen 0 bị ép phải chọn `target_intents: ["sentiment_factor", "sentiment_score", "capitalization_factor"]` thay vì chọn đúng intent dự báo nhà phân tích (`analyst_estimates`).
- **Hướng xử lý đề xuất:** Đảm bảo `_CATALOG_INTENT_FALLBACKS` lấy đầy đủ danh mục intent động từ `BrainCatalog`.

---

### Câu hỏi 3: Output/context từ các node trước có thực sự được truyền vào và có giá trị sử dụng không? (Kiểm tra xem LLM formulation & pivot đã hoạt động trơn tru không!)

#### Phát hiện 3.1: Đứt gãy luồng xoay trục (Pivot Failure) & Lặp lại Giả thuyết Thất bại
- **Node/Span:** Trình tự `SynthesisReflection` -> `HypothesisFormulation` -> `GeneratedAlphaBatch`
- **Input/Prompt & Evidence từ Trace:**
  - Qua 11 lần phản hồi mô phỏng (`SynthesisReflection`), LLM kết luận nhất quán:
    * conclusion: *"Analyst target price consensus revisions conditioned on low news media volume consistently fail to produce actionable alpha... due to excessive signal noise introduced by media volume metrics."*
    * next_actions: *"Pivot away from media volume metrics...", "Cease using raw news media volume metrics..."*
  - **Tuy nhiên:** Ở lượt `GeneratedAlphaBatch` tiếp theo (Gen 5, Gen 9, Gen 13), prompt vẫn bị khóa cứng ở 2 trường `sales_estimate_count_2` và `snt_buzz_ret`!
  - **Đặc biệt:** Output của Gen 5 (Iteration 1 batch 2) trả về nội dung `hypothesis` giống hệt 100% văn bản giả thuyết của Gen 1 (`"Cross-sectional stocks exhibiting strong positive analyst consensus revisions paired with non-extreme, moderately positive news sentiment..."`).
- **Vấn đề:** Khuyến nghị xoay trục (Next Actions Pivot) từ `SynthesisReflection` hoàn toàn bị vô hiệu hóa khi truyền downstream. Hệ thống không thể chuyển đổi danh mục trường (field catalog).
- **Root Cause:**
  1. `research_decision` / `planner_agent` không cập nhật danh sách Intent hoặc Category mới dựa trên `next_actions` của Reflection.
  2. Catalog Intent Resolver bị trơ (stuck), luôn ánh xạ chủ đề `ANALYST_SENTIMENT` ra đúng 2 trường cũ (`sales_estimate_count_2` & `snt_buzz_ret`).
- **Impact:** Hệ thống rơi vào vòng lặp vô tận (Infinite Loop of Failed Repetitions), tiêu tốn token và tài nguyên mô phỏng mà không tạo ra bất kỳ thử nghiệm mới nào.
- **Hướng xử lý đề xuất:** Thêm cơ chế "Blacklist Failed Field Combinations" vào Planner Agent. Khi Reflection kết luận một cặp dataset/field bị nhiễu (`NOISY_SUBTERM`), Planner phải ép buộc Catalog Resolver chọn Intent/Category khác.

---

### Câu hỏi 4: Có context bị mất, overwrite, truncate, stale hoặc truyền sai không?

#### Phát hiện 4.1: Nhiễm bẩn danh sách Công thức Mẫu Mực (`HIGH-PERFORMING SIGNAL LINEAGE TOPOLOGY`) bằng Alpha Thất bại
- **Node/Span:** `llm:GeneratedAlphaBatch` (Gen 5 - Span `533e2e1fc7fcdb1b`, Gen 9 - Span `819b3a2cb730b7ee`)
- **Input/Prompt thực tế:**
  Mục `HIGH-PERFORMING SIGNAL LINEAGE TOPOLOGY` ở Gen 5 và Gen 9 nạp công thức:
  `- scale(ts_covariance(ts_zscore(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number,20),rank(ts_mean(snt_buzz_ret,5)),20))`
- **Evidence từ Trace/DB:** Công thức trên chính là ứng viên `candidateb6-smut-38c80b69` được sinh ở Gen 1 và đã bị FAILED trong mô phỏng (Sharpe = -0.23, Fitness = -0.04)!
- **Vấn đề:** Context truyền sai dữ liệu: Một công thức thất bại thảm hại lại được gắn nhãn là "High-Performing Signal Lineage Exemplar" và nạp vào prompt cho LLM học theo.
- **Root Cause:** Hàm thu thập lineage topology lấy nhãn từ các ứng viên vừa khởi tạo mà không lọc theo trạng thái kiểm duyệt (`passed == True` hoặc `Sharpe >= 1.25`).
- **Impact:** LLM bị lừa rằng cấu trúc `ts_covariance` giữa EPS number và sentiment return là cấu trúc thành công cao, dẫn tới việc tiếp tục sinh các biến thể của biểu thức lỗi này.
- **Hướng xử lý đề xuất:** Lọc nghiêm ngặt danh sách Lineage Topology, chỉ chấp nhận các biểu thức có `evaluation.passed == True` hoặc `Sharpe >= 1.25`.

---

### Câu hỏi 5: Có thông tin dư thừa làm loãng context hoặc gây context rot không?

#### Phát hiện 5.1: Nạp bài báo ngoài ngành không liên quan (Academic Noise) vào Prompt Giả thuyết
- **Node/Span:** `llm:HypothesisFormulation` (User Prompt ở Gen 0 & Gen 8)
- **Input/Prompt thực tế:** User prompt nạp các bài báo NBER:
  - Article 1: *'Spillover Effects of Regulatory Inspections: Evidence from OSHA'* (Thanh tra an toàn lao động OSHA)
  - Article 2: *'How Disability Benefits in Early Life Affect Adult Outcomes'* (Trợ cấp tàn tật trẻ em SSI)
  - Article 3: *'Racial Dynamics of Federal Property Buyouts in Flood-Prone Areas'* (Mua lại nhà vùng lũ lụt)
  Và bài blog Quantpedia: *'Quantpedia in August 2026: Hello all, We hope you had a great end to the summer...'*
- **Evidence từ Trace:** Các bài báo trên hoàn toàn không liên quan đến tài chính định lượng, alpha chứng khoán hay analyst revisions.
- **Vấn đề:** Context bị làm loãng nặng nề (Context Contamination / Distraction Noise).
- **Root Cause:** Bộ lọc bài báo từ `research_agent` chỉ lọc theo từ khóa thô hoặc RSS feed mà thiếu bước kiểm tra Relevance Score đối với chủ đề alpha chứng khoán.
- **Impact:** LLM bị phân tán sự chú ý, giảm khả năng tập trung vào cơ chế kinh tế cốt lõi của thị trường chứng khoán.
- **Hướng xử lý đề xuất:** Thêm bộ lọc ngữ nghĩa (Semantic Relevance Gate) loại bỏ các bài báo thuộc lĩnh vực xã hội, y tế, chính sách lao động trước khi đưa vào Research Packet.

#### Phát hiện 5.2: Prompt Sinh Alpha bị Phình to và Cắt vụn (Context Rot trong Alpha Generation)
- **Node/Span:** `llm:GeneratedAlphaBatch` (User Prompt)
- **Input/Prompt thực tế:** Kích thước prompt lên tới 14,479 ký tự (~3,600 tokens). Mục `Known High Self-Correlation Directives` liệt kê 60+ chuỗi công thức bị rò rỉ; mục `STRICT NEGATIVE CONSTRAINTS` nhồi nhét hàng chục chuỗi bị cắt dở dạng: `group_neutralize(add(add(add(add(add(sales,min_adjusted_net_income_guidance),wor)`.
- **Evidence từ Trace:** Prompt phình to với vô số đoạn text trùng lặp và chuỗi bị cắt vụn do truncate.
- **Vấn đề:** Tràn ngập thông tin dư thừa, làm giảm mật độ thông tin hữu ích (Context Density Decay).
- **Root Cause:** Hàm `compress_correlation_feedback` và `compress_research_evidence` thực hiện nối chuỗi string thô mà không gom nhóm theo motif toán học.
- **Impact:** LLM bỏ qua các chỉ thị quan trọng nằm ở giữa prompt do hiện tượng "Lost in the Middle".
- **Hướng xử lý đề xuất:** Nén dữ liệu phản hồi tương quan thành các mẫu motif tổng quát thay vì liệt kê danh sách string dài hàng trăm dòng.

---

### Câu hỏi 6: Có hardcode/assumption/constraint nào khiến LLM bị bias hoặc làm mất khả năng exploration không?

#### Phát hiện 6.1: Hardcode Biểu thức Alpha Mẫu vào Prompt (Vi phạm nghiêm trọng Quy tắc 2 - `LLM_PROMPT_RULES.md`)
- **Node/Span:** `llm:GeneratedAlphaBatch` (System Prompt & User Prompt)
- **Input/Prompt thực tế:** Mục `HIGH-PERFORMING SIGNAL LINEAGE TOPOLOGY` tiêm trực tiếp 8 công thức alpha hoàn chỉnh:
  - `group_neutralize(ts_decay_linear(multiply(group_rank(divide(subtract(open, close)...`
  - `group_neutralize(ts_decay_linear(multiply(group_rank(reverse(ts_zscore(returns, 20))...`
  - `rank(multiply(ts_zscore(sales_estimate_count_2,20),ts_zscore(snt_buzz_ret,10)))`
- **Evidence từ Trace:** Sự xuất hiện của các công thức mẫu cụ thể trong prompt.
- **Vấn đề:** Vi phạm trực tiếp Nguyên tắc 2 của `docs/dev_rules/LLM_PROMPT_RULES.md`: *"Tuyệt đối không bias / hardcode Sample Alpha vào prompt... Cấm đưa các biểu thức alpha mẫu cụ thể vào prompt... vì LLM sẽ sao chép hoặc biến thể cục bộ quanh các mẫu này thay vì tự sáng tạo."*
- **Root Cause:** Code kế thừa cũ trong `generation.py` vẫn giữ nguyên khối `HIGH-PERFORMING SIGNAL LINEAGE TOPOLOGY` dưới dạng công thức thô.
- **Impact:** LLM bị bẫy tư duy (Prompt Priming), liên tục chép lại mẫu `rank(multiply(ts_zscore(...), ...))` khiến 100% alpha sinh ra đều quanh quẩn một mô thức toán học.
- **Hướng xử lý đề xuất:** Gỡ bỏ hoàn toàn việc nhồi nhét công thức alpha mẫu. Thay bằng mô tả cơ chế kinh tế hoặc toán tử định tính theo đúng quy chuẩn `LLM_PROMPT_RULES.md`.

#### Phát hiện 6.2: Chỉ định Phương thức Khắc phục Cưỡng bức (Prescriptive Remediation)
- **Node/Span:** `llm:GeneratedAlphaBatch` (User Prompt - Phản hồi Mô phỏng Thất bại)
- **Input/Prompt thực tế:** Feedback ghi chỉ thị cưỡng bức:
  - *"Educational guidance: To resolve concentration risk and elevate risk-adjusted Sharpe, apply subindustry cross-sectional neutralization wrappers..."*
  - *"Educational guidance: Signal risk-adjusted returns can be improved by combining cross-sectional neutralization with multi-horizon temporal decay..."*
- **Evidence từ Trace:** Phản hồi chỉ định chính xác tên toán tử `group_neutralize` và nhóm `subindustry`.
- **Vấn đề:** Vi phạm Quy tắc 2 (`LLM_PROMPT_RULES.md` - Mục 2.3: "Chỉ định Phương thức Khắc phục Cưỡng bức"): *"Cấm phát lệnh chỉ định toán tử hoặc công thức sửa lỗi cụ thể khi mô phỏng thất bại... Thay vào đó: Chỉ báo cáo chỉ số định lượng quan sát được so với ngưỡng chính sách..."*
- **Root Cause:** Template phản hồi chẩn đoán trong `generation.py` tự động chèn câu chỉ thị "Educational guidance" mang tính cưỡng bức toán tử.
- **Impact:** Ép LLM phải dùng `subindustry` và `group_neutralize`, triệt tiêu khả năng LLM tự chọn các phương pháp xử lý khác (như winsorize, scale, rank, hay chọn universe rộng hơn).
- **Hướng xử lý đề xuất:** Loại bỏ câu lệnh hướng dẫn cưỡng bức; chỉ giữ lại báo cáo định lượng gap chỉ số (PnL, Sharpe, Fitness, Turnover) và lý do kiểm duyệt của WorldQuant.

---

### Câu hỏi 7: Prompt có khiến LLM lặp lại research/hypothesis/expression cũ hoặc bỏ qua knowledge mới không?

#### Phát hiện 7.1: Bẫy Lặp lại 2 Trường (2-Field Starvation Loop)
- **Node/Span:** `llm:GeneratedAlphaBatch` (Gen 1, Gen 5, Gen 9, Gen 13)
- **Input/Prompt & Output thực tế:**
  - Gen 1 Output: `rank(multiply(rank(ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number, 20)), rank(hump(snt_buzz_ret, 0.02))))`
  - Gen 5 Output: `rank(multiply(ts_zscore(sales_estimate_count_2, 20), hump(ts_zscore(snt_buzz_bfl, 20))))`
  - Gen 9 Output: `scale(multiply(rank(ts_delta(sales_estimate_count_2, 20)), rank(reverse(ts_mean(snt_buzz, 10)))))`
  - Gen 13 Output: `scale(ts_corr(ts_delta(sales_estimate_count_2, 10), ts_mean(snt_buzz_ret, 10), 20))`
- **Evidence từ Trace:** Toàn bộ 4 batch biểu thức được sinh ra trong suốt cả lượt chạy chỉ là các phép hoán vị toán học (zscore, rank, corr, covariance, delta) của ĐÚNG 2 TRƯỜNG DỮ LIỆU: `sales_estimate_count_2` và `snt_buzz_ret`.
- **Vấn đề:** LLM bị giam cầm trong một không gian tìm kiếm cực kỳ hẹp, hoàn toàn lặp lại các công thức cũ và bỏ qua toàn bộ kiến thức mới từ catalog (như dữ liệu giá, khối lượng, tài chính, biến động).
- **Root Cause:** Danh mục `Allowed fields` bị khóa cứng đúng 2 trường từ đầu đến cuối lượt chạy. Prompt mặc dù kêu gọi "Explore varied mathematical formulations and cross-category field combinations", nhưng lại không cung cấp trường nào khác để khám phá.
- **Impact:** 100% ứng viên alpha đều thất bại với cùng một lý do (nhiễu tín hiệu sentiment), gây lãng phí toàn bộ 100% ngân sách tính toán của lượt chạy.
- **Hướng xử lý đề xuất:** Đảm bảo bộ Catalog Field Retriever cấp tối thiểu 5-10 trường thuộc nhiều nhóm khác nhau (Price/Volume, Fundamental, Analyst, News) cho mỗi lượt sinh alpha.

---

### Câu hỏi 8: Đặc biệt audit chuỗi `research → hypothesis → generation`: research output có thực sự ảnh hưởng đến prompt và kết quả downstream không?

#### Phát hiện 8.1: Sự Đứt gãy Chuỗi Nghiên cứu Downstream (Research-to-Alpha Disconnect)
- **Chuỗi kiểm toán:** `research_agent` (Thu thập tin tức/bài báo) -> `hypothesis_agent` (Sinh Giả thuyết) -> `expression_agent` (Sinh Alpha) -> `browser_simulate` (Mô phỏng WQ) -> `analyze/evaluate` (Đánh giá) -> `SynthesisReflection` (Rút kinh nghiệm).
- **Phân tích chi tiết:**
  1. **Khâu Research:** `research_agent` thu thập các bài báo arXiv và tin tức. Tuy nhiên bài báo thu được chứa nhiều rác ngoài ngành (NBER).
  2. **Khâu Hypothesis:** `hypothesis_agent` nhận thông tin và sinh ra Giả thuyết hợp lý (ví dụ: "Media Attention Friction and Analyst Target Price Revision Drift"). Giả thuyết đề xuất dùng các intent: `analyst_estimates`, `sentiment_score`, `volume`, `returns`.
  3. **Điểm Đứt gãy (Disconnect Point):** Khi chuyển sang `expression_agent`, bộ Catalog Intent Resolver chỉ chọn 2 trường đại diện (`sales_estimate_count_2` và `snt_buzz_ret`), loại bỏ hoàn toàn các intent `volume` và `returns` mà Giả thuyết đã yêu cầu!
  4. **Khâu Generation:** `expression_agent` nhận 2 trường và bị ép phải sinh biểu thức dựa trên 2 trường này. Các thông tin nghiên cứu sâu sắc về "attention friction", "price drift" hay "return momentum" từ bài báo nghiên cứu hoàn toàn bị triệt tiêu, không thể chuyển hóa thành toán tử hay biểu thức tương ứng.
  5. **Khâu Reflection:** `SynthesisReflection` phát hiện mô phỏng thất bại do nhiễu tin tức, phát lệnh khuyến nghị dừng dùng tin tức. Nhưng khuyến nghị này KHÔNG ĐƯỢC CHUYỂN THÀNH HÀNH ĐỘNG ở lượt chạy tiếp theo do Catalog Resolver không chịu thay đổi tập trường.
- **Kết luận:** Chuỗi `research → hypothesis → generation` bị **đứt gãy tại mắt xích Catalog Field Resolution**. Research output chỉ có ảnh hưởng trên mặt chữ (văn bản Giả thuyết), nhưng HOÀN TOÀN KHÔNG ảnh hưởng đến công thức alpha thực tế ở downstream!

---

## 3. Bảng Tổng hợp Phát hiện & Hướng xử lý Đề xuất

| STT | Node / Span | Vấn đề cốt lõi | Nguyên nhân gốc rễ (Root Cause) | Tác động (Impact) | Hướng xử lý đề xuất (Proposed Resolution) |
|---|---|---|---|---|---|
| 1 | `GeneratedAlphaBatch` | Mâu thuẫn chỉ thị smoothing (bắt buộc vs cấm ép buộc) | Ghép trùng khối prompt template | LLM bối rối khi chọn toán tử smoothing | Chuẩn hóa khối Dynamic Hygiene, loại bỏ chỉ thị trái ngược |
| 2 | `GeneratedAlphaBatch` | Allocation contract liệt kê 11 trường khác biệt với 2 trường Allowed | Không đồng bộ giữa Allocation Contract và Catalog Resolver | LLM có thể gọi trường ngoài Allowed fields gây lỗi AST | Chỉ hiển thị các trường đã được catalog resolver phê duyệt trong prompt |
| 3 | `GeneratedAlphaBatch` | Yêu cầu `subindustry` neutralization nhưng Allowed fields không cấp `subindustry` | Catalog resolver chỉ lấy matrix fields, quên group attributes | LLM phải tự đoán trường nhóm hoặc không dùng được toán tử nhóm | Tự động bổ sung `subindustry`, `sector` vào Allowed fields |
| 4 | `HypothesisFormulation` | System prompt ở Gen 0 thiếu intent `analyst_estimates` | Fallback intent list tĩnh chưa cập nhật đầy đủ | LLM chọn sai intent ở lượt sinh giả thuyết đầu tiên | Lấy intent list động trực tiếp từ `BrainCatalog` |
| 5 | Trình tự Reflection -> Gen | Reflection yêu cầu dừng dùng news, nhưng Generation vẫn bị khóa ở trường news | Planner Agent không chuyển đổi Intent/Category theo next_actions | Lặp lại 100% công thức thất bại qua nhiều iteration | Thêm cơ chế Blacklist Field Pair khi Reflection phát hiện `NOISY_SUBTERM` |
| 6 | `GeneratedAlphaBatch` | Exemplar List chứa công thức đã FAILED (Sharpe -0.23) | Hàm thu thập topology không lọc theo trạng thái passed/Sharpe | LLM chép lại cấu trúc alpha đã thất bại | Lọc strictly lineage topology với điều kiện `passed == True` & `Sharpe >= 1.25` |
| 7 | `HypothesisFormulation` | Nạp bài báo ngoài ngành (OSHA, trợ cấp tàn tật, mua nhà lũ lụt) | Research agent thiếu bộ lọc Relevance Score cho tài chính | Loãng context, phân tán sự chú ý của LLM | Thêm Semantic Relevance Filter trước khi đưa bài báo vào Research Packet |
| 8 | `GeneratedAlphaBatch` | Prompt phình to >14k chars, chứa danh sách string bị cắt vụn | Gom chuỗi feedback tương quan thô không qua nén motif | Context rot, làm mờ các chỉ thị quan trọng | Nén feedback tương quan thành dạng motif toán học tổng quát |
| 9 | `GeneratedAlphaBatch` | Hardcode 8 công thức alpha mẫu cụ thể vào System/User prompt | Vi phạm Quy tắc 2 (`LLM_PROMPT_RULES.md`) | Bias tư duy LLM, khiến 100% alpha bị chép lại khuôn mẫu | Gỡ bỏ toàn bộ biểu thức mẫu cụ thể khỏi prompt |
| 10 | `GeneratedAlphaBatch` | Feedback đưa ra hướng dẫn cưỡng bức toán tử (`subindustry`, `group_neutralize`) | Vi phạm Quy tắc 2 (`LLM_PROMPT_RULES.md` mục 2.3) | Ép buộc cấu trúc toán tử, triệt tiêu exploration | Chỉ cung cấp quantitative gap chỉ số và lý do rejection của WQ |
| 11 | `GeneratedAlphaBatch` | Bẫy lặp lại 2 trường (`sales_estimate_count_2` & `snt_buzz_ret`) | Catalog selection bị bó hẹp duy nhất 2 trường | 100% alpha trùng lặp biến thể toán học, không khám phá mới | Đảm bảo Catalog Retriever cấp từ 5-10 trường thuộc nhiều category |
| 12 | Trình tự R -> H -> G | Chuỗi research -> hypothesis -> generation bị đứt gãy ở Catalog Resolution | Intent từ Giả thuyết không được ánh xạ đầy đủ ra trường dữ liệu | Research output không ảnh hưởng tới biểu thức alpha downstream | Đồng bộ hóa Intent Mapper để bảo toàn 100% intent từ Giả thuyết |

---

## 4. Kết luận và Kiến nghị Hành động

Lượt chạy `run-ccd67f62-248d-468b-89cc-bde1d36f557f` (Trace `4f8f714dbce57a53a3f1a2a5d78bee7a`) đã hoàn thành về mặt tiến trình nhưng **thất bại hoàn toàn về mặt hiệu quả nghiên cứu alpha**, nguyên nhân gốc rễ nằm ở **chất lượng prompt và sự đứt gãy luồng ngữ cảnh**:

1. **Prompt vi phạm quy chuẩn dự án (`LLM_PROMPT_RULES.md`):** Đã nhồi nhét công thức alpha mẫu (hardcoded exemplars), đưa ra hướng dẫn khắc phục cưỡng bức (prescriptive remediation), và chứa nhiều chỉ thị mâu thuẫn trực tiếp.
2. **Hiện tượng "Thức ăn ngắt kết nối" (Field Starvation & Disconnect):** LLM bị khóa chặt trong bẫy 2 trường dữ liệu, khiến mọi nỗ lực sáng tạo toán học trở nên vô nghĩa.
3. **Bài học từ phản hồi bị bỏ rơi:** Phản hồi rút kinh nghiệm sâu sắc từ `SynthesisReflection` không được truyền tải thành hành động thực tế cho các bước Planner và Catalog Resolver ở iteration sau.

**Kiến nghị cho đội ngũ phát triển:** Cần thực hiện refactor luồng prompt assembly và catalog resolution theo đúng các hướng xử lý đề xuất ở Bảng 3 trước khi kích hoạt lượt chạy tiếp theo.
