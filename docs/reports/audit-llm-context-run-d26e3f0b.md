# Báo cáo Kiểm toán Chuyên sâu: Chuỗi Ngữ cảnh và Các LLM Nodes trong Run 3 (`run-d26e3f0b-7e23-4d46-8d5b-a6dd38e96215`)

**Trạng thái:** RESOLVED (Đã khắc phục hoàn toàn theo Quyết định 110)  
**Ngày cập nhật:** 2026-09-26  
**Mục tiêu:** Kiểm toán toàn diện chất lượng ngữ cảnh, dòng thông tin (information flow), các LLM nodes, prompt templates, cơ chế RAG Vector Store, Field Intent Mapping và sự kết nối giữa Research → Hypothesis → Generation → Analysis trong Run 3 (`run-d26e3f0b-7e23-4d46-8d5b-a6dd38e96215`).  
**Nguồn tham chiếu:**
- `docs/decisions/110-remediate-datafield-lockout-context-flow-and-thematic-rotation.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `CLAUDE.md`
- Database: `data/brain-research.db` (Run ID: `run-d26e3f0b-7e23-4d46-8d5b-a6dd38e96215`)
- Mã nguồn: `src/brain_research/`
**Assumption:**
- Dữ liệu lịch sử trong database `data/brain-research.db` tại Run 3 là bằng chứng thực nghiệm bất biến, phản ánh chính xác chuỗi hành vi thực tế của hệ thống.
- Mã nguồn trong `src/brain_research/` được kiểm toán độc lập dưới vai trò Auditor (chỉ phân tích và chỉ ra bằng chứng, tuyệt đối không can thiệp sửa code).
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Auditor 2 — Chuyên gia kiểm toán Context và LLM nodes  
**Change log:**
- 2026-09-26 — Hoàn thành báo cáo kiểm toán chi tiết chuỗi ngữ cảnh và các LLM nodes của Run 3.
- 2026-09-26 — Toàn bộ các phát hiện đã được khắc phục triệt để trong Quyết định Kiến trúc 110 (`docs/decisions/110-remediate-datafield-lockout-context-flow-and-thematic-rotation.md`).

---

## 1. Tổng quan Kiểm toán & Bối cảnh Thực nghiệm Run 3

Run 3 (`run-d26e3f0b-7e23-4d46-8d5b-a6dd38e96215`) được kích hoạt và vận hành từ `2026-09-25 19:55:21` đến `2026-09-26 01:28:33` UTC với mục tiêu nghiên cứu alpha tự động theo chuẩn WorldQuant BRAIN.

### 1.1. Thống kê Định lượng Tổng thể từ Database (`data/brain-research.db`)

| Thực thể (Entity) | Số lượng ghi nhận | Diễn giải trạng thái / Chi tiết |
| :--- | :--- | :--- |
| **Số Iterations** | **39** | Iteration 1 đến 39 (38 COMPLETED, 1 COMPLETED_WITHOUT_SUBMISSION) |
| **Research Packets** | **79** | 100% sinh từ `PureLLMResearchGenerator` (`synthetic://llm-research/...`) |
| **Research Hypotheses** | **79** | 100% được ánh xạ 1-1 từ 79 research packets |
| **Tổng số Candidates** | **254** | 149 LLM Provider, 49 Catalog Fallback (`-fb-`), 56 Rank Wrapper (`candidatepk-rank-`) |
| **Candidates Được Mô phỏng** | **236** | 236 simulations (224 có metrics đầy đủ, 7 timeouts, 5 skipped) |
| **Candidates Được Đánh giá** | **231** | 100% FAIL (0 passed, tỷ lệ từ chối 100%) |
| **Research Findings** | **66** | Sinh bởi `FindingSynthesizer` (LLM Analysis) |
| **Audit Events** | **863** | Ghi nhận chi tiết từng bước chuyển trạng thái trong LangGraph DAG |
| **Tỷ lệ Trường Khai phá** | **2 / 4,367 (0.046%)** | **100% candidates (254/254) bị giam trong 2 trường cố định** |

### 1.2. Thống kê Hiệu năng Alpha Quan sát được (Simulated Metrics Distribution)

| Chỉ số Định lượng (Metric) | Giá trị Tối thiểu (Min) | Giá trị Trung bình (Avg) | Giá trị Tối đa (Max) | Ngưỡng Chính sách Yêu cầu |
| :--- | :--- | :--- | :--- | :--- |
| **Sharpe Ratio** | -1.170 | 0.123 | 1.280 | $\ge 1.25$ |
| **Fitness** | -0.670 | 0.073 | 0.990 | $\ge 1.00$ |
| **Turnover** | 0.007 (0.7%) | 0.106 (10.6%) | 0.259 (25.9%) | $[0.01, 0.70]$ |
| **Lý do Từ chối Phổ biến** | `LOW_SHARPE` (219/231), `LOW_FITNESS` (220/231), `CONCENTRATED_WEIGHT` (131/231), `LOW_TURNOVER` (4/231) |

