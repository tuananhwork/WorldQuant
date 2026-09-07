# Báo Cáo Kiểm Định: Đánh Giá Toàn Diện Input Prompt LLM, Rủi Ro Dữ Liệu Unknown và Thiên Kiến Hardcode (Prompt Bias & Unknown Metadata Audit)

**Mã tài liệu:** `WQ-REPORT-PROMPT-BIAS-AUDIT-001`  
**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-07  
**Mục tiêu:** Khảo sát và đánh giá toàn diện tất cả các input prompt thực tế đã gửi tới LLM trong trace nghiên cứu `0a73b40b958d8af165f8a12b26f8f7d1` (và đối sánh với trace `0356c2e44c4602d90779f5f054351466`); tập trung vạch rõ các khiếm khuyết do trường dữ liệu bị `unknown` và các chỉ thị `hardcode` gây thiên kiến (bias), ảo giác kinh tế (hallucination) và bế tắc không gian tìm kiếm của mô hình ngôn ngữ lớn.  
**Nguồn tham chiếu:**  
- Observability traces: `0a73b40b958d8af165f8a12b26f8f7d1` & `0356c2e44c4602d90779f5f054351466` (Langfuse ClickHouse database)  
- `src/brain_research/application/generation.py` (logic biên dịch System & User Prompt cho AlphaGenerator)  
- `src/brain_research/application/context_compiler.py` (dynamic guidance, objective hierarchy, semantic fields)  
- `src/brain_research/application/analysis.py` (phân tích fault attribution, peak metrics, synthesis prompt)  
- `src/brain_research/domain/memory.py` (trích xuất fields từ expression, `COMMON_ALPHA_OPERATORS`)  
- `src/brain_research/adapters/direct_api.py` (`_field_specs` và giới hạn nạp `_BASELINE_FIELDS`)  
**Assumption:**  
- Các bản ghi observation có `type = 'GENERATION'` lưu trữ trong ClickHouse phản ánh chính xác 100% nội dung thực tế (system message và user message) mà backend đã chuyển tới LLM endpoint qua OpenAI-compatible client.  
**Câu hỏi mở:**  
- Có nên thiết lập cơ chế tự động suy diễn ngữ nghĩa (heuristic semantic inference) cho các trường chưa có rich metadata (dựa vào hậu tố tên như `_ratio`, `_amount`, `_score`, `_rank`) để loại bỏ hoàn toàn danh mục `unknown` trong prompt hay không?  
**Người/agent tạo:** Codex / DeepSeek Harness  
**Change log:**  
- 2026-09-07: Khởi tạo báo cáo audit chi tiết đánh giá toàn diện các thành phần prompt, phân loại các rủi ro do `unknown` metadata và các cơ chế `hardcode` gây lệch lạc tư duy định lượng của LLM.

---

## 1. Tổng Quan Các Input Prompt Thực Tế Trong Trace

Trong trace sự cố `0a73b40b958d8af165f8a12b26f8f7d1`, có **4 lượt gọi LLM** được ghi nhận:

1. **`llm:GeneratedAlphaBatch` (Lúc 16:56:44.237)**:
   - **System Prompt** (3.626 ký tự): Thiết lập vai trò nhà nghiên cứu định lượng WorldQuant BRAIN, định nghĩa JSON schema `GeneratedAlphaBatch`, quy định cấu trúc FASTEXPR, phân loại nhóm trường dữ liệu và chỉ thị đa dạng hóa.
   - **User Prompt** (6.493 ký tự): Chứa giả thuyết kinh tế, dẫn chứng trích xuất (Empirical Claim), danh sách trường được phép (Allowed fields), toán tử được phép, phản hồi mô phỏng lịch sử, cartography directives và các mẫu tự tương quan cần tránh.

