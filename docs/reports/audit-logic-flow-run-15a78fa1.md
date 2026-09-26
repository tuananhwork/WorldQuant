# Báo cáo Kiểm toán Logic Flow Hệ thống Autonomous Alpha Research (Run 2)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-25  
**Mục tiêu:** Kiểm toán toàn diện luồng logic, hiệu năng thực tế, các điểm nghẽn, lỗi luồng dữ liệu và nguyên nhân thất bại của đợt chạy thực nghiệm Run 2 (`run-15a78fa1-8393-4b7c-90da-02bc1c16b74f`).  
**Nguồn tham chiếu:**
- `data/brain-research.db` (Database lưu trữ đợt chạy)
- `logs/20260925T175908.620415Z_b3d6f3e787905c826331a67de914e6da.log` (Runtime log chi tiết)
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- Source code hệ thống trong `src/brain_research/`
**Assumption:** Đợt chạy Run 2 sử dụng adapter `direct_api` kết nối trực tiếp nền tảng WorldQuant Brain thật với model LLM `gemini-3.7-flash-high`, chính sách đánh giá `evaluation-adaptive-v3` (ngưỡng tối thiểu Sharpe 1.25, Fitness 1.00, Turnover tối đa 0.70).  
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Auditor 1 — Chuyên gia kiểm toán logic tổng thể hệ thống autonomous alpha research.  
**Change log:** 2026-09-25 — Hoàn tất kiểm toán toàn diện đợt chạy Run 2 (21 iterations, 70 candidates, 66 simulations).

---

## 1. Tổng quan Đợt Chạy Run 2 (`run-15a78fa1-8393-4b7c-90da-02bc1c16b74f`)

### 1.1. Thông số Vận hành Tổng quan
- **Run ID:** `run-15a78fa1-8393-4b7c-90da-02bc1c16b74f`
- **Trace ID:** `b3d6f3e787905c826331a67de914e6da`
- **Thời gian bắt đầu:** 2026-09-25 18:00:06 UTC (bắt đầu loop lúc 17:59:08 UTC)
- **Thời gian kết thúc:** 2026-09-25 19:45:42 UTC (Tổng thời lượng: ~1 giờ 46 phút)
- **Trạng thái kết thúc:** `BLOCKED` (do `ResearchManager` ra quyết định `action="TERMINATE"`)
- **Số Iterations thực hiện:** 21 iterations (hoàn tất 20 chu kỳ nghiên cứu trọn vẹn và dừng tại đầu iteration 21)
- **Tổng số Ứng viên (Candidates) sinh ra:** 70 candidates
- **Tổng số Lệnh Mô phỏng (Simulations) gửi lên WorldQuant:** 66 simulations
- **Số Alphas vượt qua In-Sample Evaluation:** 0 / 62 (Tỷ lệ pass: 0.0%)
- **Số Alphas nộp thành công lên WorldQuant OS Tracking:** 0 (0.0%)

### 1.2. Thống kê Định lượng Hiệu năng Mô phỏng (Authoritative Empirical Metrics)
Dữ liệu trích xuất trực tiếp từ 62 bản ghi mô phỏng thành công trên API WorldQuant Brain:

| Chỉ số Định lượng (Metric) | Giá trị Tối thiểu (Min) | Giá trị Trung bình (Mean) | Giá trị Tối đa (Max) | Ngưỡng Yêu cầu Chính sách (Hurdle) |
| :--- | :--- | :--- | :--- | :--- |
| **In-Sample Sharpe** | -0.86 | +0.142 | **+1.19** | >= 1.25 |
| **In-Sample Fitness** | -0.44 | +0.070 | **+0.55** | >= 1.00 |
| **Daily Turnover** | 0.0073 (0.73%) | 0.1462 (14.62%) | **0.3465 (34.65%)** | 0.0100 <= Turnover <= 0.7000 |
| **Maximum Drawdown** | 0.0335 (3.35%) | 0.2181 (21.81%) | **0.5417 (54.17%)** | N/A |
| **Annualized Returns** | -0.0684 (-6.84%)| +0.0152 (+1.52%) | **+0.0717 (+7.17%)** | > 0.0 |
| **Margin (Return/Dollar)**| -0.003578 | +0.000624 | **+0.010689** | > 0.0 |

