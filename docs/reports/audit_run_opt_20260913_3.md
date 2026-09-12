# Báo Cáo Kiểm Thử & Kiểm Toán Chi Tiết (Audit Report) - Run `run-opt-20260913-3`

- **Trạng thái**: Completed Audit
- **Ngày cập nhật**: 2026-09-12
- **Tác giả / Agent**: Audit Subagent
- **Mục tiêu**: Kiểm toán toàn diện quá trình thực thi lượt nghiên cứu alpha `run-opt-20260913-3` trên hệ thống WorldQuant Brain Research Platform.
- **Tài liệu tham chiếu**:
  - Cơ sở dữ liệu SQLite: `.local/brain-research.db`
  - Checkpoint SQLite: `.local/checkpoints.sqlite`
  - Quy tắc phát triển & kiểm toán: `docs/dev_rules/CLAUDE.md`, `docs/dev_rules/AI_DOCUMENT_RULES.md`, `docs/dev_rules/LLM_PROMPT_RULES.md`
- **Giả định**:
  - Dữ liệu audit_events, candidates, simulations, evaluations, runs trong SQLite phản ánh trung thực toàn bộ vòng đời thực thi của run `run-opt-20260913-3`.
- **Câu hỏi mở**: Không có.

---

## Lịch Sử Thay Đổi (Change Log)

| Ngày | Tác giả | Mô tả thay đổi |
|---|---|---|
| 2026-09-12 | Audit Subagent | Khởi tạo báo cáo kiểm toán chi tiết cho run `run-opt-20260913-3` dựa trên bằng chứng dữ liệu DB & logs. |

---

## 1. Tóm Tắt Kết Quả Kiểm Toán (Executive Summary)

Lượt nghiên cứu **`run-opt-20260913-3`** được khởi tạo vào `2026-09-12 18:55:39` và kết thúc ở trạng thái **`BLOCKED`** vào `2026-09-12 19:01:03`.

### Các chỉ số chính của Run:
- **Tổng số candidate sinh ra**: 5 candidates.
- **Tổng số mô phỏng (Simulation)**: 4 simulations đã thực thi trên WorldQuant BRAIN API thành công 100% (`SUCCEEDED`, mode `REAL`).
- **Tổng số đánh giá (Evaluation)**: 4 evaluation decisions (0 passed, 4 rejected/needs stabilization).
- **Trạng thái nộp bài (Live Submission)**: 0 candidate đạt ngưỡng nộp bài (0 passed evaluation, 0 submission operations, 0 alphas on Out-of-Sample submitted list).
- **Candidate thứ 5 (`cand-plan-7cdd9474`)**: Bị chặn tại bước `browser_simulate` và làm run chuyển sang trạng thái `BLOCKED` do vi phạm hợp đồng phân bổ (`ALLOCATION_CONTRACT_PLAN_FIELDS_MISSING`, `ALLOCATION_CONTRACT_PLAN_MISSING`).

---

## 2. Bảng Thống Kê Chi Tiết Các Candidate (Candidate Audit Matrix)