---

## 2. Bảng Tổng hợp Kiểm toán các LLM Nodes trong Hệ thống

Hệ thống autonomous alpha research sử dụng 4 cụm LLM nodes chính trong vòng lặp LangGraph:

| Tên Node / Component | Vai trò Thiết kế | Mô hình & Gọi LLM | Đánh giá Tuân thủ Context & Prompt Rules | Đánh giá Dòng Dữ liệu Downstream |
| :--- | :--- | :--- | :--- | :--- |
| **`research_synthesis.py`**<br>`PureLLMResearchGenerator` | Tổng hợp ý tưởng kinh tế, cơ chế thị trường và từ khóa trường dữ liệu | `OpenAICompatibleClient`<br>`complete_json(LLMResearchIdea)` | ⚠️ **CẢNH BÁO:** Đứt gãy dòng memory/experiments; RAG Vector Store bị teo tóp chỉ chứa 101/4,367 trường; magic number `1.25` | ❌ **THẤT BẠI:** Đầu ra `target_field_keywords` bị ghi đè/bóp méo bởi static template từ Manager |
| **`hypothesis_agent.py`** / **`hypothesis_nodes.py`** | Chuyển hóa packet thành giả thuyết toán học có thể kiểm chứng | `OpenAICompatibleClient`<br>`complete_json(HypothesisFormulation)` | ⚠️ **CẢNH BÁO:** Prompt ép buộc fallback vào danh sách hẹp `_CATALOG_INTENT_FALLBACKS`; `allowed_proxy_intents` rỗng | ❌ **THẤT BẠI:** Card tạo ra không chứa allowed proxies, làm tê liệt bộ chọn trường `FieldIntentMapper` |
| **`generation.py`** / **`alpha_agent.py`** / `expression_agent` | Biên dịch ngữ cảnh thành biểu thức toán học FASTEXPR | `OpenAICompatibleClient`<br>`complete_json(AlphaBatchResponse)` | ⚠️ **CẢNH BÁO:** Bị ép nhận các trường cố định; khi bị trùng lặp cấu trúc thì fallback sinh biểu thức thô | ❌ **THẤT BẠI:** 49 candidates bị ép fallback rule-based chia 2 trường `earnings_per_share_minimum` và `cashflow_efficiency_rank_derivative` |
| **`analysis.py`**<br>`FindingSynthesizer` | Phân tích thực nghiệm, chẩn đoán nguyên nhân thất bại và rút ra bài học | `OpenAICompatibleClient`<br>`complete_json(SynthesisReflection)` | ✅ **TỐT:** Chẩn đoán cực kỳ chính xác về sự vô bổ của `earnings_per_share_minimum` | ❌ **BỊ CÔ LẬP:** Báo cáo bài học được ghi vào DB nhưng không được nạp ngược lại cho `research_synthesis` |

---

## 3. Các Phát hiện Kiểm toán Chuyên sâu (Detailed Audit Findings)

---

### Finding 1: Sự Lặp lại Đơn điệu của `target_field_keywords` qua 79 Packets và Cơ chế Ghi đè Từ khóa Tĩnh

#### Bằng chứng Thực tế (Evidence):
Truy vấn bảng `research_packets` trên toàn bộ 79 packets của Run 3 cho thấy `target_field_keywords` chỉ rơi vào đúng **6 cụm từ khóa cố định**:

```python
# Phân bố tần suất target_field_keywords trong 79 packets của Run 3:
['beta', 'correlation', 'adv20', 'cap', 'volatility']                                    # 26 packets (32.9%)
['capital_efficiency', 'profitability', 'roic', 'margin_expansion', 'asset_turnover']    # 17 packets (21.5%)
['earnings_quality', 'accrual', 'operating_cash', 'working_capital', 'persistence']      # 12 packets (15.2%)
['beta', 'correlation', 'returns', 'volume', 'market']                                   # 12 packets (15.2%)
['margin', 'operating_efficiency', 'dupont', 'turnover', 'profit_margin']                 # 9 packets (11.4%)
['beta', 'correlation', 'sales', 'operating_income', 'returns']                           # 3 packets (3.8%)
# Tổng cộng: 79 packets (100%)
```

Chủ đề nghiên cứu (`theme`) cũng chỉ luân chuyển giữa 2 nhãn:
- `institutional_flow`: 41 packets (51.9%)
- `fundamental_quality`: 38 packets (48.1%)