### 1.3. Phân bố Kết quả Kiểm tra Quy chuẩn (WorldQuant Brain Simulation Checks)
Tổng số 62 alphas được API WorldQuant Brain trả về kiểm định chi tiết:
- `LOW_SHARPE: FAIL`: **62 / 62 (100.0%)** — Toàn bộ alpha không đạt Sharpe >= 1.25.
- `LOW_FITNESS: FAIL`: **62 / 62 (100.0%)** — Toàn bộ alpha không đạt Fitness >= 1.00.
- `UNITS: WARNING`: **39 / 62 (62.9%)** — Cảnh báo không tương thích đơn vị do toán tử `max(abs(x), c)`.
- `CONCENTRATED_WEIGHT: FAIL`: **38 / 62 (61.3%)** — Vi phạm giới hạn tập trung vốn vào nhóm cổ phiếu hẹp.
- `LOW_SUB_UNIVERSE_SHARPE: FAIL`: **32 / 62 (51.6%)** — Hiệu suất sụp đổ khi chia nhỏ các phân khúc universe.
- `HIGH_TURNOVER: PASS`: **62 / 62 (100.0%)** — Kiểm soát turnover tốt, không bị vượt trần 70%.
- `LOW_TURNOVER: FAIL`: **4 / 62 (6.5%)** — Tín hiệu đóng băng (turnover < 1%).
- `SELF_CORRELATION: PENDING`: **62 / 62 (100.0%)** — Chờ kiểm tra nếu pass IS.

---

## 2. Kiểm toán Chi tiết Toàn bộ End-to-End Logic Flow

### 2.1. Giai đoạn Nghiên cứu & Sinh Ý tưởng (`research_agent` & `research_synthesis`)

#### Bối cảnh & Thực trạng Vận hành
- `research_agent` thực hiện sinh tổng cộng 22 research packets (`pkt-6498eacb6fdc` đến `pkt-0259c4feb5aa`).
- Qua kiểm tra ngữ nghĩa, 22 packets này luân phiên lặp lại chỉ giữa 2 chủ đề chính:
  1. *Chủ đề 1:* "Capital Efficiency / ROIC / Operating Margin / Debt Refinancing / Option Skew" (Fundamental Quality).
  2. *Chủ đề 2:* "Idiosyncratic Institutional Flow Accumulation / Volume Decoupling / Systematic Beta Orthogonality" (Price-Volume Momentum).

#### Phát hiện Logic Trọng yếu: Bypass Semantic Deduplication
- **Mã nguồn:** `src/brain_research/agents/research_agent.py`, dòng 165:
  ```python
  mem_obj = memory if isinstance(memory, ResearchMemory) else None
  dedup = SemanticResearchDeduplicator(
      memory=mem_obj,
      threshold=getattr(self.settings, "research_semantic_dedup_threshold", 0.78),
      max_retries=getattr(self.settings, "research_max_dedup_retries", 4),
  )
  ```
- **Lỗi thực tế:** Trong LangGraph node `_research_agent` (`src/brain_research/graph/nodes/research_nodes.py`), `memory` được load từ state dưới dạng dictionary (`dict`) thông qua `_ensure_research_memory_loaded(current)`. 
- Khi truyền `memory` dạng `dict` vào `synthesize_pure_llm_packet`, biểu thức `isinstance(memory, ResearchMemory)` trả về `False`. Do đó, `mem_obj` luôn luôn bị gán bằng `None`!
- Khi `mem_obj is None`, `SemanticResearchDeduplicator` khởi tạo `self.memory = ResearchMemory()` (một đối tượng rỗng với danh sách 0 hypotheses, 0 findings).
- **Hệ quả:** Hàm `dedup.check_similarity()` so sánh vector embedding của ý tưởng mới với danh sách rỗng, luôn kết luận `is_unique=True, max_similarity=0.0`. Toàn bộ cơ chế Semantic Deduplication bị vô hiệu hóa hoàn toàn trong runtime thực tế.

---

### 2.2. Giai đoạn Sinh Giả thuyết & Lập Kế hoạch (`hypothesis_agent` & `planner_agent`)

#### Bối cảnh & Thực trạng Vận hành
- `hypothesis_agent` sinh 20 giả thuyết (`hyp-302979e4bdeb` đến `hyp-b5939b2b8942`).
- Đạt đúng ngưỡng trần `goal.max_hypotheses = 20`.

#### Bằng chứng Trùng lặp Nghiêm trọng (Identical Hypothesis Bug)
- So sánh văn bản giả thuyết giữa Giả thuyết 2 (`hyp-b328e86e32c2b07489197c35`) và Giả thuyết 3 (`hyp-060e55eb057b11f3b711beac`):
  - **Giả thuyết 2:** *"Within the US TOP3000 universe, equities exhibiting superior capital efficiency (high ROIC and operating cash flow generation) combined with subdued debt-to-equity burden significantly outperform low-efficiency, debt-heavy firms experiencing elevated out-of-the-money option-implied tail risk over a 20-day holding horizon as operational cash flow buffers against refinancing headwinds."*
  - **Giả thuyết 3:** *"Within the US TOP3000 universe, equities exhibiting superior capital efficiency (high ROIC and operating cash flow generation) combined with subdued debt-to-equity burden significantly outperform low-efficiency, debt-heavy firms experiencing elevated out-of-the-money option-implied tail risk over a 20-day holding horizon as operational cash flow buffers against refinancing headwinds."*
  - **Độ trùng khớp:** **100.0% giống nhau từng ký tự** (chỉ khác mã hash sinh ngẫu nhiên).
