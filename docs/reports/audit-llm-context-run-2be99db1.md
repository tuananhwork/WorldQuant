# Báo Cáo Kiểm Toán Context và LLM Hệ Thống WorldQuant Brain Research

**Trạng thái:** AUDITED / COMPLETED  
**Ngày cập nhật:** 2026-09-25  
**Mục tiêu:** Kiểm toán độc lập, toàn diện về Context Engineering, Luồng Thông Tin (Information Flow), Hiệu Quả Suy Luận và Tuân Thủ Quy Chuẩn Thiết Kế Prompt của tất cả các LLM Nodes trong lượt chạy thực tế của hệ thống WorldQuant Brain Autonomous Research.  
**Nguồn tham chiếu:**  
- Run ID: `run-2be99db1-8cb3-45d0-9488-810f03302de1`  
- Trace ID: `fa234ae67da2539cd210600fbd7efe14`  
- File trace: `.local/trace_fa234ae6.json` (386 spans/observations, 108 LLM generations)  
- File observations: `.local/observations_fa234ae6.json`  
- File report: `.local/report_run_2be99db1.json` (17 iterations, 67 candidates, status FAILED)  
- Database: `.local/brain-research.db` (Bảng `runs`, `iterations`, `candidates`, `simulations`, `evaluations`, `research_findings`, `research_hypotheses`)  
- Codebase: `src/brain_research/`  
- Quy chuẩn dự án: `docs/dev_rules/LLM_PROMPT_RULES.md`, `docs/dev_rules/AI_DOCUMENT_RULES.md`, `docs/dev_rules/CLAUDE.md`  
**Assumptions:**  
- Toàn bộ dữ liệu trong trace `fa234ae67da2539cd210600fbd7efe14` và cơ sở dữ liệu `.local/brain-research.db` phản ánh trung thực quá trình thực thi end-to-end của hệ thống dưới model `gemini-3.8-flash-high`.  
- Các tham số đánh giá mô phỏng tuân theo phiên bản policy `runtime-2026-09-24` (Sharpe >= 1.25, Fitness >= 1.00, Turnover <= 0.70).  
**Câu hỏi mở:** Có nên bổ sung cơ chế Semantic Expression Deduplication và Structural Distance Metric để ngăn chặn việc LLM sinh ra các biểu thức có cùng cấu trúc toán học với các biến thể đã thất bại trước đó?  
**Tác giả/Agent:** Auditor 2 (LLM / Context Audit Specialist)  
**Change log:** 2026-09-25 — Hoàn tất kiểm toán độc lập LLM & Context cho Run `run-2be99db1`.

---

## 1. Tóm Tắt Điều Hành (Executive Summary)

Lượt chạy `run-2be99db1-8cb3-45d0-9488-810f03302de1` (Trace ID `fa234ae67da2539cd210600fbd7efe14`) được thực hiện tự động qua **17 vòng lặp (iterations)**, tạo ra **67 ứng viên alpha (candidates)**, tiêu tốn **108 lượt gọi LLM** (tương đương 427.076 tokens) trước khi kết thúc với trạng thái **FAILED**.

Kiểm toán viên phát hiện 4 nguyên nhân cốt lõi dẫn đến thất bại hệ thống:
1. **Hiện tượng Ép Góc Không Gian Tìm Kiếm (Search Space Cornering & Local Optimum Lock-in):** Hệ thống bị giam cầm trong một không gian cực tiểu cục bộ: 67/67 biểu thức alpha sinh ra trong suốt 17 vòng lặp đều xoay quanh một họ biến duy nhất là `operating_profit_before_depr_amort_min_guidance_qtr` kết hợp phân nhóm `pv13_h_min10_top3000_sector`.
2. **Lỗi Logic Bộ Đếm Rollback (Circuit Breaker Flaw):** Cơ chế bảo vệ chống kẹt (Adaptive Rollback Ceiling) được thiết kế tối đa 7 lần thử cho ứng viên có Sharpe >= 1.20. Tuy nhiên, bộ đếm `peak_candidate_rollback_attempts` lại được lập chỉ mục theo `candidate_id` thay vì theo họ biểu thức (AST structure / fingerprint). Khi ứng viên mới đạt Sharpe 1.33 (chỉ sửa lookback từ 25 lên 35), ID mới được sinh ra khiến bộ đếm bị reset về 0, cấp tiếp 7 lượt rollback mới, biến cơ chế circuit breaker thành vô hiệu.
3. **Xung Đột AST Validation vs Denominator Protection Gây Bùng Nổ 54 Lượt Sửa Cú Pháp:** Quy tắc ép bảo vệ mẫu số trong prompt Refinement (`add(abs(denom), 0.001)`) xung đột trực diện với luật AST `ADDITIVE_ACCUMULATION_TRAP` (cấm >= 3 toán tử `add`). Khi LLM cố gắng bảo vệ 2 mẫu số và cộng gộp tín hiệu, AST đánh trượt, kích hoạt 54 cuộc gọi `SyntaxRepairResponse` chạy vòng lặp bóng bàn (ping-pong) với `UNCONSTRAINED_DIVIDE`.
4. **Đứt Gãy Dòng Chảy Thông Tin Giữa Analyze và Research Decision:** Node `analyze` (`llm:finding_synthesis_reflection`) đã 17 lần đúc kết chính xác rằng dữ liệu guidance theo quý có tần suất quá thưa (discrete step functions) gây nhiễu cấu trúc. Tuy nhiên, hàm gọi `reflect_and_decide_strategy` tại `decision_nodes.py` hoàn toàn KHÔNG truyền tập bài học này cho Strategist LLM (`llm:SynthesisReflectionDecision`), khiến Strategist tiếp tục mù quáng chỉ thị Modeler đào sâu vào biến thể guidance.


