# BÁO CÁO KIỂM TOÁN KIẾN TRÚC & LOGIC ĐIỀU PHỐI WORKFLOW (WORKFLOW LOGIC AUDIT REPORT)
**Mã Trace Langfuse:** `worldquant:autonomous_run: b427fbba0a62cd53c272fd46ed39ac66`  
**Run ID:** `run-92fa725b-9783-489b-b2a2-d16e714e282e`  
**Cơ sở Dữ liệu Kiểm toán:** `.local/brain-research.db` và `.local/checkpoints.sqlite`  
**Đơn vị thực hiện:** Subagent 1 - Workflow Logic Auditor

---

## 1. TỔNG QUAN ĐIỀU HÀNH (EXECUTIVE SUMMARY)

Hệ thống nghiên cứu alpha tự trị WorldQuant Brain vận hành theo mô hình đồ thị trạng thái khép kín (closed-loop state graph) điều phối bởi LangGraph, tích hợp persistence trên SQLite/PostgreSQL và truy vết Langfuse. 

Đợt thực thi kiểm toán mang Trace ID `b427fbba0a62cd53c272fd46ed39ac66` (Run ID: `run-92fa725b-9783-489b-b2a2-d16e714e282e`) được khởi chạy vào lúc **2026-09-22 09:36:30 UTC** và dừng lại ở trạng thái **`BLOCKED`** vào lúc **2026-09-22 10:36:52 UTC** (tổng thời gian thực thi: 1 giờ 22 giây).

### Tóm tắt số liệu hoạt động của Run:
- **Số Iteration thực thi:** 16 iterations.
- **Số ứng viên Alpha sinh ra:** 62 candidates (toàn bộ hợp lệ về cú pháp AST và tính duy nhất AST Fingerprint).
- **Số Simulation thực hiện trên WorldQuant Brain API:** 58 lượt mô phỏng thực tế (`execution_mode: REAL`).
- **Chất lượng Alpha vượt trội:** 12 ứng viên alpha đạt **Sharpe $\ge 1.20$**. Trong đó, đỉnh cao hiệu năng đạt được tại Iteration 10 với `candidatepk-refine-ed49154e` (Sharpe **1.32**, Fitness **0.86**, Turnover **5.56%**, Drawdown **4.8%**, PnL **+$2,597,808 USD**) và Iteration 9 với `candidatepk-refine-20479df9` (Sharpe **1.32**, Fitness **0.84**).
- **Kết quả cuối cùng:** Run bị chuyển sang trạng thái **`BLOCKED`** tại Iteration 16 trước khi gửi mô phỏng giả thuyết mới.

### Nguyên nhân cốt lõi khiến Run bị `BLOCKED` (Root Cause):
Quá trình chuyển tiếp giả thuyết mới tại Iteration 16 gặp lỗi logic **bất đồng bộ hợp đồng cấp phát (Allocation Contract Desynchronization)**. Cụ thể:
1. Sau khi chuỗi tinh chỉnh (refinement) chạm giới hạn 3 lần rollback về đỉnh (`PEAK_ROLLBACK_CIRCUIT_BREAKER_TRIGGERED`), hệ thống chuyển sang `NEW_HYPOTHESIS`.
2. Node `hypothesis_agent` lấy một giả thuyết từ hàng đợi (`hyp-7d237d68b6ce6380142bef0b` về *Intermarket Macro Shifts*) và đồng bộ các keyword vĩ mô vào `allocation_contract`.
3. Node `planner_agent` phát hiện catalog cổ phiếu US không hỗ trợ dữ liệu Macro/Cross-Asset ($>50\%$ intents bị thiếu), nên kích hoạt cơ chế tự phục hồi `_pop_next_supported_hypothesis` để lấy tiếp giả thuyết hợp lệ `hyp-0f58fcf332f2100bf2e45c3a` (*Downside Volatility Asymmetry / Options*).
4. **Lỗi logic nghiêm trọng:** Hàm `_pop_next_supported_hypothesis` cập nhật `current_hypothesis`, `hypothesis_card`, và `research_packet` nhưng **quên không đồng bộ lại `allocation_contract`**.
5. Khi đến node `browser_simulate`, hàm kiểm tra hợp đồng `_allocation_contract_mismatches` phát hiện `allocation_contract` (đang giữ keyword vĩ mô) không khớp với `hypothesis` và `card` (về Options/Volatility). Cơ chế bảo vệ kích hoạt trạng thái **fail-closed**, khóa run thành `BLOCKED` vĩnh viễn.

