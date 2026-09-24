# Báo Cáo Kiểm Toán Context và LLM Hệ Thống WorldQuant Brain Research (Cycle 2 — Sau ADR-106)

**Trạng thái:** AUDITED / COMPLETED  
**Ngày cập nhật:** 2026-09-25  
**Mục tiêu:** Kiểm toán độc lập toàn bộ các LLM Nodes, luồng lắp ráp ngữ cảnh (Context Assembly), cơ chế xử lý lỗi hạ tầng và tính tuân thủ `LLM_PROMPT_RULES.md` sau Remediation ADR-106 trên lượt chạy thực tế `run-a6fd28bf-ab32-4aa9-bed3-76112193112e`.  
**Nguồn tham chiếu:**  
- Run ID: `run-a6fd28bf-ab32-4aa9-bed3-76112193112e` (13 iterations, 47 candidates, status `PAUSED`)  
- Trace ID: `758cd66649594844aee670d53ee7a02d` (`.local/trace_758cd666.json`, `.local/observations_758cd666.json`, `.local/report_run_a6fd28bf.json`, `.local/brain-research.db`)  
- Quy chuẩn & Quyết định: `docs/decisions/106-remediate-pipeline-logic-flow-and-llm-search-space.md`, `docs/dev_rules/LLM_PROMPT_RULES.md`, `docs/dev_rules/AI_DOCUMENT_RULES.md`  
**Assumption:** Dữ liệu trace `758cd66649594844aee670d53ee7a02d` và SQLite DB phản ánh trung thực lượt chạy dưới model `gemini-3.8-flash-high`.  
**Câu hỏi mở:** Có nên tách riêng ngoại lệ `LLMProviderTimeoutError` khỏi `LLMContractError` để phân biệt lỗi mạng/timeout với lỗi sai lệch JSON schema hay không?  
**Người/agent tạo:** Auditor 2 (Cycle 2 — LLM & Context Audit Specialist)  
**Change log:** 2026-09-25 — Hoàn tất báo cáo kiểm toán Cycle 2 cho Run `run-a6fd28bf`.

---

## 1. Tổng Quan Hiệu Quả Sau ADR-106 & Thống Kê Các LLM Nodes

So với Run `run-2be99db1` (Cycle 1), ADR-106 đã giúp giảm **60.1% tổng token** (từ 427,076 xuống **170,319 tokens** qua 51 lượt gọi LLM), giảm **88.9% số lượt gọi `SyntaxRepairResponse`** (từ 54 xuống 6 lượt), thoát khỏi trường `operating_profit_before_depr_amort_min_guidance_qtr` ngay từ Iteration 2 để khám phá họ tín hiệu `cashflow_op - ts_delta(working_capital, 60)` đạt **Sharpe 1.80, Returns 13.63%, PnL $6.74M** (`candidatepk-refine-e03e5bf8`) và **Fitness 0.94** (`92bb7aac`, `67612242`).

| Tên Lượt Gọi (Observation Name) | Số Lượt (OK / Error) | Tổng Prompt Tokens | Tổng Completion Tokens | Độ Trễ TB / Max | Node Đảm Trách |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `llm:LLMResearchIdea` | 2 (2 / 0) | 598 | 1,170 | 52.4s / 96.0s | `research_agent` |
| `llm:ResearchHypothesisBatch` | 2 (1 / 1) | 2,594 | 1,106 | 194.5s / 375.3s | `hypothesis_agent` |
| `llm:HypothesisFormulation` | 1 (0 / 1) | 0 | 0 | 375.3s / 375.3s | `hypothesis_agent` |
| `llm:GeneratedAlphaBatch` | 2 (1 / 1) | 8,057 | 615 | 194.8s / 375.4s | `expression_agent` |
| `llm:finding_synthesis_reflection` | 12 (12 / 0) | 32,784 | 6,301 | 12.9s / 39.7s | `analyze` |
| `llm:SynthesisReflectionDecision` | 12 (10 / 2) | 58,994 | 9,568 | 98.5s / 375.4s | `research_decision` |
| `llm:AlphaRefinementResponse` | 14 (11 / 3) | 28,168 | 13,873 | 97.4s / 375.4s | `research_decision` |
| `llm:SyntaxRepairResponse` | 6 (6 / 0) | 3,319 | 3,172 | 13.7s / 24.8s | `research_decision` |
| **Tổng Cộng** | **51 (43 / 8)** | **134,514** | **35,805** | **—** | **170,319 tokens** |