- **Nguyên nhân:** Do Semantic Deduplication bị bypass (như đã nêu tại Mục 2.1), `research_agent` sinh lại ý tưởng y hệt và `hypothesis_agent` chuyển hóa thành câu lệnh giả thuyết trùng khít 100%.

---

### 2.3. Giai đoạn Sinh Biểu thức & Mapping Intent (`expression_agent` & `AlphaGenerator`)

#### Hiện tượng Độc quyền Trường Dữ liệu (Field Monoculture)
- Trong catalog có **4,367 trường dữ liệu** hoạt động hợp lệ trên WorldQuant Brain.
- Tuy nhiên, trong toàn bộ 70 ứng viên được sinh ra ở đợt chạy:
  - **67 / 70 ứng viên (95.7%)** sử dụng trường `earnings_per_share_minimum`.
  - **26 / 70 ứng viên (37.1%)** sử dụng trường `cashflow_efficiency_rank_derivative`.
  - Các trường cơ bản khác như `volume` (31), `returns` (22), `operating_income` (8), `assets` (4), `cap` (6) chỉ đóng vai trò phụ.

#### Nguyên nhân Gốc rễ trong Cơ chế Mapping
1. **Hardcoded Proxies & Token Fallback trong `FieldIntentMapper`:**
   - Trong `src/brain_research/application/pipeline_contracts.py` (dòng 430–550), khi card intent chứa các từ khóa như `earnings`, `analyst_estimates`, `earnings_drift`, `surprise`, `dispersion`, hàm `_candidates()` thực hiện quét token overlap.
   - Trường `earnings_per_share_minimum` có description: *"Earnings per share - The lowest estimation"* thuộc category `Analyst` với coverage 1.0. Điểm overlap và thứ hạng sắp xếp của trường này luôn đứng đầu bảng ứng viên được chọn.
2. **Hạn chế Xoay vòng Hồ chứa (Rotation Pool Size):**
   - Thuộc tính `_authoritative_rotation_pool_size = 3` kết hợp với thuật toán băm hạt giống `seed` dựa trên `card.card_hash` khiến cùng một intent luôn luôn trỏ về `earnings_per_share_minimum` cho mọi biến thể con của cùng một hypothesis card.

---

### 2.4. Giai đoạn Kiểm tra Cú pháp & Bảo vệ Đơn vị (`static_validate` & `UNITS WARNING`)

#### Thực trạng 39 Cảnh báo UNITS WARNING trên WorldQuant
- Trong 62 simulations, có **39 trường hợp (62.9%)** bị WorldQuant Brain trả về cảnh báo `UNITS: WARNING`.
- **Nội dung cảnh báo điển hình:**
  - `'Incompatible unit for input of "max" at index 1, expected "Unit[CSPrice:1,CSShare:1]", found "Unit[]"'` (đối với mẫu `max(abs(cap), 1)`)
  - `'Incompatible unit for input of "max" at index 1, expected "Unit[CSPrice:1]", found "Unit[]"'` (đối với mẫu `max(abs(vwap), 0.01)`)
  - `'Incompatible unit for input of "max" at index 1, expected "Unit[TSPrice:1,TSShare:1]", found "Unit[]"'` (đối với mẫu `max(abs(ts_mean(volume, 20)), 1)`)

#### Phân tích Cơ chế Xung đột Giữa Prompt và AST Validator
- **Trong Prompt (`src/brain_research/application/generation.py`, dòng 2295 & 2783):**
  Prompt chỉ thị cứng cho LLM:
  *"Every division operation divide(num, denom) or ratio MUST strictly protect its denominator against zero division using safe bounding such as max(abs(denom), 1000) or max(abs(denom), 1) or max(abs(denom), 0.01)."*
- **Trong Engine Kiểm tra Đơn vị của WorldQuant Brain:**
  Toán tử `max(x, y)` yêu cầu hai toán hạng $x$ và $y$ phải có **cùng đơn vị vật lý (Unit Dimensionality)**.
  Khi $x = 	ext{cap}$ (có đơn vị `Unit[CSPrice:1, CSShare:1]`) và $y = 1$ (hằng số vô thứ nguyên `Unit[]`), phép so sánh `max` bị lệch đơn vị.
- Mặc dù đây là `WARNING` chứ không phải `ERROR` (simulation vẫn chạy ra số), nhưng việc dùng `max(abs(x), 1)` trực tiếp trên các biến có thứ nguyên đã vi phạm tính nhất quán toán học định lượng và làm biến dạng phân phối ở vùng cận dưới.

---

### 2.5. Giai đoạn Đánh giá Hiệu năng & Thất bại Cấu trúc (`evaluate` & Simulation Failures)