---

## 2. TÁI HIỆN TIẾN TRÌNH THỰC THI (TRACE RECONSTRUCTION)

### 2.1. Phân rã dòng thời gian theo Iteration

| Iteration | Thời gian (UTC) | Trạng thái | Candidates sinh ra | Best Sharpe | Best Fitness | Best Turnover | Quyết định nghiên cứu (Decision) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Iter 1** | 09:36:30 - 09:39:41 | `RUNNING` | 3 candidates gốc (`pkt-83e847319056`) | -0.45 | -0.18 | 9.09% | `DEEP_REFINE` (Khởi động vòng lặp tối ưu Cash Flow Quality) |
| **Iter 2** | 09:39:41 - 09:43:44 | `RUNNING` | 4 refinements | +0.50 | +0.18 | 4.78% | `DEEP_REFINE` (Đảo chiều PnL dương, khử nhiễu ngành) |
| **Iter 3** | 09:43:44 - 09:47:34 | `RUNNING` | 4 refinements | +0.54 | +0.25 | 5.93% | `DEEP_REFINE` (Tăng cường phân rã accrual/sales) |
| **Iter 4** | 09:47:34 - 09:51:34 | `RUNNING` | 4 refinements | +0.28 | +0.08 | 6.28% | `DEEP_REFINE` (Thử nghiệm toán tử zscore dài hạn) |
| **Iter 5** | 09:51:34 - 09:57:52 | `RUNNING` | 4 refinements | +0.73 | +0.38 | 6.58% | `DEEP_REFINE` (Bắt đầu vượt mốc Sharpe 0.70) |
| **Iter 6** | 09:57:52 - 10:02:15 | `RUNNING` | 4 refinements | +0.06 | +0.01 | 7.26% | `DEEP_REFINE` (Dao động cục bộ do biến thể phép trừ) |
| **Iter 7** | 10:02:15 - 10:05:22 | `RUNNING` | 3 refinements | +0.87 | +0.44 | 6.55% | `DEEP_REFINE` (Áp dụng tích số group_rank x adv20) |
| **Iter 8** | 10:05:22 - 10:09:20 | `RUNNING` | 4 refinements | +0.59 | +0.27 | 8.24% | `DEEP_REFINE` (Mở rộng cửa sổ trễ ts_decay_linear) |
| **Iter 9** | 10:09:20 - 10:12:59 | `RUNNING` | 4 refinements | **1.32** | **0.84** | 5.63% | `DEEP_REFINE` (`candidatepk-refine-20479df9` vượt ngưỡng Sharpe) |
| **Iter 10** | 10:12:59 - 10:16:40 | `RUNNING` | 4 refinements | **1.32** | **0.86** | 5.56% | `DEEP_REFINE` (`candidatepk-refine-ed49154e` đạt PnL $2.59M) |
| **Iter 11** | 10:16:40 - 10:20:30 | `RUNNING` | 4 refinements | **1.31** | **0.85** | 6.35% | `DEEP_REFINE` (Kiểm định tính bền vững tham số lùi) |
| **Iter 12** | 10:20:30 - 10:24:16 | `RUNNING` | 4 refinements | 1.16 | 0.70 | 5.07% | `DEEP_REFINE` (Thử nghiệm biến thể số mũ signed_power) |
| **Iter 13** | 10:24:16 - 10:27:52 | `RUNNING` | 4 refinements | **1.30** | **0.85** | 5.66% | `DEEP_REFINE` (`candidatepk-refine-128f0ec9` đạt Sharpe 1.30) |
| **Iter 14** | 10:27:52 - 10:32:02 | `RUNNING` | 4 refinements | **1.30** | **0.84** | 6.72% | `DEEP_REFINE` (`candidatepk-refine-b6616ed5` đạt Sharpe 1.30) |
| **Iter 15** | 10:32:02 - 10:36:06 | `RUNNING` | 4 refinements | 0.18 | 0.05 | 4.27% | `NEW_HYPOTHESIS` (Kích hoạt Circuit Breaker sau 3 lần rollback) |
| **Iter 16** | 10:36:06 - 10:36:52 | **`BLOCKED`** | 4 candidates (`pkt-40f70a8f5951`) | N/A | N/A | N/A | `ALLOCATION_CONTRACT_BLOCKED` (Chặn trước Simulation) |