---

## 2. Chi Tiết Các Phát Hiện Cốt Lõi (Core Findings)

### Finding 1 (Critical): Nuốt lỗi `ReadTimeout`, Gọi Kép Fallback và Gán Nhãn Sai `REFINEMENT_PRODUCED_NO_CANDIDATES` tại Iteration 12

- **Evidence:**
  + Agent span `research_decision` (`108ec3c562ad95e9`, Iteration 12, kéo dài **1,126.7s = 18 phút 47 giây**) chứa 3 observations liên tiếp đều lỗi `level=ERROR`:
    1. `68bf623c28708449` (`llm:SynthesisReflectionDecision`, `lat=375.316s`): `output = {"status": "ERROR", "error": "LLM provider request failed (ReadTimeout: timed out)"}`.
    2. `9b6d293b3e16e37a` (`llm:AlphaRefinementResponse` từ `refine_with_strategic_directive`, `lat=375.354s`): `output = {"status": "ERROR", "error": "LLM provider request failed (ReadTimeout: timed out)"}`.
    3. `f09a939feed20e6a` (`llm:AlphaRefinementResponse` từ `refine_candidate_with_llm`, `lat=375.357s`): `output = {"status": "ERROR", "error": "LLM provider request failed (ReadTimeout: timed out)"}`.
  + Audit event #110 (`20:03:09.992`): `{"decision": "NEW_HYPOTHESIS", "reason": "REFINEMENT_PRODUCED_NO_CANDIDATES"}`. (Tương tự tại Iteration 11, `f8468670eea02074` và `039c7f219a13187a` đều bị `ReadTimeout` 375.3s trước khi lượt fallback `99f10cac2cf9321c` trả về 3 biểu thức hợp lệ).
  + Code: `src/brain_research/graph/nodes/decision_nodes.py:652-653`, `1044-1089`, `1313-1330` và `src/brain_research/agents/alpha_agent.py:1311, 1816, 1856, 2131, 2148`.
- **Issue:** Trong cả 2 observations `9b6d293b3e16e37a` và `f09a939feed20e6a` tại Iteration 12, **LLM hoàn toàn không sinh ra bất kỳ biểu thức nào** (không phải bị validator/compiler từ chối) mà cả hai đều chết do `ReadTimeout`. Hệ thống nuốt toàn bộ ngoại lệ timeout, gọi chồng 2 hàm refinement liên tiếp và đánh đồng lỗi sập mạng/timeout với việc "LLM không tìm ra ứng viên", từ đó cưỡng bức hủy bỏ giả thuyết đang đạt đỉnh Sharpe 1.80.
- **Root cause:**
  1. Tại `alpha_agent.py:1816` (`reflect_and_decide_strategy`), khối `except Exception: pass` nuốt `LLMContractError(ReadTimeout)` và trả về một quyết định giả (`chosen_decision=DEEP_REFINE`) kèm `suggested_operator_pool=allowed_operators[:10]` (`alpha_agent.py:1856`). Khi truyền sang `refine_with_strategic_directive` (`alpha_agent.py:2131`), `allowed_operators` bị cắt cụt chỉ còn 10 toán tử đầu bảng chữ cái (`abs..greater_equal`), mất sạch `multiply`, `subtract`, `group_rank`, `group_neutralize`, `ts_decay_linear`.
  2. Tại `alpha_agent.py:2148` và `1311`, `except Exception: return []` nuốt lỗi `ReadTimeout`. Tại `decision_nodes.py:1068`, điều kiện `if not refined_candidates:` không kiểm tra lỗi hạ tầng mà lập tức gọi tiếp `refine_candidate_with_llm`, nhân đôi thời gian chờ timeout lên 750.7s.
  3. Tại `decision_nodes.py:1318`, khi `refined_candidates` rỗng do timeout, node phát quyết định `NEW_HYPOTHESIS` (`REFINEMENT_PRODUCED_NO_CANDIDATES`) thay vì chuyển trạng thái `PAUSED` như `expression_nodes.py:633-654`.
