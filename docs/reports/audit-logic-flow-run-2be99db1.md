# BÁO CÁO KIỂM TOÁN LOGIC TỔNG & STATE FLOW WORKFLOW (RUN 2be99db1)

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-25  
**Mục tiêu:** Báo cáo kiểm toán chuyên sâu về Logic Flow, State Transitions, Repetition, Circuit Breakers, State Overwrites và Khả năng hội tụ/Submit của Run `run-2be99db1-8cb3-45d0-9488-810f03302de1`.  
**Nguồn tham chiếu:**
- Run ID: `run-2be99db1-8cb3-45d0-9488-810f03302de1`
- Trace ID: `fa234ae67da2539cd210600fbd7efe14`
- File trace: `.local/trace_fa234ae6.json`
- File observations: `.local/observations_fa234ae6.json`
- File report: `.local/report_run_2be99db1.json`
- Database: `.local/brain-research.db`
- Codebase: `src/brain_research/` (đặc biệt `src/brain_research/graph/`, `src/brain_research/agents/`, `src/brain_research/application/`)
- Quy chuẩn tài liệu: `docs/dev_rules/AI_DOCUMENT_RULES.md`, `docs/dev_rules/CLAUDE.md`

**Assumptions:** Run thực thi với cấu hình `direct_api` tương tác trực tiếp với API WorldQuant Brain thật (`execution_mode: REAL`), model LLM điều phối là `gemini-3.8-flash-high`, pipeline v2 mode là `enforced`.  
**Câu hỏi mở:**
1. Cần cơ chế làm sạch hàng đợi (`flush_candidate_queue`) hoặc chặn nạp vô hạn (`bounded_candidate_queue`) khi chuyển đổi trạng thái nghiên cứu nhằm ngăn chặn bẫy lặp vô tận.
2. Cần liên kết trực tiếp giữa các kết luận từ chối của `FindingSynthesizer` vào `all_excluded_fields` trong prompt của `AlphaRefiner` để cấm triệt để các trường dữ liệu thưa thớt đã được chứng minh là thất bại.
3. Thiết kế lại cơ chế routing khi gặp `SIMULATION_PAUSED` để ngắt đồ thị ngay lập tức (`END`) thay vì chuyển tiếp sang `evaluate` với dữ liệu giả lập cũ.

**Tác giả / Agent:** Auditor 1 — Phụ trách Audit Logic Tổng hệ thống WorldQuant Brain Research  
**Change log:** 2026-09-25 — Hoàn thành tài liệu kiểm toán chi tiết dựa trên bằng chứng runtime thực tế.

---

## 1. TỔNG QUAN ĐIỀU HÀNH (EXECUTIVE SUMMARY)

Hệ thống nghiên cứu alpha tự trị WorldQuant Brain vận hành theo mô hình đồ thị trạng thái khép kín (closed-loop state graph) điều phối bởi LangGraph, tích hợp persistence trên SQLite/PostgreSQL và truy vết Langfuse.

Đợt thực thi kiểm toán mang **Run ID: `run-2be99db1-8cb3-45d0-9488-810f03302de1`** (Trace ID: `fa234ae67da2539cd210600fbd7efe14`) được khởi chạy vào lúc **2026-09-24 16:05:57 UTC** và kết thúc đột ngột ở trạng thái **`FAILED`** vào lúc **2026-09-24 17:22:23 UTC** (tổng thời gian thực thi: 1 giờ 16 phút 26 giây) do nhận tín hiệu `KeyboardInterrupt` từ người vận hành khi hệ thống bị kẹt và không thể dừng an toàn qua cơ chế `pause`.

### Tóm tắt số liệu hoạt động thực tế của Run:
- **Số Iteration ghi nhận:** 17 iterations (16 iterations `COMPLETED`, 1 iteration `FAILED` tại ranh giới ngắt).
- **Tổng số Candidate sinh ra:** 67 candidates. Toàn bộ 67 candidates đều vượt qua kiểm tra tĩnh AST (`static_validate`) và không bị trùng lặp vân tay AST thô (`duplicate_candidates: 0`).
- **Tổng số Simulation trên WorldQuant Brain API:** 59 records trong report (55 lượt mô phỏng batch thực tế thành công `execution_mode: REAL`, 3 lượt bị `SIMULATION_PAUSED` nhưng vẫn bị đồ thị xử lý sai lệch).
- **Chất lượng Alpha cao nhất:**
  - `candidatepk-refine-24bda5d1` (Iteration 17 / thực chất đạt được tại chu kỳ 12-17): **Sharpe 1.33**, **Fitness 0.80**, **Turnover 5.90%**, **PnL +$2,255,501 USD**, Drawdown 3.71%, Margin 15.4 bps.
  - `candidatepk-refine-a2b99da7` (Iteration 9-11): **Sharpe 1.25**, **Fitness 0.74**, **Turnover 4.87%**, **PnL +$2,192,906 USD**, Drawdown 4.08%, Margin 18.2 bps.
- **Số lượng Alpha nộp thành công (`submissions`):** **0** (Không có alpha nào được nộp lên WorldQuant Brain).
- **Số lượng Audit Events:** 125 events ghi nhận trong SQLite và report.

### Tóm tắt 6 Phát hiện Cốt lõi (Core Findings):

1. **Bẫy Tinh chỉnh Vô tận (Infinite Refinement Trap):** Hệ thống bị kẹt cứng suốt 17 iterations tại cùng một Opportunity (`opp-macro_cr-254257`), cùng một Research Packet (`pkt-1164d2ab593d`) và cùng một Giả thuyết (`hyp-12fb493ce72b39f53716b795`). Nguyên nhân là `research_decision` liên tục nạp thêm 3 candidate vào `candidate_queue` ở mỗi vòng lặp, khiến hàng đợi không bao giờ rỗng. Tại `_route_after_persist`, điều kiện `if current.next_candidate_queued or bool(current.candidate_queue): return "static_validate"` luôn đúng, tạo thành một vòng lặp kín ngắn, cắt đứt hoàn toàn việc quay trở lại `research_agent` hay `hypothesis_agent`.
2. **Circuit Breaker bị vô hiệu hóa hoàn toàn:**
   - Cơ chế trần quay lui đỉnh (`Peak Candidate Rollback Ceiling` với ngưỡng 7 lần cho Tier 1) khi chạm trần thay vì chuyển sang `NEW_HYPOTHESIS` thì lại ưu tiên rút ứng viên tiếp theo từ `candidate_queue`. Khi rút được `candidatepk-refine-24bda5d1` (Sharpe 1.33), hệ thống thiết lập một trần mới (ceiling = 7), tiếp tục chu kỳ tinh chỉnh thất bại thêm 5 iterations nữa.
   - Cơ chế ngắt trùng lặp (`consecutive_duplicates >= 3` hoặc `>= 5`) hoàn toàn bị vô hiệu hóa vì các đột biến số học nhỏ (thay đổi hằng số lùi, decay, mũ) làm vân tay AST luôn khác biệt (`duplicate_count = 0`), dù bản chất kinh tế và trường dữ liệu bị lặp 100%.
3. **Lỗi State-Flow nghiêm trọng ghi đè trạng thái `PAUSED` thành `RUNNING` & Đánh giá Stale Data:**
   - Khi operator gửi lệnh dừng mềm (`RunPausedError` -> sự kiện `SIMULATION_PAUSED` tại iterations 15, 16, 17), node `browser_simulate` trả về `status = PAUSED`. Tuy nhiên, node này không xóa `current.simulation` và `current.simulation_batch`.
   - Hàm routing `_route_after_simulation` không kiểm tra trạng thái `PAUSED` mà chỉ kiểm tra sự tồn tại của simulation, dẫn đến việc chuyển tiếp sang `evaluate`.
   - Node `evaluate` lấy lại kết quả mô phỏng cũ của iteration 14 (Sharpe 1.19, Fitness 0.66) để đánh giá lại 3 lần liên tiếp.
   - Nguy hiểm nhất: Node `research_decision` sau đó **cưỡng chế ghi đè `output["status"] = RunStatus.RUNNING.value`** (dòng 1251, 1276 tại `decision_nodes.py`), xóa sạch cờ `PAUSED` và tiếp tục vòng lặp, làm vô hiệu hóa hoàn toàn cơ chế kiểm soát vận hành an toàn.
