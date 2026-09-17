# Báo cáo Kiểm toán Context & Prompt LLM (Iteration 1 Audit Report)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-17  
**Mục tiêu:** Kiểm toán chi tiết trace execution `fdd7677e00b6d0b76bf37d773276df95` của lượt chạy `run-4b86ea9a-6ff1-417b-bd3b-2826007d3452`, đánh giá tính nhất quán, hiệu quả truyền context, vi phạm quy tắc prompt và tác động downstream đối với chuỗi `research → hypothesis → generation → simulation`.  
**Nguồn tham chiếu:**  
- Trace detail log: `.local/trace_iter1_fdd7677e.json`  
- Database: `.local/brain-research.db`  
- Quy tắc thiết kế prompt: `docs/dev_rules/LLM_PROMPT_RULES.md`  
- Quy tắc tài liệu: `docs/dev_rules/AI_DOCUMENT_RULES.md`  
**Assumption:** Trace `fdd7677e00b6d0b76bf37d773276df95` phản ánh chính xác luồng thực thi LangGraph, các bản ghi Langfuse Telemetry và tương tác LLM direct API trong Iteration 1.  
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Auditor Agent  
**Change log:** 2026-09-17 — Khởi tạo báo cáo kiểm toán Iteration 1 chi tiết theo 8 tiêu chí kiểm tra prompt & context.

---

## 1. Tóm tắt Kết quả Kiểm toán (Executive Summary)

Lượt chạy `run-4b86ea9a-6ff1-417b-bd3b-2826007d3452` (trace `fdd7677e00b6d0b76bf37d773276df95`) bao gồm **145 observations**, thực hiện tổng cộng **9 lượt gọi LLM** (sử dụng mô hình `gemini-3.8-flash-high` qua Local Gateway Direct API `http://127.0.0.1:8317/v1`):
- **4 lượt gọi `llm:GeneratedAlphaBatch`** (Expression Generation Node)
- **5 lượt gọi `llm:SynthesisReflection`** (Analyze / Reflection Node)
- **0 lượt gọi LLM tại `hypothesis_agent`** (Bị bypass hoàn toàn do fallback deterministic scaffold)

### Kết quả Tổng quan:
1. **Phá vỡ Chuỗi `research → hypothesis → generation`:** Output từ `research_agent` (bài báo arXiv về tin tức sentiment & mô hình Student-t trên Russell 2000) **hoàn toàn không được chuyển hóa thành giả thuyết LLM**. Node `hypothesis_agent` đã bỏ qua bài báo và chọn các template giả thuyết có sẵn (`ResearchOpportunityEngine`), sau đó truyền dữ liệu không đồng bộ sang `expression_agent` (gửi claim bài báo sentiment kèm giả thuyết analyst revisions).
2. **Vi phạm nghiêm trọng Quy tắc Thiết kế Prompt (`LLM_PROMPT_RULES.md`):**
   - System prompt của `llm:GeneratedAlphaBatch` **hardcode trực tiếp hằng số metric** (`target Sharpe >= 1.25`, `target Fitness >= 1.00`, `target Turnover <= 0.70`), vi phạm Nguyên tắc 4.1 (Zero Magic Numbers).
   - System prompt ép buộc chỉ thị sửa lỗi cưỡng bức (*Prescriptive Remediation*: bắt buộc dùng `ts_decay_linear` và `group_neutralize`), vi phạm Nguyên tắc 2.3. Kết quả là **100% công thức sinh ra đều bị bọc `ts_decay_linear`**, làm triệt hạ khả năng tự do sáng tạo.
