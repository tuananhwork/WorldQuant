# Báo cáo Kiểm toán Ngữ cảnh và Prompt LLM: Iteration 4 (Run 4)

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-17  
**Mục tiêu:** Báo cáo kiểm toán toàn diện trace `ef9594db77847eae277b06ae9d321bf1` của lượt chạy `run-2ec54c28-7091-45f7-a160-cb85509a8a95` nhằm đánh giá chất lượng prompt, luồng dữ liệu context, tính nhất quán giữa các node LLM, và xác định nguyên nhân gốc rễ (root cause) khiến các candidate biểu thức bị Sharpe âm/thấp hoặc lặp lại ý tưởng cũ.  
**Nguồn tham chiếu:**  
- Trace detail log: `.local/trace_iter4_ef9594db.json`  
- Database: `.local/brain-research.db`  
- Quy tắc thiết kế prompt: `docs/dev_rules/LLM_PROMPT_RULES.md`  
- Quy tắc tài liệu: `docs/dev_rules/AI_DOCUMENT_RULES.md` & `CLAUDE.md`  
**Assumption:** Auditor thực hiện kiểm toán độc lập, chỉ ghi nhận bằng chứng định lượng/định tính thực tế và đề xuất hướng xử lý kỹ thuật; KHÔNG chỉnh sửa code sản phẩm trong lượt kiểm toán này.  
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Context Audit Subagent (Codex)  
**Change log:** 2026-09-17 — Khởi tạo báo cáo kiểm toán chi tiết lượt chạy `run-2ec54c28-7091-45f7-a160-cb85509a8a95`.

---

## 1. Tóm tắt Kết quả Kiểm toán (Executive Summary)

Lượt chạy `run-2ec54c28-7091-45f7-a160-cb85509a8a95` (Trace `ef9594db77847eae277b06ae9d321bf1`) được thực hiện vào lúc 01:55 - 02:12 UTC ngày 2026-09-17, trải qua 16 lượt gọi LLM (Generations) với mô hình `gemini-3.8-flash-high`. Tất cả 14 candidate biểu thức được sinh ra trong lượt chạy này đều không vượt qua được các ngưỡng chất lượng (Sharpe cao nhất đạt **0.60**, Sharpe thấp nhất **-0.26**, turnover cao nhất **0.76**).

Kiểm toán phát hiện **5 đứt gãy hệ thống nghiêm trọng** trong luồng ngữ cảnh (Context Pipeline Disconnects):