#### Bản chất Thất bại của `CONCENTRATED_WEIGHT` (61.3% Alphas Bị Từ chối)
- **Cơ chế kinh tế của trường `earnings_per_share_minimum`:**
  Dữ liệu analyst estimate mức tối thiểu của EPS là dữ liệu quý, cập nhật rời rạc (step-function). Hàng trăm cổ phiếu trong cùng một ngành có thể có giá trị minimum EPS bằng nhau hoặc bằng 0 trong nhiều tuần liên tục (zero cross-sectional variance).
- Khi đưa trường này vào phép chia hoặc nhân với `vwap` hay `cashflow_efficiency_rank_derivative`, sau đó áp dụng `group_neutralize(...)`, các giá trị bằng nhau bị dồn vào các phân vị trọng số rời rạc giống hệt nhau.
- Kết quả: Khi xây dựng danh mục, trọng số vốn bị tập trung cực đoan vào một số mã cổ phiếu cá biệt ở biên phân phối (ví dụ: ngày 2022-01-25 trọng số vọt lên 19.1% so với trần 10.0% của WorldQuant), dẫn đến 38 alphas thất bại ngay lập tức ở check `CONCENTRATED_WEIGHT`.

#### Bản chất Thất bại của `LOW_SHARPE` và `LOW_FITNESS`
- 100% alphas có Sharpe dao động quanh mức trung bình thấp +0.142 (cao nhất đạt 1.19 của ứng viên `candidate-pkt-bc0c2c067646-4-828417`).
- Do các thành phần toán học chứa nhiều lớp `rank(divide(...))` lồng nhau không có ý nghĩa động lực giá ngắn hạn, tín hiệu bị trễ và triệt tiêu lẫn nhau, không tạo ra đủ Annualized Return (|Returns| trung bình chỉ đạt 1.52%, trong khi công thức tính Fitness của WorldQuant đòi hỏi Annualized Returns đủ lớn để bù đắp cho turnover).

---

### 2.6. Giai đoạn Phân tích & Quyết định Cải tiến (`analyze`, `research_decision`, `alpha_agent`)

#### Phát hiện Lỗi Logic Chí mạng: Triệt Tiêu 100% Ứng viên Tinh chỉnh (Refinement Suppression Bug)
- **Mã nguồn:** `src/brain_research/agents/alpha_agent.py`:
  - Dòng 1613–1614 (trong `refine_candidate_with_llm`):
    ```python
    parent_fields = set(compiler.validate(cand_expr).referenced_fields)
    if parent_fields and not parent_fields.issubset(set(val.referenced_fields)):
        continue
    ```
  - Dòng 2572–2573 (trong `refine_with_strategic_directive`):
    ```python
    parent_fields = set(compiler.validate(cand_expr).referenced_fields)
    if parent_fields and not parent_fields.issubset(set(val.referenced_fields)):
        continue
    ```

- **Bằng chứng Runtime trong Log File (`b3d6f3e787905c826331a67de914e6da.log`):**
  - Tại Iteration 1 (Log lines 42–48), LLM nhận định chuẩn xác rằng ứng viên gốc thất bại do dùng `earnings_per_share_minimum` gây tập trung trọng số.
  - LLM đã đề xuất các công thức tinh chỉnh rất chất lượng:
    `group_neutralize(ts_decay_linear(rank(add(add(rank(divide(ts_backfill(cashflow_op, 60), max(abs(assets), 1))), rank(analyst_revision_rank_derivative)), subtract(rank(divide(ts_backfill(ebit, 60), max(abs(debt), 1))), rank(ts_delta(beta_last_60_days_spy, 20))))), 10), subindustry)`
    (Thay thế hoàn toàn `earnings_per_share_minimum` bằng `cashflow_op`, `ebit`, `debt`, `analyst_revision_rank_derivative`).
  - **Diễn biến lỗi:** Vì biểu thức mới đã loại bỏ trường `earnings_per_share_minimum`, biểu thức `parent_fields.issubset(...)` trả về `False`.
  - Toàn bộ các công thức tinh chỉnh xuất sắc của LLM bị vòng lặp âm thầm vứt bỏ (`continue`)!
  - `refine_with_strategic_directive` trả về danh sách rỗng `[]`.
  - Node `research_decision` ghi nhận: `DECISION_MADE: NEW_HYPOTHESIS | Reason: REFINEMENT_PRODUCED_NO_CANDIDATES`.

- **Hệ quả Hệ thống:**
  Trong **19 / 20 chu kỳ**, quyết định nghiên cứu bị ép phải từ bỏ giả thuyết đang làm (`NEW_HYPOTHESIS`) chỉ vì hệ thống tự tay xóa sạch các ứng viên cải tiến của chính mình. Vòng lặp tiến hóa đa thế hệ (Genetic / Cognitive Refinement) bị tê liệt 100%.

---

### 2.7. Giai đoạn Điều phối Chiến lược & Quyết định Dừng Hệ thống (`research_manager`)