4. **Các Node bị Bypass 100% & Vùng Code Chết (Dead Code):**
   - Node tối ưu cục bộ `optimize_agent` (Near-Pass Optimization) được thiết kế để cứu các alpha đạt Sharpe $ge 1.18$ hoặc PnL $> 1M$ USD nhằm tinh chỉnh decay/neutralization. Tuy nhiên, node này **chưa bao giờ được thực thi (0 lần)** vì ngay trước khi đánh giá routing `_route_after_research_decision`, `_inner_research_decision_impl` đã gán `output["simulation"] = None` và `output["evaluation"] = None`, khiến điều kiện `if current.evaluation is not None` luôn luôn `False`!
   - Các node `robustness_agent`, `promotion_agent`, `submit_preflight`, `browser_submit`, `reconcile` bị bypass 100%.
   - Node sinh ban đầu `expression_agent` chỉ chạy đúng 1 lần tại iteration 1, bị bypass 16 iterations còn lại.
5. **Đứt gãy liên lạc giữa Phân tích Thất bại (`analyze`) và Mô hình hóa (`alpha_agent`):**
   - Module `analyze` và `FindingSynthesizer` đã liên tục sinh ra 7 `research_findings` trong DB với kết luận đanh thép: trường `operating_profit_before_depr_amort_min_guidance_qtr` (quarterly guidance) bị thưa thớt dữ liệu nghiêm trọng trên rổ US TOP3000, gây ra hiện tượng tín hiệu bậc thang (step-function stagnation) và yêu cầu loại bỏ ngay lập tức.
   - Tuy nhiên, prompt của `refine_with_strategic_directive` trong `alpha_agent` vẫn tiếp tục truyền nguyên biểu thức chứa trường này làm `target_candidate.expression`, ép mô hình LLM tiếp tục tinh chỉnh quanh một biến số vô vọng suốt 67 ứng viên.
6. **Lý do không thể Submit Alpha:**
   - Dù đạt Sharpe rất cao (1.33 và 1.25), cả 2 ứng viên xuất sắc nhất đều thất bại trước rào cản nền tảng của WorldQuant Brain: **`WQ_CHECK_FAILED:LOW_FITNESS`** (ngưỡng bắt buộc của sàn: **Fitness $ge 1.0$**, trong khi thực tế chỉ đạt **0.80** và **0.74**).
   - Nguyên nhân toán học: Với công thức Fitness của WorldQuant:
     $$\text{Fitness} = \text{Sharpe} \times \sqrt{\frac{|\text{Returns}|}{\max(\text{Turnover}, 0.125)}}$$
     Do turnover thực tế đạt mức rất thấp (4.8% - 5.9%), mẫu số bị chặn dưới tại ngưỡng sàn $0.125$ ($12.5\%$). Tỷ suất lợi nhuận thực tế của alpha chỉ đạt $4.56\%$, khiến tỷ số $\sqrt{0.0456 / 0.125} \approx 0.604$. Khi nhân với Sharpe 1.33, Fitness bị chặn cứng ở mức $1.33 \times 0.604 = 0.803 < 1.0$.

---

## 2. TÁI HIỆN TIẾN TRÌNH THỰC THI (TRACE RECONSTRUCTION)

### 2.1. Phân rã dòng thời gian theo Iteration (17 Iterations)

Bảng dưới đây được tái hiện từ bảng `iterations`, `audit_events`, `candidates`, và `simulations` trong SQLite `.local/brain-research.db`:

| Iteration | Thời gian (UTC) | Trạng thái | Candidates xử lý | Best Sharpe | Best Fitness | Best Turnover | Quyết định (Decision) & Trọng tâm logic |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Iter 1** | 16:06:53 - 16:10:32 | `COMPLETED` | 4 cands (`pkt-1164d2ab593d`) | 1.17 | 0.73 | 5.07% | Khởi tạo Pipeline: Research, Hypothesis, Plan, Initial Expression. Sinh ra candidate `candidate-pkt-1164d2ab593d-1-571e55`. Quyết định: `MUTATE_CANDIDATE`. |
| **Iter 2** | 16:10:32 - 16:15:36 | `COMPLETED` | 4 refinements | 0.88 | 0.49 | 5.79% | Tinh chỉnh nhân tích số với tăng trưởng `est_ebitda`. Quyết định: `MUTATE_CANDIDATE` trên `candidatepk-refine-bf44c71b`. |
| **Iter 3** | 16:15:36 - 16:20:08 | `COMPLETED` | 4 refinements | 0.34 | 0.12 | 9.53% | Thử nghiệm đưa `est_eps`, `est_sales`, `sales_estimate_average` vào mô hình. Hiệu năng suy giảm mạnh (Sharpe rớt về 0.34). Rollback về đỉnh Iter 1. |
| **Iter 4** | 16:20:08 - 16:25:33 | `COMPLETED` | 4 refinements | **1.25** | **0.74** | 4.87% | **Đỉnh cao 1:** Sinh ra `candidatepk-refine-a2b99da7` (decay 12, delta 35). Sharpe vượt 1.25, nhưng trượt WQ Check `LOW_FITNESS` (0.74 < 1.0). Quyết định: `MUTATE_CANDIDATE`. |
| **Iter 5** | 16:25:33 - 16:30:46 | `COMPLETED` | 4 refinements | 0.55 | 0.30 | 13.91% | Thử nghiệm kết hợp dòng tiền `cashflow_op` và `anl4_fs_detail_estimates_basic_af_v4_nd_eps_mean`. Rollback về `candidatepk-refine-a2b99da7`. |
| **Iter 6** | 16:30:46 - 16:34:30 | `COMPLETED` | 4 refinements | 0.43 | 0.23 | 2.41% | Thử nghiệm toán tử `max(..., 0)` trên delta guidance. Rollback lần 2 về `candidatepk-refine-a2b99da7`. |
| **Iter 7** | 16:34:30 - 16:39:48 | `COMPLETED` | 4 refinements | 1.18 | 0.69 | 4.64% | Tinh chỉnh phân loại nhóm `subindustry` kết hợp `group_neutralize` ngành. Rollback lần 3 về `candidatepk-refine-a2b99da7`. |
| **Iter 8** | 16:39:48 - 16:43:50 | `COMPLETED` | 3 refinements | 0.55 | 0.21 | 11.36% | Thử nghiệm nhân tích số với `sales_estimate_average` và momentum giá `ts_av_diff(close, 20)`. Sharpe sụp đổ về -0.52. Rollback lần 4. |
| **Iter 9** | 16:43:50 - 16:49:44 | `COMPLETED` | 4 refinements | 1.09 | 0.69 | 4.62% | Chuyển đổi sang chuẩn hóa `industry` và độ trễ 65 ngày. Rollback lần 5 về `candidatepk-refine-a2b99da7`. |
| **Iter 10** | 16:49:44 - 16:53:44 | `COMPLETED` | 4 refinements | 1.06 | 0.61 | 3.92% | Thử nghiệm kết hợp đa cấp bậc `subindustry` và `industry` với decay 22. Rollback lần 6 về `candidatepk-refine-a2b99da7`. |
| **Iter 11** | 16:53:44 - 16:58:25 | `COMPLETED` | 4 refinements | 0.73 | 0.31 | 13.07% | Chạm trần Rollback Ceiling (7 lần). Thay vì đổi giả thuyết mới, hệ thống rút ứng viên tiếp theo từ `candidate_queue`. |
| **Iter 12** | 16:58:25 - 17:04:48 | `COMPLETED` | 4 refinements | **1.33** | **0.80** | 5.90% | **Đỉnh cao 2:** Mô phỏng ứng viên từ queue: `candidatepk-refine-24bda5d1` (hàm `signed_power`, số mũ 1.5, decay 8). Sharpe 1.33, Fitness 0.80 (vẫn trượt WQ Check `LOW_FITNESS`). Ceiling reset về 7! |
| **Iter 13** | 17:04:48 - 17:09:45 | `COMPLETED` | 3 refinements | 1.29 | 0.78 | 5.71% | Tinh chỉnh chuẩn hóa theo biến động `ts_std_dev(returns, 20)`. Rollback lần 1 về `candidatepk-refine-24bda5d1`. |
| **Iter 14** | 17:09:45 - 17:16:06 | `COMPLETED` | 4 refinements | 1.19 | 0.66 | 5.68% | Thay đổi sector classification sang `subindustry`. Rollback lần 2 về `candidatepk-refine-24bda5d1`. |
| **Iter 15** | 17:16:06 - 17:19:19 | `COMPLETED` | 7 cands | *(Stale 1.19)* | *(Stale 0.66)* | *(Stale 5.68%)* | **Sự cố 1:** Operator phát tín hiệu Soft-Pause. Node `browser_simulate` phát `SIMULATION_PAUSED`. Lỗi routing bỏ qua `PAUSED`, đánh giá lại kết quả cũ của Iter 14! Quyết định ghi đè trạng thái thành `RUNNING`. |
| **Iter 16** | 17:19:19 - 17:20:47 | `COMPLETED` | 7 cands | *(Stale 1.19)* | *(Stale 0.66)* | *(Stale 5.68%)* | **Sự cố 2:** Tiếp tục `SIMULATION_PAUSED`, tiếp tục lặp lại đánh giá kết quả cũ của Iter 14! Quyết định tiếp tục ghi đè trạng thái thành `RUNNING`. |
| **Iter 17** | 17:20:47 - 17:22:23 | **`FAILED`** | 18 cands | *(Stale 1.19)* | *(Stale 0.66)* | *(Stale 5.68%)* | **Sự cố 3:** Tiếp tục `SIMULATION_PAUSED`. Operator can thiệp cưỡng chế bằng `KeyboardInterrupt`. Ghi nhận sự kiện `RUN_FAILED` tại `run_boundary`. |

