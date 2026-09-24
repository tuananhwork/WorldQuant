# Báo cáo Kiểm toán Logic Tổng & State Flow (Run a6fd28bf — Cycle 2)

**Trạng thái:** COMPLETED
**Ngày cập nhật:** 2026-09-25
**Mục tiêu:** Kiểm toán luồng điều phối logic, state transitions, tối ưu hóa Near-Pass, kiểm định Robustness/Promotion, cơ chế dừng PAUSED và chuyển đổi giả thuyết của Run `run-a6fd28bf-ab32-4aa9-bed3-76112193112e` sau Remediation ADR-106.
**Nguồn tham chiếu:**
- Run ID: `run-a6fd28bf-ab32-4aa9-bed3-76112193112e` | Trace ID: `758cd66649594844aee670d53ee7a02d`
- Artifacts: `.local/trace_758cd666.json`, `.local/observations_758cd666.json`, `.local/report_run_a6fd28bf.json`, `.local/brain-research.db`, `.local/checkpoints.sqlite`
- Codebase: `src/brain_research/` | Quy chuẩn: `docs/dev_rules/AI_DOCUMENT_RULES.md`, `docs/decisions/106-remediate-pipeline-logic-flow-and-llm-search-space.md`
**Assumption:** Run thực thi ở chế độ `direct_api` (`REAL` WorldQuant Brain API), `pipeline_v2_mode = enforced`, model `gemini-3.8-flash-high`.
**Câu hỏi mở:** Cần tách biệt trạng thái `PAUSED` do người vận hành với lỗi timeout tạm thời của LLM và cho phép `robustness_agent` thăng cấp biến thể đạt chuẩn `passed=True` lên `state.candidate`.
**Người/agent tạo:** Auditor 1 (Cycle 2)
**Change log:** 2026-09-25 — Hoàn thành kiểm toán Cycle 2 sau ADR-106.

---

## 1. Đánh giá Tổng quan Sau ADR-106 (Verified Facts)

- **Thống kê thực thi:** Run chạy 13 iterations (`18:20:00` – `20:23:45 UTC`), sinh 47 candidates chính thức và thực thi tổng cộng **58 simulations thực tế (`REAL`)** trên WorldQuant Brain API (47 candidate chính + 11 biến thể robustness), ghi nhận 117 `audit_events`.
- **Cải thiện đạt được sau ADR-106:**
  1. Thoát khỏi trường dữ liệu thưa `operating_profit_before_depr_amort_min_guidance_qtr` ngay từ Iteration 2 để chuyển sang `cashflow_op` và `working_capital`, giúp tạo ra chuỗi ứng viên cực mạnh: `candidatepk-refine-e03e5bf8` (**Sharpe 1.80**, Fitness 0.81, Turnover 0.6813, PnL +$6.74M), `candidatepk-refine-5eb64a1c` (**Sharpe 1.68**, Fitness 0.87, PnL +$6.61M), `candidatepk-refine-a6982cb1` (**Sharpe 1.62**, Fitness 0.88), `candidatepk-refine-92bb7aac` (**Sharpe 1.25**, Fitness 0.94).
  2. Đặc biệt, trong `robustness_agent` (Iteration 6), hệ thống đã thực sự tạo ra **2 Alpha vượt qua 100% bài kiểm tra của WorldQuant Brain**: `candidatepk-refine-9e5cedf5-p-60to48` (WQ Alpha ID `0mXj17J8`: **Sharpe 1.30, Fitness 1.11**, Turnover 12.83%) và `candidatepk-refine-9e5cedf5-p-60to72` (WQ Alpha ID `d5bKNO6J`: **Sharpe 1.38, Fitness 1.21**, Turnover 12.78%).
  3. Mở khóa thành công các node `optimize_agent` (10 lần), `robustness_agent` (10 lần), `promotion_agent` (1 lần) và chuyển đổi sang gói nghiên cứu mới `pkt-bb3e047aed9b` ở Iteration 13.
- **Điểm nghẽn tồn đọng:** 0 submissions được thực hiện do 4 lỗi logic/state-flow nghiêm trọng dưới đây.

---

## 2. Các Phát hiện Kiểm toán Cốt lõi (Core Findings)

### FINDING 1: `optimize_agent` bị vô hiệu hóa 100% (`simulations_run = 0`, `improved = false`) và lỗi đệ quy `sanitize_ast_root_wrappers` phá hủy tham số Decay