3. **Mâu thuẫn Trạng thái & Pop Queue Ngầm tại `expression_agent`:** Khi giả thuyết đầu vào bị catalog gate từ chối (do từ khóa proxy không khớp catalog sàn), `_expression_agent` tự động pop ngầm giả thuyết tiếp theo trong `hypothesis_queue` để gửi tới LLM. Điều này dẫn đến sự lệch pha nghiêm trọng giữa `hypothesis_id`, `plan_id` trong Graph State với nội dung prompt và công thức thực tế được sinh ra.
4. **Trôi Context (Context Rot) & Phình to Token:** Prompt gửi tới `expression_agent` phình to lên đến **24,000+ ký tự (~6,000 tokens)** cho mỗi lượt gọi, bị trùng lặp nhiều lần danh sách trường (`Allowed fields` trùng với `Allowed fields by Category`) và chứa các danh mục proxy hoàn toàn không hỗ trợ trên sàn WorldQuant (`macro_shift`, `sector_rotation`, `intermarket`).

---

## 2. Kiểm toán Chi tiết theo 8 Tiêu chí

### Tiêu chí 1: Context Conflict / Instruction Chồng chéo
- **Vấn đề 1.1: Mâu thuẫn giữa Ngưỡng Động và Directives Cố định trong System Prompt**
  - **Span/Node:** `expression_agent` -> `llm:GeneratedAlphaBatch` (Generations 0, 1, 5, 8)
  - **Prompt thực tế:** System prompt mở đầu bằng *"do not assume fixed metric thresholds"*, nhưng ở mục `METRIC OPTIMIZATION & FORMULATION DIRECTIVES` lại ghi rõ: *"Construct FASTEXPR expressions aggressively aimed at achieving high Sharpe ratio (target >= 1.25) and Fitness (target >= 1.00) while strictly controlling Turnover (target <= 0.70)."*
  - **Evidence:** Trace observations `f00584b23327fe14`, `f6fe0d64532864d0`, `4eff2f67dfae3da6`, `bfd20bd509123e74`.
  - **Root Cause:** Chuỗi template trong `src/brain_research/application/generation.py` hardcode cứng hằng số con số thay vì inject từ `EvaluationPolicy`.
  - **Impact:** Gây mâu thuẫn trực tiếp cho LLM; vi phạm `LLM_PROMPT_RULES.md` Quy tắc 4.
  - **Hướng xử lý:** Xóa bỏ toàn bộ hằng số viết cứng trong prompt string template; inject động các con số từ `policy.min_sharpe`, `policy.min_fitness`, `policy.max_turnover`.

- **Vấn đề 1.2: Lệch pha Giả thuyết giữa Graph State Input và Prompt Thực tế**
  - **Span/Node:** `expression_agent` (obs 133 & obs 139)
  - **Prompt thực tế:** Parent span `expression_agent` (obs 133) nhận `hypothesis_id: hyp-cb53658b` ("Volume-Weighted Liquidity Imbalance"). Tuy nhiên, prompt gửi tới LLM Generation 1 lại chứa `"Research hypothesis: Cash Flow Earnings Quality & Accrual Persistence Arbitrage..."` (ID `hyp-b9a64740`).
  - **Evidence:** Observation `133` (parent span) vs Observation `134` (GENERATION 1 `f6fe0d64532864d0`).
  - **Root Cause:** Vòng lặp phục hồi catalog gate (`active_intent_map.status is not IntentMapStatus.SUPPORTED`) trong `_expression_agent` đã pop ngầm giả thuyết tiếp theo trong queue mà không cập nhật lại state đồng bộ.
  - **Impact:** Trích xuất lineage sai lệch; candidate metadata mang ID của giả thuyết A nhưng biểu thức lại được sinh ra cho giả thuyết B.
  - **Hướng xử lý:** Khi catalog gate không hỗ trợ, phải trả về route quay lại `hypothesis_agent` hoặc cập nhật State chính thức thay vì pop ngầm trong `expression_nodes.py`.

---