## 2. Bản Đồ Toàn Diện Các LLM Nodes Trong Run run-2be99db1

Toàn bộ lượt chạy ghi nhận **108 lượt gọi LLM** (loại `GENERATION`), sử dụng model `gemini-3.8-flash-high` thông qua gateway proxy cục bộ (`http://127.0.0.1:8317/v1`).

### Bảng Thống Kê Các Node Sinh Ngữ Cảnh (LLM Generation Breakdown)

| Tên Lượt Gọi (Observation Name) | Số Lượt Gọi | Prompt Tokens (TB / Tổng) | Completion Tokens (TB / Tổng) | Node Đảm Trách | Chức Năng Chính |
| :--- | :---: | :---: | :---: | :--- | :--- |
| `llm:LLMResearchIdea` | 1 | 299 / 299 | 636 / 636 | Research Agent | Sinh ý tưởng tài chính định lượng ban đầu từ chủ đề nghiên cứu |
| `llm:ResearchHypothesisBatch` | 1 | 2,195 / 2,195 | 675 / 675 | Hypothesis Agent | Lập giả thuyết định lượng falsifiable từ gói nghiên cứu |
| `llm:GeneratedAlphaBatch` | 1 | 7,974 / 7,974 | 519 / 519 | Alpha / Expression Agent | Sinh lô biểu thức FASTEXPR khởi tạo (3 biểu thức) |
| `llm:finding_synthesis_reflection` | 17 | 3,197 / 54,347 | 512 / 8,700 | Analyze Node | Phản tư kết quả mô phỏng, đúc kết bài học thực nghiệm |
| `llm:SynthesisReflectionDecision` | 17 | 9,073 / 154,239 | 850 / 14,442 | Research Decision | Quyết định chiến lược (Refine/Pivot/Abandon) và chỉ thị Modeler |
| `llm:AlphaRefinementResponse` | 17 | 5,190 / 88,227 | 1,546 / 26,279 | Remediation / Alpha Agent | Đột biến và tinh chỉnh biểu thức theo chỉ thị của Strategist |
| `llm:SyntaxRepairResponse` | 54 | 630 / 34,000 | 640 / 34,544 | Syntax Repair / Compiler | Sửa lỗi cú pháp AST, mẫu số không ràng buộc và bẫy tích lũy cộng |
| **Tổng Cộng** | **108** | **— / 341,281** | **— / 85,795** | **Hệ thống** | **Tổng token tiêu thụ: 427,076 tokens** |


## 3. Phân Tích Chuyên Sâu Hai Mắt Xích Trọng Tâm

### 3.1 Mắt Xích 1: research → hypothesis → generation (Khởi nguồn sai lệch và bẫy ngữ cảnh Frankenstein)

Quá trình điều tra trace cho thấy sự không nhất quán nghiêm trọng ngay từ bước chuyển tiếp giữa Research, Manager và Hypothesis:

1. **Ý tưởng Nghiên cứu Ban đầu (`llm:LLMResearchIdea`, ID: `57705a2a94bd36c2`):**
   - Chủ đề yêu cầu: `Target Factor Theme: FUNDAMENTAL_VALUATION`.
   - LLM sinh ra ý tưởng: *"Intangible-Capitalized Free Cash Flow to Enterprise Value Mispricing"*, tập trung vào việc GAAP bắt buộc hạch toán chi phí ngay cho R&D và SG&A vốn trí tuệ, làm méo mó bội số định giá EV/EBITDA và P/B.
2. **Chệch hướng tại Research Manager (`research_manager`, ID: `ed9a3f37582788a0`):**
   - Tại `manager.py:802-806`, hàm `should_pivot_theme` kiểm tra cartography từ cơ sở dữ liệu lịch sử (`.local/brain-research.db`) và phát hiện chủ đề `FUNDAMENTAL_VALUATION` đã có tỷ lệ thất bại `fail_rate >= 0.85` (từ các run trước đó).
   - Biến `theme_stalled` bị bật thành `True`. Hệ thống kích hoạt cơ chế né tránh chủ đề bế tắc tại `manager.py:981-993`, loại bỏ hoàn toàn các cơ hội thuộc `FUNDAMENTAL_VALUATION`!
   - Thay vào đó, Manager chọn cơ hội top 1 trong nhóm còn lại: `opp-macro_cr-254257` thuộc chủ đề **`MACRO_CROSS_ASSET`** (*"Commodity & Interest Rate Yield Curve Transmission"*) với các từ khóa `beta, correlation, sales, operating_income, returns`.