1. **Gãy chuỗi logic Giả thuyết → Trường Dữ liệu → Biểu thức (Hypothesis-Field Disconnect):** LLM sinh giả thuyết về *"Target Price Revision Velocity"* và *"Broker Dispersion"*, nhưng bộ lọc `FieldIntentMapper` lại tự động thu hẹp danh sách trường dữ liệu được phép (`Allowed fields`) xuống chỉ còn 2 trường không liên quan: `anl4_fs_detail_estimates_basic_af_v4_nd_eps_number` (số lượng dự báo EPS) và `snt_buzz_ret` (chỉ số sentiment volume trên mạng xã hội). Các trường thực tế về Target Price (`target_price`, `target_price_mean`, `sales_estimate_dispersion`) có sẵn trong catalog WorldQuant đã bị loại bỏ hoàn toàn.
2. **LLM bị cưỡng chế tráo đổi Giả thuyết (Hypothesis Overwrite):** Tại node `llm:GeneratedAlphaBatch` (Generations 2, 6, 10, 14), User Prompt gửi kèm rào cản `SEMANTIC INTENT CONTRACT` bắt buộc 100% biểu thức phải kết hợp `anl4_fs_detail_estimates_basic_af_v4_nd_eps_number` và `snt_buzz_ret`. Do đó, LLM buộc phải bịa ra một giả thuyết mới trong JSON output (`Analyst coverage stability combined with negative sentiment volume shock...`) để khớp với 2 trường bị ép buộc, vứt bỏ giả thuyết gốc từ `hypothesis_agent`.
3. **Phản hồi Suy ngẫm bị sai lệch (Illusory Reflection Loop):** Node `analyze` (`llm:SynthesisReflection`) nhận lại giả thuyết gốc về Target Price & Broker Dispersion, nhưng lại đánh giá trên các kết quả mô phỏng của biểu thức chỉ chạy trên `eps_number` và `snt_buzz_ret`. Suy ngẫm ghi nhận sai rằng *"Target Price Revision Velocity & Broker Dispersion thất bại thực nghiệm"*, trong khi thực tế chưa một biểu thức Target Price nào được chạy mô phỏng! Kết luận sai lệch này lại bị đẩy vào `research_memory` và kho dải giả thuyết tiếp theo.
4. **Vi phạm nghiêm trọng quy tắc Prompt (`LLM_PROMPT_RULES.md`):** Prompt `llm:GeneratedAlphaBatch` chèn trực tiếp **8 công thức alpha mẫu hardcode** (Lineage exemplars), **15+ chỉ thị khắc phục cưỡng bức (prescriptive remediation)** và **10 mẫu hình toán học bị cấm (structural fingerprints)**. Điều này vi phạm trực tiếp Nguyên tắc 2 (Không bias / hardcode sample alpha) và Nguyên tắc 3 (Giữ prompt generic).
5. **Context Rot & Bloat do phình tích tụ nhiễu:** Prompt của Expression Agent phình to từ 12,149 ký tự (Gen 2) lên **18,309 ký tự** (Gen 14), chứa đầy các thông báo lỗi AST Validation thô từ quá trình đột biến mutation (`SEMANTIC_GROUP_OPERATOR_UNIT_MISMATCH: group operator 'group_neutralize' expects... but found '4'`).

---

## 2. Kết quả Phân tích Theo 8 Câu hỏi Kiểm toán Chỉ định

### Q1. Có context nào conflict, mâu thuẫn hoặc instruction chồng chéo không?
- **Bằng chứng & Phân tích:**
  - **Conflict 1 (System Prompt vs User Intent Contract):** Trong System Prompt của `llm:GeneratedAlphaBatch`, LLM được dặn: *"Cross-Dataset Exploration: Consider field combinations... construct candidate expression using a focused, economically complementary subset of 2 to 3 fields"*. Tuy nhiên, ngay trong User Prompt, mục `SEMANTIC INTENT CONTRACT` lại ghi: *"Each generated candidate expression MUST combine and incorporate ALL required economic intents listed below using their mapped fields... Do not generate single-intent expressions"*. Khi `FieldIntentMapper` chỉ ánh xạ intent ra đúng 2 trường `eps_number` và `snt_buzz_ret`, LLM hoàn toàn bị tước đoạt khả năng chọn subset, bị ép 100% candidate phải chứa cả 2 trường này.
  - **Conflict 2 (Immutable Allocation Contract vs Allowed Fields):** Trong User Prompt, mục `IMMUTABLE OPPORTUNITY ALLOCATION CONTRACT` liệt kê các Candidate fields: `anl4_ads1detailafv110_bk, pretax_income_stddev, sales_estimate_dispersion...` và yêu cầu *"Preserve this contract in the generated context; use only catalog-supported fields"*. Nhưng ngay phía trên, danh mục `Allowed fields` lại CHỈ CHO PHÉP `anl4_fs_detail_estimates_basic_af_v4_nd_eps_number` và `snt_buzz_ret`. Prompt đưa ra hai thông tin trái ngược về việc trường nào thực sự được phép sử dụng.
  - **Conflict 3 (Mâu thuẫn hướng dẫn Turnover):** Prompt một mặt đưa chỉ thị khắc phục: *"Apply temporal smoothing filters (e.g. exponential moving averages)..."*, mặt khác tại mục Safety Constraints lại ghi: *"Rely on structural persistence... rather than forcing redundant time-series smoothing"*.

