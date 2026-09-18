# Báo cáo Kiểm toán Prompt, Ngữ cảnh và Luồng Dữ liệu LLM Node cho Research Run run-dd4c80b6-4e60-4327-ad32-0d19c1972b6c

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-18  
**Mục tiêu:** Kiểm toán chi tiết và độc lập toàn bộ các node LLM (input, system prompt, user prompt, context propagation, output, mutation, diagnostic feedback) trong đợt chạy nghiên cứu gần nhất (`run-dd4c80b6-4e60-4327-ad32-0d19c1972b6c`), đối chiếu với quy chuẩn `docs/dev_rules/LLM_PROMPT_RULES.md` và `CLAUDE.md`, xác định nguyên nhân cốt lõi khiến chỉ số Sharpe dừng ở 0.87 (chưa đạt rào cản chính sách >= 1.25 để nộp bài), và đề xuất hướng khắc phục cụ thể.  
**Nguồn tham chiếu:**  
- `docs/dev_rules/LLM_PROMPT_RULES.md`  
- `docs/dev_rules/AI_DOCUMENT_RULES.md`  
- `docs/dev_rules/CLAUDE.md`  
- `.local/brain-research.db` (SQLite DB: các bảng `runs`, `audit_events`, `research_packets`, `research_hypotheses`, `candidates`, `simulations`, `evaluations`, `experiments`, `experiment_ledger`, `research_findings`)  
- Trace span artifacts trong `.local/trace_spans/`  
- Mã nguồn hệ thống trong `src/brain_research/`  
**Assumption:**  
- Mọi dữ liệu về biểu thức, chỉ số mô phỏng, sự kiện kiểm toán và trace log trong `.local/brain-research.db` của `run-dd4c80b6-4e60-4327-ad32-0d19c1972b6c` là chính xác và hoàn chỉnh.  
- Rào cản chính sách hiện hành (`evaluation-policy-v1`): Sharpe >= 1.25, Fitness >= 0.70, Turnover <= 0.70.  
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** LLM Node Prompt & Context Auditor subagent  
**Change log:** 2026-09-18 — Khởi tạo báo cáo kiểm toán toàn diện cho đợt chạy `run-dd4c80b6-4e60-4327-ad32-0d19c1972b6c`.

---

## 1. Tổng quan Đợt Chạy Nghiên cứu run-dd4c80b6-4e60-4327-ad32-0d19c1972b6c

### 1.1 Tóm tắt tiến trình và kết quả đạt được
Trong đợt chạy nghiên cứu `run-dd4c80b6-4e60-4327-ad32-0d19c1972b6c`, hệ thống đã thực thi luồng tự động qua các node agent và ghi nhận sự tiến triển liên tục qua 5 thế hệ alpha thuộc giả thuyết `hyp-8ec6b934ae89b1bd578778bf` (chủ đề *Topological Data Analysis & News Sentiments*):

1. **Ứng viên ban đầu (`candidate-32737058-4217-4ce7-bfbb--1-35c8b1`):**
   - *Biểu thức:* `group_scale(add(rank(sales_estimate_average),rank(snt_buzz_ret)),country)`
   - *Kết quả:* Sharpe = 0.13, Fitness = 0.03, Turnover = 0.2348.
   - *Lý do từ chối:* `LOW_SHARPE`, `LOW_FITNESS`, `LOW_SUB_UNIVERSE_SHARPE`.

2. **Thế hệ biến thể 1 — Settings Mutation (`candidate32-smut-10c931c0`):**
   - *Biểu thức:* `ts_decay_linear(group_neutralize(group_rank(add(rank(sales_estimate_average),rank(snt_buzz_ret)),subindustry),subindustry),4)`
   - *Kết quả:* Sharpe = 0.75, Fitness = 0.29, Turnover = 0.3586.

3. **Thế hệ biến thể 2 — Crossover (`candidate32-cr1-f8d6b8d6`):**
   - *Biểu thức:* `group_scale(ts_decay_linear(group_neutralize(group_rank(add(rank(sales_estimate_average),rank(snt_buzz_ret)),subindustry),subindustry),4),country)`
   - *Kết quả:* Sharpe = 0.78, Fitness = 0.40, Turnover = 0.2237.