---

## 3. KIỂM TOÁN CHI TIẾT TỪNG BƯỚC PIPELINE FLOW (END-TO-END AUDIT)

Sơ đồ quy trình danh định:
$$\text{Research} \longrightarrow \text{Hypothesis} \longrightarrow \text{Generate} \longrightarrow \text{Validate} \longrightarrow \text{Simulate} \longrightarrow \text{Evaluate} \longrightarrow \text{Submit} \longrightarrow \text{Synthesis}$$

### 3.1. Research Agent (`research_agent`)
- **Tình trạng:** Thực thi đúng **1 lần duy nhất** tại giây thứ 7 của Run (`2026-09-24 16:06:04.569894`).
- **Input:** Sinh nghiên cứu bằng LLM (`PureLLMResearchGenerator`) với chủ đề được phân bổ `institutional_flow`.
- **Output:** Gói nghiên cứu `pkt-1164d2ab593d` với tiêu đề: *"Intangible-Capitalized Free Cash Flow to Enterprise Value Mispricing"*.
- **Vấn đề phát hiện:** Không có bất kỳ hoạt động nghiên cứu độc lập nào được diễn ra giữa các iterations 2-17. Khái niệm "vòng lặp nghiên cứu" (research loop) bị tê liệt ở cấp độ nghiên cứu cơ bản; toàn bộ 16 iterations sau hoàn toàn không có packet mới.

### 3.2. Research Manager (`research_manager`)
- **Tình trạng:** Thực thi đúng **1 lần duy nhất** (`2026-09-24 16:06:04.987515`).
- **Output:** Cấp phát hợp đồng `alloc-e6f39812` gắn với cơ hội `opp-macro_cr-254257`, theme `MACRO_CROSS_ASSET`.
- **Vấn đề phát hiện:** Sau Iteration 1, `research_manager` bị bypass hoàn toàn. Cơ hội `opp-macro_cr-254257` dù liên tục thất bại ở các bước sau vẫn giữ nguyên điểm số 1.0 và trạng thái `OPEN`, không hề bị phạt điểm (satiation/failure penalty) trong Factor Cartography.

### 3.3. Hypothesis Agent (`hypothesis_agent`)
- **Tình trạng:** Thực thi đúng **1 lần duy nhất** (`2026-09-24 16:06:18.095113`).
- **Output:** Giả thuyết `hyp-12fb493ce72b39f53716b795`. Tạo thẻ `hypothesis_card` và ánh xạ ý định `field_intent_map`.
- **Vấn đề phát hiện:** Yêu cầu ý định `earnings` được `FieldIntentMapper` ánh xạ sang trường dữ liệu `operating_profit_before_depr_amort_max_guidance_qtr` (dữ liệu dự báo của ban quản lý). Đây chính là điểm khởi đầu cho chuỗi sai lầm kéo dài 67 thử nghiệm.

### 3.4. Planner Agent (`planner_agent`)
- **Tình trạng:** Thực thi đúng **1 lần duy nhất** (`2026-09-24 16:06:18.402756`).
- **Output:** Kế hoạch thực nghiệm ban đầu `plan-6267d56a` (`INITIAL_ALPHA`). Bị bypass toàn bộ trong các iterations tiếp theo.

### 3.5. Expression Agent (`expression_agent`)
- **Tình trạng:** Thực thi đúng **1 lần duy nhất** (`2026-09-24 16:06:51.422429`).
- **Output:** Sinh 3 candidates ban đầu:
  1. `candidate-pkt-1164d2ab593d-1-571e55`
  2. `candidate-pkt-1164d2ab593d-2-ead14d`
  3. `candidate-pkt-1164d2ab593d-3-fb392f`
- **Vấn đề phát hiện:** Node này bị **bypass hoàn toàn từ Iteration 2 đến 17**. Tất cả 64 candidates tiếp theo được sinh ra trực tiếp bên trong node `research_decision` thông qua hàm `refine_with_strategic_directive`. Kiến trúc thiết kế phân tách giữa "Decision" và "Generation" bị xóa nhòa, dồn toàn bộ tải tính toán LLM vào node `research_decision`.

### 3.6. Static Validate (`static_validate`) & Dedupe (`dedupe`)
- **Tình trạng:** Thực thi 17 lần.
- **Kết quả:** Toàn bộ 67 biểu thức đều hợp lệ AST và cú pháp FASTEXPR. Không có biểu thức nào bị trùng lặp vân tay AST thô (`duplicate_count = 0`).
- **Hạn chế:** Chỉ kiểm tra cú pháp bề mặt. Không có bộ lọc ngữ nghĩa (semantic similarity check) để phát hiện việc lặp lại 100% logic trên cùng một trường dữ liệu thưa thớt.

### 3.7. Browser Simulate (`browser_simulate`)
- **Tình trạng:** Thực thi 17 lần (14 lần trả về kết quả thực tế `EXTERNAL_RESULT_RECONCILED`, 3 lần phát sinh `SIMULATION_PAUSED`).
- **Đánh giá:** Kết nối trực tiếp WorldQuant Brain Direct API hoạt động ổn định trong 14 iterations đầu. Tuy nhiên, xử lý exception `RunPausedError` bị khiếm khuyết nghiêm trọng (chi tiết tại Finding 3).

### 3.8. Evaluation Agent (`evaluate`)
- **Tình trạng:** Thực thi 17 lần.
- **Kết quả:** Đánh giá chính xác 100% các metrics từ WQ Brain API đối với chính sách kiểm thử. Phát hiện chính xác `WQ_CHECK_FAILED:LOW_FITNESS` đối với các alpha có Sharpe cao.
- **Khuyết tật:** Ở iterations 15, 16, 17, node này vẫn chạy và đánh giá dữ liệu cũ bị tồn đọng từ iteration 14 do lỗi routing.

### 3.9. Experiment Analyzer (`analyze`) & Finding Synthesizer
- **Tình trạng:** Thực thi 17 lần.
- **Đánh giá:** Module này hoạt động xuất sắc về mặt chẩn đoán định lượng: sinh ra 7 `research_findings` chi tiết với lập luận kinh tế sắc bén về sự thưa thớt của trường guidance.
- **Sự cố đứt gãy:** **Output của node này không được bất kỳ node hạ nguồn nào tiêu thụ!** Lời khuyên loại bỏ trường guidance bị vứt bỏ hoàn toàn.

### 3.10. Research Decision (`research_decision`)
- **Tình trạng:** Thực thi 16 lần.
- **Điểm nghẽn lớn nhất của hệ thống:**
  - Ghi đè trạng thái `status = RUNNING` làm vô hiệu hóa `PAUSED`.
  - Liên tục nạp candidate vào queue không giới hạn.
  - Xóa trắng `evaluation` và `simulation` khiến các nhánh tối ưu hóa bị tê liệt.
  - Logic rollback về đỉnh giam lỏng quy trình trong vòng lặp vô tận.

### 3.11. Optimization, Robustness, Promotion & Submit Nodes
- **Tình trạng:** **BỊ BYPASS 100% (0 lần thực thi)**:
  - `optimize_agent`: 0 lần.
  - `robustness_agent`: 0 lần.
  - `promotion_agent`: 0 lần.
  - `submit_preflight`: 0 lần.
  - `browser_submit`: 0 lần.
  - `reconcile`: 0 lần.