### Q2. Context có đủ và đúng với mục đích của node không?
- **Bằng chứng & Phân tích:**
  - **Tại `expression_agent` (`llm:GeneratedAlphaBatch`):** Context KHÔNG ĐỦ và KHÔNG ĐÚNG. Giả thuyết nghiên cứu yêu cầu phân tích *"Analyst Target Price Revision Velocity"* và *"Broker Target Price Dispersion"*, nhưng context thực tế truyền vào node không chứa bất kỳ trường Target Price hay Dispersion nào.
  - **Tại `analyze` (`llm:SynthesisReflection`):** Context KHÔNG ĐÚNG. Node nhận thông tin kết quả mô phỏng (Sharpe, Fitness, Turnover) và giả thuyết văn bản, nhưng KHÔNG nhận được biểu thức FASTEXPR thực tế đã mô phỏng. Kết quả là node suy luận lỗi dựa trên giả thiết sai rằng biểu thức đã thể hiện đúng cơ chế giả thuyết.

### Q3. Output/context từ các node trước có thực sự được truyền vào và có giá trị sử dụng không?
- **Bằng chứng & Phân tích:**
  - Ngữ cảnh từ node trước CÓ truyền vào nhưng **bị bóp nghẹt (inhibited) và biến dạng**:
    - `hypothesis_agent` tạo ra 3 proxy khái niệm (`target_price_revision_velocity`, `broker_target_price_dispersion`, `news_sentiment_score`). Nhưng khi đi qua `FieldIntentMapper` và `hypothesis_contract.py`, các intent này bị nén thành 2 trường mặc định (`eps_number` và `snt_buzz_ret`).
    - Tại `expression_agent`, LLM bị kẹt trong việc chỉ có thể sinh ra các biến thể của biểu thức: `multiply(rank(ts_zscore(eps_number, W1)), rank(ts_zscore(snt_buzz_ret, W2)))` hoặc `ts_decay_linear(multiply(...), D)`. LLM bị kìm hãm hoàn toàn khả năng sáng tạo công thức.

### Q4. Có context bị mất, overwrite, truncate, stale hoặc truyền sai không?
- **Bằng chứng & Phân tích:**
  - **Overwrite (Ghi đè Giả thuyết):** Tại Gen 2, LLM trả về JSON trong đó trường `hypothesis` bị ghi đè thành: `'Analyst coverage stability combined with negative sentiment volume shock identifies informational mispricing...'`. Giả thuyết gốc từ `hypothesis_agent` bị mất hoàn toàn trong output của candidate.
  - **Truncation / Drop (Loại bỏ Trường Dữ liệu):** Trong `generation.py` (Dòng 2380-2440), logic `filtered_prompt_fields = [f for f in prompt_fields if str(f).lower() in authoritative_set]` đã tự động LỌC BỎ tất cả các trường khác có trong catalog ngoại trừ các trường do `FieldIntentMapper` trả về. Do đó, các trường Target Price có sẵn trong catalog như `target_price`, `target_price_mean` đã bị drop sạch.
  - **Stale Context (Tích tụ Nhiễu Cũ):** Trong Gen 14, các thông báo lỗi cú pháp AST Validation từ các lượt chạy mutation cũ (`SEMANTIC_GROUP_OPERATOR_UNIT_MISMATCH... found '4'`) tiếp tục bị nhồi vào prompt dưới dạng chỉ thị khắc phục, dù đây là lỗi code mutation chứ không phải lỗi tư duy của LLM.

### Q5. Có thông tin dư thừa làm loãng context hoặc gây context rot không?
- **Bằng chứng & Phân tích:**
  - Kích thước User Prompt của `llm:GeneratedAlphaBatch` tăng đột biến qua các lượt: Gen 2 (12,149 chars) → Gen 6 (14,588 chars) → Gen 10 (14,124 chars) → Gen 14 (**18,309 chars**).
  - Prompt bị phình to bởi:
    1. **8 biểu thức alpha mẫu (Lineage Exemplars)** dài hàng trăm ký tự.
    2. **57 mẫu pattern tự tương quan cao (Known High Self-Correlation Directives)**.
    3. **10 mẫu hình dấu vết cấu trúc bị từ chối (Strict Negative Constraints / Structural Fingerprints)**.
    4. Chồng chất 15+ câu chỉ thị Remediation Directives lặp đi lặp lại.
  - Sự phình to này gây ra hiện tượng **Context Rot**: LLM chú ý quá nhiều vào các rào cản tiêu cực và biểu thức mẫu mà quên mất mục tiêu cốt lõi của giả thuyết.