- **Impact:** Lãng phí 18.8 phút tại Iteration 12 (18 HTTP POST requests thất bại) và bức tử nhánh giả thuyết `hyp-cfe7ad5158627e602048ecef` khi chỉ còn cách ngưỡng `Fitness >= 1.00` đúng 0.06 điểm (`0.94`).
- **Recommended fix:**
  + Không bắt và nuốt `LLMContractError` chứa `timeout`/`connection`/`502`/`503`/`429` trong `reflect_and_decide_strategy`, `refine_with_strategic_directive`, `refine_candidate_with_llm`; để `decision_nodes.py` bắt lỗi hạ tầng và chuyển `status = RunStatus.PAUSED.value` (bảo toàn giả thuyết và queue hiện tại).
  + Tại `alpha_agent.py:1856`, sửa `suggested_operator_pool=allowed_operators` (không cắt `[:10]`).

---

### Finding 2 (Critical): Bão `ReadTimeout` (375.3s/call), Phình Ngữ Cảnh (`Prompt Bloat`) và Gọi Kép Sai Schema tại `hypothesis_agent` & `expression_agent` (Iterations 12–13)

- **Evidence:**
  + Observation `88218d74ea17ef20` (`llm:ResearchHypothesisBatch`, `lat=375.332s`, `user_chars=19,997`) và `46124096be50d6f7` (`llm:HypothesisFormulation`, `lat=375.339s`, `user_chars=19,997`) trong `hypothesis_agent` (`0102a0c0c9fe365b`, tổng thời gian **755.3s = 12.6 phút**); tiếp theo là `f61fffe29469f5f8` (`llm:GeneratedAlphaBatch`, `lat=375.375s`, `sys_chars=8,398`, `user_chars=21,510`).
  + Cấu hình: `src/brain_research/config.py:38-39` (`llm_timeout_seconds = 60.0`, `llm_max_retries = 5`), `src/brain_research/application/llm.py:34, 255-267, 331`.
  + Code: `src/brain_research/graph/nodes/hypothesis_nodes.py:747-765, 851, 859-881, 923-951, 1055-1068, 1335-1360`, `src/brain_research/graph/nodes/decision_nodes.py:1313-1330`, `src/brain_research/graph/nodes/research_nodes.py:128-143`.
- **Issue:** Khi chuyển sang gói nghiên cứu mới `pkt-bb3e047aed9b` ở Iteration 13, `hypothesis_agent` mất 12.6 phút gọi cả `ResearchHypothesisBatch` lẫn `HypothesisFormulation` đều bị `ReadTimeout`, sau đó tạo ra giả thuyết lỗi tiêu đề `"Market Mechanism: Cross-market informational segmentation an"`, rồi `expression_agent` tiếp tục bị `ReadTimeout` sau 6.3 phút.
- **Root cause:**
  1. **Cơ chế Retry + Timeout cứng 60s gây nghẽn Proxy:** Mỗi lệnh `complete_json` thực hiện `6 attempts * 60.0s + (1+2+4+4+4)s backoff = 375.0s`. Với model suy luận sâu `gemini-3.8-flash-high`, các prompt lớn (~20k–30k chars) kèm JSON schema phức tạp thường cần 65–95s để hoàn tất thinking. Việc `httpx` cắt kết nối ở giây 60.0 và bắn retry ngay lập tức làm tích tụ các request nặng chạy ngầm trên `cli-proxy-api` (`127.0.0.1:8317`), gây timeout dây chuyền.
  2. **Không dọn dẹp State khi đổi giả thuyết gây Prompt Bloat & Ô nhiễm ngữ cảnh:** Khi phát lệnh `NEW_HYPOTHESIS`, `decision_nodes.py:1313-1330` không xóa `reflection_directives`, `diagnostic_culprits`, `failure_context`, `excluded_field_names`, `candidate`, `parent_candidate`. Tại Iteration 13, mặc dù `research_agent` đã sinh packet mới `pkt-bb3e047aed9b`, `hypothesis_nodes.py:747` vẫn rẽ vào nhánh `if is_pivot:` và nhồi toàn bộ 12 vòng lặp `reflection_directives` (~8,500 chars) và `diagnostic_culprits` của giả thuyết cũ vào `user_prompt` (tăng gấp đôi từ 10,489 lên 19,997 chars). Tương tự, `f61fffe29469f5f8` (`GeneratedAlphaBatch`) bị nhồi `BAND 2 EXPLOITATION TELEMETRY` của `candidatepk-refine-5eb64a1c` và `OBSERVED FAILURE CONTEXT` của `c55b38e0` thuộc giả thuyết cũ.
  3. **Fallback bắt nhầm `LLMContractError(ReadTimeout)` và xung đột Schema:** Tại `hypothesis_nodes.py:932` (và `1344`), `except (TypeError, LLMContractError, ValidationError):` bắt luôn lỗi `ReadTimeout` của `ResearchHypothesisBatch` để gọi tiếp `HypothesisFormulation` với **cùng một `system_prompt`** (`hypothesis_nodes.py:851`) vốn ép LLM trả về `{"hypotheses": [{...}]}` và `strict_schema=False` — vừa nhân đôi thời gian timeout lên 755s, vừa đảm bảo nếu LLM trả lời cũng sẽ lỗi validation trên `HypothesisFormulation`. Khi cả hai thất bại, fallback tại `hypothesis_nodes.py:1057-1068` lấy `claim_text` cắt 60 ký tự đầu làm title bị đứt chữ (`"...segmentation an"`).
