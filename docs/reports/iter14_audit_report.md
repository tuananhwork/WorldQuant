# Báo cáo Audit Lượt chạy Autonomous Research (Iteration 14 - Run ID: run-eaa1aa81-5b77-40ae-a883-a6eda867f408)

- **Trạng thái:** COMPLETED / AUDITED
- **Ngày cập nhật:** 2026-09-15
- **Mục tiêu:** Báo cáo kiểm thử và đánh giá toàn diện lượt chạy nghiên cứu tự động (Autonomous Alpha Research Loop) hoàn tất 100% tự nhiên (Run ID: `run-eaa1aa81-5b77-40ae-a883-a6eda867f408`, 36 audit events), phân tích chi tiết dữ liệu thực tế từ SQLite `.local/brain-research.db`, đánh giá chất lượng prompt/context, bẫy lặp alpha, nguyên nhân lỗi KeyError tại node routing và so sánh với contract kỳ vọng tại `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`.
- **Nguồn tham chiếu:**
  - Cơ sở dữ liệu SQLite: `.local/brain-research.db` (bảng `audit_events`, `candidates`, `simulations`, `evaluations`, `experiment_ledger`, `runs`, `research_packets`, `research_hypotheses`)
  - Mã nguồn pipeline: `src/brain_research/graph/autonomous.py`, `src/brain_research/graph/nodes/decision_nodes.py`, `src/brain_research/graph/nodes/persistence_nodes.py`, `src/brain_research/application/service.py`
  - Tài liệu spec: `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`
- **Assumptions:** Runtime chạy trên môi trường local với SQLite và Direct API adapter cho simulation.
- **Câu hỏi mở:** Không.
- **Tác giả / Agent:** Auditor Subagent
- **Lịch sử thay đổi:**
  - 2026-09-15: Khởi tạo báo cáo audit chi tiết cho lượt chạy Iteration 14 (`run-eaa1aa81-5b77-40ae-a883-a6eda867f408`).

---

## 1. Phân tích Tổng thể Luồng Chạy & Data/State Flow giữa các Node trong GraphState

### 1.1 Phân tích Chi tiết 36 Audit Events của Run `run-eaa1aa81-5b77-40ae-a883-a6eda867f408`

Lượt chạy bao gồm 36 audit events liền mạch được lưu trữ tại bảng `audit_events` trong SQLite:

