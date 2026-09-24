# BÁO CÁO AUDIT NGỮ NGHĨA VÀ CONTEXT TOÀN BỘ CÁC LLM NODE TRONG TRACE bb8690df69718a7915c9a385dabd98d6

**Người thực hiện**: Subagent Chuyên trách Audit Ngữ nghĩa & Context LLM  
**Tài liệu & Dữ liệu nguồn**: 
- Langfuse Trace: `.local/trace_bb8690df.json` (Trace ID: `bb8690df69718a7915c9a385dabd98d6`)
- Tổng số quan sát: 151 observations (26 LLM generations, 31 simulations, 28 evaluations)
- Codebase tham chiếu: `src/brain_research/` (`application/`, `agents/`, `graph/nodes/`)

---

## TỔNG QUAN PHÁT HIỆN HỆ THỐNG
Cuộc điều tra sâu vào 26 cuộc gọi LLM đã bóc tách toàn bộ bức tranh ngữ nghĩa xuyên suốt từ khâu nảy sinh ý tưởng, lập giả thuyết, sinh biểu thức toán học, đột biến tinh chỉnh, đến phản tư chiến lược và đúc kết khoa học. 

Hệ thống bộc lộ **5 lỗ hổng ngữ nghĩa mang tính hệ thống**:
1. **Lỗi Regex Redaction phá hủy ngữ nghĩa (`[formula omitted]`)**: Bộ lọc che dấu công thức xóa nhầm toàn bộ các mệnh đề giải thích tài chính đặt trong dấu ngoặc đơn thông thường, biến định nghĩa R&D/SG&A và Option Skew thành `[formula omitted]` trước khi đưa vào LLM lập giả thuyết.
2. **Cắt cụt xâu thô bạo (`[:256]` Truncation)**: Chủ đề nghiên cứu bị cắt cụt giữa chừng ngay từ đầu khiến context bị sứt mẻ.
3. **Mâu thuẫn ngữ nghĩa & Tự ý biến dạng giả thuyết (Semantic Distortion)**: Khi đối mặt với catalog thiếu hụt trường Dữ liệu Quyền chọn (Option IV Skew), LLM sinh biểu thức tự ý vứt bỏ cánh Skew/Tail Risk và tự viết lại giả thuyết thành "Operating Guidance & Profitability".
4. **Lỗi thứ nguyên kép (Dual Dimensional Errors)**: 
   - *Thứ nguyên tài chính*: LLM cộng trực tiếp dòng tiền dự báo 1 năm (`anl4_fcf_mean`) với tài sản vô hình tích lũy trên bảng cân đối kế toán (`acquired_finite_intangible_assets_total`) mà không khấu hao (cộng Flow với Stock).
   - *Thứ nguyên cú pháp AST*: Do compiler coi `group_rank` là `unit: None`, các nỗ lực chuẩn hóa `1 - rank` hoặc `rank - 1.0` (theo chỉ thị của Strategist) bị compiler đánh sập với lỗi `cannot combine numeric literal with non-dimensionless operand`.
5. **Nghịch lý phản tư và Vòng lặp dao động con lắc (Strategist Pendulum Oscillation)**: Strategist liên tục dao động giữa việc cấm phép nhân (`multiply`) ép sang phép cộng (`add`), rồi khi Sharpe sụp đổ lại cấm phép cộng ép quay lại phép nhân. Cuối cùng, dù alpha đạt Sharpe 1.23, Fitness 0.85, PnL > $3,000,000, ban giám đốc vẫn kết luận "Bác bỏ hoàn toàn giả thuyết" dựa trên một loạt thí nghiệm vốn chưa từng chạm đến dữ liệu Quyền chọn!

---

## TRỤC 1: TẦNG NGHIÊN CỨU & GIẢ THUYẾT (`llm:LLMResearchIdea`, `llm:ResearchHypothesisBatch`)