### Tiêu chí 2: Tính Đầy đủ và Đúng Đắn của Context theo Mục đích Node
- **Vấn đề 2.1: `hypothesis_agent` Bỏ qua LLM Call (0 LLM Calls for Hypothesis Formulation)**
  - **Span/Node:** `hypothesis_agent` (obs 015, 068, 131)
  - **Prompt thực tế:** Không có prompt nào được khởi tạo hay gửi tới LLM tại `hypothesis_agent` trong toàn bộ trace!
  - **Evidence:** Trace `fdd7677e` chỉ có 9 lượt gọi LLM (`GeneratedAlphaBatch` và `SynthesisReflection`). Không có span `GENERATION` nào thuộc `hypothesis_agent`.
  - **Root Cause:** Trong `hypothesis_nodes.py`, khi `opportunity_seed_hypothesis` được khởi tạo từ `ResearchOpportunityEngine`, logic `if opportunity_seed_hypothesis is None` đánh giá thành `False`, dẫn đến việc bỏ qua hoàn toàn bước gọi LLM (`client.complete_json`).
  - **Impact:** Triệt hạ khả năng suy luận sáng tạo của LLM từ bài báo nghiên cứu (Research Packet). Hệ thống tái sử dụng lại các mẫu giả thuyết hardcode tĩnh.
  - **Hướng xử lý:** Sửa logic điều kiện trong `hypothesis_nodes.py` để luôn ưu tiên gọi LLM đề xuất giả thuyết từ Research Dossier thay vì dùng seed tĩnh.

- **Vấn đề 2.2: Từ khóa Catalog Không Hỗ trợ (Unresolved Catalog Intent Proxies)**
  - **Span/Node:** `hypothesis_agent` -> `expression_agent` (Generation 5 `4eff2f67dfae3da6`)
  - **Prompt thực tế:** Giả thuyết `"Intermarket Macro Shifts & Sector Rotation"` chứa danh sách target keywords: `["macro_shift", "sector_rotation", "cross_asset", "intermarket", "regime"]`.
  - **Evidence:** Trace metadata của Generation 5 ghi nhận:  
    `unmatched_proxies: ["macro_shift", "sector_rotation", "cross_asset", "intermarket", "regime"]`  
    `allocation_diagnostics`: 5 trường báo lỗi `unresolved_catalog_field`.
  - **Root Cause:** `hypothesis_agent` phát sinh các khái niệm kinh tế vĩ mô không có trường tương ứng trong catalog cổ phiếu đơn lẻ của WorldQuant BRAIN.
  - **Impact:** Downstream `expression_agent` chỉ còn 3 trường cơ bản (`returns`, `cap`, `beta_last_60_days_spy`), sinh ra các biểu thức nghèo nàn và thất bại mô phỏng với Sharpe 0.00.
  - **Hướng xử lý:** Ràng buộc `hypothesis_agent` chỉ chọn các `target_intents` thuộc danh mục đã được catalog hỗ trợ (`_catalog_backed_intents`).

---

### Tiêu chí 3: Sự Chuyển giao và Giá trị Sử dụng của Output từ Node Trước
- **Vấn đề 3.1: Mâu thuẫn giữa Claim của Bài báo Nghiên cứu và Giả thuyết Đầu ra**
  - **Span/Node:** `research_agent` (obs 011) -> `hypothesis_agent` (obs 015) -> `expression_agent` (obs 017 / Generation 8)
  - **Prompt thực tế:** In Generation 8 user prompt:  
    - Empirical Claim: `[arXiv] Large Language Model-Driven Small-Capitalization Trading: Integrating Financial News Sentiment...`  
    - Research Hypothesis: `Earnings Surprise Drift & Long-Horizon Consensus Migration: Capturing persistent equity price continuation following clustered positive multi-analyst estimate upgrades.`
  - **Evidence:** Observation `bfd20bd509123e74` (Generation 8 user prompt content).
  - **Root Cause:** `hypothesis_agent` thay thế phát biểu giả thuyết bằng mẫu opportunity analyst estimates nhưng giữ nguyên `packet.claims` từ bài báo sentiment tin tức.
  - **Impact:** LLM bị bối rối khi nhận prompt chứa hai thông tin kinh tế hoàn toàn trái ngược nhau.
  - **Hướng xử lý:** Khi `hypothesis_agent` thay đổi giả thuyết, phải đồng bộ hóa `supporting_claim_ids` và bằng chứng liên quan.