- **Evidence:**
  - **SQL & Event Log:** Truy vấn `SELECT event_id, occurred_at, payload FROM audit_events WHERE run_id='run-a6fd28bf-ab32-4aa9-bed3-76112193112e' AND node='optimize_agent'` trả về 10 sự kiện (tiêu biểu Event `5b60f9f8103c2141c735aafb105f1e3ae65cde501923b563a6a2868c39ca6ce8` lúc `19:21:18.366214` cho `candidatepk-refine-5eb64a1c` với `initial_sharpe: 1.8`): cả 10/10 lần đều có `"improved": false, "iterations_run": 1, "simulations_run": 0`.
  - **Code:**
    - `src/brain_research/graph/nodes/decision_nodes.py` (dòng 1245-1302): Gán `is_near_pass = (eff_sharpe >= 1.20 or sim_pnl > 1_000_000.0)`, giữ lại `simulation`/`evaluation` của ứng viên cha (`target_cand`, ví dụ `e03e5bf8` có Sharpe 1.80, decay=3) nhưng lại **ghi đè `output["candidate"] = primary_candidate`** (ứng viên con mới sinh chưa từng mô phỏng `5eb64a1c`).
    - `src/brain_research/graph/nodes/persistence_nodes.py` (dòng 361-367): Điều kiện `or cand_pnl > 1_000_000.0` (trên bookSize $20M) khiến 10/12 iterations (kể cả Sharpe 0.22 ở Iter 1 và 0.36 ở Iter 6) đều bị đẩy vào `optimize_agent`.
    - `src/brain_research/graph/nodes/common.py` (dòng 413-422) & `src/brain_research/application/pipeline_contracts.py` (dòng 949-951): Trong `_bind_candidate_to_current_contract`, điều kiện `gate.blocking_gate == "REQUIRED_INTENT_COVERAGE" and gate.coverage.covered_intents` luôn `False` (vì `REQUIRED_INTENT_COVERAGE` chỉ bật khi `len(covered_intents) == 0`), và thiếu nhánh `or bool(candidate.field_intents)` (hơn nữa `optimizer.py` dòng 297 không truyền `field_intents` khi `compile`). Kiểm chứng trên checkpoint `step=93` cho thấy 15/15 biến thể của `AlphaOptimizerEngine` đều bị `candidate_gate` trả về `None`.
    - `src/brain_research/application/optimizer.py` (dòng 140-150, 172, 338, 403) & `src/brain_research/graph/nodes/decision_promotion.py` (dòng 123): Ghi đè cứng `opt_settings["decay"] = "4"`; bước nhảy decay chỉ cộng tối đa `+8` (`3 -> 11`); gọi nhầm `apply_factor_interaction` (nhân thêm `rank(sales)`) khi thử đổi group; đòi hỏi `eval_res.passed == True` ngay ở bước leo đồi đầu tiên.
    - `src/brain_research/domain/transformations.py` (dòng 1208-1270): `sanitize_ast_root_wrappers` đệ quy vào toàn bộ cây AST (`for child in effective_children: _unwrap_node(child)`), bóc sạch mọi `ts_decay_linear` ở nhánh con và lấy cửa sổ của `ts_decay_linear` trong cùng bên phải ghi đè lên `settings["decay"]` (khiến `5eb64a1c` đặt decay ngoài 6 bị đè thành 5, `c55b38e0` đặt decay ngoài 15 bị đè thành 10, và `67612242` bị biến thành bản sao y hệt `92bb7aac` với `decay=20`).