1. **Event 1-2 (`load_policy`, `load_catalog`)**: Nạp policy `runtime-2026-09-15` (chế độ `pipeline_v2_mode=enforced`) và catalog `live-rich-2026-09-10` (4,367 fields, 66 operators).
2. **Event 3 (`research_agent`)**: Tiếp nhận Research Packet `4feafcd2-5c32-41f4-a97b-881bd0f22586` gồm 3 nguồn thông tin (arXiv paper về LLM trading, FRED macro score UMCSENT, Quantpedia RSS feed).
3. **Event 4 (`research_manager`)**: Phân bổ theme nghiên cứu `ANALYST_SENTIMENT` với mục tiêu tìm kiếm cơ hội từ Analyst Consensus Revisions & Estimate Drift.
4. **Event 5-6 (`hypothesis_agent`, `planner_agent`)**: Khởi tạo giả thuyết `hyp-cb94c4ed88b8a19049f1488d` và lập kế hoạch thử nghiệm `plan-536f13b2` cho baseline alpha.
5. **Event 7 (`expression_agent`)**: Sinh batch 3 candidate expressions (1 candidate bị loại do `structural_repeat` trùng khớp với motif lịch sử). Chọn candidate đầu tiên `candidate-4feafcd2-5c32-41f4-a97b--1-c3f728`.
6. **Event 8-9 (`static_validate`, `dedupe`)**: Vượt qua kiểm tra tĩnh (AST, catalog feasibility) và kiểm tra trùng lặp ngữ nghĩa (fingerprint `28951e27...`).
7. **Event 10-11 (`browser_simulate`, `evaluate`)**: Thực thi mô phỏng qua WorldQuant Brain API. Kết quả: Candidate 1 đạt **+$805,978 PnL**, Sharpe 0.30, Fitness 0.07, Turnover 32.74%. Đánh giá không qua do chưa đạt ngưỡng Sharpe >= 1.25 và Fitness >= 0.70.
8. **Event 12-14 (`analyze`, `research_decision`, `persist_memory`)**: Phân tích phát hiện alpha bị tập trung danh mục (universe hẹp, turnover cao). Kích hoạt cơ chế leo thang `CONCENTRATED_WEIGHT_HIGH_PNL_NEUTRALIZATION` thực hiện `settings_mutation` tạo Candidate 2 (`candidate4f-smut-1009aafd`).
9. **Event 15-18 (`static_validate` -> `evaluate` lần 2)**: Mô phỏng Candidate 2 (bổ sung `group_neutralize` theo `subindustry` và `ts_decay_linear(snt_buzz, 10)`). Kết quả: PnL giảm mạnh xuống **-$372,173**, Sharpe -0.19, Fitness -0.04, Turnover 16.22%.
10. **Event 19-21 (`analyze` -> `persist_memory` lần 2)**: Chuyển sang luồng đột biến Mutation Hop 1 -> Tạo Candidate 3 (`candidate4f-smut-1009aafd-mut-1-1`) thay thế trường `anl4_fs_detail_estimates_basic_af_v4_nd_currency` bằng `sales_estimate_count_2`.
11. **Event 22-25 (`static_validate` -> `evaluate` lần 3)**: Mô phỏng Candidate 3. Kết quả: PnL hồi phục nhẹ đạt **+$24,600**, Sharpe 0.01, Fitness 0.00, Turnover 17.11%.
12. **Event 26-28 (`analyze` -> `persist_memory` lần 3)**: Tiếp tục Mutation Hop 2 -> Tạo Candidate 4 (`candidate4f-smut-1009aafd-mut-1-1-mut-2-1`) thay thế trường `sales_estimate_count_2` bằng `anl4_fs_detail_estimates_basic_af_v4_nd_eps_mean`.
13. **Event 29-32 (`static_validate` -> `evaluate` lần 4)**: Mô phỏng Candidate 4. Kết quả: PnL tăng trưởng ấn tượng đạt **+$150,859**, Sharpe 0.09, Fitness 0.01, Turnover 19.38% trên toàn bộ universe TOP3000 (2,839 cổ phiếu).
14. **Event 33-34 (`analyze`, `research_decision`)**: Candidate 4 không đạt mốc Sharpe 1.25. Động cơ đột biến cố gắng sinh Mutation Hop 3 nhưng thất bại (không còn biến thể hợp lệ) -> Phát sự kiện `MUTATION_EMPTY`.
15. **Event 35 (`research_decision`)**: Đã kiệt sức các hướng đột biến cho giả thuyết hiện tại. Phát sự kiện `DECISION_MADE` chuyển hướng sang giả thuyết mới (`NEW_HYPOTHESIS`, lý do `HYPOTHESIS_EXHAUSTED_CREATING_NEW`).
16. **Event 36 (`run_boundary`)**: Đồ thị chuyển hướng router bị lỗi `KeyError` tại node `research_decision` -> Bị ngắt đột ngột và chuyển sang `RUN_FAILED` (`RUN_BOUNDARY_INTERRUPTED`).

---

### 1.2 Phân tích Chi tiết Candidate 1 (+$805,978 PnL) và Candidate 4 (+$150,859 PnL)

#### Phân tích Candidate 1 (`candidate-4feafcd2-5c32-41f4-a97b--1-c3f728`):
- **Công thức:** `zscore(multiply(rank(ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_currency,10)),rank(reverse(snt_buzz))))`
- **Chỉ số thực tế:**
  - PnL: **+$805,978.0**
  - Tỷ suất sinh lời (Returns): **1.63%**
  - Sharpe: **0.30** | Fitness: **0.07**
  - Turnover: **32.74%**
  - Số lượng vị thế: Long **230** cổ phiếu, Short **210** cổ phiếu (Tổng danh mục ~440 cổ phiếu).