#### Tại sao `research_manager` Quyết định `action="TERMINATE"` ở Iteration 21?
- **Mã nguồn:** `src/brain_research/application/manager.py` (dòng 800–890) trong hàm `allocate()`:
  ```python
  # 1. Kiểm tra theme bị nghẽn (theme_stalled)
  if current_theme_normalized:
      theme_stalled = self.should_pivot_theme(current_theme_normalized, experiments, hypotheses)

  # 2. Lọc danh sách scorecards khả thi
  actionable_cards = [
      c for c in scorecards if not c.is_exhausted and not c.is_abandoned
  ] if (not is_fresh_packet_exploration and not theme_stalled) else []

  # 3. Khi không còn actionable_cards
  if not actionable_cards:
      if (
          self.budget.can_create_hypothesis()
          and len(hypotheses) < goal.max_hypotheses
      ):
          # Khám phá opportunity mới
          ...
      return ResearchAllocation(
          allocation_id=alloc_id,
          action=ResearchAction.TERMINATE,
          objective="Terminate research: no viable active hypotheses or remaining hypothesis capacity.",
          rationale="All tested research directions reached failure limit.",
      )
  ```

- **Phân tích Trạng thái Thực tế tại Iteration 21:**
  1. `theme_stalled` được đánh giá là `True` do có >= 3 thất bại liên tiếp về `CONCENTRATED_WEIGHT` trong 10 thí nghiệm gần nhất.
  2. Biến `actionable_cards` bị cưỡng bức gán thành danh sách rỗng `[]` (bỏ qua toàn bộ 13 giả thuyết chưa từng được mô phỏng).
  3. Điều kiện `len(hypotheses) < goal.max_hypotheses` được kiểm tra:
     - Số giả thuyết hiện có: `len(hypotheses) = 20`.
     - Ngưỡng tối đa: `goal.max_hypotheses = 20`.
     - Biểu thức `20 < 20` trả về **`False`**.
  4. Hệ thống rơi thẳng vào nhánh cuối cùng: trả về `action=ResearchAction.TERMINATE`.

- **Sự thiếu nhất quán trong Memory State:**
  - Trong state tại iteration 21, log ghi nhận `findings: 50, hypotheses: 50, experiments: 54` từ `research_memory` tích lũy lịch sử qua nhiều đợt chạy trước, nhưng trong `state['hypotheses']` của phiên chạy hiện tại chỉ có 20 giả thuyết.
  - Do `goal.max_hypotheses` bị chặn cứng ở 20, trong khi cơ chế `theme_stalled` phong tỏa toàn bộ giả thuyết hiện hành, `ResearchManager` bị kẹt và buộc phải dừng chạy sớm dù ngân sách thời gian và số lần mô phỏng còn rất nhiều.

---

### 2.8. Giai đoạn Hậu Đánh giá & Các Node Bị Bypass (`optimize`, `robustness`, `promotion`, `submit`, `reconcile`, `persist_memory`)

#### Danh sách Các Node Bị Bypass 100%
Do không có bất kỳ ứng viên nào vượt qua được In-Sample Evaluation (Sharpe >= 1.25 và Fitness >= 1.00), các node hạ nguồn sau đây **hoàn toàn không được kích hoạt (0 lần thực thi)**:
- `optimize_agent`: Node tối ưu hóa tham số Pareto Hill-Climbing (0 lần).
- `robustness_agent`: Node kiểm định đa cấu hình trễ và phân rã (0 lần).
- `promotion_agent`: Node đánh giá tương quan danh mục đa alpha (0 lần).
- `submit_preflight`: Node rà soát an toàn trước nộp (0 lần).
- `browser_submit`: Node thực hiện submit API lên WorldQuant Brain (0 lần).
- `reconcile`: Node đối soát trạng thái Out-of-Sample (0 lần).

#### Vấn đề Bỏ sót Lưu vết Trạng thái (`persist_memory`)
- Theo bảng `audit_events`, node `persist_memory` chỉ được gọi **3 lần** trong suốt 21 iterations.
- **Nguyên nhân trong Routing:**
  Trong `_route_after_research_decision` (`src/brain_research/graph/nodes/persistence_nodes.py`), khi quyết định là `NEW_HYPOTHESIS`, router chuyển thẳng luồng điều khiển về `research_agent` mà không đi qua `persist_memory`.
  Do đó, các snapshot trung gian của `research_memory` không được ghi nhận đều đặn vào cơ sở dữ liệu sau mỗi iteration, chỉ được lưu khi đợt chạy chuyển sang trạng thái dừng (`BLOCKED` hoặc `COMPLETED`).

---

## 3. Bảng Tổng Hợp Chi Tiết Các Phát Hiện Kiểm Toán (Audit Findings)

Dưới đây là 7 phát hiện cốt lõi từ dữ liệu kiểm toán thực nghiệm, tuân thủ nghiêm ngặt cấu trúc `evidence → issue → root cause → impact → recommended fix`:

---

### Finding 1 (CRITICAL): Bỏ qua Toàn bộ Cơ chế Semantic Deduplication do Sai Kiểu Dữ liệu trong `ResearchAgent`

- **Evidence:**
  - `src/brain_research/agents/research_agent.py`, dòng 165: `mem_obj = memory if isinstance(memory, ResearchMemory) else None`.
  - Trong runtime, `memory` truyền từ LangGraph state là một `dict`. `isinstance(dict, ResearchMemory)` trả về `False`, khiến `mem_obj = None`.
  - `SemanticResearchDeduplicator` được khởi tạo với `memory = None`, dẫn đến `dedup.check_similarity()` luôn trả về `max_similarity = 0.0`.
  - Database ghi nhận Giả thuyết 2 (`hyp-b328e86e32c2`) và Giả thuyết 3 (`hyp-060e55eb057b`) có nội dung văn bản giống nhau 100.0% từng ký tự.
- **Issue:** Hệ thống mất hoàn toàn khả năng phát hiện trùng lặp nghiên cứu giữa các iteration.
- **Root cause:** Không chuyển đổi dictionary thành thực thể Pydantic model (`ResearchMemory.model_validate(memory)`) trước khi kiểm tra kiểu đối tượng.
- **Impact:** LLM liên tục sinh lại các đề tài và giả thuyết đã thất bại, gây lãng phí 100% tài nguyên tính toán và chi phí token LLM vào các hướng đi trùng lặp.
- **Recommended fix:** Chuyển đổi an toàn `memory` sang `ResearchMemory` nếu đầu vào là `dict`:
  ```python
  if isinstance(memory, dict):
      mem_obj = ResearchMemory.model_validate(memory)
  elif isinstance(memory, ResearchMemory):
      mem_obj = memory
  else:
      mem_obj = None
  ```

---

### Finding 2 (CRITICAL): Cơ chế Tinh chỉnh Alpha Triệt tiêu 100% Ứng viên Cải tiến của LLM qua Điều kiện `parent_fields.issubset`

- **Evidence:**
  - `src/brain_research/agents/alpha_agent.py`, dòng 1614 và dòng 2573:
    `if parent_fields and not parent_fields.issubset(set(val.referenced_fields)): continue`
  - Runtime log lines 44 & 47 cho thấy LLM đã sinh các công thức thay thế trường lỗi xuất sắc, nhưng toàn bộ bị loại bỏ.
  - Bảng `audit_events` ghi nhận 19 / 20 quyết định nghiên cứu bị rơi vào `DECISION_MADE: NEW_HYPOTHESIS | Reason: REFINEMENT_PRODUCED_NO_CANDIDATES`.
- **Issue:** Vòng lặp cải tiến alpha (Refinement / Mutation Loop) bị vô hiệu hóa hoàn toàn; hệ thống không thể sửa chữa các biểu thức tiềm năng.
- **Root cause:** Logic kiểm tra áp đặt sai lầm rằng biểu thức tinh chỉnh bắt buộc phải chứa toàn bộ tập hợp trường của biểu thức cha (`parent_fields`), ngăn cấm việc thay thế hoặc loại bỏ các trường nhiễu/lỗi.
- **Impact:** Ứng viên đạt Sharpe 1.19 (`candidate-pkt-bc0c2c067646-4-828417`) và các ứng viên tiềm năng khác không thể được tối ưu hóa bước tiếp theo để vượt qua ngưỡng 1.25.
- **Recommended fix:** Loại bỏ ràng buộc `parent_fields.issubset(...)`. Cho phép LLM tự do thay thế trường theo Strategic Directives và chỉ kiểm tra tính hợp lệ về mặt cú pháp FASTEXPR và catalog compatibility:
  ```python
  # Cho phép thay thế trường; chỉ kiểm tra các trường mới có thuộc catalog hợp lệ hay không
  if not val.valid:
      continue
  ```

---

### Finding 3 (HIGH): Xung đột Đơn vị Chiều `UNITS: WARNING` do Chỉ thị Prompt Ép buộc `max(abs(...), const)` trên Biến Thứ nguyên

- **Evidence:**
  - 39 / 62 (62.9%) simulations trả về `UNITS: WARNING: Incompatible unit for input of "max" at index 1`.
  - Prompt trong `generation.py` (dòng 2295, 2783) và `alpha_agent.py` (dòng 1205, 2384) yêu cầu: *"MUST strictly protect its denominator against zero division using safe bounding such as max(abs(denom), 1000) or max(abs(denom), 1)"*.
  - Các trường như `cap`, `vwap`, `volume`, `sales`, `assets` có đơn vị chiều vật lý (`Unit[CSPrice:1, CSShare:1]`, `Unit[TSPrice:1]`), không thể so sánh `max` trực tiếp với số thực vô thứ nguyên `1`.