---

### 2.2. Chi tiết các Alpha xuất sắc nhất đạt được trong Run

Các công thức Alpha xuất sắc nhất được tìm thấy và xác thực trên API WorldQuant Brain:
1. **`candidatepk-refine-ed49154e`** (Iteration 10, Simulation `3hp7Mc3Pt4ztaK5bUIxAyyH`, Alpha ID `xA3kmdxN`):
   ```python
   group_neutralize(
       signed_power(
           multiply(
               group_rank(
                   multiply(
                       group_rank(ts_decay_linear(ts_zscore(actual_cashflow_per_share_value_quarterly, 252), 20), subindustry),
                       group_rank(ts_decay_linear(subtract(actual_cashflow_per_share_value_quarterly, actual_eps_value_quarterly), 20), subindustry)
                   ),
                   subindustry
               ),
               group_rank(adv20, subindustry)
           ),
           1.35
       ),
       subindustry
   )
   ```
   - **Chỉ số:** Sharpe = **1.32**, Fitness = **0.86**, Turnover = **5.56%**, Annualized Returns = **5.25%**, Max Drawdown = **4.80%**, PnL = **$2,597,808**.
   - **WorldQuant Checks:** `LOW_SHARPE: PASS`, `LOW_TURNOVER: PASS`, `HIGH_TURNOVER: PASS`, `CONCENTRATED_WEIGHT: PASS`, `LOW_SUB_UNIVERSE_SHARPE: PASS (1.04)`, `LOW_FITNESS: FAIL (limit: 1.0, value: 0.86)`.

2. **`candidatepk-refine-20479df9`** (Iteration 9):
   ```python
   group_neutralize(
       multiply(
           group_rank(
               multiply(
                   group_rank(ts_decay_linear(ts_zscore(actual_cashflow_per_share_value_quarterly, 252), 10), subindustry),
                   group_rank(ts_decay_linear(subtract(actual_cashflow_per_share_value_quarterly, actual_eps_value_quarterly), 10), subindustry)
               ),
               subindustry
           ),
           group_rank(adv20, subindustry)
       ),
       subindustry
   )
   ```
   - **Chỉ số:** Sharpe = **1.32**, Fitness = **0.84**, Turnover = **5.63%**, PnL = **$2,518,507**.

---

## 3. DANH MỤC PHÁT HIỆN CHI TIẾT (DETAILED FINDINGS BY SEVERITY)

### 🔴 MỨC ĐỘ NGHIÊM TRỌNG (CRITICAL SEVERITY)

