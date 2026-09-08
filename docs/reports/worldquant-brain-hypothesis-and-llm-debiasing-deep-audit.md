# Báo cáo Kiểm toán Chuyên sâu: Kiến trúc Hypothesis, Cơ chế Prompt LLM, Memory / Self-Learning & Sự Trùng lặp Cú pháp Alpha

**Trạng thái:** COMPLETED — FULL AUDIT & EMPIRICAL EVIDENCE  
**Ngày cập nhật:** 2026-09-08  
**Mục tiêu:** Kiểm toán toàn diện quy trình nghiên cứu Alpha tự động trên WorldQuant BRAIN: Làm rõ nguyên nhân tại sao dù đã tích hợp các cơ chế de-bias (Decision 37, 38, Pure English, Crossover isolation), hệ thống vẫn liên tục sinh các alpha có cú pháp và cấu trúc gần như giống hệt nhau; đánh giá bản chất kinh tế lượng của các alpha này có cùng một Hypothesis hay không; và xác định phương án cải tổ tầng sinh giả thuyết, truy xuất trường dữ liệu động và áp lực chọn lọc mô phỏng.  
**Nguồn tham chiếu:**
- Dữ liệu fetch thực tế từ WorldQuant BRAIN API qua `scripts/fetch_alphas.py` (15 Submitted OS, 20 Unsubmitted IS).
- Bảng `research_hypotheses`, `candidates`, `simulations` trong `.local/brain-research.db`.
- Mã nguồn: `src/brain_research/graph/autonomous.py`, `src/brain_research/application/generation.py`, `src/brain_research/application/context_compiler.py`, `src/brain_research/domain/memory.py`, `src/brain_research/agents/alpha_agent.py`.
- Các báo cáo kiểm toán độc lập của Subagent 1 (Hypothesis & Retrieval), Subagent 2 (Prompt & Template Injection), Subagent 3 (Simulation Gate Pressure).
**Assumption:**
- WorldQuant BRAIN đánh giá Alpha dựa trên 4 trụ cột: Information Coefficient (Sharpe $\ge 1.25$), Turnover ($0.01 \le \text{Turnover} \le 0.70$), Fitness ($\ge 1.0$), và Tương quan tự thân danh mục ($\text{Self-Correlation} < 0.70$).
**Người/agent thực hiện:** AI Quant Lead & System Architecture Team  
**Change log:** 2026-09-08 — Hoàn thành toàn diện báo cáo kiểm toán chuyên sâu kèm bằng chứng thực nghiệm.

---

## 1. Kết luận Điều hành (Executive Summary)

1. **Về mặt Hypothesis:** **100% các alpha được sinh ra và nộp gần đây đều CÙNG BẢN CHẤT GIẢ THUYẾT (Same Hypothesis).** Chúng chỉ xoay quanh 2 biến thể của cùng một chủ đề:
   - *Biến thể A:* Biên chất lượng tài chính / hiệu quả vốn (`sales/equity - debt/assets` hoặc `operating_income`, `cashflow_op`) kết hợp đột biến khối lượng ngắn hạn (`ts_mean(volume, 5)/ts_mean(volume, 60)`), cộng với đảo chiều giá ngắn hạn (`reverse(ts_zscore(returns, W))`).
   - *Biến thể B:* Biên lợi nhuận gộp/hoạt động (`sales - cogs`, `ebitda`) nhân với đỉnh giá cục bộ (`ts_arg_max(close, 20)`).
   Không có alpha nào khai thác các không gian giả thuyết trực giao như: Analyst Estimates Dispersion, Earnings Quality Accruals, Supply Chain Shock, Option Volatility Surface Skew, hay Short Squeeze Dynamics.

2. **Về mặt Cú pháp (Syntax Convergence):** Các alpha đều hội tụ về khuôn mẫu:
   `group_neutralize(ts_decay_linear(add/multiply(group_rank(...), group_rank(...)), decay), subindustry)`
   hoặc `ts_decay_linear((rank(...) + rank(...) - rank(...)) * group_neutralize(...), decay)`.