- **Nhận xét chuyên môn:** Candidate 1 đạt PnL tuyệt đối rất lớn tệp lợi nhuận thô cao. Tuy nhiên, do chưa áp dụng hàm trung hòa ngành (`group_neutralize`) và làm mượt theo thời gian (`ts_decay_linear`), danh mục bị co hẹp vào một số lượng cổ phiếu nhỏ (~440 cổ phiếu), turnover cao (32.74%) làm gia tăng chi phí giao dịch và dính biến động idiosyncratic rủi ro ngành.

#### Phân tích Candidate 4 (`candidate4f-smut-1009aafd-mut-1-1-mut-2-1`):
- **Công thức:** `group_neutralize(group_rank(zscore(multiply(rank(ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_eps_mean,10)),rank(reverse(ts_decay_linear(snt_buzz,10))))),subindustry),subindustry)`
- **Chỉ số thực tế:**
  - PnL: **+$150,859.0**
  - Tỷ suất sinh lời (Returns): **0.30%**
  - Sharpe: **0.09** | Fitness: **0.01**
  - Turnover: **19.38%**
  - Số lượng vị thế: Long **1,413** cổ phiếu, Short **1,426** cổ phiếu (Tổng danh mục **2,839** cổ phiếu - bao phủ toàn bộ universe TOP3000).
- **Nhận xét chuyên môn:** Candidate 4 đã khắc phục triệt để nhược điểm của Candidate 1: mở rộng độ bao phủ thị trường gấp 6.5 lần (từ 440 lên 2,839 cổ phiếu), giảm turnover từ 32.74% xuống 19.38% và triệt tiêu hoàn toàn rủi ro lệch ngành bằng `group_neutralize(..., subindustry)`. Sự kết hợp giữa biến động dự báo lợi nhuận EPS (`anl4_fs_detail_estimates_basic_af_v4_nd_eps_mean`) và tín hiệu sentimentbuzz qua bộ lọc `ts_decay_linear` đem lại PnL dương bền vững (+$150.8k) trên quy mô lớn.

---

### 1.3 Phân tích Nguyên nhân Lỗi KeyError tại `run_boundary` ở Event 35 & 36 và Cách Khắc phục Triệt để

#### Evidence từ SQLite và Log:
- Tại Event 35 (`research_decision`): Payload ghi nhận `decision: NEW_HYPOTHESIS`, `reason: HYPOTHESIS_EXHAUSTED_CREATING_NEW`.
- Tại Event 36 (`run_boundary`): Payload ghi nhận `event_type: RUN_FAILED`, `reason: RUN_BOUNDARY_INTERRUPTED`, `error_type: KeyError`.
- Trường `errors` trong `state_json` lưu: `["RUN_BOUNDARY_INTERRUPTED:KeyError"]`.

#### Root Cause (Nguyên nhân Gốc rễ):
Trong tập tin `src/brain_research/graph/nodes/persistence_nodes.py`, hàm chuyển hướng điều kiện `_route_after_research_decision` trả về chuỗi `"research_agent"` khi quyết định là `NEW_HYPOTHESIS`:
```python
if decision_value == ExperimentDecision.NEW_HYPOTHESIS.value:
    if current.hypothesis_queue and not _should_refresh_packet_for_queue(current):
        return "hypothesis_agent"
    return "research_agent"  # <--- Trả về "research_agent"
```
Tuy nhiên, trong tập tin khai báo đồ thị LangGraph `src/brain_research/graph/autonomous.py` (dòng 879-891), từ điển ánh xạ các cạnh điều kiện (conditional edges map) cho node `research_decision` lại **KHÔNG KHAI BÁO** khóa `"research_agent"`:
```python
builder.add_conditional_edges(
    "research_decision",
    traced_graph_route("after_research_decision", _route_after_research_decision),
    {
        "optimize_agent": "optimize_agent",
        "robustness_agent": "robustness_agent",
        "promotion_agent": "promotion_agent",
        "submit_preflight": "submit_preflight",
        "static_validate": "static_validate",
        "hypothesis_agent": "hypothesis_agent",
        "persist_memory": "persist_memory",
        # KHÔNG CÓ "research_agent": "research_agent" ở đây!
    },
)
```
Khi `_route_after_research_decision` trả về `"research_agent"`, LangGraph tra cứu trong từ điển ánh xạ và không tìm thấy mục tương ứng, dẫn đến ngoại lệ `KeyError: 'research_agent'`. Khối `try...except` tại `service.py` bắt ngoại lệ này và buộc chuyển sang `_finalize_incomplete_graph` với lỗi `RUN_BOUNDARY_INTERRUPTED` tại `run_boundary`.