---

## 4. CÁC PHÁT HIỆN KIỂM TOÁN CHUYÊN SÂU (DETAILED AUDIT FINDINGS)

---

### FINDING 1: VÒNG LẶP VÔ TẬN (INFINITE REFINEMENT TRAP) & HIỆN TƯỢNG KẸT CỨNG TẠI CÙNG MỘT GIẢ THUYẾT / CƠ HỘI

#### Evidence
1. **Trích dẫn Code:**
   - File `src/brain_research/graph/nodes/persistence_nodes.py`, dòng 444-445:
     ```python
     if current.next_candidate_queued or bool(current.candidate_queue):
         return "static_validate"
     ```
   - File `src/brain_research/graph/nodes/decision_nodes.py`, dòng 1227-1251:
     ```python
     "candidate_queue": (lambda: [
         *[c.model_dump(mode="json") if hasattr(c, "model_dump") else cast(dict[str, Any], c) for c in rest_candidates],
         *[
             (c.model_dump(mode="json") if hasattr(c, "model_dump") else cast(dict[str, Any], c))
             for c in current.candidate_queue
             ...
         ],
     ])(),
     ...
     "next_candidate_queued": True,
     ```
2. **Database Query & Output:**
   - Truy vấn số lượng gói nghiên cứu và giả thuyết được tạo ra trong run:
     ```sql
     SELECT COUNT(*) FROM research_packets WHERE run_id = 'run-2be99db1-8cb3-45d0-9488-810f03302de1';
     -- Output: 1 (pkt-1164d2ab593d)

     SELECT COUNT(*) FROM research_hypotheses WHERE run_id = 'run-2be99db1-8cb3-45d0-9488-810f03302de1';
     -- Output: 1 (hyp-12fb493ce72b39f53716b795)
     ```
   - Truy vấn số lần thực thi các node khởi tạo trong bảng `audit_events`:
     ```sql
     SELECT node, event_type, COUNT(*) 
     FROM audit_events 
     WHERE run_id = 'run-2be99db1-8cb3-45d0-9488-810f03302de1' 
       AND node IN ('research_agent', 'research_manager', 'hypothesis_agent', 'planner_agent', 'expression_agent')
     GROUP BY node, event_type;
     ```
     **Output thực tế:**
     - `research_agent` $\rightarrow$ `RESEARCH_PACKET_ACCEPTED`: **1**
     - `research_manager` $\rightarrow$ `RESEARCH_ALLOCATED`: **1**
     - `hypothesis_agent` $\rightarrow$ `HYPOTHESIS_ACCEPTED`: **1**
     - `planner_agent` $\rightarrow$ `EXPERIMENT_PLANNED`: **1**
     - `expression_agent` $\rightarrow$ `CANDIDATES_GENERATED`: **1**

#### Issue
Qua 17 iterations (và 67 candidates), hệ thống không một lần nào đổi sang Research Packet mới, không đổi Giả thuyết mới, và không chuyển Opportunity mới. Toàn bộ tài nguyên tính toán bị giam cầm tại `opp-macro_cr-254257` / `pkt-1164d2ab593d` / `hyp-12fb493ce72b39f53716b795`.

#### Root cause
1. Trong node `research_decision`, mỗi khi quyết định `MUTATE_CANDIDATE`, hàm sinh biến thể `refine_with_strategic_directive` trả về một danh sách gồm 4 ứng viên: 1 ứng viên chính (`primary_candidate`) được đặt vào trường `candidate` để chạy ngay, và 3 ứng viên còn lại (`rest_candidates`) được chèn vào đầu `candidate_queue` (dòng 1227-1241).
2. Đồng thời, cờ `next_candidate_queued` luôn luôn được gán là `True` (dòng 1250).
3. Tại hàm định tuyến `_route_after_persist` (dòng 444), điều kiện chuyển tiếp sang `static_validate` kiểm tra:
   `if current.next_candidate_queued or bool(current.candidate_queue):`
   Vì ở mỗi vòng lặp, số lượng ứng viên nạp vào queue ($+3$) luôn lớn hơn hoặc bằng tốc độ tiêu thụ, điều kiện này **VĨNH VIỄN ĐÚNG**.
4. Các nhánh định tuyến đổi giả thuyết (`NEW_HYPOTHESIS`, `MODIFY_HYPOTHESIS`, `ABANDON`) nằm ở dòng 453-476, phía sau dòng 444, nên bị **chặn đứng hoàn toàn (unreachable)**. Đồ thị LangGraph tạo thành một chu trình khép kín:
   $$\text{static\_validate} \rightarrow \text{dedupe} \rightarrow \text{browser\_simulate} \rightarrow \text{evaluate} \rightarrow \text{analyze} \rightarrow \text{research\_decision} \rightarrow \text{persist\_memory} \rightarrow \text{static\_validate}$$

#### Impact
Lãng phí 100% thời gian thực thi (hơn 1 giờ 16 phút), 55 lượt gọi API WorldQuant Brain và 36 lượt gọi LLM lớn vào một giả thuyết duy nhất đã được chứng minh là bế tắc ngay từ iteration 3. Hệ thống mất hoàn toàn khả năng tự khám phá đa dạng (thematic diversification).

#### Recommended fix
1. **File:** `src/brain_research/graph/nodes/decision_nodes.py`
   - Trong nhánh `MUTATE_CANDIDATE`: **Không nạp `rest_candidates` vào `candidate_queue`** khi đang thực hiện khai thác cục bộ (local exploitation), hoặc giới hạn dung lượng queue tối đa (`max_queue_size = 2`).
   - Chỉ đặt `next_candidate_queued = True` nếu thật sự có một batch cụ thể cần mô phỏng, và phải reset về `False` sau khi batch đó được đưa vào `browser_simulate`.
2. **File:** `src/brain_research/graph/nodes/persistence_nodes.py`
   - Sửa hàm `_route_after_persist`: Đưa việc kiểm tra `decision_val` (`NEW_HYPOTHESIS`, `ABANDON`) lên **TRƯỚC** kiểm tra `next_candidate_queued`. Nếu Strategist đã quyết định đổi giả thuyết mới hoặc bỏ cuộc, phải cưỡng chế xả hàng đợi (`flush_candidate_queue`) và chuyển sang `hypothesis_agent` hoặc `research_agent`.

---

### FINDING 2: CƠ CHẾ CIRCUIT BREAKER BỊ VÔ HIỆU HÓA HOÀN TOÀN

#### Evidence
1. **Trích dẫn Code:**
   - File `src/brain_research/graph/nodes/decision_nodes.py`, dòng 897-937:
     ```python
     adaptive_ceiling = compute_adaptive_rollback_ceiling(target_exp or peak_exp, settings)
     attempts = curr_rollback_attempts.get(peak_cand_id, 0)
     if attempts >= adaptive_ceiling:
         compiler = ExpressionCompiler(current.catalog or default_catalog())
         valid_queue = [
             AlphaCandidate.model_validate(q) if isinstance(q, dict) else q
             for q in (current.candidate_queue or [])
             if compiler.validate((AlphaCandidate.model_validate(q) if isinstance(q, dict) else q).expression).valid
         ]
         if valid_queue:
             next_cand = valid_queue[0]
             output = _with_event(
                 current,
                 "research_decision",
                 "DECISION_MADE",
                 decision=ExperimentDecision.CONTINUE_HYPOTHESIS.value,
                 reason="EXPLORE_REMAINING_QUEUE_AFTER_PEAK_ROLLBACK",
                 candidate_id=next_cand.candidate_id,
                 attempts=attempts,
                 ceiling=adaptive_ceiling,
             )
             ...
             return output
     ```
   - File `src/brain_research/graph/nodes/persistence_nodes.py`, dòng 432-442:
     ```python
     # Circuit Breaker: Nếu trùng lặp liên tiếp >= 5 lần -> Dừng an toàn
     if current.consecutive_duplicates >= 5:
         return END

     # Circuit Breaker: Nếu trùng lặp liên tiếp >= 3 lần -> Cưỡng chế đổi giả thuyết mới
     if current.consecutive_duplicates >= 3:
         if (current.hypothesis_queue or not hyps_exhausted) and not _should_refresh_packet_for_queue(current):
             return "hypothesis_agent"
         return "research_agent"
     ```
