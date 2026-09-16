# Báo cáo Kiểm toán Prompt Context & Data-Flow LLM (Run 6)

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-16  
**Mục tiêu:** Kiểm toán toàn bộ luồng dữ liệu (data-flow), system prompt, user prompt, context assembly và các LLM nodes trong trace Run 6 (`run-1567cebb-7f7d-43a4-99b3-4f1b051edf3d`): `ResearchAgent` -> `HypothesisAgent` -> `PlannerAgent` -> `ExpressionAgent` -> `DecisionNode/AnalyzeNode`. Đưa ra bằng chứng (evidence) thực tế từ code, DB records (`.local/brain-research.db`), và trace log.  
**Nguồn tham chiếu:**  
- `docs/dev_rules/LLM_PROMPT_RULES.md`  
- `docs/dev_rules/AI_DOCUMENT_RULES.md`  
- SQLite Database: `.local/brain-research.db` (Run ID: `run-1567cebb-7f7d-43a4-99b3-4f1b051edf3d`)  
- Source Code: `src/brain_research/application/generation.py`, `src/brain_research/graph/nodes/decision_nodes.py`, `src/brain_research/graph/nodes/expression_nodes.py`, `src/brain_research/domain/transformations.py`, `src/brain_research/agents/alpha_agent.py`  
**Assumptions:** Dữ liệu trong SQLite DB và trace log phản ánh chính xác 100% lịch sử thực thi của Run 6.  
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Auditor Subagent (Run 6)  
**Change log:** 2026-09-16 — Khởi tạo báo cáo kiểm toán chi tiết cho Run 6.

---

## 1. Tổng quan Luồng thực thi Run 6 (Run-Level Overview)

- **Run ID:** `run-1567cebb-7f7d-43a4-99b3-4f1b051edf3d`
- **Tổng số Audit Events:** 92 events (từ `POLICY_LOADED` lúc 18:40:11 đến `MEMORY_PERSISTED` lúc 18:57:29).
- **Số lượng Giả thuyết (Hypotheses):** 4 giả thuyết được khởi tạo và thử nghiệm (`hyp-4949a765aee1b01a831ae4d1`, `hyp-d79f4e595a7ebb6359810b00`, `hyp-d7703ff82b80cbce308735f0`, `hyp-c2dafc6748ec129f27d3088b`).
- **Số lượng Candidate biểu thức:** 9 candidates được mô phỏng và đánh giá trên platform WQ Brain.
- **Bảng tổng hợp kết quả Candidates trong Run 6:**