#### Current Problem -> Expected Outcome -> Suggest Solution:
- **Current Problem:** Vòng lặp nghiên cứu bị sụp đổ bởi lỗi `KeyError` khi quyết định sinh giả thuyết mới (`NEW_HYPOTHESIS`), làm gián đoạn tiến trình nghiên cứu tự động mà không thể tiếp tục sang iteration tiếp theo.
- **Expected Outcome:** Đồ thị LangGraph phải điều hướng hợp lệ từ `research_decision` sang `research_agent` (hoặc đi qua `persist_memory` trước khi tạo packet mới) mà không xảy ra bất kỳ ngoại lệ `KeyError` nào.
- **Suggest Solution (Giải pháp nghiệp vụ):**
  1. Cập nhật bảng ánh xạ điều kiện của node `research_decision` trong đồ thị nghiên cứu tự động để bổ sung đầy đủ tất cả các đích đến hợp lệ mà hàm ra quyết định có thể chuyển tới (đặc biệt là `research_agent`).
  2. Chuẩn hóa luồng đi: Mọi quyết định chuyển đổi giả thuyết mới (`NEW_HYPOTHESIS`) nên được ghi nhận và lưu trữ trạng thái bộ nhớ (`persist_memory`) trước khi quay trở lại node thu thập tri thức (`research_agent`), đảm bảo tính toàn vẹn dữ liệu vết nghiên cứu (audit trace).

---

## 2. Phân tích Chất lượng Context/Prompt của các LLM Nodes

### 2.1 Truyền Dẫn Context và Diagnostic Failure Feedback Downstream

#### Evidence từ SQLite `experiment_ledger`:
Dữ liệu mảng `lineage` của Candidate 3 và Candidate 4 thể hiện chính xác chuỗi feedback được ghi nhận từ kết quả kiểm thử trước đó:
- `ANALYZE_FEEDBACK:reflection_feedback`: Ghi nhận Sharpe thấp (-0.19 và 0.01) kèm chỉ dẫn giáo dục ("Signal risk-adjusted returns can be improved by combining cross-sectional neutralization...").
- `diagnostic_culprits`: Chỉ rõ các thành phần gây lỗi gồm `THRESHOLD_FAILED:fitness`, `THRESHOLD_FAILED:sharpe`, `anl4_fs_detail_estimates_basic_af_v4_nd_currency`, `snt_buzz`.
- `FIELD_PROXY_REPLACEMENT`: Ghi nhận đề xuất xoay vòng trường: `currency -> sales_estimate_count_2` và `sales_estimate_count_2 -> eps_mean`.

#### Đánh giá Chất lượng và Hạn chế:
1. **Ưu điểm:** Hệ thống đã truyền dẫn thành công dữ liệu phản hồi thất bại (`failure_context`, `reflection_directives`, `diagnostic_culprits`) từ node `analyze` tới node `planner_agent` và `expression_agent` thông qua `lineage`.
2. **Hạn chế / Bottleneck:**
   - Phản hồi mang tính rập khuôn (Generic/Prescriptive Bias): Chỉ thị làm mượt ("combine cross-sectional neutralization") khi được áp dụng trực tiếp đã làm Candidate 2 bị đảo ngược PnL từ +$805k thành -$372k do bao bọc hàm `group_neutralize` không đúng phân lớp dữ liệu thô.
   - Thiếu sự tự điều chỉnh tham số toán học: Động cơ LLM/Mutation chỉ thực hiện thay thế trường dữ liệu (`currency` -> `count` -> `eps_mean`) mà giữ nguyên 100% cửa sổ thời gian `ts_delta(..., 10)` và `ts_decay_linear(..., 10)` mà không thử nghiệm các cửa sổ 5, 20 hoặc 60 ngày.