- **Issue:** `optimize_agent` chạy trên ứng viên con sai lệch, bị chặn 100% biến thể tại `candidate_gate` (`simulations_run = 0`), không quét lưới `settings.decay` (10, 15, 20) / `neutralization`, và `sanitize_ast_root_wrappers` phá hủy cấu trúc `ts_decay_linear` đa tầng.
- **Root cause:** Lệch pha state giữa `candidate` (con) và `evaluation` (cha) ở `decision_nodes.py`; biểu thức hằng sai tại `_bind_candidate_to_current_contract` (`common.py` dòng 413); đệ quy sai quy cách trong `sanitize_ast_root_wrappers` (`transformations.py` dòng 1263).
- **Impact:** Ngăn cản hoàn toàn việc hạ Turnover của `candidatepk-refine-e03e5bf8` (Sharpe 1.80, Turnover 0.6813, decay=3) xuống < 0.35 để đẩy Fitness từ 0.81 vượt > 1.15.
- **Recommended fix:**
  1. Tại `decision_nodes.py` (dòng 1277) & `decision_promotion.py` (dòng 135): Khi định tuyến Near-Pass sang `optimize_agent`, truyền đúng ứng viên vừa được đánh giá (`current.parent_candidate` hoặc giữ `target_cand` ở `current.candidate` trước khioptimize) thay vì ứng viên con chưa mô phỏng.
  2. Tại `common.py` (dòng 413) & `optimizer.py` (dòng 297): Đồng bộ logic `gate_admitted` với `simulation_nodes.py` (bổ sung `or bool(candidate.field_intents)` và bảo toàn `field_intents` khi `compile`).
  3. Tại `optimizer.py` & `decision_promotion.py`: Bỏ ghi đè cứng `decay="4"`; bổ sung grid sweep trực tiếp trên `settings["decay"] in (8, 12, 15, 20, 25)` và `settings["neutralization"] in ("SUBINDUSTRY", "INDUSTRY", "SECTOR")` khi lỗi là `LOW_FITNESS` do turnover cao; cho phép hill-climbing cập nhật bước trung gian khi `var_score` cải thiện dù `eval_res.passed` chưa đạt.
  4. Tại `transformations.py` (dòng 1263): Không đệ quy bóc `ts_decay_linear` / `group_neutralize` bên trong các đối số của hàm con (chỉ bóc ở root hoặc toán tử số học cấp cao nhất theo đúng docstring).

---

### FINDING 2: Đánh trượt oan 2 Alpha đạt chuẩn Submit (`Fitness 1.11` & `1.21`) tại `promotion_agent` và bẫy `INCONCLUSIVE` tại `robustness_agent`

- **Evidence:**
  - **SQL Query & Output:**
    ```sql
    SELECT candidate_id, status, settings, metrics FROM simulations WHERE candidate_id LIKE 'candidatepk-refine-9e5cedf5-p-%';
    ```
    - `candidatepk-refine-9e5cedf5-p-60to48` (`alpha_id: 0mXj17J8`, `18:55:15`): `sharpe=1.3, fitness=1.11, turnover=0.1283, returns=0.0938, decay=10` — **PASS 100% WQ Checks**.
    - `candidatepk-refine-9e5cedf5-p-60to72` (`alpha_id: d5bKNO6J`, `18:56:39`): `sharpe=1.38, fitness=1.21, turnover=0.1278, returns=0.0978, decay=10` — **PASS 100% WQ Checks**.
  - **Event Log:**
    - Event `d860d3c6f4cd4536721e1ea0b9a48018682b7da9bf12d2a02b3e9c38cfaf6c55` (`18:56:39.138930`): `robustness_agent` trả về `{"status": "ROBUST", "passed": true, "pass_rate": 1.0, "dsr": 1.0}`.
    - Event `8c69d7e40e91eab64862cea5efa0ab51ebd4bec62684019e39281639047c07b0` (`18:56:39.428644`): `promotion_agent` đánh trượt ngay lập tức với `{"stage": "REJECTED", "promoted": false, "rejection_reasons": ["THRESHOLD_FAILED:fitness", "THRESHOLD_FAILED:sharpe", "WQ_CHECK_FAILED:LOW_FITNESS", "WQ_CHECK_FAILED:LOW_SHARPE"]}`.
    - 9/10 lần gọi `robustness_agent` còn lại (ví dụ Event `7e5acd035b58` lúc `19:23:01` và `6b4e83c9e956` lúc `19:41:45`) đều trả về `{"status": "INCONCLUSIVE", "passed": false, "pass_rate": 0.0, "early_stopped": true}`.
  - **Code:**
    - `src/brain_research/graph/nodes/persistence_nodes.py` (dòng 375-393): `_route_after_optimize` định tuyến vô điều kiện sang `"robustness_agent"` kể cả khi `improved == False` và `current.evaluation.passed == False`.
    - `src/brain_research/graph/nodes/decision_promotion.py` (dòng 353-355) & `src/brain_research/domain/robustness.py` (dòng 484-491): `early_stop_on_first_failure = True` làm vòng lặp `break` ngay khi biến thể đầu tiên (`-decay-3`, vốn làm tăng turnover/giảm fitness) thất bại (`total_tested = 1`). Sau đó `RobustnessAnalyzer.analyze` kiểm tra `if total_tested < min_configurations (2): status = RobustnessStatus.INCONCLUSIVE`.
    - `src/brain_research/graph/nodes/decision_promotion.py` (dòng 374-390 & 445-451) & `src/brain_research/domain/promotion.py` (dòng 140-153): Khi `robustness_agent` đạt `ROBUST`, nó không cập nhật `output["candidate"]`, `output["simulation"]`, `output["evaluation"]` bằng biến thể tốt nhất đã pass (`d5bKNO6J`, Sharpe 1.38, Fitness 1.21). Khi sang `promotion_agent`, `current.evaluation` vẫn là evaluation cũ từ Iteration 5 của `candidatepk-refine-cd96cb36` (Sharpe 0.36, Fitness 0.22, `passed=False`), khiến `evaluate_promotion` đánh trượt oan tại cổng `BASIC_PASS`.