4. **Thế hệ biến thể 3 — Mutation Hop 1 (`candidate32-cr1-f8d6b8d6-mut-1-1`):**
   - *Biểu thức:* `ts_decay_linear(group_neutralize(add(rank(ts_decay_linear(sales_estimate_average,5)),rank(ts_decay_linear(snt_buzz_ret,5))),subindustry),5)`
   - *Kết quả:* Sharpe = 0.82, Fitness = 0.42, Turnover = 0.2427.

5. **Thế hệ biến thể 4 — Mutation Hop 2 (`candidate32-cr1-f8d6b8d6-mut-1-1-mut-2-1`):**
   - *Biểu thức:* `ts_mean(group_neutralize(add(rank(ts_mean(sales_estimate_average,5)),rank(ts_mean(snt_buzz_ret,5))),subindustry),5)`
   - *Kết quả:* **Sharpe = 0.87, Fitness = 0.52, Turnover = 0.1964**.
   - *Đánh giá quan trọng:* Chỉ số Sharpe sub-universe đã vượt qua ngưỡng kiểm tra (không còn lỗi `LOW_SUB_UNIVERSE_SHARPE`). Lý do từ chối duy nhất còn lại là `THRESHOLD_FAILED:sharpe` (0.87 so với rào cản 1.25, thiếu 0.38) và `THRESHOLD_FAILED:fitness` (0.52 so meo rào cản 0.70, thiếu 0.18).

6. **Điểm nghẽn và sự đình trệ (Stagnation):**
   - Sau khi đạt đỉnh Sharpe 0.87 ở candidate 5, luồng mutation không sinh thêm được ứng viên cải tiến (`MUTATION_PRODUCED_NO_CANDIDATE` / `MUTATION_EMPTY`), dẫn tới việc rơi vào cơ chế fallback trùng lặp (`candidate32-smut-f0075702` bị trùng fingerprint `745305d4236c06b36ccb9011e3fc48fa3810e62636afe16c01c0e3814322b8a4`).
   - Luồng sau đó chuyển sang thử nghiệm các giả thuyết kế tiếp trong hàng đợi (`hyp-d49e457c6c94e914922af9bb` và `hyp-019adf3351255a45f1e4a4e2`), nhưng cả 2 giả thuyết này đều bị chặn ngay tại cổng hợp đồng (`CONTRACT_GATE_BLOCKED` / `ALLOCATION_CONTRACT_BLOCKED` do thiếu các trường/danh mục tương ứng).

---

## 2. Kết quả Kiểm toán Chi tiết theo từng LLM Node Agent

### 2.1 Node 1: `research_agent`
- **Chức năng:** Ingest tài liệu học thuật (arXiv, SEC, NBER, OECD), đóng gói `ResearchPacket`, trích xuất cơ chế kinh tế và danh mục trường dữ liệu mục tiêu.
- **Tài liệu mã nguồn:** `src/brain_research/agents/research_agent.py`, `src/brain_research/application/research.py`, `src/brain_research/application/research_lab.py`.
- **Đánh giá tuân thủ quy tắc Prompt (`LLM_PROMPT_RULES.md`):**
  - **Ngôn ngữ:** 100% tiếng Anh kỹ thuật trong system/user prompt (`ThesisProposal`, `EvidenceDossier`).
  - **Khử thiên kiến:** `research_lab.py` dòng 517 ghi rõ: *"Do not output FASTEXPR, operator names, literal catalog field names, or formula patterns. Use conceptual data intents only."*
  - **Bảo mật bằng chứng:** Sử dụng hàm `_safe_evidence_text` để lọc bỏ biểu thức công thức thô khỏi văn bản bài báo trước khi đưa vào prompt.