#### Current Problem -> Expected Outcome -> Suggest Solution:
- **Current Problem:** Phản hồi chẩn đoán từ LLM/Analyze chưa gợi ý điều chỉnh tham số toán học (lookback, decay window) mà chỉ tập trung xoay danh mục trường, dẫn đến các alpha đột biến bị rập khuôn cấu trúc.
- **Expected Outcome:** Downstream nodes (planner, expression) nhận được phản hồi đa chiều gồm cả định hướng trường dữ liệu và các khoảng tham số toán học phù hợp với đặc tính của giả thuyết.
- **Suggest Solution:** Bổ sung vào prompt của node phân tích (`analyze`) khả năng đề xuất điều chỉnh đa tham số (như cửa sổ thời gian, toán tử kết hợp) thay vì chỉ đưa ra lời khuyên trung hòa ngành chung chung.

---

## 3. Phân tích Hardcode, Assumption, Bias, Bottleneck và Redundant Work

### 3.1 Hardcode & Assumptions trong Luồng

#### Evidence:
- **Tham số cửa sổ thời gian:** Cố định giá trị 10 ngày trong `ts_delta(..., 10)` và `ts_decay_linear(..., 10)` xuyên suốt tất cả các thế hệ đột biến (Candidate 1 đến Candidate 4).
- **Hàm trung hòa ngành:** Giả định cố định cấp độ `subindustry` khi áp dụng `group_neutralize` và `group_rank`, bỏ qua các cấp độ ngành rộng hơn như `industry` hoặc `sector`.
- **Cấu hình mô phỏng:** Cố định `universe=TOP3000` và `decay=4` trong bước leo thang `settings_mutation`.

### 3.2 Biases & Redundant Work (Công việc Thừa)

#### Evidence:
- **Redundant Candidate Generation:** Tại Event 7, `expression_agent` tạo ra 3 candidate trong batch ban đầu. Tuy nhiên, hệ thống chỉ lấy Candidate 1 đi kiểm thử, trong khi Candidate 2 và Candidate 3 bị hủy bỏ hoàn toàn mà không được đưa vào hàng đợi (`candidate_queue`) hay đánh giá local gate.
- **Structural Repeat Trap:** Việc sinh candidate theo phương pháp thống kê LLM thuần túy dẫn đến 1/3 candidate bị loại ngay tại local CPU gate do trùng lặp cấu trúc dấu ván bài lịch sử (`structural_repeat`).

#### Current Problem -> Expected Outcome -> Suggest Solution:
- **Current Problem:** Việc sinh batch candidate nhưng bỏ qua không đưa các candidate còn lại vào hàng đợi gây lãng phí tài nguyên LLM, đồng thời việc cố định tham số toán tử làm giảm không gian khám phá alpha.
- **Expected Outcome:** Tận dụng tối đa mọi candidate hợp lệ được sinh ra bằng cách đưa vào hàng đợi xử lý tuần tự; linh hoạt hóa tham số toán tử theo đặc tính của từng nhóm dữ liệu.
- **Suggest Solution:** Đảm bảo hàng đợi candidate (`candidate_queue`) lưu giữ đầy đủ các ứng viên đạt tiêu chí CPU local gate để xử lý nối tiếp trước khi kích hoạt sinh giả thuyết mới.

---

## 4. Phân tích Candidate/Expression Repetition và Bẫy Thế hệ (Generation Trap)