- **Impact:** Tiêu tốn hơn 19 phút chờ timeout vô ích ở Iteration 13, làm hỏng nội dung giả thuyết mới và khiến toàn bộ run bị `PAUSED`.
- **Recommended fix:**
  + Tăng `llm_timeout_seconds` lên `120.0`–`180.0s` và giảm `llm_max_retries` xuống `2` trong `config.py:38-39`.
  + Tại `hypothesis_nodes.py:923-948, 1335-1360`, bật `strict_schema=True`, bỏ fallback sang `HypothesisFormulation` khi lỗi là timeout/network, và chỉ vào nhánh `is_pivot` khi cùng một `packet_id` (nếu `research_packet` mới vừa được tạo thì dùng nhánh fresh packet).
  + Khi chuyển sang `NEW_HYPOTHESIS` tại `decision_nodes.py:819-839, 953-980, 1313-1330` và `research_nodes.py:121-144`, xóa sạch `current_hypothesis`, `reflection_directives`, `diagnostic_culprits`, `failure_context`, `excluded_field_names`, `candidate`, `parent_candidate`.

---

### Finding 3 (Critical): Hàm `sanitize_ast_root_wrappers` Xóa Sạch `ts_decay_linear` Nội Tầng và Ghi Đè Sai `simulation_settings["decay"]`, Ngăn Cản Alpha Vượt Ngưỡng Fitness 1.00

- **Evidence:**
  + Ứng viên `candidatepk-refine-c55b38e0` (Iteration 12, sinh từ `99f10cac2cf9321c`):
    * Biểu thức LLM sinh (`ORIG EXPR`): `group_neutralize(ts_decay_linear(multiply(group_rank(divide(subtract(cashflow_op,ts_delta(working_capital,60)),max(cap,1)),industry),signed_power(subtract(1,group_rank(ts_decay_linear(ts_zscore(returns,20),10),subindustry)),2)),15),sector)`
    * Biểu thức thực tế gửi đi sau `sanitize_ast_root_wrappers` (`CLEAN EXPR`): `group_neutralize(multiply(group_rank(divide(subtract(cashflow_op, ts_delta(working_capital, 60)), max(cap, 1)), industry), signed_power(subtract(1, group_rank(ts_zscore(returns, 20), subindustry)), 2)), sector)`
    * Settings thực tế trong DB/Report (`SR 44`): `settings["decay"] = 10` (thay vì `15`!), `settings["neutralization"] = "SUBINDUSTRY"`.
  + Cùng một biểu thức `CLEAN EXPR` trên thực tế đã bị mô phỏng lặp lại ở 4 ứng viên: `e03e5bf8` (`decay=3` -> Sh=1.80, TO=68.13%, Fit=0.81), `5eb64a1c` (`decay=5` -> Sh=1.68, TO=49.87%, Fit=0.87), `a6982cb1` (`decay=6` -> Sh=1.62, TO=44.24%, Fit=0.88), và `c55b38e0` (`decay=10` -> Sh=1.37, TO=31.15%, Fit=0.84). Tương tự, `92bb7aac` (Iter 7) và `67612242` (Iter 10) bị rút gọn về cùng 1 biểu thức và cùng `decay=20` (đều cho Sh=1.25, Fit=0.94, TO=17.51%).
  + Code: `src/brain_research/domain/transformations.py:1155-1286`, `src/brain_research/graph/nodes/simulation_nodes.py:363-365`, `src/brain_research/config.py:190`, `src/brain_research/graph/nodes/decision_nodes.py:885-888, 1046-1051`.