| Candidate ID | FASTEXPR Expression | Mode | External Alpha ID | Sharpe | Fitness | Turnover | PnL ($) | Max DD | Trạng thái | Lý do từ chối (Rejection Reasons) |
|---|---|---|---|---|---|---|---|---|---|---|
| `candidate-74ddcfd7-...-1-bd21bf` | `group_neutralize(multiply(earnings_certainty_rank_derivative, divide(max_operating_cashflow_guidance, working_capital)), pv13_h_min10_top3000_sector)` | REAL | `vRk6qA7a` | -0.07 | -0.02 | 7.07% | -461,151 | 39.18% | REJECTED / NEEDS_STABILIZATION | `THRESHOLD_FAILED:fitness`, `THRESHOLD_FAILED:sharpe`, `WQ_CHECK_FAILED:CONCENTRATED_WEIGHT`, `WQ_CHECK_FAILED:LOW_FITNESS`, `WQ_CHECK_FAILED:LOW_SHARPE`, `CONCENTRATED_WEIGHT` |
| `candidate-74ddcfd7-...-2-c8ef59` | `group_neutralize(multiply(cashflow_efficiency_rank_derivative, if_else(greater(snt_social_value_fast_d1, 0), actual_eps_value_quarterly, 0)), pv13_h_min10_top3000_sector)` | REAL | `om6rpX7k` | +0.38 | +0.19 | 13.28% | +1,700,914 | 30.23% | REJECTED / NEEDS_STABILIZATION | `THRESHOLD_FAILED:fitness`, `THRESHOLD_FAILED:sharpe`, `WQ_CHECK_FAILED:CONCENTRATED_WEIGHT`, `WQ_CHECK_FAILED:LOW_FITNESS`, `WQ_CHECK_FAILED:LOW_SHARPE`, `WQ_CHECK_FAILED:LOW_SUB_UNIVERSE_SHARPE`, `LOW_SUB_UNIVERSE_SHARPE`, `CONCENTRATED_WEIGHT` |
| `candidate-74ddcfd7-...-3-07137b` | `group_neutralize(multiply(divide(volume, adv20), zscore(max_operating_cashflow_guidance)), pv13_h_min20_top3000_sector)` | REAL | `9qVm1zkd` | +0.40 | +0.23 | 9.85% | +2,034,437 | 20.58% | REJECTED / EVALUATED | `THRESHOLD_FAILED:fitness`, `THRESHOLD_FAILED:sharpe`, `WQ_CHECK_FAILED:LOW_FITNESS`, `WQ_CHECK_FAILED:LOW_SHARPE` |
| `candidate74-rank-4333cf34` | `rank(group_neutralize(multiply(earnings_certainty_rank_derivative, divide(max_operating_cashflow_guidance, working_capital)), pv13_h_min10_top3000_sector))` | REAL | `zqY061bK` | +0.58 | +0.29 | 5.09% | +1,588,425 | 11.58% | REJECTED / EVALUATED | `THRESHOLD_FAILED:fitness`, `THRESHOLD_FAILED:sharpe`, `WQ_CHECK_FAILED:LOW_FITNESS`, `WQ_CHECK_FAILED:LOW_SHARPE` |
| `cand-plan-7cdd9474` | `group_scale(rank(group_neutralize(multiply(earnings_certainty_rank_derivative, divide(max_operating_cashflow_guidance, working_capital)), pv13_h_min10_top3000_sector)), pv13_hierarchy_f2_sector)` | N/A | None | N/A | N/A | N/A | N/A | N/A | BLOCKED | Mismatch Allocation Contract (`ALLOCATION_CONTRACT_PLAN_FIELDS_MISSING`, `ALLOCATION_CONTRACT_PLAN_MISSING`) |

---

## 3. Kiểm Toán Chi Tiết Theo 7 Tiêu Chí Strict Evidence-Based

### a. LLM Node & Prompt Checks (Kiểm tra Node LLM & Prompt Construction)
- **Model Version & Prompt Hash**: Sử dụng `alpha-generation-v2:gemini-3.8-flash-high` với prompt hash `7dd163adb6a2c3b8d4c3f144adeced52fc8135fdd58bca87af02ce4fd50e50bc`.
- **Ngân sách LLM (Budget Usage)**:
  - `llm_prompt_tokens`: 6,430.0
  - `llm_completion_tokens`: 243.0
  - `llm_total_tokens`: 6,673.0 (nằm trong giới hạn `max_llm_tokens: 100000`).
  - `llm_compatibility_score`: 0.595.
- **Tuân thủ quy tắc Prompt (LLM Prompt Rules)**:
  - Sử dụng 100% tiếng Anh kỹ thuật tiêu chuẩn trong các prompt của LLM.
  - Không hardcode các công thức alpha mẫu.
  - Nạp động policy limits và catalog metadata (27 trường dữ liệu phù hợp).
- **Thực thi Reflection (`analyze` node)**:
  - Node `analyze` đã phân tích chính xác căn nguyên thất bại của từng candidate (Fault Culprit), ví dụ: xác định mẫu số không được chặn `divide(max_operating_cashflow_guidance, working_capital)` gây biến động tỉ trọng.
  - Đưa ra khuyến nghị định lượng chính xác (Actionable Prescription: bọc hàm `rank(...)` hoặc bọc clamp). Khuyến nghị này đã được truyền cho bước tạo Candidate 4 (`candidate74-rank-4333cf34`), giúp Sharpe tăng từ -0.07 lên +0.58 và giảm Drawdown từ 39.18% xuống 11.58%.

### b. Inter-Node Context Flow (Luồng Dữ Liệu Giữa Các Node)
- **Dữ liệu truyền thành công**:
  - `load_policy` và `load_catalog` đã nạp thành công policy `runtime-2026-09-12` và catalog vào graph state.
  - `research_agent` nạp manifest và xuất `research_packet` (`74ddcfd7-68a6-4d00-ac2c-258b309c3221`).
  - `hypothesis_agent` nhận packet và tạo `hypothesis` (`hyp-d31644aba60eac4482925156`).
  - `planner_agent` lập kế hoạch ban đầu `plan-d177616f` truyền sang `expression_agent`.
  - Dữ liệu ứng viên truyền thông suốt qua `static_validate`, `dedupe`, `browser_simulate`, `evaluate`, `analyze` cho 4 candidates đầu tiên.