3. **Nguyên nhân gốc rễ (Root Causes):**
   - **Bẫy Negative Priming ("Pink Elephant Effect") tại `context_compiler.py`**: Prompt cấm đoán bằng cách in nguyên văn raw expression của alpha cũ (`AVOID: '<expr>'`). Do không có sample alpha nào khác, LLM tự động lấy chính biểu thức cấm làm Few-shot ngầm định và sao chép cây AST.
   - **Vòng lặp Memory Hydration tự củng cố**: Mọi session đều nạp lại 32 alpha OS cũ từ DB vào `known_correlations` và bơm lại vào prompt của LLM.
   - **Thiên kiến truy xuất trường động (`_select_prompt_fields`)**: BM25 map theo text của hypothesis. Khi hypothesis lặp lại từ khóa *"profitability, sales, capital"*, 20 trường trả về cho LLM luôn là `sales`, `equity`, `assets`, `debt`, `capex`, `volume`, `returns`. Toàn bộ 4,500+ trường Alternative Data bị cắt đứt.
   - **Tàn dư nối chuỗi f-string trong `alpha_agent.py`**: Mã fallback `mutate_expression` vẫn tự động bọc cứng `divide(..., add(ts_std_dev(...), 0.001))`.
   - **Áp lực chọn lọc sinh tồn (Survival Bias) của Simulator**: Bất kỳ tín hiệu nào không decay hoặc không neutralize phân ngành đều trượt ngay vòng mô phỏng do Turnover cao (> 100%) hoặc Market Beta.

---

## 2. Bằng chứng Thực nghiệm từ 3 Subagents

### Task 1: Kiến trúc Hypothesis & Thuật toán Truy xuất Trường động (Subagent 1)
- **Thiết kế hiện tại:** Bị nghẽn bởi arXiv seed lặp lại ở initial run và từ điển tĩnh `THEME_TEMPLATES` ở pivot run. Kết quả: 7/30 hypothesis trong DB là *"Intermarket Macro Shifts & Sector Rotation"*, 9/30 là *"Fundamental Operating Profitability"*.
- **Hành vi `_select_prompt_fields`:**
  * Bị hiện tượng *Metric Stem Crowding*: Với Social Sentiment, 18/20 trường là biến thể của `scl12_*` và `snt_*`, 0 trường Fundamental để làm biến kiểm soát.
  * Bị hiện tượng *Semantic Hallucination*: Với Macro, kéo về 6 bản sao của giá ETF SPY và 3 bản sao dividend yield.
  * Hiện tượng *Fallback Collapse*: Khi đưa trường phi giá nhưng không phân tầng, LLM sinh biểu thức bị lỗi AST Unit Gate (`cannot combine operand units: [None, None]`), dẫn đến 100% biểu thức bị reject và hệ thống tự động fallback về 3 biểu thức mặc định: `ts_decay_linear(anl4_capex_std, 5)`, `ts_zscore(anl4_ebitda_std, 5)`, `group_zscore(adv20, subindustry)`.
- **Kết luận:** BẮT BUỘC PHẢI SỬA CẢ HAI. Nếu chỉ sửa hypothesis mà không sửa truy xuất trường thì biểu thức sẽ bị reject và rơi về fallback cũ.

### Task 2: Kiểm toán Tàn dư Prompt & Template Injection (Subagent 2)
- **Tàn dư phát hiện:** `compress_correlation_feedback` in raw expression `AVOID '<expr>'`; `parent_telemetry` in raw parent expression; `alpha_agent.py:738-878` chứa khối f-string concatenation luôn chạy do dòng 721 thiếu lệnh `return`.
- **Bằng chứng A/B test thực tế:**
  * Nhóm A (Current raw AVOID): Bị hiệu ứng *Inverse Token Swapping* (đảo `add` thành `subtract` nhưng giữ nguyên 100% khung AST bọc ngoài và phân ngành subindustry).
  * Nhóm B (Debiased abstract): Bị hiện tượng *Inductive Canonical Attraction* (LLM tự động co cụm 87.5% vào `group_neutralize(ts_decay_linear(...))` do pre-training prior).
  * Kiểm nghiệm Pink Elephant: Inject raw parent expression khiến 100% (4/4) biểu thức sao chép nguyên khung AST của parent và chỉ đổi 1 số lookback duy nhất (ví dụ 10 -> 22).