- **Issue:** Mặc dù Strategist và Modeler đã chẩn đoán đúng công thức Fitness và chủ đích chèn `ts_decay_linear(ts_zscore(returns, 20), 10)` vào **bên trong** `group_rank` kết hợp `ts_decay_linear(..., 15)` ở **bên ngoài**, bộ sanitizer tại `transformations.py` đã âm thầm xóa bỏ mọi `ts_decay_linear` nội tầng và lấy tham số `10` của nhánh con bên trong ghi đè mất tham số `15` của lớp vỏ ngoài. Đồng thời, context phản hồi cho LLM bị lệch chỉ số khi Peak Rollback và mâu thuẫn ngưỡng `min_fitness = 0.70`.
- **Root cause:**
  1. **Đệ quy phá hủy AST trong `sanitize_ast_root_wrappers` (`transformations.py:1208-1225, 1263-1284`):** Hàm `_unwrap_node` đệ quy vào tất cả `effective_children` của mọi hàm toán học (`multiply`, `divide`, `signed_power`, `group_rank`, `subtract`). Mỗi khi gặp bất kỳ `ts_decay_linear(X, W)` nào ở nhánh con, nó đều bóc bỏ toán tử đó và gán `clean_settings["decay"] = window_val` (`transformations.py:1219`). Với `c55b38e0`, `_unwrap_node` bóc `ts_decay_linear(..., 15)` ở ngoài (`decay = 15`), rồi đệ quy xuống nhánh con phải bóc tiếp `ts_decay_linear(ts_zscore(returns, 20), 10)` và **ghi đè `clean_settings["decay"] = 10`**. Ngoài ra, gốc `group_neutralize(..., sector)` không khớp với `settings["neutralization"] = "SUBINDUSTRY"` (`transformations.py:1201`) nên không được đồng bộ sang `settings["neutralization"] = "SECTOR"`, gây trung hòa kép (Sector rồi lại Subindustry).
  2. **Mù ngữ cảnh & Ghép lệch Scorecard khi Peak Rollback:** `simulation.settings` (`decay`, `neutralization`) không được đưa vào `simulation_scorecard` của `SynthesisReflectionDecision` và `AlphaRefinementResponse`. Nghiêm trọng hơn, khi Peak Rollback xảy ra (`decision_nodes.py:885-888`), `decision_nodes.py:1046-1051` và `1070-1073` truyền `target_candidate = target_cand` (ứng viên đỉnh trong quá khứ như `92bb7aac` hay `e03e5bf8`) nhưng lại truyền `simulation = current.simulation` của ứng viên thất bại hiện tại (`0265297e`, `295d22e5`, `c55b38e0`), khiến LLM đọc biểu thức của ứng viên A nhưng nhìn metrics của ứng viên B.
  3. **Mâu thuẫn ngưỡng `min_fitness = 0.70` vs `1.00` và Tê liệt `optimize_agent`:** `config.py:190` đặt `evaluation_min_fitness = 0.70`, khiến `build_evaluation_reflection_feedback` (`evaluation_nodes.py:291-296`) báo cáo `Fitness=0.84 (policy hurdle: 0.70, deficit: -0.14) (WQ_CHECK_FAILED:LOW_FITNESS)`. Ngoài ra, toàn bộ 10 lần chạy `optimize_agent` đều có `simulations_run = 0` vì `_bind_candidate_to_current_contract` (`common.py:413-422`) chặn mọi biến thể không chứa trường guidance của `required_intents = ["earnings"]`.