3. **Hậu quả tại Giả thuyết (`llm:ResearchHypothesisBatch`, ID: `5b7eeca5dd31787d`):**
   - Prompt gửi cho LLM bị ghép thành ngữ cảnh dị dạng (Frankenstein context): Tiêu đề và nội dung là *"Intangible-Capitalized Free Cash Flow"* nhưng chủ đề phân bổ lại là `MACRO_CROSS_ASSET` cùng các từ khóa bắt buộc của Macro (`beta, correlation...`).
   - LLM buộc phải dung hòa bằng cách đưa thêm các yếu tố `operating margin expansion` và `analyst revision velocity` vào câu giả thuyết.
4. **Hậu quả tại Sinh Biểu Thức (`llm:GeneratedAlphaBatch`, ID: `0e3c32420cff0921`):**
   - Bộ ánh xạ trường dữ liệu (`FieldIntentMap`) cố gắng giải quyết ý niệm *"earnings/cashflow"* từ hợp đồng phân bổ và chọn trường: `operating_profit_before_depr_amort_min_guidance_qtr`.
   - Trong danh mục trường `PRICE VOLUME` đưa vào prompt, chỉ có vỏn vẹn **2 trường**: `pv13_h_min10_top3000_sector` và `pv13_h_min20_top3000_sector`.
   - Khối chỉ thị bắt buộc trong User Prompt:
     ```text
     SEMANTIC INTENT CONTRACT:
     Construct FASTEXPR candidate expressions incorporating the target economic intents listed below using catalog-supported fields. Combine complementary factors where appropriate. Keep AST depth <= 8.
     - earnings: operating_profit_before_depr_amort_min_guidance_qtr
     ```
   - Bị ép bởi Intent Contract và danh mục trường cực kỳ hạn hẹp, `GeneratedAlphaBatch` sinh ra 3 biểu thức, trong đó cả 3 biểu thức đều lấy biến cốt lõi là `operating_profit_before_depr_amort_min_guidance_qtr` và trung hòa theo `pv13_h_min10_top3000_sector`.

### 3.2 Mắt Xích 2: evaluate → analyze → research_decision / remediation (Bẫy tối ưu cục bộ và đứt gãy phản tư)

Đây là mắt xích gây ra hiện tượng 17 vòng lặp vô nghĩa (infinite refinement loop):

1. **Bẫy "Near-Pass" (Near-Pass Trap):**
   - Ứng viên ban đầu `candidate-pkt-1164d2ab593d-1-571e55` đạt Sharpe = 1.17, Fitness = 0.73, Turnover = 5.07%, PnL = $2.39M.
   - Do ngưỡng yêu cầu của Policy là Sharpe >= 1.25 và Fitness >= 1.00, kết quả này được hệ thống coi là "cực kỳ hứa hẹn" (near-pass).
   - Đến iteration 3, biến thể `candidatepk-refine-a2b99da7` đạt Sharpe = 1.25, Fitness = 0.74 (vượt ngưỡng Sharpe, chỉ trượt Fitness).
   - Đến iteration 11, biến thể `candidatepk-refine-24bda5d1` đạt Sharpe = 1.33, Fitness = 0.80.
2. **Strategist bị ép góc và ra lệnh khóa cứng biểu thức (Search Space Cornering):**
   - Nhìn thấy Sharpe 1.17 -> 1.25 -> 1.33, Strategist LLM (`SynthesisReflectionDecision`) tin chắc rằng công thức này là "chén thánh", chỉ cần tinh chỉnh nhỏ tham số là sẽ đạt Fitness 1.00.
   - Trong `strategic_directives`, Strategist liên tục ban hành các chỉ lệnh cưỡng bức:
     * Iteration 0: *"Preserve the primary guidance-to-assets numerator and denominator scaling..."*
     * Iteration 13: *"Roll back to peak lineage model candidatepk-refine-24bda5d1, strictly maintaining pv13_h_min10_top3000_sector..."*
3. **Modeler (`AlphaRefinementResponse`) bị tước quyền sáng tạo:**
   - Modeler nhận context gồm `target_candidate` (chứa sẵn biểu thức đầy đủ của peak candidate) cùng chỉ lệnh bắt buộc phải tuân thủ Strategist.
   - Danh mục trường `thematic_fields` trong Refinement prompt chỉ là 50 chuỗi trần, thậm chí trường `operating_profit_before_depr_amort_min_guidance_qtr` còn không có trong `thematic_fields` mà chỉ tồn tại bên trong `target_candidate.expression`.
   - Modeler không có bất kỳ không gian nào để sáng tạo ngoài việc đổi lookback (từ 20 sang 25, 30, 35), đổi decay (từ 8 sang 10, 12, 14), hoặc thêm một hạng tử nhiễu (sentiment buzz, sales estimate).

---

## 4. Danh Mục Chi Tiết Các Phát Hiện (Detailed Findings)

### Finding 1 (Critical): Hiện tượng Ép Góc Không Gian Tìm Kiếm (Search Space Cornering) và Khóa Chặt Cực Tiểu Cục Bộ