- **Vấn đề 3.2: Output Phản hồi (`SynthesisReflection`) Chưa Được Sử dụng Tối đa**
  - **Span/Node:** `analyze` (`SynthesisReflection`) -> `persist_memory` -> `hypothesis_agent`
  - **Prompt thực tế:** Node `analyze` thực hiện 5 cuộc gọi LLM sinh kết luận chẩn đoán lỗi (như `UNSMOOTHED_HIGH_NOISE_SIGNAL`, `CONCENTRATED_WEIGHT`), nhưng thông tin này chỉ được lưu vào DB checkpoint và biến `reflection_directives` dạng mảng chuỗi đơn giản.
  - **Evidence:** Generation 7 (`a52a0066`), Generation 6 (`30fa22d3`), Generation 4 (`4c1b15c2`), Generation 3 (`1b6f5e25`), Generation 2 (`cdf574bd`).
  - **Root Cause:** `hypothesis_agent` bị bypass không gọi LLM, do đó các chỉ thị rút kinh nghiệm từ `analyze` không được nạp vào prompt sinh giả thuyết mới.
  - **Impact:** Lãng phí tài nguyên gọi LLM reflection; hệ thống không tự cải thiện được giả thuyết ở các vòng lặp sau.
  - **Hướng xử lý:** Đảm bảo `hypothesis_agent` luôn nạp `reflection_directives` và `diagnostic_culprits` từ bộ nhớ vào prompt tạo giả thuyết.

---

### Tiêu chí 4: Context bị Mất, Overwrite, Truncate, Stale hoặc Truyền Sai
- **Vấn đề 4.1: Phình to và Truncate Prompt do Trùng lặp Thông tin Trường**
  - **Span/Node:** `expression_agent` -> `llm:GeneratedAlphaBatch` (Generations 0, 1, 5, 8)
  - **Prompt thực tế:** User prompt phình to tới **16,410 ký tự (~4,000 tokens)**, chứa nhiều đoạn thông tin lặp lại:  
    1. Flat list `Allowed fields: close [...], high [...], low [...]`  
    2. Grouped list `Allowed fields by Category: - PRICE VOLUME: close [...], high [...]`  
    3. Allocation diagnostics block.
  - **Evidence:** Generative inputs tại trace `f00584b23327fe14`, `f6fe0d64532864d0`, `4eff2f67dfae3da6`, `bfd20bd509123e74`.
  - **Root Cause:** `context_compiler.py` ghép các chuỗi format danh mục trường mà không thực hiện deduplication.
  - **Impact:** Gây lãng phí token, làm loãng sự chú ý (attention window) của LLM đối với cơ chế kinh tế cốt lõi.
  - **Hướng xử lý:** Refactor `context_compiler.py` để xuất danh sách trường dạng gọn nhẹ, định dạng 1 lần duy nhất theo JSON hoặc Markdown Table ngắn.

- **Vấn đề 4.2: Đếm Số lượng Thử nghiệm (`Total Experiments`) Không Chính xác trong Reflection**
  - **Span/Node:** `analyze` -> `llm:SynthesisReflection` (Generations 2, 3, 4)
  - **Prompt thực tế:** User prompt tại Generation 4 báo `Total Experiments: 1`, Generation 3 báo `Total Experiments: 3`, Generation 2 báo `Total Experiments: 5`. Trong khi đó `db:load_research_memory` đã nạp 50 thử nghiệm từ trước.
  - **Evidence:** Metadata và input của Generations 4, 3, 2.
  - **Root Cause:** Hàm tính số lượng thử nghiệm chỉ đếm mảng slice trong bộ nhớ hiện tại thay vì phân biệt thử nghiệm của riêng giả thuyết hiện tại với tổng số thử nghiệm của toàn lượt chạy.
  - **Impact:** LLM đưa ra nhận định không chính xác về quy mô thực nghiệm ("failed across all 5 experiments" trong khi chỉ có 3 thử nghiệm thực hiện trong run này).
  - **Hướng xử lý:** Bổ sung phân định rõ ràng giữa `current_hypothesis_experiment_count` và `total_run_experiment_count` trong prompt.