- **Vấn đề phát hiện (Finding 4):**
  - *Node / Span Name:* `research_agent` / `RESEARCH_PACKET_ACCEPTED`
  - *Evidence:* Bảng `research_packets` trong DB cho thấy gói `32737058-4217-4ce7-bfbb-28df6185de8e` và `a14f1beb-b996-4439-b304-2106dc37fa72` có `title: None`, `abstract: None`, `target_fields: None`, toàn bộ nội dung bài báo bị dồn vào biến `mechanism`.
  - *Issue / Problem:* Schema của `ResearchPacket` chứa nhiều trường `None` không được phân rã cấu trúc chuẩn khi khởi tạo từ nguồn tìm kiếm hạt giống.
  - *Root Cause:* `ResearchPacketBuilder` trong `src/brain_research/application/research.py` dồn trực tiếp đoạn văn bản thô vào `mechanism` mà không qua bước bóc tách tiêu đề/tóm tắt chuẩn khi xử lý seed manifest.
  - *Impact:* Làm nhiễu ngữ cảnh truyền sang `hypothesis_agent` và `context_compiler`, buộc prompt compiler phải xử lý chuỗi `mechanism` chưa được gọt giũa.
  - *Recommended Fix Direction:* Cập nhật `ResearchPacketBuilder` để phân tách rõ ràng `title`, `abstract`, và `target_categories` từ nguồn tài liệu trước khi xuất packet.

---

### 2.2 Node 2: `hypothesis_agent`
- **Chức năng:** Chuyển hóa `ResearchPacket` thành thẻ giả thuyết đầu tư (`CanonicalHypothesisCard`) có thể kiểm chứng, thiết lập các mục tiêu kinh tế (`required_intents`, `holding_horizon_days`, `expected_direction`).
- **Tài liệu mã nguồn:** `src/brain_research/graph/nodes/hypothesis_nodes.py`, `src/brain_research/graph/nodes/hypothesis_formulation.py`, `src/brain_research/application/hypothesis_planning.py`.
- **Đánh giá tuân thủ quy tắc Prompt (`LLM_PROMPT_RULES.md`):**
  - **Ngôn ngữ:** 100% thuần tiếng Anh kỹ thuật (`system_prompt` dòng 594-620 trong `hypothesis_nodes.py`: *"You are an elite quantitative finance researcher at WorldQuant Brain..."*).
  - **Tiêm động danh mục & chính sách:** Tiêm động danh mục sàn có sẵn qua `prompt_catalog_categories` và vũ trụ mục tiêu qua `prompt_target_univ`. Không hardcode con số ngưỡng.
- **Vấn đề phát hiện (Finding 3):**
  - *Node / Span Name:* `hypothesis_agent` / `EXPRESSION_GATE_BLOCKED_HYPOTHESIS_POPPED_NEXT` / `ALLOCATION_CONTRACT_BLOCKED`
  - *Evidence:* DB `audit_events` ghi nhận tại thời điểm `2026-09-18 01:07:34.255072`, `hypothesis_agent` chấp nhận giả thuyết `hyp-d49e457c6c94e914922af9bb` (*Intermarket Macro Shifts & Sector Rotation*). Ngay bước sau, `expression_agent` chặn với lý do: `EXPRESSION_MISSING_INTENT:market_cap`, `EXPRESSION_MISSING_INTENT:returns`, `EXPRESSION_MISSING_INTENT:beta`. Tiếp đó, giả thuyết `hyp-019adf3351255a45f1e4a4e2` bị chặn tại `browser_simulate` với lý do thiếu danh mục `price_volume` và từ khóa `depth,imbalance,liquidity...`.
  - *Issue / Problem:* `hypothesis_agent` đề xuất và chấp nhận các giả thuyết chứa mục tiêu/ý định dữ liệu (`required_intents`) không khả thi hoặc không tồn tại trong danh mục thực tế của `BrainCatalog`.
  - *Root Cause:* Hàm `_reconcile_formulation_intents` và luồng thẩm định thẻ giả thuyết trong `hypothesis_nodes.py` chưa thực hiện kiểm tra đối chiếu ràng buộc cứng (Feasibility Gate) với `BrainCatalog` trước khi đánh dấu giả thuyết là `ACTIVE`.
  - *Impact:* Lãng phí vòng lặp thực thi, lấy các giả thuyết không thể sinh công thức ra khỏi hàng đợi rồi lập tức bị chặn ở cổng sinh biểu thức hoặc mô phỏng, dẫn đến đợt chạy bị dừng sớm.
  - *Recommended Fix Direction:* Bổ sung bước kiểm định tính khả thi (Feasibility Gate) trong `hypothesis_agent` để đảm bảo 100% `required_intents` giải trình được thành các trường/toán tử hợp lệ trong `BrainCatalog` trước khi chấp nhận thẻ giả thuyết.

---