- **Evidence:**
  + Trace Observation ID: `0e3c32420cff0921` (`llm:GeneratedAlphaBatch`), `9c2eb8d0cefc3a1f` (`llm:SynthesisReflectionDecision` iter 0), `f1d8d4bbc0e9352c` (`llm:AlphaRefinementResponse` iter 0), `a1b4634d1053a79c` (iter 1), `8e3f71bccd53bf1d` (iter 2) ... `b5a5dde5582bdaa3` (iter 16).
  + Prompt Directive trong `0e3c32420cff0921`:
    ```text
    SEMANTIC INTENT CONTRACT:
    - earnings: operating_profit_before_depr_amort_min_guidance_qtr
    Allowed fields by Category: PRICE VOLUME: pv13_h_min10_top3000_sector, pv13_h_min20_top3000_sector
    ```
  + Strategist Directive trong Observation ID `d3bcbfbebe7f8b2c` (iter 13):
    ```text
    "Roll back to peak lineage model candidatepk-refine-24bda5d1, strictly maintaining pv13_h_min10_top3000_sector"
    ```
  + Dữ liệu thực tế trong DB: Bảng `candidates` có 67 bản ghi, **100% bản ghi (67/67)** đều sử dụng `operating_profit_before_depr_amort_min_guidance_qtr` và trung hòa ngành theo `pv13_h_min10_top3000_sector` (hoặc biến thể pv13 tương đương).
- **Issue:** Toàn bộ hệ thống LLM bị ép góc tìm kiếm vào một biểu thức duy nhất. Không có bất kỳ sự đa dạng hóa hay khai phá không gian alpha mới nào diễn ra sau vòng lặp đầu tiên.
- **Root cause:**
  + Quá trình biên dịch prompt ban đầu (`generation.py`) áp đặt cứng Intent Field `operating_profit_before_depr_amort_min_guidance_qtr` và chỉ cung cấp duy nhất nhóm trường phân loại `pv13`.
  + Tín hiệu ban đầu đạt Sharpe cao (1.17 và 1.25) khiến Strategist LLM bị bẫy tâm lý "gần chạm đích" (near-pass bias), liên tục chọn `DEEP_REFINE` thay vì `EXPLORATION_JUMP` hay `NEW_HYPOTHESIS`.
  + Hệ thống truyền nguyên văn biểu thức cũ vào `target_candidate` của prompt Refinement kèm chỉ thị bảo toàn tử số và mẫu số.
- **Impact:** Lãng phí 100% ngân sách 17 vòng lặp (hơn 400.000 tokens) để thử nghiệm các biến thể vô nghĩa của cùng một tín hiệu lỗi thời. Run kết thúc với trạng thái FAILED do cạn ngân sách lặp.
- **Recommended fix:**
  + Tại `src/brain_research/graph/nodes/decision_nodes.py`: Bổ sung cơ chế cưỡng chế đa dạng hóa (Forced Exploration Jump / Diversity Forcing). Nếu một họ alpha (cùng cặp trường chính) thất bại liên tiếp 3 vòng lặp mà không cải thiện được Fitness, cấm Strategist chọn `DEEP_REFINE` trên họ trường đó và bắt buộc kích hoạt `ORTHOGONAL_PIVOT` hoặc `NEW_HYPOTHESIS`.
  + Tại `src/brain_research/agents/alpha_agent.py` (`_build_refinement_prompt`): Không đưa nguyên văn biểu thức cũ vào prompt nếu Strategist yêu cầu Pivot; thay vào đó, chỉ cung cấp cơ chế kinh tế trừu tượng và danh mục trường mới.

### Finding 2 (Critical): Lỗi Logic Reset Bộ Đếm Rollback Khiến Vô Hiệu Hóa Circuit Breaker

- **Evidence:**
  + File code & dòng: `src/brain_research/graph/nodes/decision_nodes.py:880-966`.
    ```python
    curr_rollback_attempts = dict(current.peak_candidate_rollback_attempts or {})
    if is_peak_rollback and target_cand is not None:
        peak_cand_id = target_cand.candidate_id
        adaptive_ceiling = compute_adaptive_rollback_ceiling(target_exp or peak_exp, settings)
        attempts = curr_rollback_attempts.get(peak_cand_id, 0)
        if attempts >= adaptive_ceiling:
            # Trigger Circuit Breaker -> NEW_HYPOTHESIS
        curr_rollback_attempts[peak_cand_id] = attempts + 1
    ```
  + Thực tế thực thi trong trace `fa234ae6`:
    * Vòng lặp 3 đến 10: Rollback về `candidatepk-refine-a2b99da7` (Sharpe 1.25) đúng 7 lần (`ceiling = 7`).
    * Vòng lặp 11: Candidate `candidatepk-refine-24bda5d1` xuất hiện với Sharpe 1.33. Do mang ID mới, `curr_rollback_attempts.get("candidatepk-refine-24bda5d1", 0)` trả về 0!
    * Vòng lặp 11 đến 16: Hệ thống cấp tiếp 7 lượt rollback cho `candidatepk-refine-24bda5d1`!
    * Biểu thức của `candidatepk-refine-24bda5d1` thực chất chỉ là `candidatepk-refine-a2b99da7` được bọc thêm `signed_power(..., 1.5)` và tăng lookback delta từ 30 lên 35 ngày.