### 1. Phân tích Node `a89eba365a773ad3` (`LLMResearchIdea`)
- **Vai trò**: Trưởng nhóm nghiên cứu định lượng khởi tạo ý tưởng alpha ban đầu.
- **Input Prompt**: Theme `FUNDAMENTAL_VALUATION`, Universe `TOP3000`, Region `USA`.
- **Output JSON**:
  - `anomaly_name`: *"Intangible-Adjusted Free Cash Flow Yield Divergence and Downside Skew Dislocation"*
  - `economic_rationale`: Khái niệm kinh tế rất mạch lạc: Chuẩn mực kế toán GAAP bắt buộc vốn hóa chi phí tri thức (R&D và SG&A tổ chức) vào chi phí kỳ, làm suy giảm giả tạo dòng tiền hoạt động và lợi nhuận báo cáo. Các bộ lọc định giá truyền thống (EV/EBITDA, P/B) phân loại nhầm các doanh nghiệp sáng tạo là "đắt đỏ". Bằng cách vốn hóa tài sản vô hình để điều chỉnh FCF Yield, kết hợp với Option Implied Volatility Skew (độ dốc nụ cười biến động quyền chọn) để lọc rủi ro vỡ nợ cánh trái (left-tail solvency risk), mô hình kỳ vọng tạo ra alpha vượt trội và tránh được "bẫy giá trị" (value traps).
  - `holding_horizon_days`: 42 ngày (6 tuần).
  - `target_categories`: `FUNDAMENTAL`, `OPTION`, `ANALYST`, `PRICE VOLUME`.
  - `falsification_criteria`: 4 tiêu chí kiểm định khắt khe (Fama-French 6-factor alpha t-stat < 2.0; IV Skew không giảm được drawdown; alpha bị tập trung ở decile thanh khoản thấp nhất; alpha suy giảm về 0 sau 5 ngày công bố báo cáo tài chính).
- **Đánh giá tài chính**: Luận điểm tài chính hoàn toàn vững chắc, dựa trên các nghiên cứu uy tín (Lev & Gu, 2016; Peters & Taylor, 2017; Xing, Zhang, Zhao, 2010). Không có hiện tượng hallucination dữ liệu phi thực tế ở bước này.