#### 1. FINDING-CRIT-01: Bất đồng bộ Allocation Contract khi Recovery từ Hypothesis Queue (`_pop_next_supported_hypothesis`)
- **Tập tin liên quan:** `src/brain_research/graph/nodes/planning_nodes.py` (dòng 80–180), `src/brain_research/graph/nodes/hypothesis_contract.py` (dòng 35–70, 110–180).
- **Mô tả chi tiết:**
  - Trong `hypothesis_agent`, khi giả thuyết vĩ mô `hyp-7d237d68b6ce6380142bef0b` được pop từ hàng đợi, hàm `_sync_allocation_contract_with_hypothesis` gán `target_keywords = ['cross_asset', 'intermarket', 'macro_shift', 'regime', 'sector_rotation']` vào `allocation_contract`.
  - Đến node `planner_agent`, Intent Mapper xác định $>50\%$ intents của giả thuyết vĩ mô không thể ánh xạ sang catalog cổ phiếu Mỹ (`is_unsupported = True`).
  - `planner_agent` thực hiện thu hồi giả thuyết hỏng bằng hàm `_pop_next_supported_hypothesis` để lấy `hyp-0f58fcf332f2100bf2e45c3a` (Options / Volatility).
  - **Lỗi logic:** Hàm `_pop_next_supported_hypothesis` chỉ cập nhật `current_hypothesis`, `hypothesis_card`, `research_packet` mà **không gọi `_sync_allocation_contract_with_hypothesis`**.
  - `state["allocation_contract"]` vẫn giữ nguyên danh sách từ khóa `macro_shift, intermarket...`.
  - Tại `browser_simulate`, hàm `_allocation_contract_mismatches` so sánh `expected_keywords` từ `allocation_contract` với `hypothesis.target_field_keywords` và `packet.target_field_keywords` (lúc này là `implied_volatility_put_30, implied_volatility_call_30...`), phát hiện lệch hoàn toàn.
  - Kết quả: Bắn ra 3 lỗi vi phạm contract:
    - `ALLOCATION_CONTRACT_CARD_CATEGORIES_MISSING:model`
    - `ALLOCATION_CONTRACT_HYPOTHESIS_KEYWORDS_MISSING:cross_asset,intermarket,macro_shift,regime,sector_rotation`
    - `ALLOCATION_CONTRACT_PACKET_KEYWORDS_MISSING:cross_asset,intermarket,macro_shift,regime,sector_rotation`
    và chuyển run sang `BLOCKED` ngay lập tức.

#### 2. FINDING-CRIT-02: Mâu thuẫn Ngưỡng Đánh giá Policy Nội bộ (Fitness 0.70) và Check Live Platform WQ Brain (Fitness Limit 1.0)
- **Tập tin liên quan:** `src/brain_research/application/service.py` (dòng 700: `EvaluationPolicy(min_fitness=0.70, enforce_wq_checks=True)`), `src/brain_research/agents/evaluation_agent.py`.
- **Mô tả chi tiết:**
  - Cấu hình `EvaluationPolicy` tại `service.py` đặt ngưỡng tối thiểu `min_fitness = 0.70`.
  - Tuy nhiên, cờ `enforce_wq_checks = True` buộc hệ thống phải tuân thủ nghiêm ngặt kết quả kiểm tra do WorldQuant Brain API trả về.
  - Trên nền tảng WorldQuant Brain thực tế cho thiết lập `USA / TOP3000 / delay 1`, check `LOW_FITNESS` có giới hạn chuẩn là `limit: 1.0`.
  - Khi alpha `candidatepk-refine-ed49154e` đạt Fitness **0.86** (vượt xa ngưỡng 0.70 của hệ thống), Brain API trả về `{"name": "LOW_FITNESS", "result": "FAIL", "limit": 1.0, "value": 0.86}`.
  - Evaluation Agent từ chối candidate với lý do `WQ_CHECK_FAILED:LOW_FITNESS`.
  - Do LLM/Agent chỉ nhìn thấy ngưỡng policy nội bộ là 0.70 (đã đạt), nó không nhận được chỉ thị tối ưu hóa đặc thù để đẩy Fitness vượt ngưỡng 1.0 (ví dụ: áp dụng bộ lọc biến động, trade_when, hoặc tăng độ dài làm mượt `ts_decay_linear`), dẫn đến việc tinh chỉnh lặp lại quanh vùng Fitness 0.84–0.86 cho đến khi hết ngân sách rollback.

---

### 🟠 MỨC ĐỘ CAO (HIGH SEVERITY)