2. **`llm:SynthesisReflection` (3 lượt: 16:58:30.370, 17:00:16.844, 17:03:36.179)**:
   - **System Prompt** (602 ký tự): Yêu cầu đóng vai chuyên gia định lượng phản tư nguyên nhân thành bại và xuất JSON cấu trúc (`conclusion`, `confidence`, `evidence_summary`, `tags`, `next_actions`).
   - **User Prompt** (1.392 – 2.479 ký tự): Báo cáo số liệu thử nghiệm đơn lẻ, chẩn đoán nguyên nhân gốc, cờ ổn định và chi tiết lỗi kiểm duyệt WQB.

---

## 2. Đánh Giá Các Phần Bị "UNKNOWN" và Hệ Quả Gây LLM Bias

### 2.1. Phân loại trường bị `unknown` chiếm đa số tuyệt đối (15/19 trường)
- **Hiện tượng trong Prompt**:
  - Tại phần `CATALOG METADATA`:
    ```text
    - Available Field Categories: ANALYST_ESTIMATES, CLASSIFICATION, FINANCIAL_RATIOS, FUNDAMENTAL_BASIC, PRICE_VOLUME, unknown
    ```
    Danh mục `unknown` bị liệt kê ngang hàng với các nhóm nhân tố chuẩn tắc.
  - Tại phần `Allowed fields by Category`:
    Trong tổng số 19 trường dữ liệu được cấp phát cho LLM, có tới **15 trường (chiếm 78.9%)** bị quy vào nhóm:
    ```text
    - UNKNOWN: capital_expenditure_amount [unknown], capital_expenditure_guidance_value [unknown], capital_expenditure_max [unknown], capital_expenditure_max_guidance_qtr [unknown], capital_expenditure_median [unknown], capital_expenditure_min [unknown], capital_expenditure_reported_value [unknown], capital_expenditure_stddev [unknown], cashflow_efficiency_rank_derivative [unknown], debt_basis_spread_variable_rate [unknown], fscore_bfl_profitability [unknown], fscore_bfl_quality [unknown], fscore_profitability [unknown], fscore_quality [unknown], variable_rate_debt_basis_spread [unknown]
    ```
- **Nguyên nhân kỹ thuật trong Codebase**:
  - Tại `src/brain_research/adapters/direct_api.py` (hàm `_field_specs`, dòng 230–238): API WorldQuant Brain `/data-fields/summary` chỉ trả về ID trần không kèm metadata. Module này chỉ đối chiếu với dictionary hardcode `_BASELINE_FIELDS` gồm đúng 38 trường mẫu.
  - Tất cả 4.507 trường còn lại trong catalog đều bị gán mặc định: `category = "unknown"`, `data_type = "unknown"`, `description = ""`.
  - Tại `generation.py` (hàm `_format_prompt_fields`), khi trường thiếu mô tả và kiểu dữ liệu là unknown, chuỗi định dạng biến thành: `name [unknown]`.
- **Hệ quả gây LLM Bias & Ảo giác**:
  - **Mù tịt ngữ cảnh kinh tế & cấu trúc dữ liệu**: LLM không biết trường là dữ liệu ma trận thời gian chéo (`matrix`) hay vector, đơn vị là tiền tệ USD hay tỷ số phần trăm, tần suất công bố theo quý (fundamental) hay biến động từng phút (tick/trade).
  - **Buộc LLM phải suy diễn dựa trên từ tố (Lexical Hallucination)**: LLM buộc phải đoán mò ý nghĩa từ các đoạn text tiếng Anh trong tên biến (ví dụ: `fscore`, `cashflow`). Điều này dẫn đến việc LLM kết hợp mù quáng 2 thứ hạng F-Score và Cashflow Rank thành phép nhân (`multiply(rank(fscore_bfl_quality), rank(cashflow_efficiency_rank_derivative))`), gây ra sự co cụm trọng số nghiêm trọng ở các đuôi phân phối (`CONCENTRATED_WEIGHT`).

### 2.2. Trục định hướng nghiên cứu bị `Unspecified`
- **Hiện tượng trong Prompt**:
  ```text
  STRUCTURED RESEARCH INSIGHT:
  - Economic Mechanism: Economic driver derived from: Find a bounded cross-sectional signal...
  - Alpha Implication: Direction=Unspecified | Horizon=Unspecified | Goal=Construct orthogonal alpha...
  ```