#### Vấn đề (Issue):
Mặc dù LLM Research Generator sinh ra các tiêu đề học thuật rất đa dạng và sắc sảo (ví dụ: *"Cross-Sectional Option Downside Skew Overreaction to Analyst Forecast Dispersion"*, *"Macro Yield Curve Shock Dispersion and Corporate Refinancing Duration Drag"*), nhưng toàn bộ danh sách `target_field_keywords` đưa xuống cho downstream luôn bị trói chặt vào 6 danh sách tĩnh định sẵn.

#### Nguyên nhân Gốc rễ (Root Cause):
1. **Hardcoded Blueprints trong `ResearchOpportunityEngine` (`src/brain_research/application/manager.py` dòng 43-220):**
   Trong `ResearchOpportunityEngine.DYNAMIC_THEME_TEMPLATES`, các mảng từ khóa này được viết cứng làm template cho các `FactorTheme`.
2. **Catalog Bị Bỏ Quên trong `ResearchManager.allocate()` (`src/brain_research/application/manager.py` dòng 34848):**
   Khi `ResearchManager.allocate()` thực hiện phân bổ nghiên cứu, nó gọi:
   ```python
   ranked_opps = self.opportunity_engine.discover_and_rank(
       cartography=self.memory.cartography,
       memory=self.memory,
       portfolio=latest_portfolio,
       # KHÔNG TRUYỀN catalog=current.catalog!
   )
   ```
   Do tham số `catalog` bị `None`, hàm `discover_and_rank` rơi vào nhánh fallback tĩnh:
   ```python
   if catalog is not None:
       cand_fields, matched_descriptors = self._derive_theme_candidate_fields(theme, descriptors)
   else:
       cat_obj = default_catalog() # Chỉ có 101 trường mặc định
       ...
       cand_fields = list(meta.get("target_keywords", [])) # Lấy trực tiếp từ template tĩnh!
   ```
3. **Cơ chế Đóng băng Contract (`_materialize_allocation_contract` trong `hypothesis_contract.py` dòng 301):**
   Khi cơ hội nghiên cứu được chọn, các từ khóa tĩnh này được ghi đè vào `allocation_contract` và truyền xuyên suốt qua `hypothesis_nodes.py` và `expression_nodes.py`, triệt tiêu hoàn toàn sự sáng tạo tự do của LLM.

#### Tác động (Impact):
- Toàn bộ 79 iterations bị ép quay cuồng quanh 6 nhóm khái niệm lặp đi lặp lại.
- Triệt tiêu khả năng khám phá không gian alpha mới ngoài 6 cụm từ khóa này, vi phạm nghiêm trọng Nguyên tắc 3 & 4 của `docs/dev_rules/LLM_PROMPT_RULES.md`.

#### Biện pháp Khắc phục Khuyến nghị (Recommended Fix):
1. Truyền `catalog=current.catalog` từ `ResearchManager.allocate()` vào `self.opportunity_engine.discover_and_rank()`.
2. Loại bỏ các template tĩnh `DYNAMIC_THEME_TEMPLATES` hoặc chuyển đổi cơ chế sinh cơ hội nghiên cứu sang hướng Dynamic Exploration từ Catalog Metadata thực tế.
3. Ưu tiên giữ nguyên `target_field_keywords` và `target_data_descriptions` do LLM Research Generator đề xuất thay vì ghi đè bằng contract tĩnh từ Manager.

---

### Finding 2: "Cái Bẫy Trường Cố định" (`earnings_per_share_minimum` & `cashflow_efficiency_rank_derivative`) trong Field Intent Mapper và Vector Store RAG

#### Bằng chứng Thực tế (Evidence):
1. **Kiểm tra 254 Candidate Expressions của Run 3:**
   - Số biểu thức chứa `earnings_per_share_minimum`: **254 / 254 (100.0%)** (xuất hiện tổng cộng 257 lần).
   - Số biểu thức chứa `cashflow_efficiency_rank_derivative`: **85 / 254 (33.5%)** (xuất hiện trong 100% các biểu thức liên quan đến theme `fundamental_quality`).
   - Tổng số trường catalog độc nhất được sử dụng trong toàn bộ Run 3: **15 trường** (chủ yếu là các trường chuẩn hóa nhóm như `subindustry`, `industry`, `sector`, `pv13_h_min10_top3000_sector` và các biến thể volume/market cap).
   - **4,352 trường còn lại trong catalog 4,367 trường hoàn toàn không bao giờ được chạm tới (tỷ lệ bỏ quên 99.66%).**