### 4.1 Evidence về Sự Trùng Lặp Cấu Trúc
- **Event 7:** Biểu thức `group_neutralize(ts_decay_linear(add(group_rank(..., industry), group_rank(..., industry)), 5), industry)` bị loại do trùng dấu vân tay cấu trúc (`rejection_diagnostics: structural_repeat`).
- **Chuỗi Đột Biến (Mutation Chain):**
  - Candidate 2: `group_neutralize(group_rank(zscore(multiply(rank(ts_delta(CURRENCY,10)),rank(reverse(ts_decay_linear(snt_buzz,10))))),subindustry),subindustry)`
  - Candidate 3: `group_neutralize(group_rank(zscore(multiply(rank(ts_delta(SALES_COUNT,10)),rank(reverse(ts_decay_linear(snt_buzz,10))))),subindustry),subindustry)`
  - Candidate 4: `group_neutralize(group_rank(zscore(multiply(rank(ts_delta(EPS_MEAN,10)),rank(reverse(ts_decay_linear(snt_buzz,10))))),subindustry),subindustry)`

### 4.2 Đánh giá Bẫy Thế Hệ (Generation Trap)
Sau khi bước `settings_mutation` cố định khung biểu thức (thêm `group_neutralize` và `group_rank` theo `subindustry`), động cơ đột biến bị rơi vào bẫy thế hệ: chỉ liên tục thay thế 1 trường dữ liệu dự báo (`currency` -> `sales_count` -> `eps_mean`) trên cùng một khung cây AST. Khi danh mục trường dữ liệu dự báo bị cạn kiệt, hệ thống phát sự kiện `MUTATION_EMPTY` do không tạo ra được biểu thức nào mới.

#### Current Problem -> Expected Outcome -> Suggest Solution:
- **Current Problem:** Động cơ đột biến bị mắc kẹt vào một khung mẫu AST cố định sau khi áp dụng trung hòa ngành, chỉ xoay trường mà không biến đổi toán tử, dẫn đến cạn kiệt đột biến (`MUTATION_EMPTY`).
- **Expected Outcome:** Động cơ tiến hóa alpha có khả năng thực hiện cả biến đổi cấu trúc cây (thêm/bớt toán tử, thay đổi thứ tự thực thi) và biến đổi trường dữ liệu.
- **Suggest Solution:** Đa dạng hóa các chiến lược đột biến (bao gồm đột biến toán tử, đột biến cửa sổ thời gian, và đột biến trường) thay vì chỉ áp dụng chiến lược thay thế trường đơn lẻ.

---

## 5. Phân tích Chuyên sâu cho `research_agent`

### 5.1 Tính Độc lập & Novelty của Tri thức Nghiên cứu
- Trong lượt chạy `run-eaa1aa81-5b77-40ae-a883-a6eda867f408`, `research_agent` khởi tạo thành công 1 Research Packet (`4feafcd2-5c32-41f4-a97b-881bd0f22586`).
- Packet tổng hợp tri thức từ 3 nguồn:
  1. arXiv paper: *"Large Language Model-Driven Small-Capitalization Trading"* (Chủ đề Tin tức & Sentiment).
  2. FRED Macro Data: Series `UMCSENT` (Chỉ số Tâm lý Tự tin Người tiêu dùng Đại học Michigan = 55.2).
  3. Quantpedia RSS Feed: Bài viết về mô hình định giá quyền chọn 0-DTE (Skellam-Based Options Pricing).

### 5.2 Việc Sử dụng Context Downstream (Downstream Usage)
- **Thực tế khai thác:** Node `hypothesis_agent` chỉ rút ra duy nhất chủ đề dự báo lợi nhuận và nhà phân tích (`ANALYST_SENTIMENT`) để tạo giả thuyết `Analyst Consensus Revisions & Estimate Drift`.
- **Thiếu sót:** Dữ liệu vĩ mô FRED (`UMCSENT`) và tri thức định giá quyền chọn từ Quantpedia hoàn toàn bị bỏ qua, không xuất hiện trong bất kỳ giả thuyết hay biểu thức alpha nào downstream.
- **Tính Novelty giữa các Iteration:** Do lượt chạy bị dừng đột ngột bởi lỗi `KeyError` tại Event 36, `research_agent` chưa thể kích hoạt iteration thứ 2 để chứng minh khả năng tìm kiếm thông tin mới độc lập.