### 2.3 Node 3: `expression_agent`
- **Chức năng:** Biên dịch ngữ cảnh (`context_compiler.py`), sinh các biểu thức FASTEXPR ứng viên (`GeneratedAlphaBatch`), và thực hiện đột biến/lai ghép AST (`alpha_agent.py`, `generation.py`).
- **Tài liệu mã nguồn:** `src/brain_research/application/context_compiler.py`, `src/brain_research/application/generation.py`, `src/brain_research/agents/alpha_agent.py`, `src/brain_research/graph/nodes/expression_nodes.py`.
- **Đánh giá tuân thủ quy tắc Prompt (`LLM_PROMPT_RULES.md`):**
  - **Vi phạm nghiêm trọng Nguyên tắc 2 (Prompt Priming / Hardcoded Sample Alphas):**

- **Vấn đề phát hiện 1 (Finding 1 - VI PHẠM NGUYÊN TẮC PROMPT RULES):**
  - *Node / Span Name:* `expression_agent` / `llm:GeneratedAlphaBatch` / `extract_academic_math_context`
  - *Evidence:* 
    1. Trong `src/brain_research/application/context_compiler.py`, dòng 257–268: Hàm `extract_academic_math_context` tự động nối các chuỗi công thức mẫu cố định vào prompt nếu từ khóa xuất hiện trong văn bản:
       - `"ts_std_dev(min(returns, 0), window) [Downside Semivariance / Risk Asymmetry]"`
       - `"divide(ts_std_dev(min(returns, 0), 20), add(abs(ts_std_dev(max(returns, 0), 20)), 1e-4)) [Downside Volatility Ratio]"`
       - `"ts_delta(yield_curve_slope, 20) [Macro Yield Curve Steepening]"`
       - `"ts_step(eps_revision_consensus, 5) [Analyst Revision Signal]"`
       - `"divide(ebitda, add(abs(enterprise_value), 1e-4)) [Fundamental Efficiency Ratio]"`
       - `"ts_std_dev(returns, 20) [Time-Series Return Volatility]"`
    2. Trong `src/brain_research/application/generation.py`, dòng 148–165: `FUNDAMENTAL_TAXONOMY` định nghĩa sẵn 35 biểu thức mẫu cứng (ví dụ: `"divide(liabilities, add(abs(assets), 0.001))"`, `"divide(capex, add(abs(equity), 0.001))"`).
    3. Trong `src/brain_research/application/generation.py`, dòng 2145: Chuỗi `math_context_section` được tiêm trực tiếp vào system prompt gửi tới LLM (`f"{math_context_section}\n\n"`).
  - *Issue / Problem:* Vi phạm trực tiếp Quy tắc 2 trong `docs/dev_rules/LLM_PROMPT_RULES.md` ("Tuyệt đối Không Bias / Hardcode Sample Alpha vào Prompt", "Cấm trích xuất công thức thô từ bài báo hoặc gán mẫu sẵn").
  - *Root Cause:* Hàm `extract_academic_math_context` rơi vào cơ chế fallback chèn chuỗi công thức cứng khi thiếu thông tin công thức thô, và `FUNDAMENTAL_TAXONOMY` duy trì cấu trúc công thức tĩnh.
  - *Impact:* Kìm hãm khả năng sáng tạo độc lập của LLM; khiến LLM bị định hướng vào các khuôn mẫu toán học đơn giản có sẵn thay vì tự xây dựng cấu trúc phi tuyến mới dựa trên giả thuyết và danh mục trường động.
  - *Recommended Fix Direction:* Xóa bỏ hoàn toàn mảng công thức mẫu tĩnh trong `extract_academic_math_context` và `FUNDAMENTAL_TAXONOMY`. Thay thế bằng mô tả cơ chế kinh tế, định dạng toán tử (signatures) và trường dữ liệu động từ `BrainCatalog`.