2. **Kiểm tra Bộ nhớ Vector Store Qdrant (`data/qdrant_datafield_catalog`):**
   - Số điểm vector (points count) trong collection `wq_datafields`: **101 points**.
   - Toàn bộ 4,367 trường từ snapshot chính thức (`resolve_active_catalog()`) không được đồng bộ đầy đủ vào Qdrant tại runtime (chỉ nạp 101 trường từ `default_catalog()`).

3. **Thực nghiệm Ánh xạ `FieldIntentMapper.map()` trên 79 Giả thuyết của Run 3:**
   ```python
   # Kết quả thực tế khi chạy FieldIntentMapper.map(card) cho cả 79 hypotheses:
   earnings_per_share_minimum: 79 / 79 (100.0%)
   cashflow_efficiency_rank_derivative: 45 / 79 (57.0%)
   # Không có bất kỳ trường nào khác được ánh xạ!
   ```

#### Vấn đề (Issue):
Tại sao dù có 4,367 trường dữ liệu phong phú (gồm hàng trăm trường Analyst, Cashflow, Balance Sheet, Price/Volume, Options Skew), `FieldIntentMapper` luôn luôn chỉ trả về đúng 2 trường cố định này?

#### Nguyên nhân Gốc rễ (Root Cause) — Chuỗi 4 Mắc xích Tê liệt:
1. **Mắc xích 1: `card.allowed_proxy_intents` bị rỗng:**
   Trong `hypothesis_formulation.py` và `hypothesis_nodes.py`, khi `CanonicalHypothesisCard` được tạo ra, trường `allowed_proxy_intents` không được gán giá trị (hoặc bị để mặc định là rỗng).
2. **Mắc xích 2: `_proxy_is_approved` luôn trả về `False` (`src/brain_research/application/pipeline_contracts.py` dòng 1335):**
   ```python
   @staticmethod
   def _proxy_is_approved(card: CanonicalHypothesisCard, candidate: tuple[...]) -> bool:
       _field, kind, _, _ = candidate
       if kind is not MappingKind.APPROVED_PROXY:
           return True
       approved = {_norm(value) for value in card.allowed_proxy_intents}
       return bool(approved and (_norm(_field.name) in approved ...))
   ```
   Do `approved` rỗng, `_proxy_is_approved` luôn trả về `False` cho mọi candidate kiểu `APPROVED_PROXY`.
3. **Mắc xích 3: `_authoritative_regular_candidates` trả về danh sách rỗng `[]`:**
   Dẫn đến biến `eligible` trong `_select_candidate` bị rỗng.
4. **Mắc xích 4: Fallback cưỡng bức về `candidates[0]` kèm thuật toán sắp xếp nghịch đảo:**
   Trong `_select_candidate` (dòng 1358):
   ```python
   if not eligible:
       return candidates[0]  # Luôn lấy phần tử đầu tiên trong danh sách thô!
   ```
   Trong khi đó, danh sách `candidates` thô được sắp xếp bởi `_candidates()` theo tiêu chí:
   ```python
   proxies.sort(
       key=lambda item: (
           _field_authoritative(item[0]),
           str(item[0].data_type or "").lower() == "matrix",
           item[0].is_event is False,
           item[0].coverage if item[0].coverage is not None else -1.0,
           item[2], # Score
           self._candidate_name_key(item), # Tuple tên trường
       ),
       reverse=True, # Sắp xếp giảm dần (Reverse Alphabetical)
   )
   ```
   - **Đối với khái niệm `earnings`:** Trong 214 trường có chứa chữ "earnings", tất cả các trường matrix đều đạt coverage 1.0 và score 0.95. Khi tie-break theo tên giảm dần, chuỗi `"earnings_per_share_minimum"` đứng trước `"earnings_per_share_median_value"` và `"earnings_per_share_average"` vì chữ `'min...' > 'med...' > 'avg...'` theo thứ tự ASCII nghịch đảo! Do đó `candidates[0]` **luôn luôn bất biến là `earnings_per_share_minimum`**.
   - **Đối với khái niệm `profitability`:** Trường `cashflow_efficiency_rank_derivative` có mô tả *"Ranks stocks by their ability to generate cash flows and operational profitability"* với coverage 1.0 (trong khi các trường `fscore_*_profitability` khác chỉ có coverage 0.29 - 0.37). Do đó nó đứng đầu danh sách `candidates[0]` một cách tuyệt đối.

#### Tác động (Impact):
- Toàn bộ hệ sinh thái LLM (từ Alpha Generator đến Catalog Fallback) bị "đầu độc" ngữ cảnh bởi 2 trường này.
- Hệ thống bị mù hoàn toàn trước 4,365 trường dữ liệu định lượng khác của WorldQuant BRAIN.