### 2. Phân tích Node `34ff3a6c7a4721fb` (`ResearchHypothesisBatch`)
- **Vai trò**: Chuyên viên lập kế hoạch giả thuyết chi tiết từ Research Dossier.
- **Sự cố rụng thông tin và xung đột ngữ nghĩa nghiêm trọng**:
  
  #### (a) Lỗi Regex Redaction xóa sạch định nghĩa cốt lõi thành `[formula omitted]`
  - **Chứng cứ Code**: `src/brain_research/application/hypothesis_planning.py:29-65`
    ```python
    _FORMULA_CALL_START = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z_][A-Za-z0-9_]*\s*\(")
    ```
    Hàm `_redact_balanced_formula_calls` nhằm mục đích che dấu công thức toán mẫu, nhưng regex lại khớp với **mọi từ tiếng Anh có mở ngoặc đơn `word (`**.
  - **Chứng cứ Input Prompt của `34ff3a6c7a4721fb` (Claim-1 & Claim-2)**:
    - *Claim-1*: `"Economic Rationale: Standard GAAP accounting mandates immediate expensing of knowledge capital [formula omitted], which structurally depresses reported operating earnings..."`
      *(Gốc từ LLMResearchIdea: `knowledge capital investments (R&D and organizational capital embedded in SG&A)` -> Bị xóa thành `[formula omitted]`!)*
    - *Claim-2*: `"When option markets price subdued downside tail [formula omitted], it confirms that depressed headline multiples reflect accounting conservatism..."`
      *(Gốc từ LLMResearchIdea: `downside tail risk (measured by a flat out-of-the-money put-call implied volatility smirk)` -> Bị xóa thành `[formula omitted]`!)*
    - **Hậu quả**: Hai khái niệm then chốt nhất của toàn bộ đề tài nghiên cứu: (1) R&D/SG&A capitalization và (2) OTM put-call implied volatility smirk bị biến mất thành `[formula omitted]` trước khi đến được tai Hypothesis Planner!

  #### (b) Cắt cụt xâu thô bạo (`[:256]` Truncation)
  - **Chứng cứ Code**: `src/brain_research/graph/nodes/hypothesis_nodes.py:1208-1212`
    ```python
    anomaly_name = (
        packet.hypothesis_payload.anomaly_name
        if packet.hypothesis_payload
        else packet.hypothesis[:256]
    )
    ```
  - **Chứng cứ Input Prompt của `34ff3a6c7a4721fb`**:
    `Research Topic / Anomaly: Intangible-Adjusted Free Cash Flow Yield Divergence and Downside Skew Dislocation: Standard GAAP accounting mandates immediate expensing of knowledge capital investments (R&D and organizational capital embedded in SG&A), which structurally depresses report`
    *(Cắt cụt đúng 256 ký tự ngay tại từ `report`! Trong khi trường `packet.title` chứa tên anomaly đầy đủ thì không được dùng).*

  #### (c) Rụng thông tin Horizon và Falsification Thresholds
  - `holding_horizon_days`: Từ 42 ngày (`LLMResearchIdea`) bị LLM tự ý nâng lên 63 ngày (`ResearchHypothesisBatch`).
  - `falsification_criteria`: Bị lược bỏ 2 tiêu chí sống còn (thanh khoản sub-universe và hành vi sau kỳ báo cáo earnings).
  - `falsification_thresholds`: Trả về mảng rỗng `[]` mặc dù system prompt yêu cầu định lượng rõ ràng.

  #### (d) Phớt lờ Negative Research Memory
  - Trong input prompt của `34ff3a6c7a4721fb`, mục `Actual Research Findings` có tới 5 cảnh báo:
    - *"The hypothesis that idiosyncratic tail-risk and lottery anomalies can be captured via 30-day option implied volatility skew is structurally rejected in broad cross-sectional equity universes (Top 3000)."*
    - *"Avoid repeating mechanisms already represented in this memory."*
  - Bất chấp lời cảnh báo này, `ResearchHypothesisBatch` vẫn cố chấp chọn `Option` trong `target_categories` và `longitudinal_normalized_put_call_skew` trong `target_proxies`.

---

## TRỤC 2: TẦNG SINH BIỂU THỨC ALPHA (`llm:GeneratedAlphaBatch`)

### 1. Phân tích Node `18afbc8fef14766e` (`GeneratedAlphaBatch`)
- **Vai trò**: Sinh mã FASTEXPR biểu diễn giả thuyết đầu tư.
- **Input Prompt Context Mismatch**:
  - Giả thuyết đưa vào yêu cầu: *"Firms exhibiting elevated intangible-adjusted free cash flow yields relative to their headline enterprise valuation multiples, conditioned on subdued downside implied volatility skew..."*
  - Tuy nhiên, danh sách trường được cấp phép trong prompt:
    - `Allowed fields by Category`: **HOÀN TOÀN KHÔNG CÓ TRƯỜNG OPTION / SKEW NÀO!**
    - `SEMANTIC INTENT CONTRACT` (Code: `src/brain_research/application/generation.py:2560`):
      ```text
      SEMANTIC INTENT CONTRACT:
      Construct FASTEXPR candidate expressions incorporating the target economic intents listed below using catalog-supported fields.
      - earnings: operating_profit_before_depr_amort_min_guidance_qtr
      - profitability: fscore_bfl_profitability
      ```
    - Các trường Fundamental chỉ gồm: `assets`, `sales`, `ebitda`, `equity`, `working_capital`. Không có trường chi phí R&D, không có SG&A, không có dòng tiền tự do FCF thực tế.

### 2. Sự bóp méo ngữ nghĩa và hiểu lầm tai hại của LLM:
- **Tự ý viết lại giả thuyết (Silently Rewriting Hypothesis)**:
  Nhận thấy không có dữ liệu Skew hay Intangible, LLM trong output JSON đã tự tiện viết lại trường `hypothesis` thành:
  `"hypothesis": "Firms with elevated forward guidance on operating profitability relative to their capital base, reinforced by superior fundamental cash flow efficiency, generate positive abnormal returns..."`
  -> **LLM đã vứt bỏ 100% vế Implied Volatility Skew và Intangible Capitalization!**