- **Hệ quả**:
  - Khi `Direction` (Long/Short) và `Horizon` (vòng quay nắm giữ tín hiệu) bị `Unspecified`, LLM không có bất kỳ mỏ neo định lượng nào để chọn tham số cho các toán tử chuỗi thời gian (`ts_decay_linear`, `ts_std_dev`, `ts_zscore`).
  - LLM buộc phải tự bịa ra các con số tùy tiện (như 20 ngày, 10 ngày), dẫn đến sự lệch pha hoàn toàn giữa tần suất tín hiệu và giả thuyết kinh tế ban đầu.

### 2.3. Trích xuất rác Web Scraper thành công thức toán học
- **Hiện tượng trong Prompt**:
  ```text
  Empirical Claim: arXiv.org e-Print archive Materials on this site are not peer-reviewed by arXiv. SEC.gov | Home Skip to search field Secure .gov websites use HTTPS A lock ( Lock A locked padlock ) or https:// means you’ve safely connected to the .gov website.
  Formula patterns extracted from cited sources: Organizer(s)
  ```
- **Nguyên nhân & Hệ quả**:
  - Regex bắt hàm `func_re = re.compile(r"[-+]?[A-Za-z_][A-Za-z0-9_]*(", re.I)` trong `research.py` đã biến từ ngữ pháp số nhiều `Organizer(s)` thành một "công thức toán học được trích dẫn".
  - LLM bị dẫn dụ rằng `Organizer(s)` là một mẫu cấu trúc định lượng cần học theo, gây nhiễu loạn nặng nề quá trình sinh biểu thức toán học.

---

## 3. Đánh Giá Các Phần Bị "HARDCODE" Gây LLM Bias

### 3.1. Bẫy Mâu Thuẫn Logic (Cross-Dataset Double Bind Trap)
- **Hiện tượng trong Prompt**:
  ```text
  CROSS-DATASET & EXPLORATION MANDATE: Combine at least one alternative dataset field (e.g. ANALYST_ESTIMATES) with a core economic driver (FUNDAMENTAL_BASIC or PRICE_VOLUME).
  ```
- **Xung đột chí tử**:
  - Prompt ra chỉ thị mang tính mệnh lệnh: *"Bắt buộc phải kết hợp ít nhất một trường dữ liệu thay thế (ví dụ: ANALYST_ESTIMATES) với trường cốt lõi"*.
  - Tuy nhiên, trong danh sách `Allowed fields by Category` cung cấp cho LLM, **hoàn toàn không có bất kỳ trường nào thuộc nhóm `ANALYST_ESTIMATES`**! (Chỉ có `FUNDAMENTAL_BASIC`, `PRICE_VOLUME`, `UNKNOWN` và `CLASSIFICATION`).
- **Nguyên nhân trong Codebase**:
  - Tại `src/brain_research/application/context_compiler.py` (dòng 548–567), logic tính toán kiểm tra biến `all_catalog_categories` (danh mục của toàn bộ 4.545 trường trong catalog) thay vì kiểm tra danh mục thực tế của tập trường đã chọn lọc đưa vào prompt (`prompt_fields`).
- **Tác động lên LLM**:
  - Đẩy LLM vào tình thế lưỡng nan (Double Bind): Nếu tuân thủ mệnh lệnh, LLM bắt buộc phải tự bịa ra một trường ước tính phân tích (ví dụ: `eps_estimate`) $ightarrow$ bị cổng Static Validation đánh rớt ngay lập tức. Nếu không tuân thủ, mô hình rơi vào trạng thái xung đột chỉ thị giữa System Prompt và User Prompt.