#### Biện pháp Khắc phục Khuyến nghị (Recommended Fix):
1. Sửa `_proxy_is_approved` trong `pipeline_contracts.py` để nếu `card.allowed_proxy_intents` rỗng, hệ thống sẽ cho phép các proxy hợp lệ được định nghĩa trong `_approved_proxy_names` thay vì trả về `False`.
2. Thêm cơ chế xoay vòng ngẫu nhiên hoặc đa dạng hóa (Rotation / Diversity sampling) khi chọn candidate từ nhóm có cùng điểm số tối đa, thay vì luôn cố định lấy `candidates[0]`.
3. Đồng bộ hóa toàn bộ 4,367 trường từ `resolve_active_catalog()` vào Qdrant Vector Store khi khởi tạo hệ thống.

---

### Finding 3: Đứt gãy Dòng Ngữ cảnh (Context Severance) giữa Research Synthesis, Memory và LLM Generator

#### Bằng chứng Thực tế (Evidence):
1. **Kiểm tra mã nguồn `src/brain_research/agents/research_agent.py` (dòng 344-348):**
   ```python
   def synthesize_pure_llm_packet(self, theme=..., topic=..., goal=..., memory=..., catalog=..., ...):
       ...
       idea, _ = dedup.generate_orthogonal_idea(
           generator=self.research_generator,
           theme=theme_str,
           goal=goal,
           # memory VÀ experiments KHÔNG ĐƯỢC TRUYỀN VÀO!
       )
   ```
2. **Kiểm tra `SemanticResearchDeduplicator.generate_orthogonal_idea` (`src/brain_research/application/research_synthesis.py` dòng 460):**
   Hàm này gọi `generator.generate_idea(theme=theme, goal=goal, feedback=feedback, ...)` mà không nhận cũng như không truyền `memory` hay `experiments`.
3. **Kiểm tra `PureLLMResearchGenerator.generate_idea` (`src/brain_research/application/research_synthesis.py` dòng 320):**
   ```python
   def generate_idea(self, theme=None, goal=None, feedback=None, temperature=0.7, *, memory=None, experiments=None):
       system_prompt, user_prompt = self.build_research_prompt(
           theme=theme,
           goal=goal,
           feedback=feedback,
           # memory VÀ experiments TIẾP TỤC BỊ BỎ QUÊN!
       )
   ```

#### Vấn đề (Issue):
Mặc dù hàm `build_research_prompt` đã được lập trình rất công phu để hiển thị `PRIOR RESEARCH EXECUTIVE SUMMARY` (tóm tắt các giả thuyết và findings trước đó) và `PRIOR PERFORMANCE SIGNALS` (tín hiệu thất bại/thành công từ các thí nghiệm trước), nhưng **các tham số này không bao giờ được truyền tới hàm tạo prompt**.

#### Nguyên nhân Gốc rễ (Root Cause):
Thiếu kết nối tham số (parameter pass-through gap) qua 3 tầng hàm từ `ResearchAgent` → `SemanticResearchDeduplicator` → `PureLLMResearchGenerator` → `build_research_prompt`.

#### Tác động (Impact):
- `memory_section` và `experiments_section` trong user prompt gửi tới LLM Research Generator **luôn luôn là chuỗi rỗng `""` trong suốt 79 packets của Run 3**.
- LLM Research Generator bị "mất trí nhớ hoàn toàn" (zero contextual awareness), không hề biết rằng các ý tưởng trước đó đã thất bại thảm hại ở các chỉ số nào để chuyển hướng nghiên cứu.

#### Biện pháp Khắc phục Khuyến nghị (Recommended Fix):
Bổ sung đầy đủ tham số `memory=memory` và `experiments=experiments` xuyên suốt chuỗi gọi hàm từ `synthesize_pure_llm_packet` xuống `build_research_prompt`.

---

### Finding 4: Bão hòa Cấu trúc (Structural Repeat) & Cơ chế Catalog Fallback Sinh Biểu thức Dị dạng

#### Bằng chứng Thực tế (Evidence):
1. **Phân tích 79 Sự kiện `CANDIDATES_GENERATED` của `expression_agent`:**
   - Tổng số biểu thức do LLM Provider sinh ra: **207 biểu thức**.
   - Tổng số biểu thức bị từ chối bởi bộ lọc trùng lặp cấu trúc (`structural_repeat`): **299 lượt từ chối**.
   - Số lần phải kích hoạt cơ chế `catalog_fallback` (`-fb-`): **59 lần**.
   - Tổng số candidate loại `catalog_fallback` được đưa vào kiểm thử: **49 candidates**.