- **Hiểu sai ngữ nghĩa nghiêm trọng giữa "Guidance Floor" và "Realized Cash Flow"**:
  - LLM sử dụng trường `operating_profit_before_depr_amort_min_guidance_qtr` (Mô tả catalog: *Minimum guidance value for Earnings before interest, taxes, depreciation and amortization*) như thể nó là dòng tiền hoạt động thực tế.
  - LLM sinh ra 3 biểu thức ban đầu:
    1. `group_neutralize(ts_decay_linear(add(group_rank(divide(ts_backfill(operating_profit_before_depr_amort_min_guidance_qtr, 60), ts_backfill(assets, 60)), subindustry), group_rank(ts_backfill(fscore_bfl_profitability, 60), subindustry)), 20), subindustry)`
    2. Chia `operating_profit_before_depr_amort_min_guidance_qtr` cho `sales`.
    3. Lấy `subtract(operating_profit_before_depr_amort_min_guidance_qtr, avg_ebitda_quarterly_estimate)`.
  - **Hậu quả tài chính**: Minimum guidance là kịch bản sàn bi quan nhất mà doanh nghiệp công bố để phòng ngừa rủi ro pháp lý. Doanh nghiệp có minimum guidance thấp thường đang gặp khủng hoảng hoặc chịu áp lực bán tháo. Khi nắm giữ 20-60 ngày, tín hiệu này chịu drift âm trầm trọng.
  - Kết quả backtest của 3 biểu thức ban đầu:
    - Candidate 1 (`58518e`): Sharpe **-0.31**, PnL **-$830,762**
    - Candidate 2 (`8c6ed4`): Sharpe **-0.29**, PnL **-$788,063**
    - Candidate 3 (`c07769`): Sharpe **-0.77**, PnL **-$1,160,148**

---

## TRỤC 3: TẦNG ĐỘT BIẾN & TINH CHỈNH CHIẾN LƯỢC (`llm:AlphaRefinementResponse` - 9 Calls)

### 1. Ma trận 9 cuộc gọi Refinement
| Call # | Observation ID | Target / Input Context | Hành động của LLM & Biểu thức sinh ra | Kết quả / Phản hồi Compiler & Sim |
|---|---|---|---|---|
| **1** | `e2b1ab0af9091779` | Fail do guidance âm. Cần chuyển sang FCF. | Đổi sang `anl4_fcf_mean` + `acquired_finite_intangible_assets_total`. Dùng `subtract(1, group_rank(divide(cap, ebitda)))`. | **Lỗi Compiler FASTEXPR**: Unit mismatch với số 1. |
| **2** | `5bff8c61cc4439f0` | Nhận lỗi compiler `subtract(1, ...)`. | Thay bằng `multiply(group_rank, group_rank)`. Sinh ra `candidatepk-refine-0ad12edf`. | **Đột phá**: Sharpe 0.89, Fitness 0.68, PnL $3.62M, TO 1.6%. |
| **3** | `9089c9e3dcbb0f92` | Strategist chỉ thị: Center ranks (-0.5), chia return vol. | Viết `add(add(group_rank, group_rank), -1.0)` và chia `ts_std_dev(returns, 63)`. | **Lỗi Compiler FASTEXPR**: Unit mismatch với số -1.0. |
| **4** | `3b8ac329f877b164` | Nhận lỗi compiler `add(..., -1.0)`. | Xóa `-1.0`, giữ lại chia volatility. Sinh ra `candidatepk-refine-22ee0e6e`. | Sharpe tụt xuống 0.79, Sub-universe Sharpe sụp xuống 0.25! |
| **5** | `0258cc8072bebf6f` | Strategist cấm chia vol; yêu cầu consensus drift z-score. | Dùng `ts_zscore(anl4_fcf_mean, 40)` và `signed_power(..., 1.25)`. Sinh ra `1ea27d24`. | **Rất tốt**: Sharpe 1.16, Fitness 0.76, Drawdown 3.69%. |
| **6** | `c3b6f7d6f974bf5f` | Strategist chê 169 long quá ít, bắt chuyển sang phép cộng `add`. | Chuyển sang `add(group_rank, group_rank)`, **bỏ luôn chia market cap (`cap`)**! | **Thảm họa**: Sharpe sụp đổ về 0.24, 0.05, -0.14. |
| **7** | `855c262f5fb862af` | Strategist nhận ra sụp do thiếu cap, bắt rollback về `1ea27d24`. | Khôi phục phép nhân và `/ cap`. Sinh ra `candidatepk-refine-979b494e`. | **ĐỈNH CAO**: Sharpe 1.23, Fitness 0.85, PnL $3.01M! |
| **8** | `310cf6cd84156ab1` | Strategist chê tập trung vốn, CẤM phép nhân, BẮT dùng phép cộng. | Tuân thủ tuyệt đối: dùng `add(group_rank, group_rank)` và `min(...)`. Sinh ra `c07d54b2`. | Sharpe tụt thảm hại từ 1.23 xuống 1.04, 0.32, -0.37. |
| **9** | `bf565d34fe3b3960` | Strategist nhận ra phép cộng làm loãng, CẤM cộng, BẮT nhân. | Rollback về `979b494e`, nhân với `anl4_fcf_number`, tăng decay lên 22-25. | Vòng lặp kết thúc. |