### Task 3: Áp lực Chọn lọc của Simulation Gates (Subagent 3)
- **Bản chất toán học:** Công thức WQB $\text{Fitness} = \text{Sharpe} \times \sqrt{|\text{Returns}| / \text{Turnover}}$. Giảm Turnover từ 0.70 xuống 0.07 làm tăng Fitness lên gấp 3.16 lần. Do đó `ts_decay_linear` là phương tiện dễ nhất để pass gate.
- **Dữ liệu 40 submission thật trên WQB:** 97.5% có `ts_decay_linear`, 97.5% có `group_neutralize`, 95.0% hội tụ vào `group_neutralize(ts_decay_linear(..., d), subindustry)`.
- **Thực nghiệm LLM Gate Pressure:**
  * Prompt A (Ép Sharpe $\ge 1.25$, Turnover $\le 0.70$ ngay từ đầu): 100% biểu thức tự động bọc `ts_decay_linear(rank(...) +- rank(...), 10-40)`. Mọi sáng tạo bị bóp nghẹt.
  * Prompt B (Khám phá raw signal độc lập): 100% biểu thức sinh ra các mối quan hệ kinh tế phức tạp, sâu sắc (inventory vs cash flow, margin expansion vs volume surge, VWAP divergence vs ROA).
- **Kết luận:** Áp dụng triết lý phân tầng nghiêm ngặt (Strict Two-Stage Decoupling): Tầng 1 (LLM) chỉ sinh Raw Economic Signal không áp lực gate; Tầng 2 (Engine tự động) lo việc tối ưu decay, neutralization và `trade_when`.

---

## 3. Kế hoạch Hành động Cải tổ Kiến trúc (Actionable Roadmap)

1. **Cải tổ Tầng Sinh Giả thuyết (Hypothesis Layer):**
   - Xóa bỏ từ điển tĩnh `THEME_TEMPLATES` trong `manager.py`.
   - Dùng LLM formulate hypothesis hoàn toàn dựa trên bản đồ khoảng trống trong `FactorCartography`.
   - Luân phiên offset ngẫu nhiên khi cào bài báo arXiv.
   - Lưu bền vững `target_categories` và `target_field_keywords` vào SQLite.

2. **Cải tổ Tầng Truy xuất Trường (Field Retrieval Layer):**
   - Áp dụng hạn ngạch phân tầng cứng (Hard Stratified Quotas): 40% Alternative Data mục tiêu, 25% Fundamental Control, 20% Price/Volume, 15% Group Classification.
   - Bổ sung khử trùng lặp gốc chỉ số (Metric Stem Deduplication) để không bao giờ lấy quá 1 biến thể của cùng một trường.

3. **Thanh trừng Triệt để Raw Expression Injections & Tàn dư F-string:**
   - Xóa bỏ hoàn toàn việc in raw expression trong feedback, prompt cấm và parent telemetry.
   - Cung cấp 5 mẫu hình toán tử trực giao (Orthogonal Structural Archetypes: Valuation Ratio, Momentum Divergence, Volatility Dispersion, Conditional Regime Trigger, Cross-sectional Dispersion) để giải trừ thiên kiến mặc định của LLM.
   - Xóa bỏ toàn bộ các khối f-string ghép chuỗi trong `alpha_agent.py:738-878`.

4. **Triển khai Quy trình Tối ưu hóa Hai Tầng (Strict Two-Stage Decoupling):**
   - Tầng 1: LLM tạo Raw Alpha thô, tập trung 100% vào trực giác kinh tế, cấm tự bọc decay/neutralization.
   - Tầng 2: Hệ thống tự động chạy Grid Search Decay Window ($d \in \{3, 5, 8, 10, 15, 20\}$), gán `trade_when`, và chọn mức độ trung hòa (`subindustry` / `sector`) để tối ưu hóa Sharpe và Turnover.