- **Vấn đề phát hiện 2 (Finding 2 - Điểm nghẽn Đột biến & Bế tắc Cấu trúc):**
  - *Node / Span Name:* `expression_agent` / `planner_agent` / `research_decision`
  - *Evidence:* Trong `run-dd4c80b6-4e60-4327-ad32-0d19c1972b6c`, sau khi Candidate 5 đạt Sharpe 0.87 với biểu thức tuyến tính 2 yếu tố `ts_mean(group_neutralize(add(rank(ts_mean(sales_estimate_average,5)),rank(ts_mean(snt_buzz_ret,5))),subindustry),5)`, các bước đột biến tiếp theo ghi nhận `MUTATION_EMPTY` và tạo ra các ứng viên trùng lặp (`candidate32-smut-f0075702` bị trùng fingerprint).
  - *Issue / Problem:* Không gian tìm kiếm đột biến bị bế tắc cục bộ xung quanh phép cộng tuyến tính `add(rank(A), rank(B))`.
  - *Root Cause:* Prompt hướng dẫn đột biến chưa gợi ý cho LLM các hướng biến đổi toán học phi tuyến (như `signed_power`, `zscore`, `multiply`, tỷ lệ tương quan, hoặc chuẩn hóa biến động) để phá vỡ cấu trúc cộng tuyến tính đơn giản.
  - *Impact:* Sharpe bị dậm chân tại 0.87, không thể bứt phá lên rào cản chính sách >= 1.25.
  - *Recommended Fix Direction:* Mở rộng prompt phản hồi chẩn đoán (`mutation_feedback`) để hướng dẫn LLM thử nghiệm các phép biến đổi toán học phi tuyến và tương tác đa trường (multi-field interaction) mà không ép buộc công thức cụ thể.

---

### 2.4 Node 4: `planner_agent`
- **Chức năng:** Lập kế hoạch thử nghiệm (`INITIAL_ALPHA`, `SETTINGS_MUTATION`, `CROSSOVER`, `EXPLORATION_JUMP`), chọn vũ trụ/độ trễ và quản lý nhánh nghiên cứu.
- **Tài liệu mã nguồn:** `src/brain_research/application/planner.py`, `src/brain_research/graph/nodes/planning_nodes.py`.
- **Đánh giá tuân thủ quy tắc Prompt (`LLM_PROMPT_RULES.md`):**
  - **Bản chất hoạt động:** `ResearchPlanner` hoạt động theo cơ chế thuật toán quy tắc định hình (deterministic heuristic rules) kết hợp với các cổng thẩm định, không trực tiếp thực hiện LLM prompt call riêng lẻ mà chuyển giao yêu cầu sinh biểu thức cho `expression_agent`.
  - **Quản lý chuyển tiếp:** Chuyển đổi vũ trụ linh hoạt (từ `TOP500` ở candidate 1 sang `TOP3000` ở các candidate 2–5) giúp cải thiện Sharpe từ 0.13 lên 0.87.

---

### 2.5 Node 5: `analyze` / `evaluation_agent`
- **Chức năng:** Đánh giá chỉ số mô phỏng theo `EvaluationPolicy`, phân tích nguyên nhân thất bại (`DiagnosticReport`), và tổng hợp bài học kinh nghiệm (`SynthesisReflection`, `research_findings`).
- **Tài liệu mã nguồn:** `src/brain_research/agents/evaluation_agent.py`, `src/brain_research/application/analysis.py`, `src/brain_research/graph/nodes/decision_nodes.py`, `src/brain_research/graph/nodes/evaluation_nodes.py`.
- **Đánh giá tuân thủ quy tắc Prompt (`LLM_PROMPT_RULES.md`):**
  - **Ngôn ngữ:** 100% tiếng Anh kỹ thuật (`SynthesisReflection` system prompt dòng 756-768).
  - **Chẩn đoán khách quan:** Phản hồi chỉ số định lượng quan sát được (`Sharpe=0.87`, `Fitness=0.52`, deficit thiếu hụt) và các mã chẩn đoán (`CONCENTRATED_WEIGHT`, `STATIONARY_SIGNAL`), không ra lệnh cưỡng bức công thức sửa lỗi.