- **Điểm gãy ngữ cảnh (Context Flow Failure)**:
  - Sau khi Candidate 4 hoàn tất phân tích, `planner_agent` được kích hoạt lại để đề xuất kế hoạch mới `plan-7cdd9474`. Tuy nhiên, đối tượng `experiment_plan` mới này KHÔNG sao chép hoặc khởi tạo dictionary `allocation_contract` trong `parameters`.
  - Khi Candidate 5 (`cand-plan-7cdd9474`) đi vào `browser_simulate`, hàm kiểm tra `_allocation_contract_mismatches()` phát hiện `plan_contract` rỗng, phát ra sự kiện `ALLOCATION_CONTRACT_BLOCKED` và làm gãy mạch thực thi.

### c. Research Utilization (Mức Độ Khai Thác Nghiên Cứu)
- **Source Manifest**: `['9c4b77bf731ef05f870c5ea8053dfdb535798e0409023cd671dd723d1fbbfdb9', '923b61eebd52e0655c4236290445d6804c3c0a589a37169542f5a7f2b3c58524']`.
- **Khai thác bài báo academic**: Packet trích xuất luận điểm từ bài nghiên cứu *"Large Language Model-Driven Small-Capitalization Trading: Integrating Financial News Sentiment, Macroeconomic Indicators, and Technical Signals"* về hiện tượng tín hiệu lead-lag tin tức vĩ mô / ngành kết hợp với chất lượng dòng tiền / dồn tích tài chính.
- **Chuyển hóa thành Giả thuyết**: `hypothesis_agent` đã cụ thể hóa luận điểm này thành giả thuyết `hyp-d31644aba60eac4482925156` (kết hợp chất lượng lợi nhuận dòng tiền dòng vốn lưu động với hiệu ứng tin tức sentiment vĩ mô).
- **Mapping công thức**: `expression_agent` đã ánh xạ đúng các khái niệm này sang các trường dữ liệu hợp lệ trong catalog: `snt_social_value_fast_d1`, `earnings_certainty_rank_derivative`, `max_operating_cashflow_guidance`, `working_capital`.

### d. State & Pipeline Continuity (Tính Liên Tục Của State & Pipeline)
- Trạng thái vòng lặp được theo dõi qua iteration `run-opt-20260913-3:iteration-1`.
- Các checkpoint được lưu đầy đủ vào `.local/checkpoints.sqlite` (thread `run-opt-20260913-3:iteration-1`).
- Đã ghi lại 39 audit events trong bảng `audit_events` để phục vụ truy vết lineage từ hypothesis -> plan -> candidate -> simulation -> evaluation -> analysis.
- Sự gián đoạn pipeline diễn ra ở Candidate 5 do thiếu hụt thông tin contract trong state của planner node khi tự động thích ứng.

### e. Bottlenecks & Failure Analysis (Phân Tích Sức Chứa, Điểm Nghẽn & Thất Bại)
- **Tỉ lệ mô phỏng thành công**: 4/4 (100%) mô phỏng thực thi trên WQ BRAIN API thành công kỹ thuật (`SUCCEEDED` mode `REAL`).
- **Phân tích hiệu năng chỉ số (Evaluation Metrics)**:
  - Ngưỡng đạt bài (Hurdle Policy): Sharpe IS >= 1.25, Fitness >= 1.00.
  - Candidate 1: Sharpe -0.07, Turnover 7.07%, Fitness -0.02.
  - Candidate 2: Sharpe 0.38, Turnover 13.28%, Fitness 0.19.
  - Candidate 3: Sharpe 0.40, Turnover 9.85%, Fitness 0.23.
  - Candidate 4: Sharpe 0.58, Turnover 5.09%, Fitness 0.29.
  - *Đánh giá tiến trình*: Candidate 4 thể hiện sự cải thiện rõ rệt sau reflection (Sharpe tăng +0.65 so với Candidate 1, Drawdown giảm từ 39.18% xuống 11.58%, Turnover duy trì mức thấp 5.09%), chứng minh cơ chế tự điều chỉnh qua reflection hoạt động hiệu quả về mặt định lượng.
- **Căn nguyên trạng thái BLOCKED của Run**:
  - Run không bị lỗi do WQ API hay lỗi crash mã nguồn.
  - Run bị dừng chủ động do Safe Gate trong `browser_simulate`: khi Candidate 5 được lập kế hoạch tự động (`plan-7cdd9474`), tham số `allocation_contract` bị bỏ sót. Validator phát hiện lỗi contract `ALLOCATION_CONTRACT_PLAN_FIELDS_MISSING` và `ALLOCATION_CONTRACT_PLAN_MISSING` nên đã block run để tránh vi phạm quy ước phân bổ.