---

### Tiêu chí 5: Thông tin Dư thừa làm Loãng Context (Context Rot)
- **Vấn đề 5.1: Dư thừa Tài liệu Cú pháp Toán tử Tĩnh trong System Prompt**
  - **Span/Node:** System Prompt của `llm:GeneratedAlphaBatch`
  - **Prompt thực tế:** System prompt dài tới **7,842 ký tự**, chứa toàn bộ định nghĩa cú pháp, số lượng đối số (arity bounds), và quy tắc đơn vị cho 66 toán tử trong catalog ở MỌI cuộc gọi LLM.
  - **Evidence:** Trace inputs tại Generations 0, 1, 5, 8.
  - **Root Cause:** Chèn cố định toàn bộ manual toán tử vào system prompt mà không lọc theo danh mục toán tử liên quan.
  - **Impact:** Gây context rot nặng nề (~2,000 tokens dư thừa mỗi request).
  - **Hướng xử lý:** Chỉ bao hàm các toán tử phổ biến hoặc các toán tử thuộc danh mục yêu cầu của giả thuyết.

---

### Tiêu chí 6: Hardcode / Bias / Constraint Khống chế Khả năng Exploration
- **Vấn đề 6.1: VI PHẠM `LLM_PROMPT_RULES.md` — Hardcode Con số Ngưỡng Định lượng**
  - **Span/Node:** System Prompt `llm:GeneratedAlphaBatch`
  - **Prompt thực tế:** `target >= 1.25` (Sharpe), `target >= 1.00` (Fitness), `target <= 0.70` (Turnover).
  - **Evidence:** Observation `f00584b23327fe14` System Prompt text.
  - **Root Cause:** Vi phạm trực tiếp Quy tắc 4.1 trong `LLM_PROMPT_RULES.md` ("Zero Magic Numbers in Prompts").
  - **Impact:** Khi cấu hình chính sách thay đổi, LLM vẫn bị định hướng theo các con số cứng cũ.
  - **Hướng xử lý:** Loại bỏ ngay lập tức các con số cứng và thế bằng biến đọc động từ `policy`.

- **Vấn đề 6.2: VI PHẠM `LLM_PROMPT_RULES.md` — Directives Chỉ định Công thức Khắc phục Cưỡng bức**
  - **Span/Node:** System Prompt `llm:GeneratedAlphaBatch`
  - **Prompt thực tế:**  
    `- Return Factor Smoothing: Raw daily return factors cause HIGH_TURNOVER violations (> 0.70). Smooth return inputs with time-series rank or decay transformations...`  
    `- Group Neutralization: Apply cross-sectional and group transformations (such as group neutralization)...`
  - **Evidence:** 100% công thức sinh ra trong trace đều bị ép cấu trúc `ts_decay_linear(group_neutralize(...), 10)` hoặc `ts_decay_linear(rank(...), 10)`.
  - **Root Cause:** Vi phạm Quy tắc 2.3 trong `LLM_PROMPT_RULES.md` ("Cấm chỉ định phương thức khắc phục cưỡng bức").
  - **Impact:** Bóp chết không gian sáng tạo công thức; LLM chỉ lặp đi lặp lại việc bọc `ts_decay_linear` xung quanh các biến số mà không thử nghiệm các dạng biến đổi phi tuyến hay regime filtering khác.
  - **Hướng xử lý:** Chuyển các chỉ thị cưỡng bức thành phân tích đánh đổi tổng quát (trade-off rationale) để LLM tự quyết định cấu trúc biểu thức.

---