#### 3. FINDING-HIGH-01: Gộp Toàn bộ Checkpoint của các Iteration vào chung một Thread ID (`iteration-1`)
- **Tập tin liên quan:** `src/brain_research/application/service.py` (dòng 795: `graph_config = {"configurable": {"thread_id": f"{run_id}:{iteration_id}"}}`), `src/brain_research/graph/autonomous.py`, `.local/checkpoints.sqlite`.
- **Mô tả chi tiết:**
  - Khi `service.run_loop()` chạy, nó gọi `run_once()` tại vòng lặp ngoài với `iteration_id="iteration-1"`.
  - Bên trong LangGraph, các node `research_decision` lặp lại nội bộ liên tục qua 16 iterations bằng cách gọi tiếp các nhánh trong đồ thị.
  - Toàn bộ 122 bản ghi checkpoint trong `.local/checkpoints.sqlite` đều mang `thread_id = 'run-92fa725b-9783-489b-b2a2-d16e714e282e:iteration-1'`.
  - Khi người dùng hoặc worker muốn khôi phục (resume/rollback) tại một iteration cụ thể (ví dụ: Iteration 10 nơi có alpha đạt Sharpe 1.32), hệ thống không thể truy vấn theo `thread_id` của `iteration-10` mà phải đọc tuần tự lịch sử checkpoint của `iteration-1`.

#### 4. FINDING-HIGH-02: Bản ghi Iteration trung gian trong Database bị treo vĩnh viễn ở trạng thái `RUNNING`
- **Tập tin liên quan:** `src/brain_research/persistence/runtime.py` (hàm `save_state`), `src/brain_research/persistence/models.py`.
- **Mô tả chi tiết:**
  - Trong hàm `save_state`, khi `state.iteration_id` tăng lên (ví dụ `iteration-2`), một bản ghi mới được tạo trong bảng `iterations` với `status = 'RUNNING'` và `completed_at = NULL`.
  - Tuy nhiên, bản ghi của iteration trước đó (`iteration-1`) không bao giờ được cập nhật thành `COMPLETED` và `completed_at` không được gán thời gian kết thúc.
  - Kết quả trong DB: 15/16 iterations đều có trạng thái `RUNNING` và `completed_at: NULL`. Chỉ iteration cuối cùng (`iteration-16`) có `completed_at` do kết thúc ở trạng thái `BLOCKED`.

---

### 🟡 MỨC ĐỘ TRUNG BÌNH (MEDIUM SEVERITY)

#### 5. FINDING-MED-01: Sinh Giả thuyết Vượt ngoài Phạm vi Hỗ trợ của Catalog vào Hàng đợi
- **Tập tin liên quan:** `src/brain_research/application/research_synthesis.py`, `src/brain_research/graph/nodes/hypothesis_nodes.py`.
- **Mô tả chi tiết:**
  - Bộ sinh giả thuyết LLM (`PureLLMResearchGenerator`) khi sinh danh sách giả thuyết ban đầu đã sinh ra các đề tài vĩ mô/liên thị trường (*Intermarket Macro Shifts, Cross-asset regime shifts*) cho một phiên nghiên cứu cổ phiếu (Equity US).
  - Dù cơ chế tự phục hồi `_pop_next_supported_hypothesis` đã được thiết kế để bỏ qua các giả thuyết này, việc đưa giả thuyết không khả thi vào hàng đợi gây lãng phí chu kỳ xử lý và làm tăng rủi ro lệch contract khi chuyển đổi.

#### 6. FINDING-MED-02: Bảng `known_correlations` Không được Ghi nhận (Dead Persistence Layer)
- **Tập tin liên quan:** `src/brain_research/persistence/runtime.py`, `src/brain_research/application/portfolio.py`.
- **Mô tả chi tiết:**
  - Bảng `known_correlations` trong `.local/brain-research.db` có 0 bản ghi dù đã thực thi 58 thí nghiệm và có nhiều alpha tương đồng.
  - Tính toán tương quan giữa các alpha mới và alpha cũ chỉ được thực hiện trên bộ nhớ đệm (in-memory) trong suốt phiên chạy mà không được ghi xuống bảng `known_correlations` để các phiên chạy sau tái sử dụng.

---

### 🟢 MỨC ĐỘ THẤP / TỐI ƯU HÓA (LOW / OPTIMIZATION)