2. **Các Mẫu Biểu thức Dị dạng do Fallback Sinh ra trong Database:**
   ```lisp
   ;; Phép chia 2 rank của 2 trường cố định:
   group_neutralize(divide(rank(earnings_per_share_minimum), rank(cashflow_efficiency_rank_derivative)), exchange)
   
   ;; Phép nhân zscore của 2 trường cố định:
   group_scale(multiply(zscore(earnings_per_share_minimum), zscore(cashflow_efficiency_rank_derivative)), industry)
   
   ;; Phép cộng rank với reverse rank:
   add(rank(earnings_per_share_minimum), reverse(rank(cashflow_efficiency_rank_derivative)))
   
   ;; Phép trừ zscore:
   group_zscore(subtract(zscore(earnings_per_share_minimum), zscore(cashflow_efficiency_rank_derivative)), country)
   ```

#### Vấn đề (Issue):
Tại sao hệ thống lại sinh ra hàng loạt biểu thức "vô nghĩa về mặt kinh tế" như việc chia hoặc nhân trực tiếp `earnings_per_share_minimum` với `cashflow_efficiency_rank_derivative`?

#### Nguyên nhân Gốc rễ (Root Cause):
1. **Bão hòa Cấu trúc do Bị Giam Cầm trong 2 Trường:** Do prompt của `expression_agent` liên tục chỉ nhận được 2 trường `earnings_per_share_minimum` và `cashflow_efficiency_rank_derivative`, LLM chỉ sau 3-4 iterations đã thử hết các kết hợp toán học cơ bản (`ts_decay_linear`, `group_rank`, `subtract`). Sau đó, mọi biểu thức LLM mới sinh ra đều bị `StrictAstPreflightValidator` từ chối vì trùng fingerprint cấu trúc (`structural_repeat`).
2. **Kích hoạt Cơ chế Fallback Quy tắc (`_catalog_fallback_expressions` trong `generation.py` dòng 434):** Khi toàn bộ biểu thức LLM bị loại, hệ thống tự động gọi hàm `_catalog_fallback_expressions(required_fields=required_intent_fields)`.
3. **Lắp ghép Toán tử Cơ học (Rule-based Brute Force):** Hàm này lấy trực tiếp 2 trường bắt buộc (`earnings_per_share_minimum` và `cashflow_efficiency_rank_derivative`) và ghép nối với các toán tử 2 ngôi (`divide`, `multiply`, `add`, `subtract`, `reverse`) mà không có bất kỳ logic kinh tế định lượng nào.

#### Tác động (Impact):
- 49 candidates dị dạng này làm tiêu tốn thời gian chạy mô phỏng CDP Browser của hệ thống.
- 100% các biểu thức fallback này đều thất bại với Sharpe gần bằng 0 và Fitness dưới 0.1.

#### Biện pháp Khắc phục Khuyến nghị (Recommended Fix):
1. Khi LLM Provider bị bế tắc cấu trúc, thay vì fallback cơ học sinh biểu thức thô, hệ thống cần gửi feedback yêu cầu LLM đổi mới không gian biểu thức (Re-prompting với Negative Constraints).
2. Mở rộng không gian trường dữ liệu như đã nêu ở Finding 2 để giải quyết tận gốc nguyên nhân bão hòa cấu trúc.

---

### Finding 5: LLM Analysis Nhận diện Chính xác Vấn đề nhưng Bị Cô lập Khỏi Luồng Điều phối

#### Bằng chứng Thực tế (Evidence):
Trích xuất từ bảng `research_findings` (66 findings do LLM `FindingSynthesizer` sinh ra trong Run 3):
- **Finding 1 (`finding-7c7b0793e486d0f2`):**
  > *"The fundamental wedge relied on an operating margin anchor combined with market beta and minimum EPS forecasts, which proved too noisy and cross-sectionally sparse to generate persistent risk-adjusted excess returns... Without granular, direct options sentiment metrics, the interaction collapses into noisy, uncompensated low-volatility tilt."*
- **Finding 2 (`finding-61822817ad192445`):**
  > *"The primary failure mode was severe signal stagnation and low turnover (~0.01), driven by the high temporal persistence of quarterly static inputs such as minimum EPS and slow-moving cash flow efficiency derivatives... The formulations lacked explicit balance-sheet leverage metrics."*
- **Finding 4 (`finding-22f4d2bf0ab61c5b`):**
  > *"The primary structural failure mode was low-turnover stagnation driven by high temporal persistence in static quarterly fundamental inputs, specifically 'earnings_per_share_minimum' and slow-moving cash flow efficiency derivatives..."*