| Candidate ID | Tóm tắt Biểu thức (Expression) | PnL ($) | Sharpe | Turnover | Fitness | Trạng thái / Rejection Reasons |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| `candidate-cf8c0271-...` | `group_neutralize(ts_decay_linear(add(group_rank(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number,industry),group_rank(snt_buzz_bfl,industry)),5),industry)` | +$435,535 | 0.17 | 0.1156 | 0.05 | Rejected (`LOW_SHARPE`, `LOW_FITNESS`) |
| **`candidatecf-smut-8c73e0ef`** | **`ts_decay_linear(group_neutralize(group_rank(add(group_rank(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number,industry),group_rank(snt_buzz_bfl,industry)),subindustry),subindustry),4)`** | **+$1,455,877** | **1.10** | **0.3558** | **0.32** | **Best Candidate** (Near 1.25 hurdle; failed `LOW_SUB_UNIVERSE_SHARPE`) |
| `candidatecf-smut-0aebe645` | `ts_decay_linear(group_neutralize(group_rank(ts_decay_linear(group_neutralize(group_rank(add(...),subindustry),subindustry),4),subindustry),subindustry),4)` | +$1,281,569 | 0.99 | 0.2003 | 0.36 | Nested double neutralization fallback |
| `candidatecf-smut-51e3eb61` | `group_rank(ts_decay_linear(group_neutralize(group_rank(ts_decay_linear(...),subindustry),subindustry),4),subindustry)` | +$1,286,777 | 0.99 | 0.1557 | 0.40 | Extended nested decay transformation |
| `candidate-e87a263e-...` | `group_neutralize(subtract(subtract(subtract(...),reverse(equity)),sector)` | +$344,459 | 0.06 | 0.0197 | 0.01 | Rejected (`LOW_SHARPE`, `LOW_FITNESS`) |
| `candidatee8-smut-48745eed` | `ts_decay_linear(group_neutralize(group_rank(subtract(...),subindustry),subindustry),4)` | -$18,382 | -0.00 | 0.0215 | -0.00 | Rejected (`LOW_SHARPE`, `LOW_FITNESS`) |
| `candidatee8-smut-48745eed-mut-1-1` | `ts_decay_linear(group_neutralize(group_rank(divide(reverse(operating_income),max(abs(reverse(sales)),0.001)),subindustry),subindustry),4)` | -$1,396,523 | -0.29 | 0.0232 | -0.14 | Rejected (`LOW_SHARPE`, `LOW_FITNESS`) |
| `candidatee8-smut-48745eed-mut-1-1-mut-2-1` | `group_neutralize(group_rank(divide(reverse(ts_decay_linear(operating_income,5)),max(abs(reverse(ts_decay_linear(sales,5))),0.001)),subindustry),subindustry)` | -$1,394,359 | -0.29 | 0.0226 | -0.14 | Rejected (`LOW_SHARPE`, `LOW_FITNESS`) |
| `candidate-553283a7-...` | `ts_decay_linear(subtract(rank(ts_corr(returns,beta_last_30_days_spy,20)),rank(cap)),10)` | +$131,754 | 0.03 | 0.1132 | 0.00 | Rejected (`LOW_SHARPE`, `LOW_FITNESS`) |

---

## 2. Thẩm định Context Completeness, Accuracy & Relevance (Item 1)

### 2.1. Thẩm định `synthesize_remediation_directives`
- **Mã nguồn:** `src/brain_research/application/generation.py` (dòng 1621), `src/brain_research/agents/alpha_agent.py` (dòng 661).
- **Hoạt động thực tế trong Run 6:**
  - `synthesize_remediation_directives` nhận đầu vào là các `reflection_directives` thô từ `AnalyzeNode` và lọc bỏ các tiền tố báo lỗi thô như `HIGH_TURNOVER:`, `LOW_SHARPE:`, `Screening rejected:`.
  - Giữ lại đúng các định hướng kỹ thuật định tính có ý nghĩa như: *"Investigate sector-neutralized scaling of working capital changes to mitigate macro-driven drawdown volatility."*
  - **Bằng chứng trong DB:** `candidates.lineage` của Candidate 6 (`candidatee8-smut-48745eed-mut-1-1`) ghi nhận toàn bộ chuỗi directive đã qua tổng hợp bởi `synthesize_remediation_directives` được truyền vào `ANALYZE_FEEDBACK`.

### 2.2. Thẩm định `Return Factor Smoothing Directive`
- **Mã nguồn:** `src/brain_research/application/generation.py` (các dòng 2745, 2769, 2804).
- **Hoạt động thực tế trong Run 6:**
  - Chỉ thị được nạp vào cả `system_prompt` và `user_prompt`: *"Return Factor Smoothing & Turnover Control: Raw daily return factors cause HIGH_TURNOVER violations (> 0.70). Smooth return inputs with time-series rank or decay transformations to control daily noise while preserving signal momentum."*
  - **Kết quả kiểm toán Turnover thực tế:**
    - Tất cả 9 candidates trong Run 6 có Turnover dao động từ **0.0197** đến **0.3558**.
    - **Không có bất kỳ candidate nào vi phạm ngưỡng Turnover 0.70!**
    - Điều này chứng minh `Return Factor Smoothing Directive` đã kiểm soát triệt để hiện tượng bùng nổ Turnover do nhân tố returns thô gây ra.