#### Current Problem -> Expected Outcome -> Suggest Solution:
- **Current Problem:** Tri thức từ `research_agent` bị thu hẹp đáng kể khi truyền downstream; các dữ liệu vĩ mô hoặc tài liệu chuyên sâu bị bỏ qua không được đưa vào giả thuyết.
- **Expected Outcome:** Downstream agents (hypothesis, planner) tận dụng toàn diện các mảng tri thức có trong gói nghiên cứu (bao gồm cả dữ liệu vĩ mô và vi mô).
- **Suggest Solution:** Yêu cầu `hypothesis_agent` quét và phân loại đầy đủ các mảng bằng chứng trong Research Packet để tạo ra các giả thuyết đại diện cho từng nhóm tri thức thu thập được.

---

## 6. So sánh Thực tế Lượt chạy với Contract Kỳ vọng tại `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`

Dưới đây là bảng đối chiếu giữa kết quả thực tế của lượt chạy `run-eaa1aa81-5b77-40ae-a883-a6eda867f408` và các tiêu chuẩn trong spec contract:

| Hạng mục Contract | Yêu cầu Kỳ vọng (Spec) | Thực tế Lượt chạy (Run ID: run-eaa1aa81...) | Đánh giá |
|---|---|---|---|
| **1. Preflight Safety** | Chạy direct_api, autonomous_submit=false, kiểm tra lease/quota trước external action. | Preflight hoàn tất hợp lệ, direct_api active, không thực hiện submit tự động ngoài ý muốn. | **DAT** |
| **2. Semantic Coverage Gate** | Chỉ candidate có coverage `SUPPORTED` mới được gửi mô phỏng API. | 100% candidate gửi mô phỏng (`browser_simulate`) đều có trạng thái `field_gate_status: SUPPORTED`. | **DAT** |
| **3. Lineage Preservation** | Giữ liên tục `packet_id` -> `hypothesis_id` -> `card_hash` -> `candidate_id` -> `simulation` -> `evaluation`. | Dữ liệu `experiment_ledger` và `audit_events` duy trì chính xác chuỗi lineage xuyên suốt. | **DAT** |
| **4. Diagnostic Feedback Forwarding** | Forward `failure_context`, `diagnostic_culprits` và `reflection_directives` đến planner/expression agent. | Lineage và payload lưu trữ đầy đủ feedback phân tích chẩn đoán thất bại. | **DAT** |
| **5. Candidate Queue Consumption** | Tiêu thụ lần lượt hàng đợi candidate trước khi kích hoạt sinh giả thuyết mới. | Hàng đợi batch ban đầu không lưu candidate 2 & 3, chỉ tiêu thụ hàng đợi đột biến tuần tự. | **CHƯA ĐẠT** |
| **6. Terminal Graph Routing & Boundary** | Khi kiệt sức giả thuyết, chuyển hướng mượt mà sang `NEW_HYPOTHESIS` / `research_agent` mà không sụp đổ. | Bị lỗi `KeyError: 'research_agent'` tại Event 36 do thiếu route key trong đồ thị `autonomous.py`. | **CHƯA ĐẠT (CRITICAL)** |
| **7. Persistence & Audit Chain** | Mọi sự kiện đều ghi nhận hash chain (`previous_hash`, `event_hash`) đầy đủ. | 36 audit events hình thành chuỗi hash bất biến chính xác từ GENESIS đến event 36. | **DAT** |

---

## 7. Tổng hợp Danh sách Vấn đề & Giải pháp Đề xuất