### 2. Hai phát hiện sâu sắc về lỗi thứ nguyên và chỉ thị
#### (a) Lỗi thứ nguyên kinh tế: Stock-Flow Mismatch
Xuyên suốt từ Call 1 đến Call 9, LLM sử dụng cấu trúc:
`add(ts_backfill(anl4_fcf_mean, 60), ts_backfill(acquired_finite_intangible_assets_total, 120))`
- `anl4_fcf_mean`: Dòng tiền tự do dự phóng hàng năm (đơn vị: USD/năm - đại lượng **Flow**).
- `acquired_finite_intangible_assets_total`: Giá trị tài sản vô hình tích lũy từ các thương vụ M&A trong quá khứ nằm trên bảng cân đối kế toán (đơn vị: USD tài sản - đại lượng **Stock**).
- Việc cộng trực tiếp một đại lượng Stock với Flow là sai lầm căn bản trong phân tích tài chính doanh nghiệp. Lẽ ra tài sản vô hình phải được trích khấu hao (amortization flow) hoặc chi phí R&D phải được vốn hóa theo mô hình khấu hao lũy kế.

#### (b) Nguồn gốc lỗi thứ nguyên cú pháp `subtract(1, group_rank)` và `add(..., -1.0)`
- **Tại sao LLM làm như vậy?**
  1. Với `subtract(1, group_rank(divide(cap, ebitda), subindustry))`: Tỷ số Cap/EBITDA càng cao thì cổ phiếu càng đắt. Sau khi `group_rank`, cổ phiếu đắt nhất có điểm 1.0, rẻ nhất có điểm 0.0. LLM muốn biến thành tín hiệu Value (rẻ thì điểm cao) nên thực hiện phép đảo ngược đại số hiển nhiên: $1 - Rank$.
  2. Với `add(..., -1.0)`: Xuất phát trực tiếp từ chỉ thị của Strategist tại Loop 2: *"Center and symmetrically balance the interacting yield ranks (e.g. subtract 0.5 or apply group_zscore)"*. LLM cộng 2 rank [0, 1] được [0, 2], rồi cộng với `-1.0` để dịch tâm về [-1, 1].