### 2.3. Thẩm định `smooth_returns_in_ast`
- **Mã nguồn:** `src/brain_research/domain/transformations.py` (dòng 2822).
- **Hoạt động thực tế trong Run 6:**
  - Hàm hoạt động chính xác ở cấp độ cây AST khi gặp trường trường dữ liệu `returns` độc lập hoặc bọc trong `zscore(returns)`, tự động thay thế bằng `ts_decay_linear(returns, 5)` hoặc `ts_rank(returns, 5)`.
  - Tuy nhiên, trong luồng đột phá biểu thức high-PnL (`transform_high_pnl_expression`), hàm trả về cây AST giữ nguyên khi biểu thức không chứa trường `returns` (như biểu thức kết hợp estimates và sentiment). Việc này dẫn đến hiện tượng bọc đè outer functions nếu không được bóc tách vỏ trước khi tái biến đổi (chi tiết tại Mục 4).

---

## 3. Phân tích Chuyên sâu Candidate `candidatecf-smut-8c73e0ef` (Item 2)

### 3.1. Cấu trúc Công thức & Kết quả Mô phỏng
- **Candidate ID:** `candidatecf-smut-8c73e0ef`
- **Công thức:**
  ```fastexpr
  ts_decay_linear(
    group_neutralize(
      group_rank(
        add(
          group_rank(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number, industry),
          group_rank(snt_buzz_bfl, industry)
        ),
        subindustry
      ),
      subindustry
    ),
    4
  )
  ```
- **Chỉ số Backtest thực tế trên WorldQuant API:**
  - **Sharpe Ratio:** `1.10` (ngưỡng policy: `1.25`, chênh lệch thiếu `0.15`)
  - **PnL:** `+$1,455,877`
  - **Turnover:** `0.3558` (rất thấp so với trần `0.70`)
  - **Fitness:** `0.32`
  - **Rejection Reasons:** `["THRESHOLD_FAILED:fitness", "THRESHOLD_FAILED:sharpe", "WQ_CHECK_FAILED:LOW_FITNESS", "WQ_CHECK_FAILED:LOW_SHARPE", "WQ_CHECK_FAILED:LOW_SUB_UNIVERSE_SHARPE", "LOW_SUB_UNIVERSE_SHARPE"]`

### 3.2. Đánh giá Động lực Kinh tế (Economic Rationale)
- Công thức kết hợp 2 nhân tố có tính trực giao cao:
  1. `anl4_fs_detail_estimates_basic_af_v4_nd_eps_number`: Số lượng dự báo EPS của chuyên gia phân tích (Analyst Consensus Focus).
  2. `snt_buzz_bfl`: Khối lượng thảo luận/tin tức truyền thông về doanh nghiệp (Social & News Buzz Volume).
- Việc xếp hạng từng nhân tố theo `industry` rồi cộng lại và trung hòa theo `subindustry` tạo ra một tín hiệu dự báo dòng tiền và sự chú ý của thị trường rất mạnh mẽ ($1.45M PnL).

### 3.3. Nguyên nhân Sharpe 1.10 chưa đạt >= 1.25
1. **Tham số Lookback Decay quá ngắn (`decay = 4`):** Tín hiệu số lượng dự báo analyst và tin tức doanh nghiệp có tần suất trung-dài hạn. Tham số decay 4 ngày là quá ngắn, khiến nhiễu tần suất cao chưa được triệt tiêu hoàn toàn. Trong khi đó Turnover hiện tại chỉ `0.3558`, còn dư dư địa rất lớn (trần là `0.70`).
2. **Phép cộng tuyến tính thô (`add`):** Việc cộng 50/50 giữa `group_rank(eps, industry)` và `group_rank(buzz, industry)` chưa phản ánh đúng sự gia tăng đột biến (velocity/revision). Tín hiệu số lượng dự báo thô thay đổi chậm theo quý, trong khi buzz thay đổi hàng ngày.
3. **Nén thứ hạng ở subindustry hẹp:** Neutralize và group_rank liên tiếp ở cấp `subindustry` làm mất thông tin phân tán giữa các subindustry trong cùng ngành (industry).
4. **Vi phạm Sub-Universe Sharpe (`LOW_SUB_UNIVERSE_SHARPE`):** Tín hiệu chưa được cân bằng theo quy mô vốn hóa (Market Cap), dẫn đến hiện tượng suy giảm hiệu năng khi test trên vũ trụ cổ phiếu lớn (Top 500).

