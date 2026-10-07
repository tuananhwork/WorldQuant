# Báo Cáo Kiểm Toán Độc Lập: Input / Output Các Node LLM Và Đối Chiếu Thực Nghiệm Trace 56c5bfc4ec521dee05de1e668a591a1f

**Trạng thái:** COMPLETED  
**Ngày thực hiện:** 2026-10-06  
**Người thực hiện:** Lead Quantitative Systems Auditor  
**Mục tiêu:** Kiểm toán độc lập trên 2 luồng:  
1. **Luồng 1 (Codebase Contract):** Rà soát toàn bộ hợp đồng dữ liệu Input/Output, schema Pydantic, câu lệnh Prompt, và luồng tiêu thụ downstream của các node LLM (`LLMResearchIdea`, `ResearchHypothesisBatch`, `GeneratedAlphaBatch`, `finding_synthesis_reflection`, `SynthesisReflectionDecision`, `AlphaRefinementResponse`, `SyntaxRepairResponse`).  
2. **Luồng 2 (Live Trace Evidence):** Truy vấn trực tiếp REST API Langfuse trên Trace ID `56c5bfc4ec521dee05de1e668a591a1f` (Run ID: `run-5fe69a9a-a9c6-4c85-bfde-94ab07514ad3`), trích xuất định lượng toàn bộ prompt, completions, token usage, độ trễ và đối chiếu cơ sở dữ liệu SQLite (`data/brain-research.db`).  

---

## 1. Tóm Tắt Định Lượng Thực Nghiệm (Trace Telemetry Summary)

Qua phân tích 21 Observations (trong đó có 6 cuộc gọi `GENERATION` LLM model `gemini-3.8-flash-high`) của Trace `56c5bfc4ec521dee05de1e668a591a1f`:

| # | Node / Observation Name | Observation ID | Input Tokens | Output Tokens | Tỷ lệ Out/In | Prompt Chars (Sys / User) | Output Chars | Chi phí ($) |
|---|---|---|---|---|---|---|---|---|
| **1** | `llm:LLMResearchIdea` (Attempt 1) | `86080a0d5fe65739` | 298 | **1,376** | **4.62x** | 589 / 953 | 2,697 | $0.00166 |
| **2** | `llm:LLMResearchIdea` (Attempt 2) | `f71d38fb13332fb6` | 298 | **1,646** | **5.52x** | 589 / 953 | 2,570 | $0.00194 |
| **3** | `llm:ResearchHypothesisBatch` | `d4210daab542005b` | 3,099 | **2,774** | **0.90x** | 2,240 / 11,827 | 5,041 | $0.00308 |
| **4** | `llm:GeneratedAlphaBatch` | `f275bd3f84a2504a` | 4,522 | **3,717** | **0.82x** | 8,941 / 11,107 | 1,255 | $0.00291 |
| **5** | `llm:finding_synthesis_reflection` | `8dc9636919ad68e7` | 825 | **819** | **0.99x** | 1,279 / 2,047 | 1,727 | $0.00090 |
| **6** | `llm:SynthesisReflectionDecision` | `27ea743b7b227411` | 3,456 | **1,907** | **0.55x** | 5,052 / 6,720 | 2,228 | $0.00166 |
| **TỔNG** | **6 Lượt gọi LLM (1 Iteration)** | — | **12,498** | **12,239** | **0.98x** | **18,690 / 33,607** | **15,518** | **$0.01215** |

---

## 2. Phát Hiện Trọng Yếu Qua 2 Luồng Kiểm Toán (Key Audit Findings)

### Phát Hiện 1: Chuỗi Nhân Quả Tai Hại Bóp Chết Giả Thuyết Sau Đúng 1 Lần Thử (The Catastrophic Causality Chain)

Phân tích sâu trên Trace `56c5bfc4ec521dee05de1e668a591a1f` và cơ sở dữ liệu SQLite phát hiện một chuỗi lỗi dây chuyền mang tính hệ thống:

1. **Gốc rễ 1: Horizon bị ép cứng = 1 ngày trong Hợp Đồng Phân Bổ (`manager.py:101`)**:
   - Mặc dù `LLMResearchIdea` đề xuất `holding_horizon_days: 20`, và `ResearchHypothesisBatch` đề xuất `holding_horizon_days: 30`, lớp `ResearchAllocationContract` tại `src/brain_research/domain/manager.py:101` lại có giá trị mặc định:
     ```python
     class ResearchAllocationContract(StrictModel):
         ...
         target_horizon_days: int = 1  # <-- HARDCODED DEFAULT
     ```