- **Lỗ hổng của Prompt**:
  - Prompt có câu nhắc nhở chung chung: *"Numeric literals are dimensionless: never mix a numeric literal directly with a non-dimensionless field/expression in add/subtract."*
  - Tuy nhiên, trong hệ thống kiểu của FASTEXPR AST Validator, toán tử `group_rank` trả về kiểu dữ liệu có `unit: None` (chứ không phải `dimensionless`). Do đó compiler quăng lỗi: `operator 'subtract'/'add' cannot combine numeric literal with non-dimensionless operand unit: None`.
  - Prompt không hề giải thích rằng `group_rank` bị coi là `unit: None` và cấm dùng hằng số số học, mà phải dùng toán tử chuyên dụng `reverse(...)` hoặc `group_zscore(...)`.

#### (c) Nghịch lý Dao động con lắc (Pendulum Oscillation)
LLM Alpha Refinement tuân thủ chỉ thị rất nghiêm túc, nhưng chính sự tuân thủ này phơi bày mâu thuẫn chỉ đạo của Strategist:
- Loop 4: Bắt bỏ nhân chuyển sang cộng -> Loop 5: Sụp đổ Sharpe.
- Loop 5: Bắt rollback về nhân -> Loop 6: Đạt đỉnh Sharpe 1.23, Fitness 0.85.
- Loop 6: Chê tập trung danh mục, cấm nhân bắt chuyển sang cộng -> Loop 7: Sharpe tụt xuống 1.04.
- Loop 7: Lại chê cộng làm loãng, cấm cộng bắt quay lại nhân!

---

## TRỤC 4: TẦNG PHẢN TƯ CHIẾN LƯỢC & ĐÚC KẾT KHOA HỌC (`SynthesisReflectionDecision` & `finding_synthesis_reflection`)

### 1. Phân tích 7 lượt Quyết định Chiến lược (`SynthesisReflectionDecision`)
- **Chẩn đoán nguyên nhân thất bại**:
  - *Vòng 1 (`d12ba2fe9c710761`)*: Rất chuẩn xác khi chỉ ra rằng việc dùng minimum guidance khiến danh mục chịu drift âm vì đó là ngưỡng sàn rủi ro chứ không phản ánh khả năng tạo tiền thực sự.
  - *Vòng 2 (`2025c9f8bbfeb320`)* & *Vòng 3 (`d77a42b91dacba81`)*: Bị hiện tượng **Đổ lỗi sai (Misattribution)**.
    - Tại Vòng 2, Strategist chỉ thị: *"Incorporate low-turnover risk conditioning by weighting the post-interaction signal inversely by medium-term idiosyncratic volatility (ts_std_dev(returns, 40 to 63))"*.
    - Nhưng khi đưa `ts_std_dev(returns)` vào mẫu số, Sharpe tụt từ 0.89 xuống 0.79 và Sub-universe Sharpe sụp xuống 0.25 (do cổ phiếu biến động mạnh ở các nhóm vốn hóa nhỏ bị phạt nặng vô căn cứ). 
    - Sang Vòng 3, Strategist đổ lỗi cho việc chia volatility và lập tức đưa `divide(..., ts_std_dev)` vào danh sách cấm `forbidden_motifs`.
  - *Vòng 6 (`a322a86ab7d193f2`)*: **Tiêu chuẩn kép tai hại**.
    - Candidate `candidatepk-refine-979b494e` đạt kết quả gần như chạm đích: **Sharpe 1.23** (thiếu đúng 0.02 để vượt 1.25), **Fitness 0.85** (vượt xa hurdle 0.70), **PnL $3,010,129**, **Returns 6.08%**, **Drawdown 4.46%**.
    - Strategist lại coi đây là thất bại nặng vì lỗi `LOW_SUB_UNIVERSE_SHARPE` (0.06 vs 0.53) do danh mục có 169 long, cấm tiệt phép nhân (`multiply`) và power scaling, ép dùng phép cộng `add`. Hành động này đã trực tiếp phá hủy một alpha đang trên đà vượt rào thành công.