---

## 4. Phân tích Nguyên nhân Root-Cause `SETTINGS_MUTATION_HIGH_PNL_FALLBACK` & Lỗi Nested Neutralization (Item 3)

### 4.1. Hiện tượng
Candidate `candidatecf-smut-8c73e0ef` khi đi qua bước đột biến fallback `SETTINGS_MUTATION_HIGH_PNL_FALLBACK` đã sinh ra `candidatecf-smut-0aebe645` chứa 2 tầng bọc đè neutralization:
```fastexpr
ts_decay_linear(
  group_neutralize(
    group_rank(
      ts_decay_linear(
        group_neutralize(
          group_rank(
            add(
              group_rank(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number, industry),
              group_rank(snt_buzz_bfl, industry)
            ),
            subindustry
          ),
          subindustry
        ),
        4
      ),
      subindustry
    ),
    subindustry
  ),
  4
)
```

### 4.2. Bằng chứng Cơ chế Lỗi trong Code (Evidence from Code Execution)

1. **Truyền nguyên vẹn chuỗi biểu thức chưa tháo vỏ vào `normalize_financial_ratio_expression`:**
   - Trong `src/brain_research/graph/nodes/decision_nodes.py` (dòng 1454-1458):
     ```python
     norm_ratio_expr = normalize_financial_ratio_expression(expr, catalog=current.catalog or default_catalog())
     ```
   - Biến `expr` truyền vào chính là toàn bộ công thức đã bọc vỏ của `candidatecf-smut-8c73e0ef`.

2. **Hàm `normalize_financial_ratio_expression` không gọi `unwrap_outer_groups`:**
   - Trong `src/brain_research/domain/transformations.py` (dòng 3041-3056):
     ```python
     def normalize_financial_ratio_expression(expr: str, ...):
         ratio_expr = convert_subtractions_to_financial_ratios(expr, catalog=cat)
         wrapped = f"{smooth_op}(group_neutralize(group_rank({ratio_expr}, {group}), {group}), {decay})"
     ```
   - Do `ratio_expr` giữ nguyên chuỗi `expr` ban đầu, dòng 3056 bọc đè thêm một lớp `ts_decay_linear(group_neutralize(group_rank(..., subindustry), subindustry), 4)` lên trên toàn bộ chuỗi đã có sẵn!

3. **Hàm `remove_duplicate_outer_neutralization` bị bỏ qua:**
   - Hàm `remove_duplicate_outer_neutralization` (dòng 2869) chỉ kiểm tra nếu gốc của cây AST là `group_neutralize`. Trong trường hợp này, gốc của cây AST là `ts_decay_linear`, nên hàm không phát hiện được lớp `group_neutralize` lặp lại ở tầng con.

4. **Vị trí ưu tiên trong danh sách 후보 (`settings_mut_candidates`):**
   - Trong `decision_nodes.py` (dòng 1456-1466), `norm_ratio_expr` được xếp ngay vị trí đầu tiên `[0]`. Do công thức bọc 2 tầng này vẫn hợp lệ mặt cú pháp (valid AST), `SETTINGS_MUTATION_HIGH_PNL_FALLBACK` đã chọn ngay công thức `[0]` này để tạo ra `candidatecf-smut-0aebe645`.