### Q6. Có hardcode/assumption/constraint nào khiến LLM bị bias hoặc làm mất khả năng exploration không?
- **Bằng chứng & Phân tích (Vi phạm `LLM_PROMPT_RULES.md`):**
  - **Vi phạm Nguyên tắc 2.1 (Hardcode Sample Alphas):** Prompt chèn trực tiếp 8 biểu thức alpha mẫu như:  
    `ts_decay_linear((rank(divide(ebitda, add(cap, 0.001))) + rank(divide(cashflow_op, add(cap, 0.001))) - rank(divide(liabilities, add(assets, 0.001)))) * group_neutralize(...), 4)`.  
    LLM bị dẫn dắt và cố gắng bắt chước các khung cấu trúc này.
  - **Vi phạm Nguyên tắc 2.3 (Chỉ định Khắc phục Cưỡng bức):** Prompt ép LLM: *"Abandon complex three-way interaction models..."*, *"Address the DATA_FREQUENCY_STEP_DISCONTINUITY fault by moving from fixed daily cross-sectional sampling..."*, *"Discontinue multi-source composite interaction alphas..."*.
  - **Hardcode Intent Fallback:** File `hypothesis_contract.py` có hàm `_allocation_contract_targets` và `_CATALOG_INTENT_FALLBACKS` cố định theme `ANALYST_CONSENSUS` luôn luôn đẻ ra intent `analyst_estimates`, khiến pipeline luôn rơi vào bẫy chọn trường `sales_estimate_count_2` hoặc `eps_number`.

### Q7. Prompt có khiến LLM lặp lại research/hypothesis/expression cũ hoặc bỏ qua knowledge mới không?
- **Bằng chứng & Phân tích:**
  - **Lặp lại Giả thuyết:**  
    - Gen 1 Formulate: *"Analyst Target Price Revision Velocity and Dispersion Duality Hypothesis"*  
    - Gen 5 Formulate: *"Analyst Target Price Consensus Convergence and Media Sentiment Alignment Drift"*  
    Cả 2 giả thuyết này hoàn toàn trùng lặp về mặt bản chất kinh tế! Lý do: Prompt gửi cho `hypothesis_agent` ở Gen 5 vừa yêu cầu *"Formulate a novel, orthogonal hypothesis"*, vừa ấn định `Research allocation theme: ANALYST_SENTIMENT` và `Required opportunity keywords: target_price, revision_velocity, disagreement, broker, dispersion`. LLM không thể thoát ra khỏi các từ khóa này.
  - **Lặp lại Biểu thức & Sharpe âm/thấp:**  
    Do cả 14 candidate biểu thức đều bị trói vào 2 trường `eps_number` (dữ liệu đếm số lượng dự báo EPS, mang bản chất step-function thay đổi rất chậm) và `snt_buzz_ret` (dữ liệu return sentiment mạng xã hội, rất nhiều nhiễu), việc nhân 2 trường này tạo ra các tín hiệu có turnover cao (0.76) hoặc Sharpe cực thấp/âm (-0.26 đến 0.60).