- **Impact:** Vô hiệu hóa hoàn toàn khả năng làm mượt từng thành phần tín hiệu phi tuyến của LLM, làm hỏng thử nghiệm `decay=15` ở Iteration 12 và chặn đứng cơ hội nâng Fitness từ 0.88–0.94 lên >= 1.00.
- **Recommended fix:**
  + Sửa `sanitize_ast_root_wrappers` (`transformations.py:1186-1286`): **Chỉ** bóc tách `group_neutralize` và `ts_decay_linear` ở chuỗi wrapper ngoài cùng (root spine); tuyệt đối không bóc `ts_decay_linear` hoặc `group_neutralize` nằm bên trong các toán tử khác (`multiply`, `divide`, `group_rank`, `signed_power`, `subtract`, `add`). Khi nút gốc là `group_neutralize(X, G)` với `G` thuộc `{"sector", "industry", "subindustry", "market"}`, cập nhật luôn `clean_settings["neutralization"] = G.upper()` và gỡ wrapper gốc.
  + Tại `decision_nodes.py:1045-1082`, khi `is_peak_rollback=True` và tìm thấy `target_exp`, phải truyền `simulation=target_exp.simulation` và `evaluation=target_exp.evaluation` (đúng của `target_cand`) kèm `simulation.settings` vào prompt.
  + Đổi `evaluation_min_fitness` mặc định tại `config.py:190` và `domain/promotion.py:62` từ `0.70` thành `1.00`.

---

### Finding 4 (High): Đứt Gãy Cầu Nối `Analyze -> Decision`, Tự Động Blacklist Trường Cốt Lõi, Lỗi Lọc Trường `Price Volume` và Vi Phạm `LLM_PROMPT_RULES.md`

- **Evidence:**
  + Trong cả **12/12** observations `llm:SynthesisReflectionDecision` (`9aa8e97243a0f159` .. `68bf623c28708449`), trường `"recent_research_findings"` trong `user_prompt` đều là mảng rỗng `[]`.
  + Trong `88218d74ea17ef20` (`ResearchHypothesisBatch` Iter 13), `user_prompt` chứa:
    * `Excluded Fields: operating_profit_before_depr_amort_min_guidance_qtr, ..., adv20, returns, subindustry, cashflow_op, working_capital, cap, sector, cashflow`
    * `Diagnostic Culprits: ..., group_neutralize(signed_power(multiply(group_rank(divide(ts_decay_linear(subtract(cashflow_op, ts_delta(working_capital, 60)), 40), max(cap, 1000)), subindustry), ...), 1.5), sector)`
  + Trong `ad5696a97f7d7790` và `f61fffe29469f5f8` (`GeneratedAlphaBatch`), mục `PRICE VOLUME` chỉ có 2 trường grouping (`market`, `pv13_h_min10_top3000_sector` / `subindustry`), **0 trường giá/khối lượng**, `Allowed Grouping Fields` vẫn đổ 135+ trường `pv13_*`, và `SEMANTIC INTENT CONTRACT` vẫn ép `earnings: operating_profit_before_depr_amort_min/max_guidance_qtr`.
  + Code: `decision_nodes.py:633-651`, `alpha_agent.py:1100-1106, 1690-1695`, `evaluation_nodes.py:1285-1318`, `research_synthesis.py:512, 578`, `context_compiler.py:1199-1220`, `theme_diversification.py:249`, `hypothesis_contract.py:257, 532`, `generation.py:2813`.