2. **Database Query & Output:**
   - Kiểm tra biến `peak_candidate_rollback_attempts` trong state snapshot của Iteration 17:
     ```json
     "peak_candidate_rollback_attempts": {
         "candidate-pkt-1164d2ab593d-1-571e55": 1,
         "candidatepk-refine-a2b99da7": 7,
         "candidatepk-refine-24bda5d1": 4
     }
     ```
   - Kiểm tra số lượng duplicate:
     ```sql
     SELECT COUNT(*) FROM audit_events WHERE run_id = 'run-2be99db1-8cb3-45d0-9488-810f03302de1' AND event_type = 'CANDIDATE_DUPLICATE';
     -- Output: 0
     ```

#### Issue
Cả hai cơ chế Circuit Breaker được thiết kế để bảo vệ hệ thống khỏi vòng lặp vô tận đều thất bại hoàn toàn trong việc dừng hoặc chuyển hướng quá trình nghiên cứu:
1. Circuit Breaker dựa trên số lần Rollback về đỉnh (`Peak Rollback Circuit Breaker`) không kích hoạt `NEW_HYPOTHESIS`.
2. Circuit Breaker dựa trên trùng lặp (`Deduplication Circuit Breaker`) không bao giờ phát hiện trùng lặp.

#### Root cause
1. **Tại Peak Rollback Circuit Breaker:**
   - Ứng viên `candidatepk-refine-a2b99da7` có Sharpe 1.25 ($ge 1.20$), được phân loại vào Tier 1 (Near-Pass) với trần rollback `adaptive_ceiling = 7`.
   - Khi đã thử nghiệm thất bại đủ 7 lần (từ Iteration 4 đến 11), khối lệnh `if attempts >= adaptive_ceiling:` được kích hoạt (dòng 898).
   - Tuy nhiên, thay vì phát tín hiệu ngắt `ADAPTIVE_PEAK_ROLLBACK_CIRCUIT_BREAKER_TRIGGERED` và chuyển sang `NEW_HYPOTHESIS`, code lại kiểm tra `if valid_queue:` (dòng 905).
   - Vì `candidate_queue` luôn chứa hàng chục ứng viên tích lũy từ các vòng trước, `valid_queue` luôn có phần tử. Hệ thống rút ứng viên `candidatepk-refine-24bda5d1` từ queue và tiếp tục giả thuyết (`CONTINUE_HYPOTHESIS`).
   - Khi mô phỏng `candidatepk-refine-24bda5d1`, ứng viên này đạt Sharpe 1.33 ($ge 1.20$), khiến hệ thống gán một bộ đếm rollback mới tinh (`attempts = 0`, `ceiling = 7`) cho mã ID này! Vòng lặp 7 lần lại được lặp lại từ đầu.
2. **Tại Deduplication Circuit Breaker:**
   - Cơ chế dedupe so sánh chuỗi băm AST Fingerprint (`ast_fingerprint`). Mỗi khi mutate, LLM chỉ cần thay đổi số ngày lookback từ 60 sang 65, thay đổi decay từ 10 sang 12, hoặc đổi hàm rank sang zscore. Băm AST thay đổi 100%, do đó `consecutive_duplicates` luôn bằng 0.

#### Impact
Hệ thống không thể tự ngắt (self-terminate) khi rơi vào bẫy cực trị địa phương (local optimum). Dù đã thử nghiệm đến 67 lần thất bại, hệ thống vẫn kiên trì thử nghiệm tiếp cho đến khi bị con người can thiệp tắt bằng tay.

#### Recommended fix
1. **File:** `src/brain_research/graph/nodes/decision_nodes.py`
   - Sửa logic dòng 898-937: Khi `attempts >= adaptive_ceiling`, **BẮT BUỘC kích hoạt ngắt `NEW_HYPOTHESIS` ngay lập tức**, không được fallback sang `valid_queue`. Hàng đợi cũ của giả thuyết thất bại phải bị hủy bỏ hoàn toàn (`output["candidate_queue"] = []`).
2. **File:** `src/brain_research/application/ast_validator.py` hoặc `dedupe`:
   - Bổ sung cơ chế **Semantic / Structural Deduplication**: Nếu một candidate mới sử dụng cùng tập hợp trường dữ liệu cốt lõi ($>80\%$ token trùng nhau) và cùng cấu trúc toán tử chính với các candidate đã thất bại trong lineage, phải tính là một lần duplicate về mặt ngữ nghĩa (`semantic_duplicate`) để kích hoạt circuit breaker sau 3-5 lần lặp.

---

### FINDING 3: LỖI STATE-FLOW GHI ĐÈ TRẠNG THÁI `PAUSED` THÀNH `RUNNING` & ĐÁNH GIÁ LẶP DỮ LIỆU CŨ (STALE SIMULATION)

#### Evidence
1. **Trích dẫn Code:**
   - File `src/brain_research/graph/nodes/simulation_nodes.py`, dòng 430-437:
     ```python
     except RunPausedError:
         output = _with_event(
             current,
             "browser_simulate",
             "SIMULATION_PAUSED",
         )
         output["status"] = RunStatus.PAUSED.value
         return output
     ```
   - File `src/brain_research/graph/nodes/persistence_nodes.py`, dòng 221-239:
     ```python
     def _route_after_simulation(
         state: GraphState,
     ) -> Literal["evaluate", "reconcile", "persist_memory"]:
         current = GraphStateModel.from_state(state)
         ...
         if current.simulation is not None or bool(current.simulation_batch):
             return "evaluate"
         return "persist_memory"
     ```
   - File `src/brain_research/graph/nodes/decision_nodes.py`, dòng 1251 & 1276:
     ```python
     output["status"] = RunStatus.RUNNING.value
     ```
2. **Event Log & Timestamp thực tế trong SQLite `audit_events`:**
   - **Iteration 15:**
     - `2026-09-24 17:17:55.536028` | `browser_simulate` | `SIMULATION_PAUSED`
     - `2026-09-24 17:17:55.661426` | `evaluate` | `EVALUATION_COMPLETED` (Sharpe: 1.19, Fitness: 0.66)
     - `2026-09-24 17:19:19.201517` | `research_decision` | `DECISION_MADE` (`status` bị đổi thành `RUNNING`)
   - **Iteration 16:**
     - `2026-09-24 17:19:27.994169` | `browser_simulate` | `SIMULATION_PAUSED`
     - `2026-09-24 17:19:28.118627` | `evaluate` | `EVALUATION_COMPLETED` (Sharpe: 1.19, Fitness: 0.66)
     - `2026-09-24 17:20:46.550244` | `research_decision` | `DECISION_MADE` (`status` bị đổi thành `RUNNING`)
   - **Iteration 17:**
     - `2026-09-24 17:20:55.313572` | `browser_simulate` | `SIMULATION_PAUSED`
     - `2026-09-24 17:20:55.446517` | `evaluate` | `EVALUATION_COMPLETED` (Sharpe: 1.19, Fitness: 0.66)
     - `2026-09-24 17:22:23.712568` | `run_boundary` | `RUN_FAILED` (KeyboardInterrupt)

#### Issue
Khi người dùng kích hoạt tạm dừng hệ thống qua lệnh CLI (`uv run python main.py pause`), lệnh này hoàn toàn **bị vô hiệu hóa**. Hệ thống không những không dừng mà còn:
1. Tiếp tục chạy vòng lặp ngầm thêm 3 iterations nữa.
2. Đánh giá sai lệch: Node `evaluate` đánh giá lặp lại đúng kết quả mô phỏng cũ của candidate 52 (`candidatepk-refine-6bc472e6`, Sharpe 1.19, Fitness 0.66) dù candidate này thuộc về iteration trước.
3. Node `research_decision` tự ý ghi đè trạng thái `PAUSED` thành `RUNNING`.

#### Root cause
1. Khi `RunPausedError` nảy sinh tại `browser_simulate`, khối `except` trả về `output["status"] = RunStatus.PAUSED.value` nhưng **không xóa `current.simulation` và `current.simulation_batch`**. Trong cơ chế merge state của LangGraph, các giá trị cũ của iteration 14 vẫn tồn tại trong state.
2. Hàm routing `_route_after_simulation` (dòng 221-239) **hoàn toàn không có dòng code nào kiểm tra `if current.status == RunStatus.PAUSED:`**! Nó thấy `current.simulation_batch` không rỗng (chứa batch của vòng 14) nên trả về ngay `"evaluate"`.
3. Node `evaluate` nhận batch cũ, tiến hành chấm điểm và chuyển tiếp sang `analyze`.
4. Node `research_decision` nhận chẩn đoán từ `analyze`, gọi LLM Model để sinh 4 candidates mới, và tại dòng 1251 cũng như dòng 1276, code cứng nhắc gán:
   `output["status"] = RunStatus.RUNNING.value`
   Ghi đè hoàn toàn trạng thái `PAUSED` ban đầu, đưa hệ thống tiếp tục chạy sang iteration tiếp theo.