### f. AST & Expression Quality (Chất Lượng AST & Cú Pháp Biểu Thức)
- Cấu trúc AST compiler và validator (`ExpressionCompiler`) kiểm tra 100% cú pháp FASTEXPR trước khi gửi đến WorldQuant BRAIN API.
- **Sửa lỗi Lookback Scalar Validation**: Cơ chế kiểm tra trong `src/brain_research/domain/alpha.py` đã bắt buộc tất cả các tham số lookback / window / lag trong các hàm time-series (`ts_mean`, `zscore`, `rank`, `group_neutralize`, v.v.) phải là hằng số số nguyên dương (`> 0`).
- Không có bất kỳ biểu thức nào có chữ ký toán tử AST không hợp lệ hay tham số lookback sai kiểu bị lọt tới WQ BRAIN API trong run này.

### g. LIVE SUBMISSION CHECK (Kiểm Tra Nộp Bài Thực Tế Trên WQ BRAIN)
- **Số lượng ứng viên qua bước Evaluation**: 0 / 4 candidates.
- **Bảng `submission_operations`**: 0 bản ghi (rỗng).
- **Kiểm tra trạng thái Out-of-Sample (OS) trên WQ BRAIN Platform**:
  - Không có bất kỳ alpha nào từ run `run-opt-20260913-3` được gửi lên hệ thống WorldQuant BRAIN để xếp hàng nộp bài OS (`https://platform.worldquantbrain.com/alphas/submitted`).
  - Tất cả 4 alpha được tạo ra đều dừng lại ở bước kiểm thử In-Sample (IS simulation trên API với ID `vRk6qA7a`, `om6rpX7k`, `9qVm1zkd`, `zqY061bK`) và bị từ chối ở bước Evaluation do chưa đạt ngưỡng Sharpe 1.25.

---

## 4. Nguyên Nhân Gốc Rễ (Root Cause Analysis)

1. **Về việc Run bị BLOCKED**:
   - Trong quá trình tự động đề xuất plan mới sau khi phân tích candidate 4 (`analyze` node), `planner_agent` đã tạo ra `plan-7cdd9474` nhưng không kế thừa hoặc gắn đối tượng `allocation_contract` vào `plan.parameters`.
   - Node `browser_simulate` thực hiện kiểm tra an toàn nghiêm ngặt (`_allocation_contract_mismatches`). Do thiếu contract trong plan mới, hệ thống dừng chạy khẩn cấp để đảm bảo tính an toàn hợp đồng.

2. **Về việc Chưa Có Alpha Nộp Thành Công (No Submitted Alphas)**:
   - Các candidate ban đầu gặp phải vấn đề phân tán tỉ trọng hoặc biến động lớn ở mẫu số (`divide(max_operating_cashflow_guidance, working_capital)`).
   - Dù Candidate 4 đã cải thiện Sharpe lên 0.58 và Fitness lên 0.29, mức này vẫn thấp hơn ngưỡng hurdle rate của chính sách (Sharpe >= 1.25, Fitness >= 1.00). Do đó, hệ thống không kích hoạt quy trình nộp bài tự động.

---

## 5. Giải Pháp Khắc Phục Đề Xuất (Proposed Fixes)

1. **Khắc phục Lỗi Allocation Contract ở Planner Node**:
   - Cập nhật node `planner_agent` trong `src/brain_research/graph/autonomous.py` (và ứng với `planner.py`): Khi lập một `experiment_plan` mới trong vòng lặp thích ứng, bắt buộc sao chép `allocation_contract` từ state hiện tại hoặc kế thừa từ hypothesis card sang `plan.parameters["allocation_contract"]`.
2. **Cải Tiến Công Thức Alpha Động (Dynamic Alpha Mutation)**:
   - Bổ sung quy tắc bọc giới hạn mẫu số tự động (`max(abs(denominator), 0.01)`) hoặc tự động bọc `group_rank` / `zscore` đối với các trường dữ liệu dòng tiền / dồn tích nhằm đưa Sharpe vượt ngưỡng 1.25 nhanh hơn qua ít vòng lặp hơn.
3. **Đảm Bảo Báo Cáo & Giám Sát**:
   - Thêm log cảnh báo chi tiết tại `planner_agent` nếu phát hiện `allocation_contract` bị rỗng trước khi chuyển giao state sang các node downstream.