- **Issue:** (1) Định tuyến mù từ `optimize_agent` sang `robustness_agent`; (2) Xung đột giữa `early_stop_on_first_failure=True` và `min_configurations=2` luôn sinh `INCONCLUSIVE`; (3) `robustness_agent` làm rơi 2 Alpha đã đạt chuẩn Submit (`0mXj17J8` và `d5bKNO6J`) vì không cập nhật `state.evaluation` trước khi vào `promotion_agent`.
- **Root cause:** Thiếu cổng kiểm tra `evaluation.passed` hoặc `optimization_report.improved` tại `_route_after_optimize`; thiếu cơ chế thăng cấp biến thể đạt chuẩn (`best_passing_experiment`) trong `_robustness_agent` lên `state["candidate"]` / `state["simulation"]` / `state["evaluation"]`.
- **Impact:** Trực tiếp đánh mất 2 Alpha đã vượt toàn bộ tiêu chuẩn WorldQuant Brain trên thực tế (`d5bKNO6J` với Sharpe 1.38, Fitness 1.21 và `0mXj17J8` với Sharpe 1.30, Fitness 1.11) và tiêu tốn 9 lượt mô phỏng vô ích cho nhánh `INCONCLUSIVE`.
- **Recommended fix:**
  1. Tại `persistence_nodes.py` (dòng 375-393): Chỉ định tuyến từ `optimize_agent` sang `robustness_agent` khi `current.evaluation.passed == True` (tức ứng viên gốc đã pass hoặc `optimize_agent` đã nâng cấp ứng viên lên `passed == True`); ngược lại chuyển thẳng về `persist_memory`.
  2. Tại `decision_promotion.py` (dòng 374-390): Trong `_robustness_agent`, nếu `current.evaluation` chưa pass nhưng trong `rob_experiments` có biến thể đạt `exp.evaluation.passed == True`, tự động cập nhật `output["candidate"]`, `output["simulation"]`, `output["evaluation"]` bằng biến thể pass có composite score cao nhất trước khi chuyển sang `promotion_agent`.

---

### FINDING 3: Lỗi mạng tạm thời `ReadTimeout` của LLM bị gán thành `RunStatus.PAUSED`, làm dừng toàn bộ vòng lặp 1000 Iterations ở Iteration 13

- **Evidence:**
  - **Event Log & Observations:**
    - Từ `19:44:23Z` đến `20:23:44Z`, có 6 cuộc gọi LLM gặp `ReadTimeout` (mỗi cuộc gọi tốn đúng ~375s = 6 lần thử $\times$ 60s timeout + 15s backoff): `llm:SynthesisReflectionDecision` (`19:44:23`–`19:50:38`), 2 lần `llm:AlphaRefinementResponse` (`19:50:39`–`20:03:09`), `llm:ResearchHypothesisBatch` (`20:04:50`–`20:11:06`), `llm:HypothesisFormulation` (`20:11:06`–`20:17:21`), và `llm:GeneratedAlphaBatch` (`20:17:29`–`20:23:44`).
    - Event `25fd888e6527aa276affedd9190b31bc94b11911dddd595814fffeb2473d2d6c` (`20:23:44.745825`): `expression_agent` phát `GENERATION_PAUSED` (`reason: "INFRASTRUCTURE_OR_NETWORK_ERROR"`, `error_message: "LLM provider request failed (ReadTimeout: timed out)"`).
    - Event `f6381749d81934fd64ccbd0a457ba60b1bed0c08eaf1c2dc898d88d8818f7714` (`20:23:44.874659`): `persist_memory` lưu `status: "PAUSED"`, kết thúc toàn bộ Run.
  - **Code:**
    - `src/brain_research/graph/nodes/expression_nodes.py` (dòng 615-647): Khi bắt `LLMContractError` có chữ `"timeout"`, node phát sự kiện `GENERATION_PAUSED` và gán cứng `output["status"] = RunStatus.PAUSED.value`.
    - `src/brain_research/graph/nodes/persistence_nodes.py` (dòng 424-436) & `src/brain_research/application/service.py` (dòng 874-884): Khi `status == RunStatus.PAUSED`, `_route_after_persist` trả về `END` và vòng lặp ngoài `run_loop` thực hiện `break` dừng hẳn chương trình.