#### Impact
- Phá vỡ rào cản an toàn vận hành (Operational Safety Boundary). Người vận hành không thể soft-pause hệ thống một cách duyên dáng (graceful pause), buộc phải dùng lệnh ngắt cưỡng bức (`kill -9` hoặc `Ctrl+C`).
- Ô nhiễm dữ liệu chẩn đoán: 3 lần gọi LLM Strategist và LLM Model ở iterations 15, 16, 17 tiêu tốn token và chi phí dựa trên dữ liệu ảo (stale simulation metrics).

#### Recommended fix
1. **File:** `src/brain_research/graph/nodes/simulation_nodes.py`
   - Trong khối `except RunPausedError:`: Phải gán `output["simulation"] = None` và `output["simulation_batch"] = []`.
2. **File:** `src/brain_research/graph/nodes/persistence_nodes.py`
   - Sửa hàm `_route_after_simulation`: Bổ sung kiểm tra đầu tiên:
     ```python
     if current.status in {RunStatus.PAUSED, RunStatus.PAUSED.value}:
         return "persist_memory"
     ```
   - Tại `_route_after_persist`: Đảm bảo khi `current.status == RunStatus.PAUSED`, đồ thị phải chuyển tiếp về **`END`** để dừng việc thực thi graph ngay lập tức.
3. **File:** `src/brain_research/graph/nodes/decision_nodes.py`
   - Sửa dòng 1251 và 1276: **Không gán đè `output["status"] = RunStatus.RUNNING.value`** nếu trạng thái hiện tại đang là `RunStatus.PAUSED` hoặc bất kỳ trạng thái dừng nào. Sử dụng:
     ```python
     output["status"] = current.status.value if current.status != RunStatus.RUNNING else RunStatus.RUNNING.value
     ```

---

### FINDING 4: CÁC NODE BỊ BYPASS 100% & VÙNG CODE CHẾT (DEAD CODE TRONG ROUTING OPTIMIZE_AGENT)

#### Evidence
1. **Trích dẫn Code:**
   - File `src/brain_research/graph/nodes/decision_nodes.py`, dòng 1242-1243:
     ```python
     output.update(
         {
             "research_decision": ExperimentDecision.MUTATE_CANDIDATE.value,
             ...
             "simulation": cast(Any, None),
             "evaluation": cast(Any, None),
             "submission_request": cast(Any, None),
     ```
   - File `src/brain_research/graph/nodes/persistence_nodes.py`, dòng 328-338 (`_route_after_research_decision`):
     ```python
     if current.evaluation is not None and not current.evaluation.passed:
         sim_metrics = current.simulation.metrics if current.simulation else {}
         cand_pnl = float(sim_metrics.get("pnl", 0.0) or 0.0)
         ...
         if eval_sharpe >= near_pass_threshold or (cand_pnl > 1_000_000.0 and eval_sharpe >= target_sharpe * 0.5 and cand_turnover <= 0.35):
             return "optimize_agent"
     ```
2. **Database Query & Output:**
   - Kiểm tra số lần thực thi của `optimize_agent` trong `audit_events`:
     ```sql
     SELECT COUNT(*) FROM audit_events WHERE run_id = 'run-2be99db1-8cb3-45d0-9488-810f03302de1' AND node = 'optimize_agent';
     -- Output: 0
     ```

#### Issue
Node `optimize_agent` (AlphaOptimizerEngine - phụ trách tối ưu hóa tham số Pareto: decay, neutralization, truncation) hoàn toàn **không bao giờ được gọi (0 lần)** trong suốt 17 iterations, mặc dù trong run có tới 2 candidates đạt chuẩn Near-Pass hoàn hảo:
- `candidatepk-refine-a2b99da7`: Sharpe 1.25, PnL $2.19M USD.
- `candidatepk-refine-24bda5d1`: Sharpe 1.33, PnL $2.25M USD.

#### Root cause
1. Logic định tuyến `_route_after_research_decision` (dòng 328) kiểm tra:
   `if current.evaluation is not None and not current.evaluation.passed:`
2. Tuy nhiên, state đầu vào của hàm định tuyến này chính là output được trả về từ `research_decision`.
3. Tại dòng 1242-1243 của `decision_nodes.py`, khi quyết định `MUTATE_CANDIDATE`, code đã chủ động gán:
   `"simulation": None, "evaluation": None`
4. Do đó, khi hàm routing chạy, `current.evaluation` luôn luôn là `None`. Điều kiện `if current.evaluation is not None` bị sai 100%, bỏ qua nhánh `optimize_agent` và rơi thẳng vào dòng 340:
   `if current.next_candidate_queued: return "persist_memory"`
5. Toàn bộ logic Near-Pass Optimization biến thành **Dead Code (code chết không thể tiếp cận)**.

#### Impact
Đánh mất cơ hội lớn nhất để đưa alpha đạt chuẩn nộp (submission pass). Với các alpha có Sharpe 1.25 - 1.33, chỉ cần thông qua `optimize_agent` để cân chỉnh lại cửa sổ `ts_decay_linear` hoặc thay đổi phương thức `neutralization` sang `INDUSTRY` hay `SUBINDUSTRY`, tỷ suất lợi nhuận (returns) có thể được cải thiện để kéo Fitness vượt qua ngưỡng 1.0. Việc bypass node này khiến hệ thống mất đi chiếc phao cứu sinh duy nhất trước khi nộp.

#### Recommended fix
1. **File:** `src/brain_research/graph/nodes/decision_nodes.py`
   - Không được gán `"simulation": None` và `"evaluation": None` trước khi routing diễn ra. Cần lưu lại thông tin evaluation của candidate đỉnh vào trường `last_evaluation` hoặc `parent_evaluation` trong state.
2. **File:** `src/brain_research/graph/nodes/persistence_nodes.py`
   - Sửa hàm `_route_after_research_decision`: Kiểm tra cả `current.evaluation` lẫn `state.get("last_evaluation")` hoặc lấy scorecard từ `current.current_experiment`.

---

### FINDING 5: ĐỨT GÃY KẾT NỐI GIỮA PHÂN TÍCH THẤT BẠI (`ANALYZE`) VÀ SINH CÔNG THỨC MỚI

#### Evidence
1. **Database Query & Output:**
   - Kiểm tra các khuyến nghị của module phân tích trong bảng `research_findings`:
     ```sql
     SELECT finding_id, recommended_next_actions 
     FROM research_findings 
     WHERE run_id = 'run-2be99db1-8cb3-45d0-9488-810f03302de1';
     ```
     **Output thực tế (từ 7 findings liên tiếp):**
     - Finding 1: *"Abandon corporate guidance proxies in favor of universally available fundamental items..."*
     - Finding 2: *"Discard corporate management guidance fields in favor of standard, universally reported GAAP/Compustat accounting fundamentals..."*
     - Finding 3: *"Replace management guidance line items with universally reported SEC fundamentals such as operating cash flow, R&D expense..."*
     - Finding 4: *"Pivot to an orthogonal field family aligned with the hypothesis instead of repeating the failed topology."*
     - Finding 5, 6, 7: *"Abandon management guidance fields (operating_profit_before_depr_amort_min_guidance_qtr) in favor of continuously populated fundamental accounting items..."*
2. **Kiểm tra biểu thức của toàn bộ 67 candidates:**
   - 67/67 candidates ($100\%$) đều chứa trường: `operating_profit_before_depr_amort_min_guidance_qtr` (hoặc biến thể guidance `min_net_income_guidance`).
   - Không có một candidate nào chuyển sang các trường nền tảng liên tục như `cashflow_op`, `ebitda`, `sales`, `assets` một cách độc lập mà không bị dính chặt vào guidance.

#### Issue
Dù hệ thống phân tích tự động (`FindingSynthesizer` và `analyze`) đã 7 lần liên tiếp đưa ra kết luận và khuyến nghị rõ ràng rằng trường `operating_profit_before_depr_amort_min_guidance_qtr` là nguyên nhân cốt lõi gây thất bại do thiếu hụt dữ liệu trên rổ TOP3000, hệ thống sinh biểu thức hạ nguồn (`refine_with_strategic_directive`) hoàn toàn **không tiếp thu** và tiếp tục sinh ra 100% công thức dựa trên chính trường dữ liệu độc hại đó.