- **Vấn đề phát hiện (Finding 5):**
  - *Node / Span Name:* `analyze` / `EXPERIMENT_ANALYZED` / `SynthesisReflection`
  - *Evidence:* Trong bảng `research_findings` của DB cho `run-dd4c80b6-4e60-4327-ad32-0d19c1972b6c`, bản ghi `finding-c49cd3b13cfa446d` ghi nhận kết luận tổng hợp: *"The dynamic portfolio optimization strategy... failed... weak sub-universe Sharpe ratios"*. Tuy nhiên, tại Candidate 5 (`candidate32-cr1-f8d6b8d6-mut-1-1-mut-2-1`), chỉ số sub-universe Sharpe đã hoàn toàn đạt yêu cầu và không còn xuất hiện mã lỗi `LOW_SUB_UNIVERSE_SHARPE` trong `rejection_reasons`.
  - *Issue / Problem:* Báo cáo tổng hợp tri thức (`SynthesisReflection`) tích lũy tất cả các lỗi lịch sử của các candidate trước (candidate 1–4) và tiếp tục báo cáo lỗi `LOW_SUB_UNIVERSE_SHARPE` dù candidate mới nhất đã khắc phục xong lỗi này.
  - *Root Cause:* Hàm tạo prompt phản hồi tổng hợp `SynthesisReflection` trong `analysis.py` gộp chung tất cả `rejection_reasons` lịch sử của toàn bộ thử nghiệm thuộc giả thuyết mà không lọc bỏ những lỗi đã được giải quyết ở candidate gần nhất.
  - *Impact:* Truyền phản hồi chẩn đoán sai lệch sang các vòng lặp sau, khiến LLM tiếp tục tập trung sửa lỗi sub-universe Sharpe (vốn đã hết) thay vì tập trung nâng cao Sharpe tổng thể từ 0.87 lên 1.25.
  - *Recommended Fix Direction:* Cập nhật bộ tổng hợp chẩn đoán trong `analysis.py` để phân định rõ các lỗi đã được khắc phục ở candidate mới nhất và chỉ phản hồi các điểm nghẽn hiện hữu.

---

## 3. Phân tích Nguyên nhân Cốt lõi Ngăn cản Sharpe Đạt Rào cản Policy (Sharpe 0.87 vs Hurdle >= 1.25)

Dựa trên bằng chứng thực nghiệm từ DB và trace log của `run-dd4c80b6-4e60-4327-ad32-0d19c1972b6c`:

1. **Sự bẫy vào Mô thức Công thức Cố định (Formula Archetype Entrapment):**
   - Tất cả 5 candidate được đánh giá trong đợt chạy này đều duy trì cùng một mô thức toán học: `ts_mean/ts_decay_linear(group_neutralize(add(rank(sales_estimate_average), rank(snt_buzz_ret)), subindustry), window)`.
   - Việc hardcode công thức mẫu trong `extract_academic_math_context` và `FUNDAMENTAL_TAXONOMY` (Finding 1) đã vô hình trung định hướng LLM luôn kết hợp 2 yếu tố này bằng phép cộng `add(rank(...), rank(...))`.

2. **Thiếu sự Kết hợp Phi tuyến và Tương tác Đa trường (Lack of Non-Linear Transformations):**
   - Biểu thức hiện tại đạt Sharpe 0.87 và Fitness 0.52 với Turnover rất thấp (0.1964). Đây là một tín hiệu cực kỳ sạch và ổn định (`STATIONARY_SIGNAL`).
   - Tuy nhiên, việc chỉ dùng phép cộng xếp hạng đơn thuần không khai thác được tính phi tuyến giữa dự báo doanh thu (`sales_estimate_average`) và tâm lý tin tức (`snt_buzz_ret`). Các phép toán như nhân tương tác (`multiply`), lũy thừa dấu (`signed_power`), hoặc tỷ lệ chuẩn hóa theo biến động chưa từng được LLM thử nghiệm do prompt đột biến thiếu định hướng toán học generic.

3. **Hiện tượng Đình trệ Không gian Đột biến (Search Space Stagnation):**
   - Sau khi đạt 0.87 ở hop 2, pipeline đột biến rơi vào trạng thái `MUTATION_EMPTY` do các gợi ý đột biến chỉ xoay quanh việc thay đổi cửa sổ tham số (từ 5 về 4) hoặc lặp lại cấu trúc cũ dẫn đến trùng lặp fingerprint.

---

## 4. Tổng hợp Danh mục Vi phạm và Định hướng Khắc phục (Actionable Recommendations)