- **Issue:** Hơn 60% biểu thức vi phạm cảnh báo đơn vị của WorldQuant Brain, làm sai lệch phân phối toán học ở vùng giá trị nhỏ.
- **Root cause:** Prompt chỉ định phương thức fix lỗi cứng nhắc (prescriptive prompt) bằng hằng số vô thứ nguyên thay vì chuẩn hóa phân phối không thứ nguyên (dimensionless scaling).
- **Impact:** Alphas bị phạt chất lượng trên nền tảng WorldQuant và có nguy cơ bị từ chối khi submit.
- **Recommended fix:** Tuân thủ `docs/dev_rules/LLM_PROMPT_RULES.md`: Không hardcode mẫu `max(abs(x), 1)`. Hướng dẫn LLM khử thứ nguyên trước khi chia bằng các toán tử như `rank(x)`, `ts_zscore(x, d)`, `group_zscore(x, g)` hoặc sử dụng hằng số có cùng bậc thứ nguyên phù hợp.

---

### Finding 4 (HIGH): Hiện tượng Độc Quyền Trường Dữ Liệu `earnings_per_share_minimum` Chiếm 95.7% Gây Thất Bại `CONCENTRATED_WEIGHT`

- **Evidence:**
  - 67 / 70 candidates (95.7%) sử dụng `earnings_per_share_minimum`.
  - 38 / 62 simulations (61.3%) thất bại ở check `CONCENTRATED_WEIGHT`.
  - `FieldIntentMapper._approved_proxy_names` và thuật toán tính token overlap ưu tiên tuyệt đối trường này cho mọi intent liên quan đến earnings, forecast, analyst, quality.
- **Issue:** Toàn bộ không gian khám phá 4,367 trường của catalog bị co hẹp thành 1 trường dữ liệu rời rạc, bước nhảy thấp.
- **Root cause:** Cơ chế mapping intent thiếu tính năng trừng phạt (penalty) hoặc cấm xoay vòng đối với các trường đã liên tục gây lỗi cấu trúc (`CONCENTRATED_WEIGHT`).
- **Impact:** Hầu hết alphas bị dồn trọng số danh mục vào nhóm cổ phiếu hẹp, không thể phân tán rủi ro trên Universe TOP3000.
- **Recommended fix:** Kích hoạt cơ chế cách ly trường động (`Field Quarantine` / `Dynamic Blacklist`) ngay khi trường đó gây lỗi `CONCENTRATED_WEIGHT` quá 2 lần trong cùng một run. Tăng cường hồ chứa xoay vòng ngẫu nhiên đa dạng hóa trường trong `_select_candidate`.

---

### Finding 5 (HIGH): `ResearchManager` Dừng Chạy Sớm Bỏ Rơi 13 Giả Thuyết Khả Thi Do Kẹt Điều Kiện `theme_stalled` và `max_hypotheses`

- **Evidence:**
  - Tại Iteration 21, `ResearchManager.allocate()` trả về `action=TERMINATE`.
  - Khi `theme_stalled = True`, `actionable_cards` bị gán bằng `[]`, bỏ qua 13 giả thuyết có điểm tiềm năng cao (`score = 0.8`) chưa từng được chạy thí nghiệm.
  - Điều kiện tạo giả thuyết mới `len(hypotheses) < goal.max_hypotheses` bị chặn vì `20 < 20` là `False`.
- **Issue:** Hệ thống kết thúc đợt chạy sớm dù ngân sách iterations (100) và simulations (2000) còn rất dồi dào, bỏ rơi hơn một nửa số lượng giả thuyết đã được tạo ra.
- **Root cause:** Logic `allocate()` coi `theme_stalled` là lý do để đóng băng TOÀN BỘ các hypothesis card, thay vì chỉ đóng băng các hypothesis thuộc theme bị nghẽn và tiếp tục thực thi các hypothesis thuộc theme khác.
- **Impact:** Đợt chạy kết thúc trong trạng thái `BLOCKED` ở iteration 21, không hoàn thành mục tiêu nghiên cứu tự chủ liên tục.
- **Recommended fix:** Khi `theme_stalled = True`, chỉ loại trừ các hypothesis thuộc theme bị nghẽn; giữ lại các hypothesis thuộc các theme khác trong `actionable_cards` để tiếp tục thử nghiệm:
  ```python
  actionable_cards = [
      c for c in scorecards 
      if not c.is_exhausted and not c.is_abandoned and not self._is_card_in_stalled_theme(c, stalled_themes)
  ]
  ```

---

### Finding 6 (MEDIUM): Bỏ sót Lưu Vết Memory Snapshot (`persist_memory`) Giữa Các Iteration Nghiên Cứu Bình Thường