#### Root cause
1. Trong `alpha_agent.py` (hàm `refine_with_strategic_directive`, dòng 2047-2052), payload truyền vào prompt của LLM bao gồm:
   ```json
   "target_candidate": {
       "candidate_id": "candidatepk-refine-a2b99da7",
       "expression": "group_neutralize(ts_decay_linear(add(group_rank(divide(ts_backfill(operating_profit_before_depr_amort_min_guidance_qtr,60)..."
   }
   ```
2. Nhiệm vụ của LLM được định nghĩa là: *"Refine candidate expression using Strategist's synthesis reflection and strategic directives"*. Khi được cung cấp một biểu thức mục tiêu sẵn có, mô hình ngôn ngữ có xu hướng giữ nguyên phần khung cốt lõi (core trunk) và chỉ thay đổi các toán tử bao bọc, hằng số hoặc thêm bớt các nhánh phụ (leaf modifications).
3. Các khuyến nghị trong `recommended_next_actions` của `research_findings` được lưu vào cơ sở dữ liệu nhưng **không được inject vào danh sách `quarantined_fields` hoặc `all_excluded_fields`** trong prompt của `AlphaRefiner`. Trường guidance không hề bị cách ly, cho phép LLM tiếp tục sử dụng nó vô điều kiện.

#### Impact
Gây ra hiện tượng "cố đấm ăn xôi" trong nghiên cứu định lượng. Hệ thống mất hoàn toàn khả năng thích ứng dựa trên kinh nghiệm quá khứ (inability to adapt from negative memory), biến module `FindingSynthesizer` thành một tính năng ghi chép thụ động vô dụng.

#### Recommended fix
1. **File:** `src/brain_research/graph/nodes/decision_nodes.py`
   - Trong hàm `_research_decision_impl`: Khi `FindingSynthesizer` phát hiện một trường dữ liệu là nguyên nhân gây thất bại cấu trúc (structural failure culprit) hoặc đưa ra khuyến nghị *"Abandon <field>"*, hàm phải tự động thêm trường đó vào `new_quarantined_fields` và cập nhật vào state.
2. **File:** `src/brain_research/agents/alpha_agent.py`
   - Khi một trường đã nằm trong `quarantined_fields`, hàm `refine_with_strategic_directive` phải từ chối nhận biểu thức chứa trường đó làm `target_candidate`, hoặc ép buộc LLM phải thay thế hoàn toàn nhánh toán tử chứa trường bị cách ly bằng một trường hợp lệ từ catalog.

---

### FINDING 6: ĐÁNH GIÁ NGUYÊN NHÂN ALPHA KHÔNG ĐẠT TIÊU CHUẨN SUBMIT (RÀO CẢN WQ BRAIN LOW_FITNESS)

#### Evidence
1. **Dữ liệu Simulation thực tế từ WorldQuant Brain API:**
   - Candidate: `candidatepk-refine-24bda5d1` (Alpha ID: n/a, Operation: `run-2be99db1...:simulation:candidatepk-refine-24bda5d1`)
   - Bảng metrics thực tế:
     - `pnl`: **+$2,255,501 USD**
     - `sharpe`: **1.33** (Vượt ngưỡng policy 1.25)
     - `fitness`: **0.80** (Trượt ngưỡng sàn WQ Brain 1.0)
     - `turnover`: **0.059** (5.90%)
     - `returns`: **0.0456** (4.56% hàng năm)
     - `drawdown`: **0.0371** (3.71%)
     - `margin`: **0.001545** (15.4 bps)
   - Mảng `checks` trả về từ WorldQuant Brain:
     ```json
     [
       {
         "name": "LOW_SHARPE",
         "result": "PASS",
         "limit": 1.25,
         "value": 1.33
       },
       {
         "name": "LOW_FITNESS",
         "result": "FAIL",
         "limit": 1.0,
         "value": 0.8
       },
       {
         "name": "LOW_TURNOVER",
         "result": "PASS",
         "limit": 0.01,
         "value": 0.059
       },
       {
         "name": "HIGH_TURNOVER",
         "result": "PASS",
         "limit": 0.7,
         "value": 0.059
       },
       {
         "name": "CONCENTRATED_WEIGHT",
         "result": "PASS"
       },
       {
         "name": "LOW_SUB_UNIVERSE_SHARPE",
         "result": "PASS",
         "limit": 0.58,
         "value": 0.66
       }
     ]
     ```

#### Issue
Hệ thống tạo ra được biểu thức có Sharpe rất cao (1.33) và PnL vượt $2.25M USD nhưng vẫn bị đánh trượt và không thể nộp lên sàn WorldQuant Brain.

#### Root cause
1. **Quy tắc tính toán Fitness của WorldQuant Brain:**
   Trên nền tảng WorldQuant Brain, chỉ số Fitness đo lường hiệu quả sinh lời trên một đơn vị rủi ro và chi phí giao dịch, được tính theo công thức chuẩn:
   $$\text{Fitness} = \text{Sharpe} \times \sqrt{\frac{|\text{Annualized Returns}|}{\max(\text{Turnover}, 0.125)}}$$
2. **Phân tích toán học trên kết quả thực tế:**
   - Alpha có turnover rất thấp: $\text{Turnover} = 0.059$ ($5.9\%$).
   - Vì $0.059 < 0.125$, WorldQuant áp dụng mức sàn mẫu số bắt buộc là $0.125$ ($12.5\%$).
   - Tỷ suất sinh lời hàng năm của alpha: $\text{Returns} = 0.0456$ ($4.56\%$).
   - Căn bậc hai tỷ lệ sinh lời:
     $$\sqrt{\frac{0.0456}{0.125}} = \sqrt{0.3648} \approx 0.60398$$
   - Giá trị Fitness thực tế:
     $$\text{Fitness} = 1.33 \times 0.60398 = 0.8033 \approx 0.80$$
3. **Mâu thuẫn cấu trúc của trường dữ liệu Guidance:**
   - Dữ liệu dự báo lợi nhuận của ban quản lý (`operating_profit_before_depr_amort_min_guidance_qtr`) chỉ được cập nhật mỗi quý 1 lần và chỉ có khoảng $20\% - 30\%$ công ty trong rổ US TOP3000 công bố.
   - Việc áp dụng `ts_backfill(..., 60)` giúp tín hiệu có độ trễ mượt, dẫn đến turnover rất thấp ($5.9\%$), nhưng đồng thời làm triệt tiêu sức mạnh sinh lời (alpha returns chỉ đạt $4.56\%$ do tín hiệu bị phẳng và trễ).
   - Để đạt Fitness $\ge 1.0$ với Sharpe 1.33 và sàn turnover $0.125$, alpha bắt buộc phải đạt tỷ suất sinh lời tối thiểu:
     $$\text{Returns}_{\min} = 0.125 \times \left(\frac{1.0}{1.33}\right)^2 = 0.125 \times 0.565 = 0.0706 \quad (7.06\%)$$
   - Tín hiệu guidance không thể nào bứt phá từ $4.56\%$ lên $7.06\%$ returns nếu không kết hợp với các trường dữ liệu giá/khối lượng/analyst có tần suất cao và độ phủ toàn diện hơn.

#### Impact
Hệ thống không thể sản sinh bất kỳ alpha nào đủ chuẩn submit dù đã tiệm cận rất gần về Sharpe. Việc thiếu hiểu biết về cơ chế tính Fitness của sàn khiến chiến lược tinh chỉnh tiếp tục tối ưu hóa mù quáng vào việc giảm turnover thay vì tăng cường tỷ suất sinh lời (returns).

#### Recommended fix
1. **Cập nhật tri thức vào System Prompt của Modeler:**
   Bổ sung rõ ràng định nghĩa toán học của Fitness và cơ chế sàn turnover ($0.125$) vào prompt: Khi turnover đã $< 12.5\%$, việc giảm turnover thêm không làm tăng Fitness nữa; thay vào đó, bắt buộc phải gia tăng tỷ suất sinh lời (Returns / Margin) bằng cách tăng cường tương tác với các nhân tố động lượng hoặc phân tán lợi nhuận.
2. **Kích hoạt đúng quy trình Near-Pass Optimization:**
   Đưa các alpha có Sharpe $ge 1.25$ và Fitness $0.80$ vào `optimize_agent` để kiểm thử các biến thể gia tăng độ nhạy tín hiệu (ví dụ: giảm cửa sổ decay, chuyển từ `group_rank` sang `group_zscore` có trọng số, hoặc thu hẹp độ trễ backfill từ 60 ngày xuống 20-30 ngày).