### 2. Phân tích 7 lượt Đúc kết Khoa học (`finding_synthesis_reflection`)
- **Thiên kiến bi quan và Bóp méo thực nghiệm (Empirical Distortion)**:
  - Hãy đối chiếu kết luận ở Vòng 7 (`fa9dc6bd062a691d`):
    `"The hypothesis is decisively rejected across all 28 formulations due to structural dimensional mismatch in defining intangible-adjusted FCF and failure to achieve robust sub-universe performance. Adding balance-sheet stocks of acquired finite intangibles directly to annual cash flow streams creates a fundamentally misspecified metric that fails to capture unpriced economic earning power."`
  - **Sự thật thực nghiệm**:
    - Mô hình thực sự tạo ra **hơn $3,000,000 PnL** với Sharpe **1.23** và Drawdown chỉ **4.46%**!
    - Tín hiệu kết hợp giữa Intangible-adjusted FCF yield và Consensus revision momentum hoạt động cực kỳ mạnh mẽ trên thị trường. Nó chỉ gặp vấn đề ở phân lớp cổ phiếu thanh khoản nhỏ trong sub-universe test.
    - Đúc kết kết luận rằng giả thuyết "decisively rejected" và "thất bại trong việc nắm bắt sức mạnh kinh tế" là hoàn toàn bất công và thiếu trung thực với dữ liệu thực nghiệm $3M PnL.
- **Nghịch lý tự vạch trần (Self-Exposing Paradox)**:
  - Trong chính các báo cáo finding (từ Vòng 2 đến Vòng 7), LLM đều ghi nhận:
    `"Furthermore, the operationalized expressions omitted the proposed implied volatility skew conditioning entirely, testing only noisy combinations of analyst FCF and balance-sheet intangible assets divided by market cap."`
  - **Nghịch lý khoa học nghiêm trọng**: Giả thuyết ban đầu về *Implied Volatility Skew* **chưa từng được kiểm chứng thực tế dù chỉ một lần** (do catalog không có trường dữ liệu này). Việc hệ thống tuyên bố "Bác bỏ giả thuyết Implied Volatility Skew" dựa trên 28 biểu thức hoàn toàn không chứa Skew là một sai lầm nghiêm trọng về phương pháp luận khoa học (Methodological Invalidity).

---

## BẢNG TỔNG KẾT ĐỐI CHIẾU CHỨNG CỨ TRACE LANGFUSE

| Hạng mục Audit | Node ID | Trích dẫn Input Prompt | Trích dẫn Output JSON | Bản chất Sai lệch / Mismatch |
|---|---|---|---|---|
| **Lỗi Regex Redaction** | `34ff3a6c7a4721fb` | `"...knowledge capital [formula omitted], which structurally depresses..."` | `"...intangible_capitalized_fcf_to_ev..."` | Mọi từ tiếng Anh mở ngoặc đơn `word (` bị regex che thành `[formula omitted]`, làm mất định nghĩa R&D/SG&A và Option Skew. |
| **Cắt cụt ký tự** | `34ff3a6c7a4721fb` | `"Research Topic / Anomaly: ... which structurally depresses report"` | *(Không thể khôi phục phần đuôi)* | Cắt cụt chuỗi `[:256]` làm sứt mẻ context giả thuyết đầu vào. |
| **Bỏ rơi Skew & Đổi giả thuyết** | `18afbc8fef14766e` | `Research hypothesis: ... conditioned on subdued downside implied volatility skew ...` | `"hypothesis": "Firms with elevated forward guidance on operating profitability..."` | Do catalog không có trường Skew/Option, LLM tự ý bỏ vế Skew và đổi giả thuyết sang Operating Guidance. |
| **Dùng sai trường Guidance** | `18afbc8fef14766e` | `- earnings: operating_profit_before_depr_amort_min_guidance_qtr` | `divide(ts_backfill(min_guidance, 60), assets)` | Dùng mức sàn rủi ro (Minimum Guidance) làm dòng tiền thực tế, khiến cả 3 alpha ban đầu âm nặng (-0.31, -0.29, -0.77). |
| **Stock-Flow Mismatch** | `e2b1ab0af9091779` | Fail check do guidance âm. | `add(anl4_fcf_mean, acquired_finite_intangible_assets_total)` | Cộng trực tiếp dòng tiền năm (FCF - Flow) với tồn kho tài sản vô hình lũy kế (Intangible Assets - Stock). |
| **Lỗi AST Unit Compiler** | `e2b1ab0af9091779` | Directives: inverting valuation. | `subtract(1, group_rank(cap/ebitda))` | `group_rank` trả về `unit: None`, compiler cấm trừ với hằng số `1` (dimensionless). |
| **Lỗi AST Unit Compiler 2** | `9089c9e3dcbb0f92` | Directives: "Center ranks (subtract 0.5)". | `add(add(group_rank, group_rank), -1.0)` | LLM làm đúng theo chỉ thị Strategist nhưng bị compiler đánh sập vì `add(..., -1.0)` vi phạm unit. |
| **Dao động con lắc** | `a322a86ab7d193f2` vs `b8cd23c94c63e5bb` | Loop 6: Candidate đạt Sharpe 1.23, Fitness 0.85, PnL $3M. | Loop 6: Cấm `multiply`, bắt `add`. Loop 7: Cấm `add`, bắt `multiply`! | Strategist mâu thuẫn, liên tục cấm và bắt xen kẽ giữa phép nhân và phép cộng, làm mất đà tối ưu alpha. |
| **Đúc kết thiếu trung thực** | `fa9dc6bd062a691d` | Peak Sharpe 1.23, Fitness 0.85, PnL $3,010,129. | `"The hypothesis is decisively rejected across all 28 formulations..."` | Bác bỏ một alpha sinh lời $3M chỉ vì sub-universe check, đồng thời bác bỏ giả thuyết Skew vốn chưa từng được test! |