### Q8. Đặc biệt audit chuỗi `research → hypothesis → generation`: research output có thực sự ảnh hưởng đến prompt và kết quả downstream không?
- **Bằng chứng & Phân tích:**
  - Chuỗi `research → hypothesis → generation` bị **đứt gãy và mang tính ảo tưởng (illusory)**:
    1. **Research Agent:** Thu thập các bài báo arXiv về *"Large Language Model-Driven Small-Capitalization Trading"*, *"Topological Data Analysis for Portfolio Optimization"*, *"Asymmetric Nonlinear Return Extrapolation"*.
    2. **Hypothesis Agent:** Trích dẫn mã claim `677facf8-1dec-4ac8-b2f8-9f148e3d77c8` vào JSON output, nhưng nội dung giả thuyết tạo ra lại viết về Target Price Revisions & Broker Dispersion (được định hướng bởi các keywords từ theme chứ không phải từ nội dung toán học của bài báo).
    3. **Field Intent Mapper & Expression Agent:** Ánh xạ giả thuyết ra 2 trường `eps_number` và `snt_buzz_ret`. LLM hoàn toàn bỏ qua các phát hiện từ bài báo arXiv và bài nghiên cứu, chỉ viết công thức nhân/cộng thô giữa 2 trường này.
    4. **Downstream Feedback Loop:** Giả thuyết bị gắn nhãn "thất bại" trong memory DB, khiến hệ thống tin rằng giả thuyết về Target Price Revision không hoạt động, trong khi chưa hề có bất kỳ biểu thức Target Price nào được chạy thực nghiệm!

---

## 3. Bảng Tổng hợp các Vấn đề Phát hiện (Issues & Root Causes)

| STT | Node / Span | Input / Prompt Thực tế | Evidence từ Trace / DB / Code | Vấn đề | Root Cause | Impact | Hướng xử lý đề xuất |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | `expression_agent` (`llm:GeneratedAlphaBatch`) | `Allowed fields: anl4_fs_detail_estimates_basic_af_v4_nd_eps_number; snt_buzz_ret` | Trace Gen 2, 6, 10, 14. Code: `generation.py` dòng 2380-2440. | Thiếu trường dữ liệu phù hợp với giả thuyết (Target Price, Dispersion). | `FieldIntentMapper` lọc cứng `prompt_fields` chỉ giữ lại trường do intent resolver trả về, loại bỏ các trường catalog hợp lệ khác. | 100% candidate biểu thức không thể hiện đúng giả thuyết; Sharpe thấp/âm. | Cho phép `prompt_fields` giữ lại tất cả các trường catalog khớp với `target_keywords` của giả thuyết. |
| **2** | `expression_agent` (`llm:GeneratedAlphaBatch`) | `SEMANTIC INTENT CONTRACT: Each generated candidate expression MUST combine...` | Trace Gen 2, 6, 10, 14. JSON output trả về `hypothesis` mới. | LLM bị cưỡng chế tráo đổi giả thuyết trong output JSON. | Rào cản `SEMANTIC INTENT CONTRACT` ép LLM dùng đúng 2 trường duy nhất, bắt buộc LLM sửa giả thuyết cho khớp với trường. | Mất dấu vết giả thuyết gốc; thông tin lineage bị sai lệch. | Nới lỏng rào cản `SEMANTIC INTENT CONTRACT`, cho phép LLM linh hoạt chọn các trường trong catalog khớp với từ khóa. |
| **3** | `analyze` (`llm:SynthesisReflection`) | User Prompt chứa Giả thuyết gốc + Metrics của candidate khác bản chất. | Trace Gen 3, 4, 7, 8, 11, 12, 13, 15, 16. DB table `research_findings`. | Suy ngẫm kết luận sai về nguyên nhân thất bại của giả thuyết. | Node `analyze` không được cung cấp công thức biểu thức FASTEXPR thực tế đã mô phỏng. | Lưu kết luận sai vào `research_findings`, chặn các nghiên cứu Target Price thực sự trong tương lai. | Truyền đầy đủ `expression` thực tế và danh sách trường thực tế vào prompt của `SynthesisReflection`. |
| **4** | `expression_agent` (`llm:GeneratedAlphaBatch`) | Section `HIGH-PERFORMING SIGNAL LINEAGE TOPOLOGY` chứa 8 công thức mẫu hardcode. | Trace Gen 2, 6, 10, 14. System/User Prompt. | Vi phạm quy tắc `LLM_PROMPT_RULES.md` (hardcode sample alphas). | Code `generation.py` nhồi trực tiếp danh sách công thức mẫu vào prompt. | LLM bị bias, lặp lại các mẫu hình công thức cũ thay vì sáng tạo topology mới. | Loại bỏ hoàn toàn các biểu thức mẫu cụ thể khỏi prompt; chỉ cung cấp toán tử và quy tắc cú pháp generic. |
| **5** | `expression_agent` (`llm:GeneratedAlphaBatch`) | Directives: *"Abandon complex three-way interaction..."*, *"Address DATA_FREQUENCY_STEP_DISCONTINUITY..."* | Trace Gen 10, 14. Prompt phình lên 18,309 chars. | Vi phạm quy tắc prescriptive remediation; phình to prompt gây context rot. | Tích tụ tất cả các câu phản hồi remediation từ các lượt chạy cũ vào prompt tiếp theo. | Context rot; LLM bị hoang mang bởi các chỉ thị mâu thuẫn nhau. | Giới hạn tối đa 2-3 phản hồi định lượng gần nhất; loại bỏ các câu phán xét định tính ép buộc. |
| **6** | `expression_agent` (Mutation) | Lỗi AST Validation: `SEMANTIC_GROUP_OPERATOR_UNIT_MISMATCH... found '4'` | Trace Gen 14. Candidates: `candidate5e-smut-cf68b400-mut-1-1-mut-2-2`. | Mutation sinh ra biểu thức lỗi cú pháp (chèn số `4` vào hàm group). | Bug trong `ASTGeneticEngine` khi thay thế toán tử time-series bằng group operator nhưng không loại bỏ đối số lookback. | Sinh ra các candidate hỏng (`BLOCKED`), làm bẩn log remediation prompt. | Sửa bug mutation trong `ASTGeneticEngine` để đảm bảo signature toán tử hợp lệ trước khi preflight; loại bỏ log AST lỗi khỏi prompt LLM. |
| **7** | `hypothesis_agent` (`llm:HypothesisFormulation`) | Prompt Gen 5 gửi lại đúng theme `ANALYST_CONSENSUS` và các keywords cũ. | Trace Gen 1, Gen 5. | LLM lặp lại giả thuyết cũ dù được yêu cầu tạo giả thuyết orthogonal. | Node planning/bandit chọn lại theme cũ và ép từ khóa cũ vào prompt. | Vòng lặp nghiên cứu bị kẹt trong cùng một ý tưởng lặp đi lặp lại. | Đảm bảo Theme Bandit chuyển đổi hẳn sang Theme và Keywords khác khi giả thuyết trước bị falsify. |