---

## 5. ĐÁNH GIÁ HIỆU QUẢ THỰC TẾ & TỔNG KẾT KHẢ NĂNG SINH ALPHA

### 5.1. Bảng Đánh giá Hiệu quả Từng Bước

| Bước trong Pipeline | Đánh giá Hiệu quả | Điểm thắt nút (Bottleneck) / Lỗi chính |
| :--- | :--- | :--- |
| **1. Research Agent** | **Rất Kém (1/10)** | Chỉ chạy 1 lần duy nhất trong toàn bộ run. Hoàn toàn không có nghiên cứu mới giữa các iterations. |
| **2. Hypothesis Agent** | **Kém (2/10)** | Ánh xạ intent `earnings` sai lầm sang trường guidance thưa thớt, không thể phục hồi hoặc thay đổi. |
| **3. Planner Agent** | **Kém (2/10)** | Chỉ lập kế hoạch cho thử nghiệm đầu tiên, bị bỏ qua trong toàn bộ quá trình tinh chỉnh tiếp theo. |
| **4. Expression Agent** | **Trung bình (5/10)** | Sinh được công thức ban đầu hợp lệ cú pháp, nhưng sau đó bị bypass hoàn toàn bởi `research_decision`. |
| **5. Static Validate & Dedupe**| **Tốt (8/10)** | Kiểm tra AST và Fingerprint rất nhanh, không lỗi cú pháp. Điểm trừ: Không bắt được trùng lặp ngữ nghĩa. |
| **6. Browser Simulate** | **Khá (7/10)** | Tương tác API WQ Brain mượt mà, ghi nhận kết quả chính xác. Điểm trừ: Xử lý exception pause bị lỗi state. |
| **7. Evaluation Agent** | **Rất Tốt (9/10)** | Bắt lỗi chính xác theo luật sàn WQ Brain (`LOW_FITNESS`). Điểm trừ: Bị ép đánh giá dữ liệu cũ ở 3 vòng cuối. |
| **8. Experiment Analyzer**| **Khá (7/10)** | Khả năng chẩn đoán kinh tế và phân tích nguyên nhân rất sâu sắc. Điểm trừ: Output bị vứt bỏ, không tác động hạ nguồn. |
| **9. Research Decision** | **Cực Kém (1/10)** | Trọng tâm lỗi: Ghi đè `RUNNING`, nạp queue vô hạn, xóa `evaluation`, vô hiệu hóa circuit breaker. |
| **10. Post-IS Optimization** | **Tê Liệt (0/10)** | Bị bypass 100% do lỗi logic state-flow. Vùng code chết. |
| **11. Submit Execution** | **Chưa đạt (0/10)** | Không nộp được alpha nào lên nền tảng WorldQuant Brain. |

### 5.2. Đánh giá Khả năng Sinh Alpha
- **Điểm sáng:** Hệ thống đã chứng minh được năng lực sinh biểu thức FASTEXPR cực kỳ chuẩn xác, phức tạp, không hề bị lỗi cú pháp toán học hay lỗi AST của sàn. Năng lực khai thác cục bộ (local exploitation) giúp đẩy Sharpe từ mức âm ($-0.12$) lên mức đỉnh cao (**$1.33$**), chứng minh năng lực mô hình hóa của LLM là rất mạnh.
- **Điểm tối:** Hệ thống thiếu hoàn toàn tính linh hoạt trong chiến lược điều phối cấp cao (strategic meta-orchestration). Khi đã chạm trần toán học của một nhánh dữ liệu, hệ thống không biết cách "từ bỏ" (abandon) để tìm kiếm miền đất mới, dẫn đến sự lãng phí tài nguyên và không đạt được mục tiêu nộp alpha thành công lên sàn WorldQuant Brain.

---

## 6. KẾ HOẠCH HÀNH ĐỘNG & ĐỀ XUẤT KỸ THUẬT (ACTIONABLE REMEDIATION PLAN)

Bảng phân công các hạng mục kỹ thuật cần sửa đổi khẩn cấp:

| ID | Module / File cần sửa | Hàm / Vị trí | Nội dung sửa đổi cụ thể | Mức độ ưu tiên |
| :--- | :--- | :--- | :--- | :--- |
| **REM-01** | `src/brain_research/graph/nodes/decision_nodes.py` | `_inner_research_decision_impl` (dòng 1251, 1276) | **Loại bỏ việc ghi đè cứng `output["status"] = RunStatus.RUNNING.value`**. Bảo toàn trạng thái `PAUSED` hoặc trạng thái dừng hiện hành của hệ thống. | **P0 (Khẩn cấp)** |
| **REM-02** | `src/brain_research/graph/nodes/persistence_nodes.py` | `_route_after_simulation` (dòng 221-239) | **Bổ sung kiểm tra cờ dừng**: Nếu `current.status == RunStatus.PAUSED`, lập tức trả về `"persist_memory"`, không được chuyển sang `evaluate`. | **P0 (Khẩn cấp)** |
| **REM-03** | `src/brain_research/graph/nodes/decision_nodes.py` | `_inner_research_decision_impl` (dòng 1242-1243) | **Không xóa trắng `evaluation` và `simulation`** khỏi state output. Lưu trữ vào `parent_evaluation` để hàm routing `_route_after_research_decision` nhận diện được alpha Near-Pass và kích hoạt `optimize_agent`. | **P0 (Khẩn cấp)** |
| **REM-04** | `src/brain_research/graph/nodes/persistence_nodes.py` | `_route_after_persist` (dòng 444-476) | **Đảo thứ tự ưu tiên kiểm tra**: Đưa kiểm tra `decision_val` (`NEW_HYPOTHESIS`, `ABANDON`) lên trước `next_candidate_queued`. Khi đã có quyết định đổi giả thuyết, phải xả sạch queue cũ (`candidate_queue = []`). | **P1 (Cao)** |
| **REM-05** | `src/brain_research/graph/nodes/decision_nodes.py` | `_inner_research_decision_impl` (dòng 898-937) | **Củng cố Circuit Breaker**: Khi `attempts >= adaptive_ceiling`, dứt khoát chuyển sang `NEW_HYPOTHESIS`, xóa bỏ logic fallback sang `valid_queue` để tránh reset bộ đếm rollback lặp lại vô tận. | **P1 (Cao)** |
| **REM-06** | `src/brain_research/agents/alpha_agent.py` | `refine_with_strategic_directive` (dòng 1980-2030) | **Liên kết Finding Synthesis vào Prompt**: Tự động đưa các trường bị `FindingSynthesizer` khuyến nghị loại bỏ vào `all_excluded_fields` và cấm mô hình sử dụng lại biểu thức chứa trường này làm `target_candidate`. | **P1 (Cao)** |
| **REM-07** | `src/brain_research/agents/alpha_agent.py` | System Prompt của Modeler (dòng 2014) | **Cập nhật công thức tính Fitness**: Cung cấp rõ ràng logic sàn turnover $0.125$ của WorldQuant Brain để mô hình tập trung gia tăng tỷ suất sinh lời (Returns) thay vì chỉ chăm chăm giảm turnover. | **P2 (Trung bình)** |

---

## 7. KẾT LUẬN

Báo cáo kiểm toán này xác nhận rằng thất bại của **Run `run-2be99db1-8cb3-45d0-9488-810f03302de1`** không xuất phát từ việc thiếu hụt năng lực sinh biểu thức hay lỗi hạ tầng API WorldQuant Brain, mà xuất phát từ **3 lỗi kiến trúc nghiêm trọng trong logic điều phối luồng trạng thái (State-Flow Orchestration)**:
1. Bẫy nạp hàng đợi vô tận vô hiệu hóa bước chuyển giả thuyết mới.
2. Xóa trạng thái đánh giá làm tê liệt hoàn toàn nhánh tối ưu hóa Near-Pass (`optimize_agent`).
3. Ghi đè trạng thái phá vỡ cơ chế dừng mềm an toàn (`PAUSED`).

Việc khắc phục triệt để 7 hạng mục khuyến nghị trên là điều kiện tiên quyết để hệ thống WorldQuant Brain Research vận hành tự trị thực sự, hội tụ nhanh và nộp thành công các alpha đạt chuẩn chất lượng cao lên nền tảng WorldQuant Brain.