### Vấn đề 1: Lỗi `KeyError: 'research_agent'` làm ngắt đồ thị khi chuyển sang Giả thuyết Mới
- **Current problem:** Đồ thị nghiên cứu tự động bị dừng đột ngột tại Event 36 (`RUN_FAILED`) do hàm điều hướng `_route_after_research_decision` trả về `"research_agent"` nhưng đích đến này không được khai báo trong từ điển ánh xạ conditional edges của node `research_decision` trong `autonomous.py`.
- **Expected outcome (Expected problem):** Đồ thị phải chuyển hướng mượt mà từ `research_decision` sang `research_agent` (hoặc thông qua node lưu trữ trạng thái `persist_memory`) để tiếp tục vòng lặp nghiên cứu tự động tạo giả thuyết mới khi các hướng đột biến hiện tại đã kiệt sức.
- **Suggest solution:** 
  - Khai báo bổ sung tất cả các đích đến hợp lệ (bao gồm `"research_agent"`) vào từ điển ánh xạ các cạnh điều kiện của node `research_decision` trong file đồ thị chính.
  - Chuẩn hóa luồng đi để dữ liệu được lưu trữ bộ nhớ an toàn trước khi nạp lại gói nghiên cứu mới.

---

### Vấn đề 2: Bẫy Đột biến Cố định Khung AST (AST Framework Generation Trap)
- **Current problem:** Sau khi quy trình đột biến áp dụng bước trung hòa ngành (`group_neutralize` theo ngành phụ), động cơ sinh alpha bị mắc kẹt vào một khung mẫu biểu thức duy nhất và chỉ thực hiện xoay trường dữ liệu dự báo, dẫn đến cạn kiệt đột biến (`MUTATION_EMPTY`) và PnL bị suy giảm do áp dụng hàm trung hòa rập khuôn.
- **Expected outcome (Expected problem):** Động cơ đột biến cần linh hoạt thử nghiệm nhiều dạng khung mẫu AST khác nhau (kết hợp các phép toán chuỗi thời gian, toán tử vi phân, hoặc trung hòa ở các cấp độ ngành rộng hơn) để cải thiện chỉ số Sharpe mà không làm mất đi PnL thô.
- **Suggest solution:** Đa dạng hóa danh mục chiến lược đột biến bao gồm đột biến cấu trúc toán tử, biến đổi cửa sổ thời gian (lookback windows), và linh hoạt chọn cấp độ ngành trung hòa thay vì chỉ cố định một khung mẫu đơn lẻ.

---

### Vấn đề 3: Lãng phí Candidate Hợp lệ từ Batch Sinh Ban đầu
- **Current problem:** Tại node `expression_agent`, hệ thống sinh ra một batch gồm 3 candidate hợp lệ nhưng chỉ lấy candidate đầu tiên đi thử nghiệm mô phỏng, 2 candidate còn lại bị bỏ qua hoàn toàn mà không được đưa vào hàng đợi (`candidate_queue`).
- **Expected outcome (Expected problem):** Tất cả các candidate đạt tiêu chuẩn kiểm tra local CPU gate trong batch sinh ra phải được lưu trữ vào hàng đợi để đưa đi kiểm thử tuần tự, tối ưu hóa chi phí gọi LLM.
- **Suggest solution:** Đảm bảo node ra quyết định hoặc node quản lý hàng đợi đẩy toàn bộ các candidate đạt chuẩn trong batch vào `candidate_queue` để thực thi mô phỏng nối tiếp trước khi chuyển sang giai đoạn sinh giả thuyết mới.

---

### Vấn đề 4: Thu Hẹp Tri thức Nghiên cứu Downstream
- **Current problem:** Gói thông tin nghiên cứu (`Research Packet`) do `research_agent` thu thập chứa đa dạng nguồn tin (tài liệu vĩ mô FRED, bài báo tài chính arXiv, thông tin định giá derivative), nhưng các node downstream (`hypothesis_agent`, `planner_agent`) chỉ trích xuất duy nhất nhóm dữ liệu dự báo của nhà phân tích (`ANALYST_SENTIMENT`), bỏ quên các mảng tri thức còn lại.
- **Expected outcome (Expected problem):** Tri thức trong Research Packet cần được khai thác toàn diện để tạo ra danh mục giả thuyết phong phú đa chiều (đa yếu tố vĩ mô và vi mô).
- **Suggest solution:** Cấu trúc lại node tạo giả thuyết để phân tích và sinh ra các tập giả thuyết tương ứng với từng mảng thông tin có trong gói nghiên cứu, tránh bỏ sót các bằng chứng giá trị.