### 3.2. Tiêm Nhiễm Thử Nghiệm Lịch Sử Lệch Lạc (Historical Priming Bias)
- **Hiện tượng trong Prompt**:
  ```text
  Relevant Historical Experiments for this Signal Theme:
  - [FAILED - Concentrated Weight]: 'ts_zscore(ebitda,5)' -> Reason: Concentrated weight exceeded the policy limit. Fix: reduce exposure concentration...
  - Alpha: 'ts_zscore(ebitda,5)' | Sharpe: 0.45 | Turnover: 0.61 | Fitness: 0.20...
    => Biểu thức 'ts_zscore(ebitda,5)' bị vi phạm CONCENTRATED_WEIGHT...
  - [FAILED - High Turnover (0.01)]: 'ts_decay_linear(capex,5)' ...
  ```
- **Thiên kiến gây ra**:
  - Trường `ebitda` **hoàn toàn không có mặt trong danh sách trường cho phép** của vòng nghiên cứu này.
  - Việc nhồi biểu thức chứa trường không hợp lệ làm LLM bị "neo tư duy" (Anchoring Bias) vào khung biểu thức `ts_zscore(...)` và tên biến `ebitda`.

### 3.3. Phản Hồi Turnover Ngược Logic Định Lượng (Inverted Turnover Guidance)
- **Hiện tượng trong Prompt**:
  ```text
  - [FAILED - High Turnover (0.01)]: 'ts_decay_linear(capex,5)' -> Reason: Turnover exceeded the policy limit. Fix: reduce trading churn or sensitivity using available Time Series smoothing or regime-filtering options in context.
    => Biểu thức 'ts_decay_linear(capex,5)' đạt Sharpe=0.16 nhưng bị vi phạm Turnover=0.01. Hãy đề xuất các phương án catalog-valid làm giảm turnover...
  ```
- **Tác hại kinh tế**:
  - Turnover thực tế là `0.01` (ngưỡng sàn tối thiểu `LOW_TURNOVER` của WorldQuant Brain — tín hiệu bị đóng băng, gần như không có giao dịch).
  - Tuy nhiên, prompt dán nhãn là `High Turnover` và yêu cầu LLM *"giảm trading churn"*, *"làm giảm turnover"* bằng cách bọc thêm `ts_decay_linear`.
  - LLM bị "dạy sai" tri thức định lượng: nó tưởng 0.01 là cao và cố gắng tìm cách làm mượt tiếp, khiến turnover càng tụt về 0.00, triệt tiêu hoàn toàn khả năng giao dịch của alpha.

### 3.4. Nhầm Lẫn Cú Pháp: Gộp Toán Tử Thành "Trường Đã Khám Phá"
- **Hiện tượng trong Prompt**:
  ```text
  Cartography & Diversity Directives:
  - Highly saturated themes with high failure rates (AVOID over-using): FUNDAMENTAL_VALUATION
  - Explored fields so far: capex, ts_zscore, ebitda, fscore_bfl_quality, cashflow_efficiency_rank_derivative, exchange, group_scale
  ```
- **Nguyên nhân trong Codebase**:
  - Tại `src/brain_research/domain/memory.py` (dòng 171–200 và dòng 226–229), hàm `extract_expression_fields` lọc toán tử dựa trên một danh sách tĩnh hardcode `COMMON_ALPHA_OPERATORS` gồm đúng 29 từ khóa.
  - Các toán tử phổ biến như `ts_zscore`, `group_scale` và trường phân loại `exchange` **không có tên trong danh sách 29 từ này**.
  - Hàm coi `ts_zscore` và `group_scale` là **Fields** và ghi vào `explored_field_tokens`.
- **Hệ quả gây LLM Bias**: LLM nhận được thông tin sai lệch rằng `ts_zscore` và `group_scale` là các "trường dữ liệu đã dùng", làm méo mó nhận thức cú pháp FASTEXPR của mô hình.