- **Issue:** Đánh đồng lỗi timeout mạng tạm thời của LLM (`ReadTimeout`) với lệnh dừng chủ động của người vận hành (`RunStatus.PAUSED`), khiến cả vòng lặp trong (LangGraph) lẫn vòng lặp ngoài (`run_loop` 1000 iterations) dừng vĩnh viễn.
- **Root cause:** `expression_nodes.py` (dòng 646) lạm dụng `RunStatus.PAUSED` cho lỗi hạ tầng LLM tạm thời; sau khi ADR-106 bảo vệ nghiêm ngặt trạng thái `PAUSED`, trạng thái này trở thành công tắc tự hủy toàn cục. Ngoài ra `llm_timeout_seconds = 60.0` (`config.py` dòng 38) là quá ngắn đối với model suy luận khi context phình to ở Iteration 12-13.
- **Impact:** Làm đứt gãy toàn bộ tiến trình tự trị ở Iteration 13/1000 chỉ vì một đợt nghẽn kết nối LLM tạm thời.
- **Recommended fix:**
  1. Tại `expression_nodes.py` (dòng 615-654): Khi gặp lỗi timeout LLM tạm thời, **không gán `status = RunStatus.PAUSED.value`** (chỉ gán `PAUSED` khi `PauseControl(settings.pause_path).is_paused()` là `True`). Thay vào đó giữ `status = RunStatus.RUNNING.value`, đặt `candidate = None`, `next_candidate_queued = False` để graph định tuyến qua `persist_memory` và thử lại ở iteration kế tiếp (hoặc tăng `llm_timeout_seconds` mặc định lên `120.0`–`180.0`s với exponential backoff thực sự).
  2. Tại `persistence_nodes.py` (dòng 137-146): Bổ sung kiểm tra `terminal_statuses` đầy đủ trong `_route_after_expression`.

---

### FINDING 4: Chuyển đổi `NEW_HYPOTHESIS` ở Iteration 12-13 bị kích hoạt sớm do nuốt lỗi `ReadTimeout` và bị ghi đè mất tính độc lập ở các node hạ nguồn