- **Issue:** Bộ đếm lần thử rollback bị reset về 0 mỗi khi có một candidate ID mới đạt đỉnh Sharpe cục bộ, khiến trần ngắt mạch (`adaptive_ceiling`) không bao giờ phát huy tác dụng ngăn chặn bế tắc.
- **Root cause:** Chỉ mục của bộ đếm `peak_candidate_rollback_attempts` dùng khóa là chuỗi trần `candidate_id` (được sinh ngẫu nhiên UUID hoặc hash ở mỗi candidate mới), thay vì dùng khóa định danh theo giả thuyết (`hypothesis_id`) hoặc theo cấu trúc cây cú pháp chuẩn hóa (AST semantic skeleton hash).
- **Impact:** Hệ thống rơi vào vòng lặp vô hạn (infinite rollback loop), tiêu tốn toàn bộ số vòng lặp tối đa của run mà không thoát ra được để thử giả thuyết mới.
- **Recommended fix:**
  + Tại `src/brain_research/graph/nodes/decision_nodes.py`: Sửa đổi khóa lưu trữ của `peak_candidate_rollback_attempts`. Thay vì dùng `peak_cand_id`, sử dụng `current_hypothesis_id` hoặc `ast_structural_fingerprint` (loại bỏ tham số lookback/decay).
  + Áp đặt một trần ngắt mạch cứng cấp Giả thuyết (Hypothesis-Level Rollback Budget): Một giả thuyết chỉ được phép có tối đa 8 lượt rollback tổng cộng xuyên suốt toàn bộ các candidate của nó.

### Finding 3 (Critical): Xung Đột Giữa Prompt Denominator Protection và AST Rule Gây 54 Lượt Sửa Cú Pháp Lãng Phí

- **Evidence:**
  + File code & dòng:
    * System Prompt của `AlphaRefinementResponse` tại `src/brain_research/agents/alpha_agent.py:2024-2026`:
      ```text
      "6. Mandatory Safe Denominator Protection: Every division operation divide(num, denom) or ratio MUST strictly protect its denominator against zero division using catalog-supported absolute magnitude bounds or safe offset wrappers (e.g. max(abs(denom), 0.001) or add(abs(denom), 0.001)). Bare unconstrained denominators fail preflight validation and are never simulated.
"
      ```
    * AST Rule trong `ExpressionCompiler` / AST Validator:
      `ADDITIVE_ACCUMULATION_TRAP: expression contains >= 3 'add' operators`
      `UNCONSTRAINED_DIVIDE: division operation requires denominator protection...`
  + Phân tích 54 cuộc gọi `SyntaxRepairResponse` trong trace `fa234ae6`:
    * **41 lần** ném lỗi `ADDITIVE_ACCUMULATION_TRAP` (chứa 3 đến 5 toán tử `add`), trong đó có 13 lần vượt quá độ sâu cây cú pháp (`expression depth 11 exceeds limit 10`).
    * **13 lần** ném lỗi `UNCONSTRAINED_DIVIDE`.
    * Trace minh chứng chu kỳ bóng bàn (ping-pong):
      - Repair 5 (ID: `8ad5b3c7ad11a664`): Sửa `ADDITIVE_ACCUMULATION_TRAP` bằng cách bỏ `add` trong mẫu số -> biến thành `divide(..., ts_backfill(assets, 60))`.
      - Ngay sau đó, Repair 6 (ID: `dc81ab4c47402101`): Compiler ném `UNCONSTRAINED_DIVIDE`, buộc LLM phải bọc lại `max(ts_backfill(assets, 60), 1)`!
      - Repair 7 (ID: `a09947e36f52d31a`): Xóa `add` ở mẫu số `sales` -> biến thành unconstrained.
      - Ngay sau đó, Repair 8 (ID: `7ac6ac7b918544c4`): Compiler lại bắt lỗi unconstrained, bắt LLM sửa lại lần nữa!
- **Issue:** Prompt đưa ra chỉ dẫn kỹ thuật sai lệch và hardcode công thức mẫu (`add(abs(denom), 0.001)`), vi phạm trực tiếp `LLM_PROMPT_RULES.md` và xung đột trực diện với bộ tiền kiểm AST nội bộ.
- **Root cause:**
  + Trong prompt, kỹ sư prompt đã đề xuất `add(abs(denom), 0.001)` như một ví dụ hợp lệ để bảo vệ mẫu số.
  + Mặt khác, AST Validator lại cài đặt quy tắc chống bẫy cộng (`ADDITIVE_ACCUMULATION_TRAP`) đếm tổng số toán tử `add` thô trong toàn biểu thức mà không phân biệt giữa việc cộng gộp tín hiệu và cộng bù mẫu số.
  + Khi biểu thức kết hợp 2 mẫu số được bảo vệ bằng `add` cộng với 1 phép cộng gộp tín hiệu (`add(signal1, signal2)`), tổng số `add` bằng 3, ngay lập tức bị AST đánh trượt.
- **Impact:**
  + Tiêu tốn vô ích **54 lượt gọi LLM** (34.000 prompt tokens + 34.544 completion tokens = 68.544 tokens).
  + Kéo dài thời gian chạy của mỗi iteration thêm 1-2 phút, làm suy giảm tính toàn vẹn của biểu thức và làm phình to trace.