- **Issue:** Kết quả phân tích của node `analyze` vẫn bị rơi 100%; cơ chế loại trừ trường tự động xóa sổ cả `returns`, `cap`, `adv20`, `cashflow_op`, `working_capital`, `subindustry`, `sector`; bộ chọn trường cho `GeneratedAlphaBatch` làm mất toàn bộ trường `Price Volume` và tiếp tục ép trường guidance; đồng thời vẫn còn vi phạm `LLM_PROMPT_RULES.md`.
- **Root cause:**
  1. **Thiếu tham số `findings` tại `decision_nodes.py:633-651`:** Hàm `reflect_and_decide_strategy` đã có tham số `findings` nhưng `decision_nodes.py` không truyền `findings=current.findings`. Ngoài ra `alpha_agent.py:1691` đọc `f_dict.get("insight")` thay vì `f_dict.get("conclusion")` của `ResearchFinding`.
  2. **Tự sát danh mục trường (`evaluation_nodes.py:1285-1318`):** Khi ứng viên trượt `LOW_SHARPE`, `analysis.py:525` gán `fault_culprit` bằng cả biểu thức nhánh con. `evaluation_nodes.py:1285-1318` tách mọi token trong `fault_culprit` khớp với `all_target_field_names` (toàn bộ 4,367 trường catalog) và đẩy vào `excluded_field_names` cùng `diagnostic_culprits`, khiến `returns`, `cap`, `adv20`, `cashflow_op`, `working_capital`, `subindustry`, `sector` bị xóa khỏi `thematic_fields` từ Iteration 4 và nhồi công thức AST thô vào prompt (vi phạm Nguyên tắc 2 `LLM_PROMPT_RULES.md`).
  3. **Lỗi `TypeError` ngầm ở Vector Search & Nhận diện nhầm trường Price/Volume:**
     * `research_synthesis.py:512` gọi `search_vector_datafields(q, catalog=cat, top_k=5)` truyền dư tham số `catalog=cat` (hàm tại `vector_store.py:245` không nhận `catalog`), gây `TypeError` ở 100% lượt gọi và rơi vào fallback lấy 6 trường đầu bảng chữ cái (`accrued_liabilities_total`...) ghi đè mất `idea.target_field_keywords`.
     * `context_compiler.py:1199-1220`: Hàm `is_price(name)` khớp token `{"high", "low", "return"}` trên tên trường, khiến `anl4_..._ebitda_low`, `anl4_..._totassets_low`, `return_assets`, `return_equity` bị tính là trường `Price Volume`, chiếm hết 100% quota `q_pv` và đẩy sạch `close`, `returns`, `volume`, `adv20`, `cap` khỏi prompt.
     * `theme_diversification.py:249` ánh xạ `MACRO_CROSS_ASSET -> INSTITUTIONAL_FLOW`, sau đó `hypothesis_contract.py:257, 532` ghi đè `target_intents = ["earnings"]`, và `FieldIntentMapper` (`pipeline_contracts.py:456`) ưu tiên `coverage=1.0` nên luôn chọn `operating_profit_before_depr_amort_min/max_guidance_qtr`.
  4. **Vi phạm `LLM_PROMPT_RULES.md` còn tồn đọng:** `alpha_agent.py:1104` và `analysis.py:514` vẫn chỉ định cưỡng bức toán tử `ts_decay_linear` và hardcode hằng số (`15-20 days`, `10 bps`, `6-8 bps`, `4.5 bps`); `generation.py:2813` vẫn in 135+ trường `pv13_*`; `alpha_agent.py:2078-2103` không thông báo trần `AST depth <= 10` cho Modeler khiến Iteration 9 tốn 4 lượt gọi `SyntaxRepairResponse` (`1cf8137f`, `66779086`, `462ee11c`, `aae126a7`).
- **Impact:** Làm mù Strategist trước kết luận của Analyze, làm nghèo nàn hóa tập trường dữ liệu trong cả Generation lẫn Refinement, và tiếp tục lặp lại lỗi ép trường guidance ở đầu mỗi giả thuyết mới.
- **Recommended fix:**
  + Truyền `findings=current.findings` tại `decision_nodes.py:650` và đọc `f_dict.get("conclusion")` tại `alpha_agent.py:1691`.
  + Tại `evaluation_nodes.py:1285-1318`, chỉ đưa trường vào `excluded_field_names` khi lỗi là `DATA_FREQUENCY_STEP_DISCONTINUITY` hoặc trường guidance thưa thớt; tuyệt đối không tách token từ `NOISY_SUBTERM` để khóa các trường cơ sở (`returns`, `cap`, `adv20`, `cashflow_op`, `working_capital`, `subindustry`, `sector`) và không đẩy biểu thức AST vào `diagnostic_culprits`.
  + Bỏ `catalog=cat` và sửa `hit.get("name")` tại `research_synthesis.py:512-514`; sửa `is_price()` tại `context_compiler.py:1199-1206` chỉ kiểm tra các trường thuộc category `Price Volume` thực sự; giữ nguyên `hyp.target_intents` của LLM trong `_align_hypothesis_to_allocation` (`hypothesis_contract.py:532`).
  + Dùng `_curate_grouping_fields` tại `generation.py:2813`, bổ sung quy tắc `Keep AST depth <= 10` vào `alpha_agent.py:2090`, và xóa tên toán tử `ts_decay_linear` khỏi chuỗi chẩn đoán tại `alpha_agent.py:1104` & `analysis.py:514`.