- **Evidence:**
  - **Observations & DB:**
    - Tại Iteration 12 (`19:44:23`–`20:03:09`), giả thuyết `hyp-cfe7ad5158627e602048ecef` mới chỉ dùng 3 lần rollback (`peak_candidate_rollback_attempts: {'hyp-cfe7ad5158627e602048ecef': 3}`, trần là 6). Tuy nhiên do 2 lệnh gọi `llm:AlphaRefinementResponse` bị `ReadTimeout`, Event `0b7406fc8d44` (`20:03:09.992035`) phát `decision: "NEW_HYPOTHESIS", reason: "REFINEMENT_PRODUCED_NO_CANDIDATES"`.
    - Tại `20:03:10`–`20:04:46`, `llm:LLMResearchIdea` sinh ra ý tưởng mới độc lập về kinh tế: `pkt-bb3e047aed9b` (*"Cross-Asset Refinancing Fragility and Implied Tail-Risk Divergence"*, lý thuyết tín dụng Merton + độ lệch biến động quyền chọn `OPTION`, `target_categories: ["FUNDAMENTAL", "OPTION", "PRICE VOLUME", "ANALYST"]`, 14 từ khóa về nợ ngắn hạn và implied volatility).
    - Thế nhưng ngay sau đó, `pkt-bb3e047aed9b` và `hyp-e756dfca764efd8b12832fe2` bị biến dạng qua 4 tầng: (1) Event `b6a52aa07bbe` ghi `target_field_keywords` thành 16 trường đầu bảng chữ cái (`accrued_liabilities_total`, `call_breakeven_10`, `adjfactor`); (2) Event `7b75696e38ca` (`research_manager`) ghi đè `target_categories: ["Model", "Fundamental"]`, `target_keywords: ["beta", "correlation", "sales", "operating_income", "returns"]`; (3) `hypothesis_agent` gặp `ReadTimeout` và fallback về `target_intents: ["earnings"]`; (4) `expression_agent` nhận `selected_prompt_fields` hoàn toàn không có trường `OPTION` hay nợ vay nào, lặp lại đúng tập trường `beta_last_*_days_spy`, `correlation_last_*_days_spy`, `operating_income`, `working_capital` của Giả thuyết 1.
  - **Code:**
    - `src/brain_research/graph/nodes/decision_nodes.py` (dòng 1065, 1087, 1317): `except Exception: refined_candidates = []` nuốt lỗi `LLMContractError(ReadTimeout)` và kích hoạt nhầm `NEW_HYPOTHESIS`.
    - `src/brain_research/application/research_synthesis.py` (dòng 280-284): `generate_idea` nhận tham số `memory` và `experiments` nhưng quên truyền vào `self.build_research_prompt(theme=theme, goal=goal, feedback=feedback)`.
    - `src/brain_research/application/research_synthesis.py` (dòng 521-530, 578): Khi vector store trống, lấy 6 trường đầu tiên theo thứ tự alphabet của mỗi category (`matching_cat_fields[:6]`) ghi đè mất `idea.target_field_keywords`.
    - `src/brain_research/application/manager.py` (dòng 240-271) & `src/brain_research/graph/nodes/hypothesis_contract.py` (dòng 257, 518-539): `_align_hypothesis_to_allocation` cưỡng chế ghi đè `target_categories`, `target_field_keywords` và `target_intents` của giả thuyết mới theo template tĩnh của `MACRO_CROSS_ASSET` (`INSTITUTIONAL_FLOW -> ["earnings"]`).
- **Issue:** Ý tưởng nghiên cứu mới do LLM sinh ra (`pkt-bb3e047aed9b`) thực sự mới và độc lập về mặt học thuật, nhưng đã bị kích hoạt sớm do lỗi nuốt timeout và bị 4 cơ chế ghi đè tĩnh ở hạ nguồn xóa sạch danh mục `OPTION`, từ khóa nợ/biến động và ép quay lại intent `["earnings"]`.
- **Root cause:** Nuốt ngoại lệ `LLMContractError` trong `decision_nodes.py`; bỏ sót tham số `memory`/`experiments` ở `research_synthesis.py` dòng 280; fallback cắt lát alphabet `matching_cat_fields[:6]` ở dòng 527; và hàm `_align_hypothesis_to_allocation` (`hypothesis_contract.py` dòng 518) ghi đè mù quáng metadata của giả thuyết LLM bằng template cố định.
- **Impact:** Vứt bỏ sớm giả thuyết đang đạt Sharpe 1.80 ở Iteration 12 và làm mất hoàn toàn tính đa dạng trường dữ liệu của giả thuyết mới ở Iteration 13.
- **Recommended fix:**
  1. Tại `decision_nodes.py` (dòng 1065, 1087): Không nuốt `LLMContractError` thành `NEW_HYPOTHESIS`; nếu cả 2 lần gọi refiner bị timeout, giữ nguyên giả thuyết hiện tại và thử lại ở vòng sau (hoặc rút từ queue/fallback mutation an toàn).
  2. Tại `research_synthesis.py` (dòng 280-284 & 521-530, 578): Truyền đầy đủ `memory=memory, experiments=experiments` vào `build_research_prompt`; giữ nguyên `idea.target_field_keywords` thay vì ghi đè bằng 6 trường alphabet đầu tiên.
  3. Tại `research_nodes.py` (dòng 60-75), `manager.py` & `hypothesis_contract.py` (dòng 518-539): Xoay vòng `theme` khi chuyển sang `NEW_HYPOTHESIS`; trong `_align_hypothesis_to_allocation`, hợp nhất (union) `target_categories`, `target_field_keywords`, `target_intents` từ `packet`/`hypothesis` của LLM thay vì ghi đè cứng bằng template tĩnh.