- **Recommended fix:**
  + Xóa bỏ hoàn toàn ví dụ `add(abs(denom), 0.001)` khỏi System Prompt tại `alpha_agent.py:2025` để tuân thủ `LLM_PROMPT_RULES.md`. Thay vào đó, chỉ thị trừu tượng: *"Protect division denominators against zero division using non-zero magnitude lower bounds (e.g. max floor bounding). Never use addition wrappers in denominators to avoid consuming additive operator budget."*
  + Cập nhật AST Validator: Loại trừ các toán tử `add` nằm trong ngữ cảnh bù mẫu số (offset guard) khỏi bộ đếm `ADDITIVE_ACCUMULATION_TRAP`, hoặc ưu tiên tuyệt đối toán tử `max(abs(...), eps)` cho mọi bài toán mẫu số.


### Finding 4 (High): Đứt Gãy Dòng Chảy Thông Tin: Bỏ Rơi Toàn Bộ Kết Luận Của Analyze Node

- **Evidence:**
  + File code & dòng:
    * Gọi `llm:finding_synthesis_reflection` tại `src/brain_research/application/analysis.py:1347-1454`.
    * Chữ ký hàm `reflect_and_decide_strategy` tại `src/brain_research/agents/alpha_agent.py:1405-1427`:
      ```python
      def reflect_and_decide_strategy(
          self,
          candidate: AlphaCandidate | dict[str, Any] | None = None,
          *,
          candidate_batch: Sequence[AlphaCandidate | dict[str, Any]] | None = None,
          simulation: CandidateSimulation | dict[str, Any] | None = None,
          # ... KHÔNG CÓ THAM SỐ findings!
          diagnostic_culprits: Sequence[str] | None = None,
          quarantined_fields: Sequence[str] | None = None,
      ) -> SynthesisReflectionDecision:
      ```
    * Gọi hàm tại `src/brain_research/graph/nodes/decision_nodes.py:609-627`: Tham số `current.findings` hoàn toàn KHÔNG được truyền vào `active_agent.reflect_and_decide_strategy`.
  + Nội dung thực tế trong DB: Bảng `research_findings` lưu trữ 17 bài học phân tích thực nghiệm sâu sắc. Ví dụ:
    * Finding 0 (ID: `finding-32a151a2289b699f`): *"taking short-term differences (ts_delta 20) over quarterly guidance creates step-function distortion..."*
    * Finding 3 (ID: `finding-56288b00d78093a3`): *"quarterly management guidance fields are discontinuous step functions with sparse cross-sectional coverage across the US TOP3000... creates fundamental mismatch..."*
    * Finding 16 (ID: `finding-e969b8750cd59a6d`): *"failure across 67 trials confirms that the failure is structural: quarterly management guidance updates occur too infrequently..."*
  + Tuy nhiên, trong prompt gửi lên `llm:SynthesisReflectionDecision` (17 lượt gọi trong trace), mục `findings` hoặc `empirical_lessons` hoàn toàn KHÔNG TỒN TẠI.
- **Issue:** Đứt gãy dòng chảy thông tin (Information Disconnection). Tri thức được chiết xuất từ node `analyze` bị cô lập và không bao giờ đến được bộ não chiến lược (`research_decision`).
- **Root cause:** Thiếu hụt tham số `findings` trong chữ ký hàm `reflect_and_decide_strategy` của `AlphaAgent` và thiếu việc trích xuất bài học đưa vào `user_payload` của Strategist prompt.
- **Impact:** Strategist LLM bị "mù" trước các kết luận khoa học của Analyze node. Dù Analyze node đã chỉ ra guidance bị lỗi step-function và độ phủ kém từ vòng lặp 0, Strategist vẫn tiếp tục ép Modeler thử nghiệm guidance suốt 17 vòng lặp.
- **Recommended fix:**
  + Thêm tham số `findings: Sequence[ResearchFinding | dict[str, Any]] | None = None` vào `reflect_and_decide_strategy` tại `src/brain_research/agents/alpha_agent.py`.
  + Truyền `findings=current.findings` từ `decision_nodes.py:616`.
  + Trích xuất 3 bài học gần nhất (`recent_findings`) inject vào User Prompt của Strategist dưới đề mục: `"EMPIRICAL LESSONS FROM RECENT EXPERIMENTS:"`.

### Finding 5 (High): Bùng Nổ Kích Thước Ngữ Cảnh, Dư Thừa Lặp Lại và Ô Nhiễm Siêu Dữ Liệu Trần

- **Evidence:**
  + Thống kê Token Prompt trong Trace `fa234ae6`:
    * `llm:SynthesisReflectionDecision`: Trung bình **9,073 prompt tokens/call** (tổng 154,239 tokens qua 17 calls).
    * `llm:GeneratedAlphaBatch`: **7,974 prompt tokens**.
    * `llm:AlphaRefinementResponse`: Trung bình **5,190 prompt tokens/call**.
  + Đoạn mã gây phình to ngữ cảnh:
    * `src/brain_research/agents/alpha_agent.py:2004` và `2055`:
      `grouping_fields = catalog.grouping_fields if hasattr(catalog, "grouping_fields") else []`
      Truyền toàn bộ danh sách hơn **130 trường phân nhóm thô** (`pv13_1l_scibr`, `pv13_2l_scibr`, ..., `single_sector_pureplay_company_count`) vào JSON payload của mọi lần gọi Decision và Refinement.
    * `src/brain_research/agents/alpha_agent.py:1994`:
      `thematic_fields` truyền một mảng gồm **50 chuỗi tên trường trần** không có bất kỳ thuộc tính nào (không category, không data type, không update frequency).
    * `src/brain_research/application/generation.py:2776-2779` và `2816`:
      Câu quy tắc *"Signal Persistence & Turnover Alignment: Temporal parameters and smoothing transformations should align with the economic horizon without forcing redundant time-series operators..."* xuất hiện nguyên văn ở cả `system_prompt` lẫn `user_prompt`.