2. **Gốc rễ 2: Bộ lọc tần số `is_field_incompatible_with_short_horizon` xóa sạch trường BCTC cốt lõi (`generator.py:335-348`)**:
   - Khi nhận `target_horizon_days: 1` từ allocation contract, `AlphaGenerator` kích hoạt chế độ `short_horizon = True`.
   - Hàm `is_field_incompatible_with_short_horizon` lập tức tước bỏ toàn bộ các trường BCTC cơ bản: `cashflow_op`, `assets`, `sales`, đưa chúng vào danh sách `unresolved_allocation_fields` với lý do `"unresolved_catalog_field"` (dù các trường này 100% có mặt trong catalog!).
3. **Hậu quả tại Modeler: LLM bị bỏ đói trường dữ liệu, buộc phải dùng trường cổ tức thưa thớt**:
   - Prompt gửi cho `GeneratedAlphaBatch` hoàn toàn sạch bóng các trường dòng tiền, chỉ còn lại trường dự báo cổ tức `anl4_fs_detail_estimates_basic_af_v4_nd_div_mean`.
   - Modeler buộc phải sinh công thức:
     `group_neutralize(add(group_rank(analyst_revision_rank_derivative, subindustry), group_rank(ts_delta(ts_backfill(anl4_fs_detail_estimates_basic_af_v4_nd_div_mean, 20), 20), subindustry)), subindustry)`
4. **Mô phỏng sụp đổ**:
   - Biểu thức mô phỏng trên WorldQuant (ID: `kqg0o03O`) bị âm nặng: **Sharpe = -0.95, Fitness = -0.52, PnL = -$1,865,607**, rớt thảm hại ở kiểm tra `LOW_SUB_UNIVERSE_SHARPE` do dữ liệu cổ tức bị zero-inflated và rỗng ở nhóm vốn hóa nhỏ.
5. **LLM Strategist chẩn đoán xuất sắc nhưng bị Code Python "bức tử" (`decision_nodes.py:1270-1275`)**:
   - Tại Observation `27ea743b7b227411` (`llm:SynthesisReflectionDecision`), LLM nhận định:
     > *"The current alpha candidate completely deviates from the underlying economic hypothesis. Instead of capturing operating cash flow profitability relative to accruals, it combined analyst revision rank with a 20-day change in dividend forecast estimates... The core hypothesis—that cash-flow-driven operating profitability combined with positive analyst cash flow sentiment generates persistent alpha—remains sound and untested."*
   - Strategist chọn: **`CONTINUE_HYPOTHESIS`**.
   - **Tuy nhiên**, mã nguồn Python tại `decision_nodes.py:1270-1275` có logic:
     ```python
     if refl_chosen in ("CONTINUE_HYPOTHESIS",) and curr_sharpe < 0.70 and peak_sharpe < 0.70:
         reason_str = f"SUB_THRESHOLD_SHARPE_PIVOT_NEW_HYPOTHESIS: peak={peak_sharpe:.2f}, curr={curr_sharpe:.2f} < 0.70"
         output["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value
     ```
   - Do candidate đầu tiên có Sharpe -0.95 < 0.70, **code Python lập tức override quyết định của LLM Strategist, vứt bỏ toàn bộ đề tài Cash Flow sang `NEW_HYPOTHESIS` chỉ sau duy nhất 1 lần thử!**

---

### Phát Hiện 2: Tỷ Lệ Token Phình To Dị Thường Tại `llm:LLMResearchIdea` (4.62x - 5.52x)

- **Input:** Chỉ ~300 tokens (vài dòng yêu cầu theme `QUALITY_PROFITABILITY`).
- **Output:** Lên tới **1,376 - 1,646 tokens**!
- **Nguyên nhân trong Codebase (`research_synthesis.py:39-88`):**
  Schema `LLMResearchIdea` bắt LLM phải sinh:
  - `economic_rationale`: 792 ký tự văn tự học thuật dài dặc.
  - `market_mechanism`: 366 ký tự.
  - `falsification_criteria`: Danh sách 3 điều kiện bác bỏ phức tạp (mỗi điều kiện 2-3 câu).
- **Sự lãng phí downstream:**
  Khi kiểm tra toàn bộ luồng sử dụng tại `research_synthesis.py:739-765`, trường `falsification_criteria` trong `LLMResearchIdea` **hoàn toàn KHÔNG BAO GIỜ được đọc**! Nó bị bỏ rơi 100% vì bước tiếp theo (`ResearchHypothesisBatch`) lại bắt LLM viết lại một bộ `falsification_criteria` hoàn toàn mới!

---

### Phát Hiện 3: Sự Trùng Lặp Tam Giác (Triplicate Narrative) Trong `HypothesisFormulation`

- **Nguyên nhân trong Codebase (`domain/models.py:100-150`):**
  Schema `HypothesisFormulation` yêu cầu đồng thời 3 trường văn bản tự sự:
  1. `statement`: Tuyên bố giả thuyết (400 chars).
  2. `rationale`: Căn cứ kinh tế (500 chars).
  3. `mechanism`: Cơ chế thị trường (400 chars).