| STT | Node / Span Name | Vấn đề & Bằng chứng thực tế | Nguyên nhân cốt lõi | Tác động | Định hướng khắc phục |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | **expression_agent** / `extract_academic_math_context` | Hardcode 6 biểu thức mẫu cố định (`context_compiler.py:257-268`) và 35 mẫu trong `FUNDAMENTAL_TAXONOMY` (`generation.py:148-165`). Vi phạm **LLM_PROMPT_RULES.md Rule 2**. | Cơ chế fallback tự động nối chuỗi công thức tĩnh khi quét thấy từ khóa trong packet. | Kìm hãm tính sáng tạo của LLM, khiến LLM lặp lại các công thức mẫu có sẵn. | Xóa bỏ mảng công thức tĩnh; chỉ cung cấp cơ chế kinh tế và danh mục toán tử/trường động. |
| 2 | **expression_agent** & **planner_agent** | Đột biến bế tắc sau candidate 5 (Sharpe 0.87, Fitness 0.52, Turnover 0.196), ghi nhận `MUTATION_EMPTY` và trùng fingerprint. | Prompt phản hồi đột biến chưa gợi ý các phép biến đổi phi tuyến/tương tác đa trường. | Sharpe bị dậm chân ở 0.87, không đạt mốc policy >= 1.25. | Bổ sung định hướng chẩn đoán gợi ý biến đổi phi tuyến (non-linear, zscore, interaction) generic. |
| 3 | **hypothesis_agent** | Chấp nhận giả thuyết thiếu trường dữ liệu khả thi (`hyp-d49e457c6c94e914922af9bb`), gây lỗi `EXPRESSION_MISSING_INTENT` và `ALLOCATION_CONTRACT_BLOCKED`. | Khâu thẩm định giả thuyết chưa đối chiếu tính khả thi cứng với `BrainCatalog`. | Lãng phí vòng lặp thực thi, làm dừng đợt chạy sớm khi giải phóng hàng đợi. | Thiết lập Cổng kiểm định tính khả thi (Feasibility Gate) trước khi đánh dấu giả thuyết là ACTIVE. |
| 4 | **research_agent** | Bảng `research_packets` chứa `title: None`, `abstract: None`, văn bản thô bị dồn toàn bộ vào `mechanism`. | `ResearchPacketBuilder` không bóc tách tiêu đề/tóm tắt khi xử lý seed manifest. | Làm nhiễu ngữ cảnh truyền sang các node LLM tiếp theo. | Bóc tách cấu trúc `title`, `abstract`, `target_categories` chuẩn từ nguồn thu thập. |
| 5 | **analyze** / **evaluation_agent** | Báo cáo tri thức `research_findings` ghi nhận lỗi `LOW_SUB_UNIVERSE_SHARPE` dù candidate 5 đã khắc phục xong. | Prompt tổng hợp `SynthesisReflection` gộp tất cả lỗi lịch sử của các candidate cũ. | Truyền phản hồi chẩn đoán sai lệch sang các vòng đột biến sau. | Cập nhật bộ tổng hợp chẩn đoán để chỉ phản hồi các điểm nghẽn còn tồn tại ở candidate mới nhất. |

---

## 5. Kết luận Kiểm toán

Đợt chạy nghiên cứu `run-dd4c80b6-4e60-4327-ad32-0d19c1972b6c` đã chứng minh tính hiệu quả của hệ thống tự động khi nâng Sharpe từ **0.13** (candidate ban đầu) lên **0.87** (candidate 5: `ts_mean(group_neutralize(add(rank(ts_mean(sales_estimate_average,5)),rank(ts_mean(snt_buzz_ret,5))),subindustry),5)`) với chỉ số Fitness đạt **0.52** và Turnover cực kỳ ấn tượng **0.1964**.

Tuy nhiên, việc Sharpe bị chặn ở mức 0.87 (chưa vượt rào cản chính sách 1.25) xuất phát từ 2 điểm nghẽn chính trong kiến trúc Prompt & Context:
1. **Prompt Priming do Hardcode Công thức Mẫu:** Sự tồn tại của các công thức mẫu tĩnh trong `context_compiler.py` và `generation.py` đã làm giảm tính sáng tạo phi tuyến của LLM.
2. **Thiếu Định hướng Đột biến Phi tuyến:** Phản hồi chẩn đoán chưa kích thích LLM áp dụng các phép biến đổi tương tác phi tuyến đối với tín hiệu đã ổn định.

Báo cáo kiểm toán này được lưu trữ chính thức tại `docs/reports/audit_prompt_context_run_dd4c80b6.md` làm cơ sở dữ liệu đối chứng cho các bước tối ưu hóa tiếp theo.