---

## 4. Kết luận và Hướng Xử lý Kỹ thuật Đề xuất

Cuộc kiểm toán lượt chạy `run-2ec54c28-7091-45f7-a160-cb85509a8a95` đã làm sáng tỏ lý do tại sao hệ thống sinh ra các candidate có Sharpe thấp/âm và liên tục lặp lại các cấu trúc cũ. Nguyên nhân không nằm ở năng lực của LLM Gemini 3.8 Flash High, mà nằm ở **sự đứt gãy luồng ngữ cảnh và các rào cản prompt cứng nhắc/bias trong pipeline python execution**.

### Kế hoạch Remediation Kỹ thuật (Cho các phiên làm việc tiếp theo):
1. **Sửa đổi bộ lọc trường (`FieldIntentMapper` & `generation.py`):** Đảm bảo tất cả các trường catalog phù hợp với từ khóa giả thuyết (đặc biệt là Target Price và Dispersion) đều được đưa vào `Allowed fields`.
2. **Loại bỏ Hardcode Alphas & Prescriptive Directives:** Tuân thủ 100% `docs/dev_rules/LLM_PROMPT_RULES.md`, dọn dẹp các biểu thức mẫu và câu phán xét cưỡng bức khỏi prompt.
3. **Cung cấp Biểu thức Thực tế cho Node Reflection:** Đảm bảo `SynthesisReflection` đánh giá đúng biểu thức đã mô phỏng chứ không đánh giá mù trên tên giả thuyết.
4. **Sửa lỗi Mutation Engine:** Khắc phục bug sinh tham số thừa trong `ASTGeneticEngine` để tránh tạo ra các biểu thức lỗi cú pháp.