### 3.5. Cấm Đoán Cấu Trúc Cực Đoan (Negative Structural Over-Constraining)
- **Hiện tượng trong Prompt**:
  ```text
  Known High Self-Correlation Directives (Server Feedback):
  The following factor themes and expressions exhibited high self-correlation on the WQB server:
  - AVOID expressions structurally similar to: 'rank(capex / (depre_amort + 0.01)) * rank(ts_decay_linear(ts_delta(returns, 1), 30)) * rank(ts_decay_linear(ts_av_diff(close, 40), 10)) * rank(ts_decay_linear(ts_rank(close / vwap, 60), 80)) * -1' (structural pattern: '*(*(...))', correlated with omKnpVxm, r=1.0000)
  ...
  NEGATIVE CONSTRAINTS & DECORRELATION RULES:
  DO NOT generate expressions matching the saturated structural patterns: *(*(...)), ts_decay_linear(*(...)), ts_decay_linear(...).
  ```
- **Hậu quả ức chế không gian tìm kiếm**:
  - Mẫu `*(*(...))` cấm mọi biểu thức có từ 2 phép nhân lồng nhau.
  - Mẫu `ts_decay_linear(...)` cấm toán tử làm mượt cơ bản nhất của WorldQuant Brain.
  - Các ví dụ cấm correlation đưa vào prompt chứa đầy các trường lạ không có trong catalog (`depre_amort`, `vwap`, `returns`, `cashflow_op`, `current_ratio`), làm loãng ngữ cảnh và chiếm dụng token vô ích.

### 3.6. Quy Chụp Nguyên Nhân Gốc Trong Prompt Phản Tư (`SynthesisReflection`)
- **Hiện tượng trong User Prompt của `SynthesisReflection`**:
  ```text
  Hypothesis ID: hyp-dd5f88dff921
  Hypothesis Statement: Find a bounded cross-sectional signal exploiting high-quality capital efficiency & profitability spread without look-ahead.
  Peak Metrics: {'max_sharpe': 0.0, 'best_turnover': 0.0, 'best_fitness': 0.0...}
  Diagnostic Culprit: rank(fscore_bfl_quality)
  Root Cause: Instability/Drawdown is driven by unconstrained denominator 'rank(fscore_bfl_quality)'.

  Experiment Details:
  - 'group_neutralize(multiply(rank(fscore_bfl_quality),rank(cashflow_efficiency_rank_derivative)),exchange)': Sharpe=-0.37, Turnover=0.01, Fitness=-0.17...
  ```
- **Hệ quả gây thiên kiến phục tùng (Compliance Bias) & Ảo giác**:
  1. **Ảo giác Mẫu số**: Biểu thức thuần túy là phép nhân (`multiply`), không có phép chia hay mẫu số. Nhưng vì prompt người dùng khẳng định chắc nịch: *"Root Cause: Instability/Drawdown is driven by unconstrained denominator 'rank(fscore_bfl_quality)'"*, LLM bị ép phải giải trình theo hướng mẫu số độc hại. Nó hallucinate ra các lập luận kinh tế khiên cưỡng để biện minh cho một "mẫu số không hề tồn tại".
  2. **Bóp méo số liệu `max_sharpe = 0.0`**: Dù Sharpe thực tế là `-0.37`, biến khởi tạo `0.0` trong code khiến prompt báo cáo `max_sharpe: 0.0`, khiến LLM hiểu nhầm rằng biểu thức đã từng đạt mức hòa vốn trong quá khứ.

---

## 4. Kết Luận & Khuyến Nghị Kiến Trúc

Báo cáo kiểm định xác nhận rằng các khiếm khuyết trong prompt trước đây bắt nguồn từ:
1. **Sự đứt gãy trong làm giàu dữ liệu (Data Enrichment Gap)**: Thiếu vắng việc đồng bộ metadata chi tiết từ WorldQuant API khiến phần lớn các trường rơi vào trạng thái `unknown`.
2. **Các ràng buộc cứng thiếu kiểm soát ngữ cảnh (Context-Insensitive Hardcoding)**: Các lệnh cấm cấu trúc cào bằng, các chỉ thị bắt buộc nhóm trường không tồn tại, và danh sách toán tử hardcode không đầy đủ trong bộ nhớ đã làm suy giảm nghiêm trọng chất lượng sinh mã định lượng của LLM.