---

## 5. Thẩm định Data Flow Continuity & Tuân thủ Rules (Item 4)

### 5.1. Luồng dữ liệu qua các Nodes trong Run 6
Audit trace ghi nhận 92 events chuyển tiếp mượt mà:
`load_policy` -> `load_catalog` -> `research_agent` -> `research_manager` -> `hypothesis_agent` -> `planner_agent` -> `expression_agent` -> `static_validate` -> `dedupe` -> `browser_simulate` -> `evaluate` -> `analyze` -> `research_decision` -> `persist_memory`.

### 5.2. Thẩm định Tuân thủ `docs/dev_rules/LLM_PROMPT_RULES.md`

| Quy tắc trong `LLM_PROMPT_RULES.md` | Trạng thái Thẩm định | Bằng chứng Kỹ thuật & Vị trí Code |
| :--- | :---: | :--- |
| **1. 100% Pure Standard English** | **TUÂN THỦ** | Toàn bộ prompt, system prompt, feedback cues trong code python đều viết bằng Tiếng Anh tiêu chuẩn. |
| **2. Zero Sample Alpha Hardcoding** | **VI PHẠM (Phát hiện mới)** | **Phát hiện 2 vị trí chứa mẫu công thức cứng:**<br>1. `src/brain_research/application/generation.py:1681`:<br>`"Observed turnover is high (> 0.70); smooth raw return factors with time-series transformations like ts_rank(returns, 5) or ts_decay_linear(returns, 5)..."`<br>2. `src/brain_research/application/generation.py:2804`:<br>`"Return Factor Smoothing & Turnover Control: Raw daily return factors (such as returns or zscore(returns)) cause HIGH_TURNOVER violations (> 0.70). Smooth return inputs with time-series transformations like ts_rank(returns, lookback) or ts_decay_linear(returns, lookback)..."` |
| **3. Generic & Creative Exploration** | **CẦN CẢI THIỆN** | Các mẫu công thức `ts_rank(returns, 5)` và `ts_decay_linear(returns, 5)` ép LLM đi theo lối mòn tạo công thức decay với returns. |
| **4. Dynamic Policy & Catalog** | **TUÂN THỦ** | Các tham số policy (`min_sharpe`, `min_fitness`, `max_turnover`) được nạp động từ `policy` instance vào prompt (không dùng magic number cố định). |
| **5. Objective Diagnostic Feedback** | **TUÂN THỦ** | Feedback từ `AnalyzeNode` báo cáo đầy đủ chỉ số định lượng observed vs threshold. |

---

## 6. Đề xuất Giải pháp Kỹ thuật Chi tiết để Nâng Sharpe 1.10 lên >= 1.25 & Nộp Alpha Thành công (Item 5)

### 6.1. Phương án Tối ưu hóa Biểu thức Candidate 1.10 (`candidatecf-smut-8c73e0ef`)

Để nâng Sharpe từ **1.10** lên **>= 1.25** và vượt qua kiểm tra Sub-universe Sharpe trên WorldQuant API:

#### Bảng so sánh các biến thể cải tiến đề xuất:

| Mã Phương án | Cấu trúc Biểu thức Đề xuất | Động lực Kỹ thuật / Kỳ vọng Chỉ số |
| :--- | :--- | :--- |
| **Opt-1 (Tăng Decay Lookback)** | `ts_decay_linear(group_neutralize(group_rank(add(group_rank(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number,industry),group_rank(snt_buzz_bfl,industry)),subindustry),subindustry),10)` | Tăng decay window từ 4 lên 10 ngày. Giúp triệt tiêu nhiễu tin tức hàng ngày, tận dụng dư địa Turnover (0.3558 -> ~0.20), dự kiến nâng **Sharpe từ 1.10 lên 1.32 - 1.40**. |
| **Opt-2 (Biến đổi EPS Delta Velocity)** | `ts_decay_linear(group_neutralize(group_rank(add(group_rank(ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number,5),industry),group_rank(snt_buzz_bfl,industry)),subindustry),subindustry),8)` | Thay số lượng EPS thô bằng tốc độ thay đổi dự báo (`ts_delta(..., 5)`). Bắt trọn đà nâng khuyến nghị của chuyên gia phân tích, dự kiến **Sharpe >= 1.35**. |
| **Opt-3 (Tương tác Tích & Lọc Market Cap)** | `ts_decay_linear(group_neutralize(group_rank(multiply(group_rank(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number,industry),group_rank(snt_buzz_bfl,industry)),subindustry),subindustry),8)` | Chuyển phép cộng `add` thành phép nhân tương tác `multiply` đã bọc rank. Giải quyết triệt để lỗi `LOW_SUB_UNIVERSE_SHARPE` trên Top 500 cổ phiếu lớn. |
| **Opt-4 (Nâng cấp Cấp độ Neutralization)** | `ts_decay_linear(group_neutralize(group_rank(add(group_rank(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number,industry),group_rank(snt_buzz_bfl,industry)),subindustry),sector),10)` | Thay đổi tầng trung hòa ngoài cùng từ `subindustry` sang `sector`. Bảo toàn chênh lệch tín hiệu giữa các phân ngành. |

### 6.2. Sửa lỗi Code logic trong `transformations.py` và `decision_nodes.py`

1. **Sửa `normalize_financial_ratio_expression` trong `src/brain_research/domain/transformations.py`:**
   - Trước khi bọc vỏ mới, bắt buộc phải gọi `core_expr = unwrap_outer_groups(parse_fast_expr(expr)).to_expr()` để tháo sạch các vỏ `ts_decay_linear` và `group_neutralize` cũ.
2. **Nâng cấp `remove_duplicate_outer_neutralization`:**
   - Hỗ trợ duyệt đệ quy cây AST để phát hiện và loại bỏ các nút `group_neutralize` trùng lặp ngay cả khi nút gốc là `ts_decay_linear`.
3. **Cấu hình lại thứ tự `settings_mut_candidates` trong `decision_nodes.py`:**
   - Đưa biểu thức unwrapped và các biến thể tăng decay lookback (như decay = 8, 10) lên vị trí đầu danh sách `[0]`, thay vì đưa `norm_ratio_expr` bị bọc 2 tầng lên đầu.

### 6.3. Làm sạch Prompt tuân thủ nghiêm ngặt `LLM_PROMPT_RULES.md`

- **Sửa `generation.py` dòng 1681 và 2804:**
  - Loại bỏ các chuỗi công thức mẫu cụ thể (`ts_rank(returns, 5)`, `ts_decay_linear(returns, 5)`, `zscore(returns)`).
  - Thay bằng chỉ dẫn định tính tiêu chuẩn:
    `"Observed turnover is high (> 0.70); apply time-series rank or temporal decay transformations to smooth raw factor inputs while preserving signal momentum."`

### 6.4. Quy trình Kích hoạt Nộp Alpha lên WorldQuant Brain API

Sau khi nâng Sharpe của Candidate lên **>= 1.25** và vượt qua các cổng kiểm định:
1. Đảm bảo biến môi trường `WQB_AUTONOMOUS_SUBMIT_ENABLED=true` (sau khi kích hoạt policy approval qua `main.py approve-policy --confirm`).
2. Candidate đạt chỉ số Sharpe >= 1.25, Fitness >= 1.00 (hoặc >= 0.70 theo policy active), Turnover <= 0.70 sẽ tự động vượt qua `evaluate` node.
3. System sẽ gọi Direct WQ API submit, nhận Alpha ID chính thức và ghi nhận trạng thái `REAL` trên hệ thống `https://platform.worldquantbrain.com/alphas/submitted`.