- **Issue:** Ngữ cảnh bị phình to (Token Bloat), chứa nhiều thông tin rác và trùng lặp, trong khi lại thiếu siêu dữ liệu cấu trúc cần thiết cho việc lập luận toán học.
- **Root cause:** Context Assembly gom toàn bộ thuộc tính của catalog mà không qua bộ lọc tinh gọn (compact representation) hoặc nén ngữ cảnh.
- **Impact:**
  + Tăng độ trễ suy luận (latency) và chi phí token lên gấp 3-4 lần mức cần thiết.
  + Việc cung cấp danh sách tên trường trần mà không có kiểu dữ liệu (`matrix` vs `vector` vs `event`) khiến Modeler liên tục dùng sai toán tử, dẫn đến lỗi biên dịch.
- **Recommended fix:**
  + Rút gọn danh sách `grouping_fields` trong prompt: Chỉ giữ lại các trường chuẩn (`subindustry, industry, sector`) và tối đa 3-5 trường phân nhóm đặc thù theo vùng/universe.
  + Bổ sung siêu dữ liệu tối thiểu cho `thematic_fields`: Định dạng dạng bảng ngắn gọn kèm kiểu dữ liệu và tần suất (`name [type, freq]`), ví dụ: `assets [matrix, quarterly]`, `close [matrix, daily]`.
  + Khử trùng lặp giữa `system_prompt` và `user_prompt` trong `generation.py`.

### Finding 6 (Medium): Vi Phạm Quy Chuẩn Prompt LLM: Chèn Công Thức Mẫu và Ký Tự Phi ASCII

- **Evidence:**
  + Đối chiếu với `docs/dev_rules/LLM_PROMPT_RULES.md`:
    * Section 2 (Cấm Sample Alpha / Prompt Priming): *"Hệ thống phải loại bỏ hoàn toàn các dạng 'mớm bài' (prompt priming), công thức mẫu (sample alphas)... Không hardcode ví dụ công thức mẫu như rank(...), add(abs(x), 0.001)..."*
    * Section 1 (100% Pure Standard English): *"Không chứa ký tự Unicode... trong bất kỳ biến nào được đưa vào chuỗi prompt gửi tới LLM."*
  + Dữ liệu thực tế trong Trace `fa234ae6`:
    * Có **82/108 cuộc gọi LLM** chứa công thức mẫu:
      - 17/17 cuộc gọi `AlphaRefinementResponse` chứa mẫu: `e.g. max(abs(denom), 0.001) or add(abs(denom), 0.001)` (`alpha_agent.py:2025`).
      - 54 cuộc gọi `SyntaxRepairResponse` và 17 cuộc gọi `SynthesisReflectionDecision` chứa mẫu: `rank(group_neutralize(...))`, `subtract(operating_profit_..., ebitda_...)`.
    * Có **5 cuộc gọi LLM** chứa ký tự Unicode phi ASCII (ký tự gạch ngang dài `—` U+2014 và `–` U+2013):
      - `llm:ResearchHypothesisBatch` (ID: `5b7eeca5dd31787d`)
      - `llm:finding_synthesis_reflection` (ID: `33c735f8cef90f3f`, `a33b09b73c3c4183`, `e725d3227a481991`, `bcfa2456f8a4179c`).
- **Issue:** Vi phạm quy tắc bất biến về khử thiên kiến công thức mẫu và chuẩn hóa tiếng Anh kỹ thuật thuần túy ASCII.
- **Root cause:**
  + Kỹ sư đưa ví dụ công thức vào System Prompt để hướng dẫn LLM cách bọc mẫu số.
  + Các chuỗi mô tả tiếng Anh chứa ký tự typography (`—`, `–`) từ bài báo hoặc văn bản học thuật không được lọc chuẩn hóa ASCII trước khi ghép prompt.
- **Impact:**
  + Việc "mớm" công thức `add(abs(denom), 0.001)` trực tiếp gây ra lỗi bão hòa toán tử cộng ở Finding 3.
  + Có nguy cơ làm xáo trộn tokenization của LLM với các ký tự Unicode đặc biệt.
- **Recommended fix:**
  + Loại bỏ 100% các chuỗi công thức mẫu trong System Prompt tại `alpha_agent.py`.
  + Thêm hàm tiền xử lý ASCII vệ sinh chuỗi (`clean_ascii_prompt(text)`) trước khi gửi lên API để chuẩn hóa mọi ký tự typography về dạng ASCII tiêu chuẩn (`-`).

---

## 5. Đánh Giá Tuân Thủ Quy Chuẩn Hệ Thống