### Tiêu chí 7: Trùng lặp Research/Hypothesis/Expression Cũ & Bỏ qua Knowledge Mới
- **Vấn đề 7.1: Thiếu Ngữ cảnh Biểu thức Thất bại Cụ thể (Negative Expression Examples)**
  - **Span/Node:** `expression_agent` -> `llm:GeneratedAlphaBatch`
  - **Prompt thực tế:** User prompt chỉ truyền danh sách tên trường bị loại trừ (`excluded_field_names`), không truyền biểu thức AST cụ thể đã bị từ chối ở lượt trước.
  - **Evidence:** Generation 5 sinh ra các biểu thức dạng `scale(multiply(rank(...)))` tương tự các dạng biểu thức thất bại trước đó.
  - **Root Cause:** Biến `excluded_expressions` chỉ dùng để check trùng xâu khớp chính xác mà không đưa các mẫu AST thất bại vào prompt làm ví dụ phản diện (negative constraint).
  - **Impact:** LLM lặp lại các biến thể cú pháp gần như hệt nhau của cùng một biểu thức đã thất bại.
  - **Hướng xử lý:** Đưa tối đa 3-5 biểu thức thất bại gần nhất cùng lý do thất bại định lượng vào prompt dưới dạng `FAILED_FORMULATION_EXAMPLES`.

---

### Tiêu chí 8: Audit Chuyên sâu Chuỗi `research → hypothesis → generation`

#### Luồng Dữ liệu Thực tế trong Trace `fdd7677e`:
1. **Research Agent:** Ingest bài báo arXiv về *"LLM-Driven Small-Cap Trading with News Sentiment & Macro Indicators"*. Tạo `ResearchPacket` mang chủ đề `ANALYST_SENTIMENT`.
2. **Hypothesis Agent:** Không gọi LLM. Bỏ qua bài báo nghiên cứu, lấy template có sẵn từ `ResearchOpportunityEngine` để tạo giả thuyết `Earnings Surprise Drift` (`hyp-72bf2783`).
3. **Expression Agent (LLM Generation 8):** Nhận `ResearchPacket` mang phát biểu giả thuyết `Earnings Surprise Drift`, nhưng prompt user lại chứa claim của bài báo *News Sentiment*. LLM sinh ra biểu thức kết hợp `sales_estimate_count_2` và `snt_buzz_ret`. Simulation báo lỗi `CONCENTRATED_WEIGHT` và `LOW_SHARPE` (Sharpe 0.27).
4. **Hypothesis Agent (Vòng 2):** Không gọi LLM. Lấy giả thuyết `Intermarket Macro Shifts & Sector Rotation` (`hyp-790f2846`). Tạo target keywords `macro_shift`, `sector_rotation` không hề tồn tại trong catalog sàn.
5. **Expression Agent (LLM Generation 5):** Tất cả proxy field đều không khớp catalog. Fallback về 3 trường cơ bản (`returns`, `cap`, `beta`). Sinh biểu thức đơn giản, mô phỏng ra Sharpe 0.00.

#### Đánh giá Chuỗi:
- **TÍNH KẾT NỐI: HOÀN TOÀN BỊ ĐỨT GÃY (DISCONNECTED).**
- Output nghiên cứu thực tế từ `research_agent` không tác động tới `hypothesis_agent`.
- Output từ `hypothesis_agent` sinh ra các từ khóa không tương thích với catalog, khiến `expression_agent` phải fallback về các trường giá/khối lượng tối thiểu, triệt hạ hoàn toàn ý tưởng nghiên cứu ban đầu.

---

## 3. Bảng Tổng hợp Tất cả các Vấn đề Phát hiện

