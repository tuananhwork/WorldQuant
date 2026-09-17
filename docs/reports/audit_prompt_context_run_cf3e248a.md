# Báo cáo Kiểm toán Prompt LLM & Lan truyền Ngữ cảnh (Context Propagation) - Run cf3e248a

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-18  
**Mục tiêu:** Kiểm toán toàn bộ đầu vào (LLM inputs), system prompts, user prompts, cơ chế lan truyền ngữ cảnh (context propagation), và đầu ra (outputs) của tất cả các node LLM trong đợt nghiên cứu `run-cf3e248a-650c-4088-93cc-3ac669553a72` cùng trạng thái CSDL SQLite (`.local/brain-research.db`) và các checkpoint lưu trữ (`.local/checkpoints.sqlite`).  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/dev_rules/GIT.md`
- SQLite DB: `.local/brain-research.db`
- Checkpoint DB: `.local/checkpoints.sqlite`
- Source Code: `src/brain_research/`  
**Assumption:**
- Dữ liệu trace log, audit events và bản ghi trong CSDL `.local/brain-research.db` phản ánh chính xác 100% hành vi runtime của hệ thống tại đợt thực thi `run-cf3e248a-650c-4088-93cc-3ac669553a72`.
- Mọi kết luận kiểm toán dựa thuần túy trên bằng chứng định lượng, mã nguồn và dấu vết dữ liệu thực tế.  
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** LLM Node Prompt & Context Auditor subagent  
**Change log:** 2026-09-18 — Khởi tạo và hoàn thành báo cáo kiểm toán prompt & context cho run `run-cf3e248a-650c-4088-93cc-3ac669553a72`.

---

## 1. Tóm tắt Tổng quan (Executive Summary)

Đợt kiểm toán độc lập đã rà soát chi tiết toàn bộ chuỗi xử lý LLM và đồ thị LangGraph trong đợt thực thi `run-cf3e248a-650c-4088-93cc-3ac669553a72` (trạng thái: `COMPLETED_WITHOUT_SUBMISSION`, 1 iteration, 7 candidate evaluations, 0 submitted alphas).

Qua kiểm tra đối chiếu dữ liệu CSDL SQLite (`.local/brain-research.db`), bảng `checkpoints.sqlite`, chuỗi audit events và mã nguồn ứng dụng tại `src/brain_research/`, kiểm toán viên ghi nhận **5 phát hiện nghiêm trọng (Critical / High Findings)** liên quan đến lệch pha ngữ cảnh, triệt tiêu giả thuyết sáng tạo, hardcode mẫu công thức sửa lỗi và chỉ định hướng dẫn khắc phục cưỡng bức vi phạm quy chuẩn thiết kế prompt LLM.

### Kết quả đánh giá khắc phục các vấn đề trước đây (Comparison with Previous Findings):
1. **Tái sử dụng Giả thuyết Cũ (Fix Status: PARTIALLY FIXED / NEW DEFECT):** Hệ thống không còn sao chép 100% văn bản giả thuyết giữa các Packet như ở run trước (Packet 1 có nội dung tin tức/analyst, Packet 2 có nội dung dòng tiền fundamental). Tuy nhiên, lại xuất hiện **Phát hiện Mới**: Lệch pha chủ đề giữa bằng chứng crawl được (Analyst Revisions) và văn bản giả thuyết (Cash Flow Quality) trong Packet 2.
2. **Triệt tiêu Giả thuyết Sáng tạo (Fix Status: NOT FIXED):** `hypothesis_agent` đã sinh ra 7 giả thuyết độc lập, nhưng **6 trên 7 giả thuyết sáng tạo** (Yield Curve Transmission, Turnover Shock, Volatility Skew...) đã bị cổng lọc trường (`expression_agent` gate) hủy bỏ hoàn toàn mà không sinh được bất kỳ candidate nào.
3. **Hardcode Mẫu Công thức & Prompt Priming (Fix Status: NOT FIXED):** Prompt hệ thống trong `generation.py` đã được làm sạch ví dụ alpha mẫu, nhưng trong mã nguồn `alpha_agent.py` vẫn duy trì các chuỗi template công thức cứng (`f"ts_decay_linear(group_neutralize(group_rank({core_expr}, subindustry), subindustry), 4)"`), dẫn đến 100% candidate sinh ra bị trói buộc vào đúng 1 mẫu toán học duy nhất.
4. **Chỉ định Phương thức Khắc phục Cưỡng bức (Fix Status: NOT FIXED):** Phản hồi chẩn đoán trong `evaluation_nodes.py` trực tiếp đưa ra các chỉ thị ép buộc như `"apply subindustry cross-sectional neutralization wrappers"`, vi phạm trực tiếp Quy tắc Prompt tại `docs/dev_rules/LLM_PROMPT_RULES.md`.

---

## 2. Phạm vi & Đối tượng Kiểm toán (Audit Scope)

- **Run ID kiểm toán:** `run-cf3e248a-650c-4088-93cc-3ac669553a72`
- **Cơ sở dữ liệu kiểm chứng:** `.local/brain-research.db` (các bảng `runs`, `research_packets`, `research_hypotheses`, `candidates`, `experiments`, `audit_events`, `simulations`, `evaluations`) và `.local/checkpoints.sqlite`.
- **Mã nguồn các LLM Node & Module liên quan:**
  - `research_agent`: `src/brain_research/agents/research_agent.py` & `src/brain_research/graph/nodes/research_nodes.py`
  - `hypothesis_agent`: `src/brain_research/graph/nodes/hypothesis_nodes.py`, `src/brain_research/graph/nodes/hypothesis_formulation.py` & `src/brain_research/graph/nodes/hypothesis_contract.py`
  - `planner_agent`: `src/brain_research/graph/nodes/planning_nodes.py`
  - `expression_agent`: `src/brain_research/agents/alpha_agent.py` & `src/brain_research/graph/nodes/expression_nodes.py`
  - `analyze` / `evaluation_agent`: `src/brain_research/agents/evaluation_agent.py`, `src/brain_research/graph/nodes/evaluation_nodes.py` & `src/brain_research/graph/nodes/decision_nodes.py`

---

## 3. Chi tiết Các Phát hiện Kiểm toán (Detailed Findings)

### Phát hiện 1: Claim-to-Hypothesis Topic Mismatch & Fallback Topic Hardcoding tại `research_agent`
- **Node / Span Name:** `research_agent` / `RESEARCH_PACKET_ACCEPTED` (Packet ID: `2a104ec3-34f9-4800-86b9-758c45e6cca0`)
- **Bằng chứng (Evidence):**
  - **Dữ liệu CSDL SQLite (`.local/brain-research.db` - Bảng `research_packets`):**
    - Packet ID: `2a104ec3-34f9-4800-86b9-758c45e6cca0` (as_of: 2026-09-17 20:15:43).
    - `source_manifest` & `claims`: Nguồn bằng chứng crawl từ arXiv với câu truy vấn:
      `search_query=cat:q-fin.PM AND (all:"forecast dispersion" OR all:"earnings revision" OR all:"analyst disagreement" OR all:"recommendation change")`
    - `hypothesis` & `hypothesis_payload`:
      `"Cash Flow Earnings Quality & Accrual Persistence Arbitrage: Differentiating genuine economic earnings from working capital accrual distortions across reporting entities."`
    - `target_categories`: `['Fundamental', 'Cash Flow', 'Balance Sheet']`
    - `target_field_keywords`: `['earnings_quality', 'accrual', 'operating_cash', 'working_capital', 'persistence']`
  - **Mã nguồn:** `src/brain_research/graph/nodes/research_nodes.py` (dòng 120-180) & `src/brain_research/agents/research_agent.py` (dòng 340-380).
- **Vấn đề (Issue):** Gói nghiên cứu thứ 2 (Packet 2) bị đứt gãy hoàn toàn về mặt ngữ nghĩa giữa nguồn bằng chứng thu thập được (về Analyst Revisions & Forecast Dispersion) và văn bản giả thuyết xuất ra (về Cash Flow Earnings Quality & Accrual Persistence).
- **Nguyên nhân gốc rễ (Root Cause):** Khi chạy ở chế độ `pipeline_v2_mode` hoặc khi quy trình nghiên cứu kích hoạt logic fallback/preset, `research_nodes.py` đã gán đè một thẻ giả thuyết tĩnh (`Cash Flow Earnings Quality...`) mà không cập nhật mảng `claims` tương ứng hoặc không thực hiện truy xuất lại tài liệu khoa học thuộc đúng chủ đề dòng tiền/accruals.
- **Tác động (Impact):** Ngữ cảnh gửi tới `hypothesis_agent` và `expression_agent` chứa các thông tin mâu thuẫn (bằng chứng nói về Analyst, danh mục trường và giả thuyết đòi hỏi Fundamental Cash Flow). Điều này làm rối loạn quy trình chọn trường dữ liệu và khiến hạ nguồn không thể sinh biểu thức phù hợp.
- **Hướng khắc phục (Recommended Fix Direction):** Đảm bảo `research_agent` luôn sinh thẻ giả thuyết động bám sát 100% vào nội dung các `claims` vừa crawl được. Nếu sử dụng các thẻ chủ đề dự phòng (fallback topic cards), bộ truy xuất (retrieval) bắt buộc phải fetch đúng tài liệu và trường dữ liệu liên quan đến chủ đề đó.

---

### Phát hiện 2: Loại bỏ / Triệt tiêu Các Giả thuyết LLM Sáng tạo & Cổng Ép trường Cứng nhắc tại `hypothesis_agent` & `expression_agent`
- **Node / Span Name:** `hypothesis_agent` & `expression_agent` gate / `HYPOTHESIS_ACCEPTED` -> `EXPRESSION_GATE_BLOCKED_HYPOTHESIS_POPPED_NEXT`
- **Bằng chứng (Evidence):**
  - **Dữ liệu CSDL SQLite (`.local/brain-research.db` - Bảng `research_hypotheses` & `audit_events`):**
    - Các giả thuyết sáng tạo được sinh ra nhưng bị POPPED/BLOCKED không sinh được candidate nào:
      1. `hyp-00ddeab215851da9bb551bea`: *"Commodity & Interest Rate Yield Curve Transmission: Term structure steepening and energy shocks dictating cross-sectional factor spreads and cyclical rotation."*
      2. `hyp-0c86814db8717570691b7f71`: *"Abnormal Turnover Shock & Institutional Accumulation: Detecting anomalous volume surges relative to trailing baselines indicating unannounced institutional position building."*
      3. `hyp-fc9dbb13e03e658e66d7f383`: *"Implied Volatility Surface Skew & Tail Risk Differential: Exploiting pricing divergences between option-implied tail protection demand and realized cross-sectional volatility."*
      4. `hyp-2493af853a2d76e2c2351786`: *"Asset Tangibility & Book-to-Market Disparity Arbitrage: Capitalizing on balance sheet conservatism..."*
      5. `hyp-627c3854e76fe60cae593521`: *"Cross-Sectional Residual Velocity & Acceleration Drift..."*
    - Event trace Audit IDs: `81e5add3d31727aa5fc859e819231b0c8112c1e1e2c1ebd55e6df478997687ec` và `be2ea826cd6917440bd1594d540c31e07a217f93036e3034bd30c0f0ddcb7883` (Node: `expression_agent`, Type: `EXPRESSION_GATE_BLOCKED_HYPOTHESIS_POPPED_NEXT`, Reason: `NO_VALID_GENERATION_CANDIDATE`).
  - **Mã nguồn:** `src/brain_research/graph/nodes/expression_nodes.py` (dòng 210-340) & `src/brain_research/graph/nodes/hypothesis_contract.py` (dòng 110-190).
- **Vấn đề (Issue):** 6 trên tổng số 7 giả thuyết tài chính độc đáo do LLM sinh ra đã bị hệ thống pop bỏ (discard) hoàn toàn khỏi hàng đợi mà không sinh được bất kỳ biểu thức candidate nào.
- **Nguyên nhân gốc rễ (Root Cause):** Cổng lọc trường dữ liệu (`field_gate_status` / `unresolved_allocation_fields` / `incompatible_required_intent_fields`) trong `expression_nodes.py` kiểm tra tính tương thích trường một cách quá cứng nhắc. Khi catalog retrieval không trả về đúng tên trường macro/volatility skew mong muốn, hệ thống không thực hiện mapping trường đại diện (field proxy mapping) mà lập tức đánh dấu thất bại và pop bỏ giả thuyết.
- **Tác động (Impact):** Khai phá giả thuyết mới (Novel Hypothesis Exploration) bị triệt tiêu hoàn toàn. Hệ thống quay về kẹt trong việc lặp đi lặp lại các biến thể của duy nhất Giả thuyết 1.
- **Hướng khắc phục (Recommended Fix Direction):** Bổ sung cơ chế linh hoạt Field Intent Mapping trong `hypothesis_contract.py` và `expression_nodes.py`. Khi các trường lý thuyết (như yield curve hay option skew) chưa khả thi trong sàn WorldQuant, tự động map sang các đại diện Price/Volume/Fundamental tương đương thay vì hủy bỏ giả thuyết.

---

### Phát hiện 3: Hardcode Mẫu Công thức Sửa lỗi (Formula Template Priming) trong Mutation tại `alpha_agent.py`
- **Node / Span Name:** `expression_agent` / `alpha_agent.py` / `CANDIDATES_GENERATED` & `settings_mutation` / `ast_crossover`
- **Bằng chứng (Evidence):**
  - **Mã nguồn:** `src/brain_research/agents/alpha_agent.py`:
    - Dòng 848–849:
      ```python
      expr_pool.append(f"ts_decay_linear(group_neutralize(group_rank({core_expr}, subindustry), subindustry), 4)")
      expr_pool.append(f"ts_decay_linear(group_neutralize(group_rank({expression}, subindustry), subindustry), 4)")
      ```
    - Dòng 1145, 1155, 1158, 1161, 1164, 1167:
      ```python
      f"ts_decay_linear(group_neutralize(group_rank({ratio_core}, subindustry), subindustry), 4)"
      f"group_neutralize(group_rank({core_expr}, subindustry), subindustry)"
      f"group_neutralize(group_rank({candidate.expression}, subindustry), subindustry)"
      ```
  - **Dữ liệu CSDL SQLite (`.local/brain-research.db` - Bảng `candidates`):**
    - Candidate 1 (base): `group_zscore(add(zscore(analyst_revision_rank_derivative),multiply(zscore(snt_buzz),zscore(return_assets))),sector)`
    - Candidate 2 (mutation): `ts_decay_linear(group_neutralize(group_rank(add(zscore(analyst_revision_rank_derivative),multiply(zscore(snt_buzz),zscore(return_assets))),subindustry),subindustry),4)`
    - Candidate 3 (crossover): `group_zscore(ts_decay_linear(group_neutralize(group_rank(add(zscore(analyst_revision_rank_derivative),multiply(zscore(snt_buzz),zscore(return_assets))),subindustry),subindustry),4),sector)`
    - Candidate 4–7: Tất cả 100% candidate còn lại trong run đều là các bản chỉnh sửa window size hoặc bọc ngoài của đúng khuôn mẫu `ts_decay_linear(group_neutralize(group_rank(...), subindustry), 4)`.
  - **Vi phạm:** Trực tiếp vi phạm Quy tắc Prompt tại `docs/dev_rules/LLM_PROMPT_RULES.md` Mục 2 (Zero Sample Alpha Hardcoding / No Prescriptive Formula Templates).
- **Vấn đề (Issue):** Các candidate biểu thức sinh ra trong quá trình đột biến (mutation) và lai ghép (crossover) được tạo bằng cách nối các chuỗi template công thức cứng (`hardcoded formula template strings`) thay vì qua biến đổi AST tổng quát hoặc để LLM tự do sáng tạo.
- **Nguyên nhân gốc rễ (Root Cause):** File `alpha_agent.py` duy trì các đoạn code bọc chuỗi tĩnh (string wrapping) khi xử lý chẩn đoán low Sharpe hoặc high turnover.
- **Tác động (Impact):** 100% ứng viên biểu thức trong run bị đóng khung vào một khuôn dạng duy nhất, làm mất tính đa dạng cấu trúc toán học và vi phạm nguyên tắc de-biasing.
- **Hướng khắc phục (Recommended Fix Direction):** Loại bỏ toàn bộ các chuỗi template công thức hardcode khỏi `alpha_agent.py`. Thay thế bằng bộ biến đổi AST động (AST mutation engine) dựa trên các toán tử generic và dynamic parameter sampling.

---

### Phát hiện 4: Vi phạm Quy tắc Prompt: Chỉ định Phương thức Khắc phục Cưỡng bức (Prescriptive Educational Guidance) tại `evaluation_nodes.py`
- **Node / Span Name:** `evaluate` / `analyze` / `evaluation_nodes.py` / `EVALUATION_COMPLETED` & `EXPERIMENT_ANALYZED`
- **Bằng chứng (Evidence):**
  - **Mã nguồn:** `src/brain_research/graph/nodes/evaluation_nodes.py`:
    - Dòng 200–201:
      ```python
      " Educational guidance: To resolve concentration risk and elevate risk-adjusted Sharpe, apply subindustry cross-sectional "
      "neutralization wrappers and simulate over a broader universe to expand active constituent count."
      ```
    - Dòng 219–220:
      ```python
      "Educational guidance: Signal risk-adjusted returns can be improved by combining cross-sectional neutralization "
      "with multi-horizon temporal decay or smoothing to reduce idiosyncratic risk."
      ```
    - Dòng 231–234:
      ```python
      "Educational guidance: To reduce excessive turnover, consider temporal smoothing over lookback horizons "
      "aligned with signal frequency..."
      ```
  - **Trace Payload / CSDL SQLite (`.local/brain-research.db` - Bảng `audit_events` & `experiments.analysis`):**
    Chuỗi `reflection_feedback` lưu trong CSDL chứa nguyên văn các câu chỉ thị cưỡng bức này:
    `"Educational guidance: To resolve concentration risk and elevate risk-adjusted Sharpe, apply subindustry cross-sectional neutralization wrappers and simulate over a broader universe to expand active constituent count."`
  - **Vi phạm:** Trực tiếp vi phạm `docs/dev_rules/LLM_PROMPT_RULES.md` Mục 2, Nguyên tắc 3 (*"Cấm phát lệnh chỉ định toán tử hoặc công thức sửa lỗi cụ thể khi mô phỏng thất bại..."*).
- **Vấn đề (Issue):** Văn bản chẩn đoán thất bại mô phỏng (`reflection_feedback`) gửi tới LLM và agent hạ nguồn chứa các câu lệnh ép buộc sử dụng phép biến đổi và toán tử cụ thể (`apply subindustry cross-sectional neutralization wrappers`).
- **Nguyên nhân gốc rễ (Root Cause):** `evaluation_nodes.py` hardcode chuỗi hướng dẫn "Educational guidance" mang tính chỉ định công thức thay vì dừng lại ở việc báo cáo chỉ số định lượng khách quan.
- **Tác động (Impact):** ĐỊNH HƯỚNG THIÊN VỊ (prompt priming) nghiêm trọng cho LLM và agent sửa lỗi ở các bước sau, khiến hệ thống liên tục bọc biểu thức bằng `group_neutralize(..., subindustry)`.
- **Hướng khắc phục (Recommended Fix Direction):** Xóa bỏ toàn bộ các câu chỉ định toán tử/công thức cụ thể trong `evaluation_nodes.py`. Chỉ báo cáo chỉ số định lượng quan sát được so với ngưỡng chính sách (ví dụ: "Observed Sharpe: 0.23 vs hurdle: 1.25", "Observed turnover: 0.23 vs max allowed: 0.70") và phân tích đánh đổi toán học tổng quát.

---

### Phát hiện 5: Kẹt trong Tối ưu Cục bộ & Kết thúc Run Sớm (Premature Run Termination) tại `decision_nodes.py` / `workflow.py`
- **Node / Span Name:** `research_decision` / `workflow.py` / `COMPLETED_WITHOUT_SUBMISSION`
- **Bằng chứng (Evidence):**
  - **Dữ liệu CSDL SQLite (`.local/brain-research.db`):**
    - Bảng `runs`: `run_id`: `run-cf3e248a-650c-4088-93cc-3ac669553a72`, status: `COMPLETED_WITHOUT_SUBMISSION`, tổng số iteration = 1.
    - Bảng `audit_events`: Event ID `1621cd0a910a90aa4cec0af9f07f1dee80627045b303696f308a2418a12d8e61` (`MUTATION_EMPTY`, `MUTATION_PRODUCED_NO_CANDIDATE`).
  - **Mã nguồn:** `src/brain_research/graph/nodes/decision_nodes.py` & `src/brain_research/graph/workflow.py`.
- **Vấn đề (Issue):** Run nghiên cứu dừng lại đột ngột chỉ sau 1 iteration duy nhất và 7 lần đánh giá candidate (đều là biến thể của Candidate 1), kết thúc với trạng thái `COMPLETED_WITHOUT_SUBMISSION` mà không cố gắng quay lại `research_agent` để crawl nguồn bằng chứng mới hay thử nghiệm các giả thuyết khác.
- **Nguyên nhân gốc rễ (Root Cause):** Khi `research_decision` gặp tình huống `MUTATION_PRODUCED_NO_CANDIDATE` (do candidate mutation bị trùng lặp hoặc không qua static validation), luồng điều hướng trong `workflow.py` không kích hoạt cơ chế fallback quay về `research_agent` mà lập tức kết thúc đồ thị LangGraph.
- **Tác động (Impact):** Lãng phí ngân sách nghiên cứu (research budget usage); không phát huy được sức mạnh của vòng lặp tự động đa bước.
- **Hướng khắc phục (Recommended Fix Direction):** Cập nhật đồ thị điều hướng trong `workflow.py` và `decision_nodes.py`: Khi candidate mutation bị bế tắc hoặc không sinh được candidate mới, tự động reset hàng đợi giả thuyết hoặc chuyển hướng quay về `research_agent` để cập nhật gói nghiên cứu mới trước khi cho phép kết thúc run.

---

## 4. Danh mục Kiểm tra Tuân thủ Quy tắc Prompt (Prompt Compliance Checklist)

| Quy tắc Kiểm toán (LLM_PROMPT_RULES.md) | Trạng thái | Ghi chú & Bằng chứng thực tế |
|---|---|---|
| **1. 100% Pure Standard English** | **PASSED** | Toàn bộ prompt (System, User, Remediation, Reflection) không chứa tiếng Việt. |
| **2. Zero Sample Alpha Hardcoding** | **FAILED** | Cấu trúc code `alpha_agent.py` (dòng 848, 1145) hardcode mẫu công thức `ts_decay_linear(group_neutralize(group_rank(...), subindustry), 4)`. |
| **3. No Prescriptive Remediation** | **FAILED** | Diagnostic feedback trong `evaluation_nodes.py` (dòng 200, 219) chỉ định cưỡng bức `"apply subindustry cross-sectional neutralization wrappers"`. |
| **4. Generic & Unbiased Exploration** | **FAILED** | 6/7 giả thuyết sáng tạo bị pop bỏ do cổng ép trường cứng nhắc; 100% candidate thuộc 1 dạng mẫu duy nhất. |
| **5. Dynamic Policy Thresholds** | **PASSED** | Ngưỡng Sharpe, Turnover, Fitness được đọc động từ `EvaluationPolicy`. |
| **6. Dynamic Catalog Retrieval** | **PASSED** | Các trường được chọn lọc qua `selected_prompt_fields` từ catalog. |

---

## 5. Kết luận & Khuyên nghị Hành động (Conclusion & Recommendations)

Đợt kiểm toán đợt thực thi `run-cf3e248a-650c-4088-93cc-3ac669553a72` cho thấy mặc dù hệ thống đã tuân thủ 100% về mặt ngôn ngữ Tiếng Anh và truy xuất chính sách động, nhưng vẫn tồn tại **5 lỗi kiến trúc prompt và lan truyền ngữ cảnh nghiêm trọng**:
1. Lệch pha ngữ cảnh giữa bằng chứng crawl và nội dung giả thuyết trong `research_agent`.
2. Cổng ép trường quá cứng làm pop bỏ 85% giả thuyết sáng tạo do LLM tạo ra.
3. Hardcode mẫu công thức `ts_decay_linear(group_neutralize(group_rank(...), subindustry), 4)` trong `alpha_agent.py`.
4. Chỉ định phương thức khắc phục cưỡng bức trong `evaluation_nodes.py`.
5. Dừng run sớm sau 1 iteration khi bị bế tắc đột biến candidate.

Các phát hiện trên cần được khắc phục hoàn toàn ở lớp mã nguồn trước khi khởi chạy các đợt nghiên cứu tiếp theo.