| Tiêu Chí Kiểm Toán | Trạng Thái | Đánh Giá Chi Tiết |
| :--- | :---: | :--- |
| **100% Pure Standard English** (`LLM_PROMPT_RULES.md` §1) | **ĐẠT (95%)** | 100% prompt bằng tiếng Anh chuyên ngành. Không có tiếng Việt hay Code-Switching. Tồn tại một số ký tự Unicode typography (`—`, `–`) tại 5 cuộc gọi. |
| **Zero Sample Alpha Hardcoding** (`LLM_PROMPT_RULES.md` §2) | **VI PHẠM (FAIL)** | System Prompt của Refinement hardcode công thức `add(abs(denom), 0.001)`, trực tiếp mớm bài cho LLM và kích hoạt bẫy AST. |
| **Generic & Creative Exploration** (`LLM_PROMPT_RULES.md` §3) | **VI PHẠM (FAIL)** | LLM bị ép góc nghiêm trọng: 67/67 biểu thức bị khóa vào cùng 1 cặp trường; Strategist ra lệnh cưỡng bức giữ nguyên công thức. |
| **Dynamic Policy & Dynamic Catalog** (`LLM_PROMPT_RULES.md` §4) | **ĐẠT** | Các ngưỡng Sharpe (1.25), Fitness (1.00), Turnover (0.70) được truyền động từ policy; trường dữ liệu được truy xuất động. |
| **Objective Diagnostic Feedback** (`LLM_PROMPT_RULES.md` §5) | **ĐẠT MỘT PHẦN** | Phản hồi mô phỏng có số liệu định lượng, nhưng Strategist lại đưa ra chỉ thị mang tính áp đặt cú pháp cụ thể. |
| **Định dạng Tài liệu AI** (`AI_DOCUMENT_RULES.md`) | **TUÂN THỦ 100%** | Tài liệu viết bằng tiếng Việt, đầy đủ metadata, cấu trúc 5 phần cho từng finding, lưu tại `docs/reports/`. |

---

## 6. Lộ Trình Khắc Phục Kỹ Thuật (Remediation Roadmap)

Dựa trên các bằng chứng thực tế, Auditor 2 đề xuất 4 nhóm giải pháp kỹ thuật theo thứ tự ưu tiên:

### Bước 1: Khắc Phục Lỗi Logic Circuit Breaker & Chống Kẹt Không Gian (Ưu tiên P0)
- **Vị trí:** `src/brain_research/graph/nodes/decision_nodes.py`
- **Giải pháp:**
  1. Thay đổi khóa của `peak_candidate_rollback_attempts`: Sử dụng `hypothesis_id` hoặc `skeleton_hash` của biểu thức thay vì `candidate_id`.
  2. Bổ sung trần ngắt mạch cấp Giả thuyết: Tối đa 6 lần rollback cho cùng một giả thuyết. Sau 6 lần mà không đạt Fitness, bắt buộc chuyển sang `NEW_HYPOTHESIS` hoặc `EXPLORATION_JUMP`.
  3. Cài đặt cơ chế cấm lặp lại trường (Field Stagnation Ban): Nếu một cặp trường chính (`operating_profit_... + assets`) đã được thử nghiệm qua 3 thế hệ con mà không tăng được Fitness, đưa cặp trường này vào `excluded_field_names` của lượt tiếp theo.

### Bước 2: Chuẩn Hóa Prompt Khử Mẫu Số & Loại Bỏ Xung Đột AST (Ưu tiên P0)
- **Vị trí:** `src/brain_research/agents/alpha_agent.py:2024-2026`
- **Giải pháp:**
  1. Xóa bỏ hoàn toàn ví dụ `add(abs(denom), 0.001)`. Thay thế bằng chỉ dẫn trừu tượng không có công thức mẫu.
  2. Chỉ thị rõ: Sử dụng `max(abs(denom), eps)` cho mẫu số để bảo toàn ngân sách toán tử `add` cho logic tín hiệu.
  3. Sửa `ExpressionCompiler` để không phạt các toán tử bảo vệ mẫu số trong quy tắc `ADDITIVE_ACCUMULATION_TRAP`.

### Bước 3: Nối Lại Mắt Xích Thông Tin Analyze → Decision (Ưu tiên P1)
- **Vị trí:** `src/brain_research/agents/alpha_agent.py` & `decision_nodes.py`
- **Giải pháp:**
  1. Cập nhật chữ ký `reflect_and_decide_strategy` để nhận `findings`.
  2. Truyền `findings=current.findings` từ `decision_nodes.py`.
  3. Đưa 2-3 phát hiện gần nhất của Analyze node vào prompt của Strategist để Strategist nhận thức được các cảnh báo cấu trúc (như discrete step functions của guidance).

### Bước 4: Tinh Gọn Ngữ Cảnh và Bổ Sung Siêu Dữ Liệu Trường (Ưu tiên P2)
- **Vị trí:** `src/brain_research/agents/alpha_agent.py` & `generation.py`
- **Giải pháp:**
  1. Rút gọn danh sách `grouping_fields` từ 130 trường xuống 5-10 trường liên quan nhất.
  2. Bổ sung `[type, frequency]` cho các trường trong `thematic_fields`.
  3. Loại bỏ các đoạn văn bản lặp lại nguyên văn giữa System Prompt và User Prompt.
  4. Thêm bộ lọc chuẩn hóa ký tự Unicode typography sang chuẩn ASCII trước khi gửi lên API.