- **Thực tế Trace `d4210daab542005b`:**
  LLM lặp lại cùng một nội dung (Firms with cash-flow operating profitability outperform accrual peers...) ba lần liên tiếp với câu từ biến tấu nhẹ.
- Ngoài ra, schema còn yêu cầu cả `target_data_descriptions` VÀ `target_field_descriptions`, trong khi dòng 125 của `models.py` chỉ làm nhiệm vụ copy:
  `if descs and not data.get("target_data_descriptions"): data["target_data_descriptions"] = list(descs)`
  Điều này khiến kích thước output JSON bị đẩy vọt lên **5,041 ký tự (2,774 output tokens)**.

---

### Phát Hiện 4: Nghẽn Context Input Prompt Cực Nặng Tại `llm:GeneratedAlphaBatch` (11,107 ký tự User Prompt)

Kiểm toán bóc tách từng phần trong 11,107 ký tự của User Prompt (`f275bd3f84a2504a`):
1. **Khối `RECOMMENDED INTENT GUIDANCE` chiếm 3,559 ký tự**:
   - Chứa thông tin mâu thuẫn: Hướng dẫn LLM tập trung vào `operating_profitability: ebitda`, `operating_cash_flow: operating_income`, nhưng cả 2 trường này đều bị chặn khỏi danh sách trường được phép dùng!
   - Chèn thêm danh sách `Explored fields so far` dài dặc hàng chục trường cũ.
2. **Khối `PRICE VOLUME: subindustry` chiếm 2,618 ký tự**:
   - Dành hơn 2.6k ký tự chỉ để in danh sách các trường grouping và classification lặp đi lặp lại.
3. **Thời gian sinh & Token Output (3,717 tokens)**:
   - Mặc dù JSON output chỉ dài 1,255 ký tự (4 biểu thức), nhưng provider (`gemini-3.8-flash-high`) đã tính tới **3,717 output tokens** do bao gồm cả CoT thinking/reasoning tokens ngầm.

---

### Phát Hiện 5: Dead Field Trong `CandidateBatchDisposition` (`models.py:985-996`)

- Schema `CandidateBatchDisposition` khai báo:
  ```python
  class CandidateBatchDisposition(StrictModel):
      candidate_id: str
      disposition: CandidateDispositionType
      rationale: str = Field(default="", description="Economic and quantitative justification for this disposition")
  ```
- Kiểm tra `decision_nodes.py:840` và `decision_nodes.py:1620`:
  Code Python downstream **chỉ đọc duy nhất `disp.candidate_id` và `disp.disposition`**.
  Trường `rationale` bị bỏ xó 100%, nhưng LLM vẫn phải tốn hàng trăm token viết lý do cho từng candidate trong batch.

---

## 3. Kiến Nghị & Kế Hoạch Sửa Đổi Khuyến Nghị (Actionable Recommendations)

1. **Khắc phục triệt để bẫy Target Horizon (`domain/manager.py:101`)**:
   - Sửa `target_horizon_days: int = 20` (thay vì default = 1) trong `ResearchAllocationContract`.
   - Đồng bộ hóa `target_horizon_days` từ `ResearchHypothesis.holding_horizon_days` sang allocation contract thay vì dùng giá trị mặc định.
2. **Khắc phục bẫy Override `CONTINUE_HYPOTHESIS` (`decision_nodes.py:1270-1275`)**:
   - Cấp ít nhất 2 đến 3 cơ hội thử nghiệm cho một đề tài mới trước khi kích hoạt rule `SUB_THRESHOLD_SHARPE_PIVOT_NEW_HYPOTHESIS`. Nếu LLM Strategist yêu cầu `CONTINUE_HYPOTHESIS` vì nhận diện candidate đầu tiên bị lệch primitive, hệ thống phải tôn trọng quyết định của Strategist.
3. **Cắt tỉa Dead Narrative trong `LLMResearchIdea` (`research_synthesis.py`)**:
   - Loại bỏ trường `falsification_criteria` khỏi `LLMResearchIdea` (vì không node nào dùng, và bước sau tự sinh).
   - Rút gọn `economic_rationale` (max 512 chars) và `market_mechanism` (max 256 chars).
4. **Hợp nhất văn tự trong `HypothesisFormulation` (`domain/models.py`)**:
   - Gộp `statement`, `rationale`, `mechanism` thành 1 trường `statement` duy nhất chứa đầy đủ luận điểm kinh tế.
   - Khai tử trường duplicate `target_field_descriptions` (chỉ giữ `target_data_descriptions`).
5. **Cắt bỏ `rationale` khỏi `CandidateBatchDisposition` (`domain/models.py`)**:
   - Áp dụng nguyên lý Dead Narrative Pruning (tương tự ADR-169): loại bỏ `rationale` khỏi disposition.