---

## KHUYẾN NGHỊ KHẮC PHỤC NGAY CHO CODEBASE

1. **Sửa Regex che công thức (`src/brain_research/application/hypothesis_planning.py`)**:
   - Thay thế `_FORMULA_CALL_START` bằng regex chỉ khớp với danh sách hàm/toán tử có trong catalog (ví dụ: `re.compile(r"(ts_decay_linear|group_rank|rank|ts_zscore|divide|add|multiply)\s*\(")`) thay vì khớp với bất kỳ từ tiếng Anh nào `[A-Za-z_]+ \(`.
2. **Loại bỏ cắt chuỗi `[:256]` (`src/brain_research/graph/nodes/hypothesis_nodes.py`)**:
   - Sử dụng `packet.title` hoặc `packet.hypothesis` đầy đủ với hàm truncate thông minh theo ranh giới câu (`_clean_boundary_truncate`), không cắt ngang từ.
3. **Đồng bộ hóa Contract Catalog và Hypothesis**:
   - Khi Hypothesis yêu cầu các trường không có trong Catalog (như Options IV Skew), Catalog Resolver phải gắn cờ `UNSUPPORTED_HYPOTHESIS_INTENTS` ngay từ đầu để chuyển hướng giả thuyết, tránh để LLM "tự biên tự diễn" đổi giả thuyết.
4. **Cập nhật Unit Metadata cho Compiler AST và Prompt**:
   - Khai báo rõ ràng trong AST Validator: `group_rank` và `rank` có `unit: dimensionless`.
   - Bổ sung vào prompt: Khi muốn đảo ngược rank, hướng dẫn LLM dùng `reverse(group_rank(...))` thay vì `subtract(1, group_rank(...))`; khi muốn chuẩn hóa, dùng `group_zscore` thay vì `add(..., -1.0)`.
5. **Cải tiến logic của Strategist và Synthesis Finding**:
   - Chặn đứng hiện tượng dao động con lắc: Nếu một họ candidate đạt Sharpe > 1.20 và PnL > $2M, cấm Strategist đưa toán tử cốt lõi của candidate đó vào `forbidden_motifs`.
   - Kết luận khoa học phải phân biệt rạch ròi giữa: "Giả thuyết không thể kiểm chứng do thiếu dữ liệu" và "Giả thuyết bị bác bỏ bởi thực nghiệm".