| STT | Node / Span | Evidence (Trace/Log/Code) | Vấn đề Thực tế | Root Cause | Impact | Hướng Xử lý Đề xuất |
|---|---|---|---|---|---|---|
| 1 | `llm:GeneratedAlphaBatch` | Gen 0, 1, 5, 8 | Hardcode `target >= 1.25`, `target <= 0.70` | Text template cố định | Vi phạm `LLM_PROMPT_RULES.md` R4.1 | Inject động từ `policy` |
| 2 | `llm:GeneratedAlphaBatch` | Gen 0, 1, 5, 8 | Ép buộc dùng `ts_decay_linear` & `group_neutralize` | Directives cưỡng bức | Vi phạm `LLM_PROMPT_RULES.md` R2.3; 100% expr bị trùng dạng | Đưa về trade-off rationale mở |
| 3 | `hypothesis_agent` | Trace obs 015, 068, 131 | 0 lượt gọi LLM formulation | Logic seed opportunity bypass LLM | Bỏ qua nghiên cứu bài báo | Luôn ưu tiên LLM formulation từ Dossier |
| 4 | `expression_agent` | Trace obs 133 vs 134 | Graph State mang `hyp-cb53658b` nhưng LLM prompt mang `hyp-b9a64740` | Inline queue pop ngầm khi catalog gate fail | Trích xuất lineage sai; lệch pha context | Chuyển route về state thay vì pop ngầm |
| 5 | `hypothesis_agent` -> `expression_agent` | Gen 5 metadata | Target keywords (`macro_shift`, `sector_rotation`) ăn 5/5 lỗi `unresolved_catalog_field` | Hypothesis agent tạo proxy ngoài catalog | Downstream bị mất trường, Sharpe 0.00 | Ràng buộc hypothesis chỉ lấy intent từ catalog |
| 6 | `research_agent` -> `expression_agent` | Gen 8 prompt content | Prompt chứa Claim về News Sentiment nhưng Hypothesis về Analyst Revisions | `hypothesis_agent` không sync `claims` | LLM bị mâu thuẫn thông tin | Đồng bộ claim khi thay đổi giả thuyết |
| 7 | `expression_agent` | Prompt length 16,410 chars | Danh sách trường xuất hiện 2-3 lần (`Allowed fields` & `Allowed fields by Category`) | Concatenation trùng lặp trong `context_compiler` | Context rot, lãng phí ~6,000 tokens | Deduplicate & định dạng lại bảng gọn nhẹ |
| 8 | `llm:SynthesisReflection` | Gen 2, 3, 4 user prompt | Prompt báo `Total Experiments: 1` hoặc `3` không khớp lịch sử DB | Filter slice bộ nhớ sai lệch | LLM đưa ra kết luận số liệu sai | Tách bạch count current run vs cumulative |

---

## 4. Khuyến nghị Nâng cấp cho Iteration 2

1. **Tuân thủ Bất biến Quy tắc `LLM_PROMPT_RULES.md`:**
   - Xóa bỏ toàn bộ hằng số hằng số cứng (`1.25`, `1.00`, `0.70`).
   - Xóa các câu chỉ định công thức cưỡng bức (`Smooth return inputs with time-series rank or decay...`).
2. **Kích hoạt 100% LLM tại `hypothesis_agent`:**
   - Sửa logic trong `hypothesis_nodes.py` để đảm bảo `hypothesis_agent` luôn sử dụng LLM suy luận giả thuyết từ `ResearchPacket` và `EvidenceDossier`.
3. **Chuẩn hóa Catalog Intent Mapping ở tầng Hypothesis:**
   - Ép buộc `hypothesis_agent` chọn `target_intents` trực tiếp từ danh mục `_catalog_backed_intents` của catalog đang hoạt động.
4. **Tối ưu hóa Context Compiler:**
   - Định dạng lại danh sách trường dữ liệu dưới dạng gọn nhẹ (compact JSON/table), xóa bỏ các khối trùng lặp để giảm chiều dài prompt từ 24,000+ ký tự xuống dưới 8,000 ký tự.
5. **Cơ chế Truyền tải Lỗi Phản diện (Negative Constraints):**
   - Đưa các biểu thức đã thất bại cùng chỉ số định lượng cụ thể vào prompt của `expression_agent` dưới dạng ví dụ phản diện để LLM tránh lặp lại.