#### 7. FINDING-LOW-01: Dung lượng Payload State JSON Phình to Qua Từng Iteration
- **Tập tin liên quan:** `src/brain_research/graph/state.py`.
- **Mô tả chi tiết:**
  - Cột `state_json` trong bảng `runs` của run này đạt dung lượng **~4.9 MB**.
  - Nguyên nhân do `GraphStateModel` tích lũy danh sách audit events (120 events), toàn bộ lịch sử 58 experiments, memory snapshots và telemetry qua từng node.
  - Cần duy trì lệnh dọn dẹp checkpoint định kỳ (`python main.py prune-checkpoints`) để tránh làm chậm tốc độ I/O của SQLite.

---

## 4. KHUYẾN NGHỊ KIẾN TRÚC & GIẢI PHÁP SỬA LỖI (RECOMMENDATIONS & ACTION PLAN)

### 1. Sửa lỗi Bất đồng bộ Allocation Contract trong `_planner_agent` (Khắc phục Root Cause `BLOCKED`)
Tại `src/brain_research/graph/nodes/planning_nodes.py`, cập nhật `_pop_next_supported_hypothesis` để luôn đồng bộ lại `allocation_contract` với giả thuyết mới được pop:

```python
# Patch trong src/brain_research/graph/nodes/planning_nodes.py
if popped_hyp is not None and new_card is not None and new_intent_map is not None:
    from brain_research.graph.nodes.hypothesis_contract import (
        _sync_allocation_contract_with_hypothesis,
    )
    # Đồng bộ hóa hợp đồng cấp phát với giả thuyết mới được pop
    synced_contract = _sync_allocation_contract_with_hypothesis(
        current.allocation_contract,
        popped_hyp,
        new_packet or current.research_packet,
    )
    current = current.model_copy(
        update={
            "current_hypothesis": popped_hyp,
            "hypothesis_card": new_card,
            "field_intent_map": new_intent_map,
            "research_packet": new_packet or current.research_packet,
            "hypothesis_queue": remaining_queue,
            "hypotheses": updated_hyps_list,
            "allocation_contract": synced_contract,
        }
    )
    popped_hypothesis_update["allocation_contract"] = synced_contract
```

### 2. Đồng bộ Ngưỡng Policy Nội bộ với Check Limits của Brain Platform
- Cập nhật `min_fitness` mặc định trong cấu hình và `service.py` từ `0.70` lên `1.0` (hoặc đồng bộ động từ metadata catalog / universe).
- Bổ sung chỉ dẫn chiến lược (Strategic Directives) phản hồi rõ ràng khi check `LOW_FITNESS` bị fail trên Brain API để Alpha Agent ưu tiên áp dụng các toán tử giảm turnover và tăng fitness (như `ts_decay_linear(..., 20)`, `group_rank`, `trade_when`).

### 3. Chuẩn hóa Quản lý Vòng đời Iteration trong Persistence
Tại `src/brain_research/persistence/runtime.py` trong hàm `save_state`:
- Khi ghi nhận một `iteration_id` mới (ví dụ `iteration-2`), tự động cập nhật bản ghi của iteration trước đó (`iteration-1`) sang `status = 'COMPLETED'` và gán `completed_at = now`.

### 4. Phân đoạn Thread ID Checkpoint theo Iteration
Cập nhật cơ chế checkpointing trong `service.py` để mỗi iteration LangGraph có thể lưu dưới namespace riêng biệt hoặc gắn metadata span cụ thể, hỗ trợ truy xuất và time-travel rollback chính xác theo từng iteration.

---

## 5. KẾT LUẬN

Hệ thống điều phối alpha tự trị đã thể hiện năng lực tạo sinh alpha lượng hóa có phẩm chất đầu tư rất cao (Sharpe **1.32**, PnL **+$2.59M**, Sub-universe Sharpe **1.04** trên nền tảng thật của WorldQuant Brain). Lỗi dừng pipeline tại Trace `b427fbba0a62cd53c272fd46ed39ac66` hoàn toàn là **lỗi thiếu bước đồng bộ state hợp đồng cấp phát (state synchronization bug) trong nhánh recovery của planner agent**.

Việc áp dụng các bản vá logic đề xuất ở Mục 4 sẽ giải quyết dứt điểm rủi ro `BLOCKED`, bảo đảm pipeline vận hành liên tục, ổn định và tự động chuyển giao alpha đạt chuẩn vào giai đoạn submit.