- **Finding 10 (`finding-dfe0ab34b7179e91`):**
  > *"Specifically, utilizing static fundamental proxies such as earnings_per_share_minimum introduced excessive temporal autocorrelation, freezing cross-sectional rankings across trading periods and failing WorldQuant turnover hurdles."*

#### Vấn đề (Issue):
LLM Analysis (`FindingSynthesizer`) đã phân tích định lượng cực kỳ thông minh và chỉ ra chính xác 100% thủ phạm gây thất bại là việc lạm dụng trường tĩnh `earnings_per_share_minimum` và `cashflow_efficiency_rank_derivative`. Tuy nhiên, **hệ thống vẫn lặp lại chính xác sai lầm đó thêm 35 iterations nữa**!

#### Nguyên nhân Gốc rễ (Root Cause):
1. **Cô lập Báo cáo Bài học (Finding Isolation):** Báo cáo finding được lưu vào DB (`research_findings`) và cập nhật vào `state.research_memory`, nhưng như đã phân tích ở Finding 3, `ResearchAgent` và `ResearchManager` không nạp các findings này vào prompt của vòng lặp nghiên cứu tiếp theo.
2. **Thiếu Cơ chế Quarantine Trường Tự động:** Mặc dù hệ thống có event `FIELD_QUARANTINED` (ghi nhận 22 lần trong audit log), nhưng logic cách ly trường chỉ áp dụng cục bộ trong một số nhánh của `research_decision`, không cập nhật vào danh sách loại trừ trường toàn cục (`excluded_field_names`) của `FieldIntentMapper`.

#### Tác động (Impact):
- Sự lãng phí tài nguyên tính toán LLM: Hệ thống chi tiền gọi LLM Analysis để rút ra kết luận sâu sắc nhưng lại vứt bỏ kết luận đó và tiếp tục "đâm đầu vào ngõ cụt".

#### Biện pháp Khắc phục Khuyến nghị (Recommended Fix):
1. Nạp danh sách các bài học `key_findings` từ `ResearchFinding` vào System/User prompt của `ResearchAgent` và `HypothesisAgent`.
2. Khi một trường dữ liệu bị xác định là `noisy_subterm` hoặc gây `signal_stagnation` trong 3 iterations liên tiếp, tự động đẩy trường đó vào `state.excluded_field_names` để `FieldIntentMapper` không bao giờ chọn lại trường đó trong cùng một run.

---

### Finding 6: Đánh giá Tuân thủ Quy tắc Prompt (`docs/dev_rules/LLM_PROMPT_RULES.md`)

Kiểm tra đối chiếu toàn bộ các prompt templates và code logic liên quan đến LLM trong `src/brain_research/`:

| Tiêu chí Quy tắc trong `LLM_PROMPT_RULES.md` | Kết quả Kiểm toán | Chi tiết Đánh giá & Bằng chứng |
| :--- | :--- | :--- |
| **1. 100% Pure Standard English** | ✅ **TUÂN THỦ** | 0 ký tự tiếng Việt trong toàn bộ các prompt templates, system instructions, error cues và LLM message payloads. Tiếng Việt được bảo lưu chuẩn xác cho tài liệu và UI. |
| **2. Zero Sample Alpha Hardcoding** | ✅ **TUÂN THỦ** | Không phát hiện các công thức mẫu như `rank(volume)`, `rank(cap)`, `add(abs(x), 0.001)` hay các biểu thức cụ thể được mớm vào prompt của LLM. |
| **3. Zero Raw Paper Formulas** | ✅ **TUÂN THỦ** | Không có hiện tượng trích xuất công thức thô từ bài báo chèn vào prompt; hệ thống trích xuất cơ chế kinh tế. |
| **4. Dynamic Policy & Zero Magic Numbers** | ⚠️ **VI PHẠM NHỎ** | Tại `src/brain_research/application/research_synthesis.py` (dòng 570), giá trị `threshold=1.25` bị viết cứng trong falsification criteria mặc định thay vì đọc động từ `policy.min_sharpe`. |
| **5. Dynamic Catalog Retrieval** | ❌ **VI PHẠM** | Qdrant Vector Store chỉ nạp 101 trường (từ catalog mặc định); `ResearchOpportunityEngine` sử dụng `DYNAMIC_THEME_TEMPLATES` chứa các danh sách từ khóa cố định; `FieldIntentMapper` bị kẹt cứng trong 2 trường do lỗi logic proxy. |

---

## 4. Ma trận Dòng Ngữ cảnh & Vòng đời Thông tin (Context Lifecycle Matrix)

Dưới đây là sơ đồ dòng thông tin thực tế quan sát được trong Run 3 qua từng node:

```
[Research Manager]
       │  (Sử dụng DYNAMIC_THEME_TEMPLATES tĩnh do thiếu catalog param)
       ▼
  Allocation Contract: Target Keywords = ['margin', 'operating_efficiency', 'dupont', 'turnover', 'profit_margin']
       │
       ▼
[PureLLMResearchGenerator]
       │  (Mất kết nối với memory/findings quá khứ; RAG Vector Store chỉ có 101 trường)
       ▼
  Research Packet: Target Intents = ['earnings', 'profitability']
       │
       ▼
[Hypothesis Agent]
       │  (Tạo CanonicalHypothesisCard nhưng để allowed_proxy_intents = [])
       ▼
  Canonical Hypothesis Card
       │
       ▼
[Field Intent Mapper]
       │  (_proxy_is_approved = False -> eligible = [] -> Luôn trả về candidates[0])
       ▼
  Mapped Fields: ['earnings_per_share_minimum', 'cashflow_efficiency_rank_derivative']
       │
       ▼
[Expression Agent (Alpha Generator)]
       │  (LLM bị ép sinh biểu thức với 2 trường trên -> Bị trùng lặp cấu trúc)
       ▼
  [Fallback Triggered: _catalog_fallback_expressions(required_fields=[...])]
       │
       ▼
  Candidates: divide(rank(earnings_per_share_minimum), rank(cashflow_efficiency_rank_derivative))
       │
       ▼
[Browser Simulation (CDP)] -> Sharpe = 0.60, Fitness = 0.34, Turnover = 0.009 (Thất bại)
       │
       ▼
[Evaluation Node] -> 100% REJECTED (LOW_SHARPE, LOW_FITNESS, LOW_TURNOVER)
       │
       ▼
[LLM Analysis (FindingSynthesizer)]
       │  (Kết luận chính xác: earnings_per_share_minimum gây đóng băng turnover)
       ▼
  Research Finding (Lưu vào DB nhưng BỊ CÔ LẬP, không truyền ngược lại cho vòng sau)
       │
       ▼
[Vòng lặp quay lại Iteration tiếp theo mà không thay đổi bất kỳ hành vi nào!]
```

---

## 5. Tổng kết & Đề xuất Khắc phục Toàn diện (Actionable Roadmap)

Để giải phóng hoàn toàn tiềm năng sáng tạo của hệ thống và khai phá toàn bộ **4,367 trường dữ liệu** của WorldQuant BRAIN, các vấn đề kỹ thuật cần được khắc phục theo thứ tự ưu tiên:

### Bước 1: Mở khóa Bộ chọn trường `FieldIntentMapper` (Ưu tiên Cao nhất)
- Cập nhật logic `_proxy_is_approved` trong `pipeline_contracts.py` để không trả về `False` khi `allowed_proxy_intents` rỗng nếu intent nằm trong danh mục proxy hợp lệ.
- Bổ sung cơ chế chọn ngẫu nhiên có trọng số (weighted random sampling / rotation) trong nhóm các trường có điểm số cao nhất, thay vì cố định lấy `candidates[0]`.

### Bước 2: Đồng bộ Toàn diện Vector Store Catalog
- Đảm bảo hàm `ensure_catalog_indexed()` trong `vector_store.py` luôn đọc từ `resolve_active_catalog()` (4,367 trường) thay vì `default_catalog()` (101 trường).
- Tự động kiểm tra số lượng points trong Qdrant ($\ge 4,000$) trước khi bắt đầu research loop.

### Bước 3: Hàn gắn Dòng Ngữ cảnh Phản hồi (Context Pass-Through)
- Bổ sung việc truyền `memory` và `experiments` từ `ResearchAgent.synthesize_pure_llm_packet()` qua `SemanticResearchDeduplicator` xuống `PureLLMResearchGenerator.generate_idea()`.
- Truyền `catalog=current.catalog` từ `ResearchManager.allocate()` vào `discover_and_rank()`.

### Bước 4: Tự động hóa Cơ chế Cách ly Trường Thất bại (Active Field Quarantine)
- Kết nối các chẩn đoán từ `FindingSynthesizer` với danh sách `excluded_field_names` trong GraphState, đảm bảo các trường tĩnh gây đóng băng turnover như `earnings_per_share_minimum` sẽ bị loại trừ trong các iterations kế tiếp.

### Bước 5: Khử Triệt để Magic Numbers trong Prompts
- Đọc động `threshold` trong `falsification_criteria` của `research_synthesis.py` từ `EvaluationPolicy` đang hoạt động, tuân thủ 100% `LLM_PROMPT_RULES.md`.

---
*Báo cáo được thực hiện độc lập bởi Auditor 2 dựa trên bằng chứng dữ liệu thực tế từ Run 3 và mã nguồn `src/brain_research/`.*