- **Evidence:**
  - Bảng `audit_events` chỉ có 3 sự kiện `MEMORY_PERSISTED` trong suốt 21 iterations.
  - `_route_after_research_decision` điều hướng trực tiếp `NEW_HYPOTHESIS -> research_agent` mà không đi qua `persist_memory`.
- **Issue:** Cơ sở dữ liệu và checkpoint không cập nhật trạng thái `ResearchMemory` sau mỗi vòng lặp; nếu hệ thống gặp sự cố mất điện/crash đột ngột, toàn bộ bài học đúc kết của các iteration trước sẽ bị mất khỏi DB.
- **Root cause:** Kiến trúc đồ thị LangGraph thiết kế nhánh rẽ `NEW_HYPOTHESIS` đi tắt, bỏ qua node lưu bền vững bộ nhớ.
- **Impact:** Giảm tính bền vững (durability) và khả năng phục hồi (fault tolerance) của hệ thống khi chạy dài hạn.
- **Recommended fix:** Đảm bảo mọi chu kỳ lặp đều phải đi qua `persist_memory` trước khi quay trở lại `research_agent` hoặc `expression_agent`.

---

### Finding 7 (MEDIUM): Trùng Lặp 100% Hoàn Toàn Giữa Giả Thuyết 2 và Giả Thuyết 3

- **Evidence:**
  - `hyp-b328e86e32c2` (Iteration 2) và `hyp-060e55eb057b` (Iteration 3) có chuỗi ký tự `statement` và `rationale` trùng khớp 1:1.
- **Issue:** Hệ thống lãng phí tài nguyên sinh và mô phỏng 2 lần một giả thuyết giống hệt nhau.
- **Root cause:** Kết hợp giữa lỗi bypass Semantic Deduplicator (Finding 1) và thiếu lớp kiểm tra deduplication chuỗi văn bản thuần túy (exact string match check) trước khi ghi nhận `HYPOTHESIS_ACCEPTED`.
- **Impact:** Làm giảm hiệu quả đa dạng hóa danh mục nghiên cứu.
- **Recommended fix:** Bổ sung lớp kiểm tra exact string hash deduplication đối với `hypothesis.statement` trong `hypothesis_agent`.

---

## 4. Đánh Giá Hiệu Quả Thực Tế và Kết Luận

### 4.1. Đánh Giá Hiệu Quả Thực Tế Từng Bước
1. **Research & Packet Synthesis:** Đã tạo được 22 packets có cấu trúc chuẩn, nhưng bị giới hạn về tính đa dạng do lỗi bypass Semantic Deduplication.
2. **Expression Generation:** Bộ dịch FASTEXPR hoạt động ổn định, 100% biểu thức sinh ra hợp lệ cú pháp, nhưng bị nghẽn đơn điệu ở trường `earnings_per_share_minimum`.
3. **Simulation Adapter:** Adapter `direct_api` hoạt động tốt, thực hiện thành công 62/66 simulations trên môi trường WorldQuant Brain thực tế, độ trễ và tỷ lệ lỗi thấp.
4. **Evaluation:** Cơ chế kiểm định `evaluation-adaptive-v3` bắt lỗi chuẩn xác và phản ánh trung thực các khiếm khuyết của biểu thức (CONCENTRATED_WEIGHT, LOW_SHARPE, LOW_FITNESS).
5. **Alpha Refinement:** Hoàn toàn tê liệt do lỗi kiểm tra `parent_fields.issubset`, ngăn cản các biểu thức tiến hóa lên mức đạt chuẩn.
6. **Research Manager:** Đóng vai trò kiểm soát ngân sách tốt nhưng bị dừng sớm do cơ chế phong tỏa theme quá rộng.

### 4.2. Kết Luận Kiểm Toán
Hệ thống nghiên cứu autonomous alpha đã vận hành trơn tru về mặt hạ tầng kết nối API thật, tuân thủ luồng LangGraph và thực hiện được 21 iterations với 66 simulations. Tuy nhiên, đợt chạy Run 2 không thể tạo ra alpha đạt chuẩn nộp sàn WorldQuant Brain vì **hai điểm nghẽn logic mang tính quyết định**:
1. Lỗi kiểm tra `parent_fields.issubset` trong `AlphaAgent` đã triệt tiêu 100% khả năng tự sửa lỗi và cải tiến alpha của LLM.
2. Lỗi type checking trong `ResearchAgent` đã vô hiệu hóa bộ lọc trùng lặp ngữ nghĩa, kết hợp với cơ chế mapping thiên lệch dẫn đến việc 95.7% alphas bị trói chặt vào một trường dữ liệu rời rạc gây vi phạm tập trung trọng số.

Sau khi khắc phục các lỗi logic được nêu chi tiết trong báo cáo này, hệ thống sẽ mở khóa được toàn bộ tiềm năng sáng tạo của LLM và khả năng tối ưu hóa đa thế hệ để sản sinh ra các alphas đạt chuẩn sản xuất trên WorldQuant Brain.
