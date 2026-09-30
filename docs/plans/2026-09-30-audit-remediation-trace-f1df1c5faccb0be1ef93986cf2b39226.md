# Kế hoạch Khắc phục Toàn diện Đứt Gãy Ngữ nghĩa Đa Tầng, Lỗi Định Tuyến Hậu Đánh Giá và Lỗi Lưu Trữ Cơ Sở Dữ Liệu (Sau Audit Trace f1df1c5faccb0be1ef93986cf2b39226)

- **Trạng thái:** PROPOSED
- **Ngày cập nhật:** 2026-09-30
- **Tác giả / Agent:** Principal Quantitative Architect & Research Engineer
- **Mục tiêu:** Khắc phục triệt để toàn diện các nhóm lỗi kiến trúc phát hiện qua kiểm toán chuyên sâu 1.722 observations của Trace `f1df1c5faccb0be1ef93986cf2b39226` (Run ID `run-7ddb5dba-88e0-4c76-8a67-645e30257af0`):
  1. Đứt gãy luồng ngữ nghĩa qua các node (`research_agent` $\rightarrow$ `research_manager` $\rightarrow$ `hypothesis_agent` $\rightarrow$ `planner_agent` $\rightarrow$ `expression_agent`).
  2. Lỗi định tuyến hậu đánh giá (`research_decision` $\rightarrow$ `optimize_agent` $\rightarrow$ `robustness_agent`).
  3. **Bug lưu trữ `save_evaluation` sai thời điểm trong `_dedupe` và `service.py`** làm mất trạng thái đạt chuẩn In-Sample (`passed=True`) của Alpha tốt nhất (`1FKHyK6UZ4no8WtsmzPjlz` / `candidatepk-refine-f4f65f97`, Sharpe 1.96, Fitness 1.04, PnL $6.77M).
  4. **Lỗi bốc nhầm trường `vector` trong `_resolve_thematic_fields`** làm sập mô phỏng trên WorldQuant Brain với lỗi `Operator does not support event inputs`.
  5. **Hiện tượng Context Rot do phình to `reflection_directives`** (>45 đoạn lặp lại, >6,000 ký tự) và cấm nhầm trường phân nhóm/thị trường cốt lõi vào `excluded_field_names`.
  6. **Kẹt vòng lặp Pydantic retry tại `hypothesis_agent`** do ràng buộc `max_length=8` của `target_intents` mà không hướng dẫn rõ trong prompt hoặc tự động cắt tỉa.
- **Nguồn tham chiếu:**
  - Báo cáo kiểm toán: `docs/reports/audit-trace-f1df1c5faccb0be1ef93986cf2b39226.md`
  - Quyết định kiến trúc 137: `docs/decisions/137-llm-prompt-context-purification-and-cross-node-datafield-coherence.md`
  - Quyết định kiến trúc 138: `docs/decisions/138-cross-node-intent-preservation-and-post-eval-routing-integrity.md`
  - Quy tắc phát triển: `docs/dev_rules/LLM_PROMPT_RULES.md`, `docs/dev_rules/CLAUDE.md`
  - `src/brain_research/application/manager.py`
  - `src/brain_research/graph/nodes/hypothesis_contract.py`
  - `src/brain_research/application/pipeline_contracts.py`
  - `src/brain_research/graph/nodes/planning_nodes.py`
  - `src/brain_research/application/generation.py`
  - `src/brain_research/graph/nodes/decision_nodes.py`
  - `src/brain_research/graph/nodes/persistence_nodes.py`
  - `src/brain_research/graph/nodes/expression_nodes.py`
  - `src/brain_research/application/service.py`
  - `src/brain_research/persistence/runtime.py`
  - `src/brain_research/agents/alpha_agent.py`
  - `src/brain_research/graph/nodes/evaluation_nodes.py`
  - `src/brain_research/domain/models.py`
  - `src/brain_research/graph/nodes/hypothesis_nodes.py`
- **Assumption:**
  - Tiến trình worker đang chạy (PID `884787`) sẽ được khởi động lại sau khi toàn bộ bài kiểm thử đơn vị (TDD Red-Green-Refactor) hoàn tất để nạp toàn bộ mã nguồn mới vào RAM (bao gồm cả `alpha_agent.py` đã lưu lúc `04:12:47 +07:00`).
  - Không thay đổi bất kỳ rào cản an toàn nộp bài nào (`WQB_AUTONOMOUS_SUBMIT_ENABLED=false`).
  - Alpha `1FKHyK6UZ4no8WtsmzPjlz` (GrOrEvLO) đã được xác thực mô phỏng thật thành công trên WorldQuant Brain và đủ điều kiện phê duyệt nộp bài thủ công.
- **Câu hỏi mở & Kết luận Thống nhất:**
  - *Câu hỏi:* Có nên tắt hẳn cơ chế sinh biểu thức fallback cơ học (`-fb-`) khi LLM sinh được biểu thức hợp lệ về cú pháp AST nhưng lệch intent seed tĩnh hay không?
  - *Kết luận:* **Tuyệt đối KHÔNG ép dùng fallback cơ học khi LLM đã sinh biểu thức hợp lệ AST và sử dụng trường có trong catalog.** Cơ chế fallback `-fb-` chỉ kích hoạt như một giải pháp cứu cánh cuối cùng (last resort) khi và chỉ khi LLM hoàn toàn không sinh được biểu thức nào hợp lệ về mặt cú pháp AST sau tất cả các vòng syntax repair.
- **Change log:**
  - 2026-09-30 — Khởi tạo kế hoạch khắc phục 6 Phase ban đầu.
  - 2026-09-30 — Bổ sung 4 phát hiện chí mạng từ kết quả kiểm toán thực nghiệm: (1) bug `save_evaluation` sai thời điểm trong `_dedupe`/`service.py`; (2) lỗi bốc nhầm trường `vector` trong `_resolve_thematic_fields`; (3) dọn dẹp context rot `reflection_directives` và `excluded_field_names`; (4) validator tự động cắt `target_intents[:8]` trong `models.py`. Nâng cấp lộ trình thành 7 Phase hoàn chỉnh.

---

## 1. Phạm vi Tác động Toàn diện (Scope & Affected Modules)

| STT | Module / File | Vấn đề trong Trace `f1df1c5faccb0be1ef93986cf2b39226` | Giải pháp Kỹ thuật Cốt lõi |
| :-: | :--- | :--- | :--- |
| **1** | `src/brain_research/application/manager.py` | Ghi đè Theme của `ResearchPacket` mới ở 20/31 vòng (64.5%) ngay khi `len(experiments) > 0`. | Khi `is_fresh_packet_exploration=True` và `packet.theme` hợp lệ, luôn bảo toàn theme của packet mới bất kể lịch sử `experiments` cũ trong run. |
| **2** | `src/brain_research/graph/nodes/hypothesis_contract.py` | `_align_hypothesis_to_allocation` ghi đè trắng `target_intents` của LLM bằng 1-2 intent tĩnh của theme. | Kết hợp (merge) các `hypothesis.target_intents` hợp lệ (được catalog hỗ trợ) với `intents` của theme thay vì xóa bỏ chúng. |
| **3** | `src/brain_research/application/pipeline_contracts.py` | `ExpressionSemanticGate.check` bắt buộc biểu thức chứa 100% `required_intents`, làm 8/31 vòng bị ép sang fallback cơ học (`-fb-`) và sập Round #1, #28, #37. | Chấp nhận biểu thức nếu phủ được **ít nhất 1 intent** trong `required_intents` HOẶC sử dụng ít nhất 1 trường thuộc `allocation_candidate_fields` / `target_field_keywords` của giả thuyết. |
| **4** | `src/brain_research/graph/nodes/planning_nodes.py` | Khi `pivot_hypothesis_to_catalog_domain` sửa giả thuyết chứa từ `"sovereign"`, không cập nhật `research_packet` $\rightarrow$ lỗi `CARD_PARITY:RESEARCH_PACKET_CARD_HASH_MISMATCH` (sập Round #1 & #23). | Đồng bộ `statement`, `target_intents` và `card_hash` mới vào `current.research_packet` ngay trong `_planner_agent` khi pivot. |
| **5** | `src/brain_research/application/generation.py` | `IMMUTABLE OPPORTUNITY ALLOCATION CONTRACT` hiển thị các `Candidate fields` không nằm trong 20 trường `Allowed fields by Category` ở 18/31 vòng (58.1%); `selected_prompt_fields` lưu bản chụp trước khi ghép `prompt_contract_fields`. | Lọc `Candidate fields` hiển thị trong contract chỉ giữ các trường nằm trong `prompt_fields` thực tế; cập nhật `selected_prompt_fields` sau khi đã ghép `prompt_contract_fields`. |
| **6** | `src/brain_research/graph/nodes/decision_nodes.py` & `persistence_nodes.py` | `research_decision` sinh ứng viên con $B_0$ nhưng giữ `simulation`/`evaluation` của cha $A$ $\rightarrow$ chuyển nhầm $B_0$ chưa simulate sang `optimize_agent` & `robustness_agent` (15/15 lượt INCONCLUSIVE); không xóa `optimization_report` làm các Alpha `PASSED` thật sự (`16aLyB7Rc4oI9joGF38nwP8`, `1FKHyK6UZ4no8WtsmzPjlz`) bị bỏ qua Optimize & Robustness. | Tách bạch rõ: (a) Khi gán `candidate = B_0` (`MUTATE_CANDIDATE`), bắt buộc đặt `simulation = None`, `evaluation = None`, `optimization_report = None`; (b) `_route_after_optimize` chỉ sang `robustness_agent` khi `evaluation.passed` hoặc `optimization_report.improved`; (c) Kiểm tra `has_optimized` theo đúng `candidate_id` hiện hành. |
| **7** | `src/brain_research/graph/nodes/expression_nodes.py`, `application/service.py`, `persistence/runtime.py` | **Bug `save_evaluation` sai thời điểm trong `_dedupe`:** Vòng lặp `for cand in unique_batch:` gọi `persist(p_state)` khi `p_state["evaluation"]` vẫn mang kết quả trượt của ứng viên cũ $\rightarrow$ lưu `passed=0` cho ứng viên chưa mô phỏng. Sau đó khi ứng viên mô phỏng đạt `passed=True`, `runtime.py:save_evaluation` thấy bản ghi đã tồn tại nên bỏ qua không cập nhật, làm lệnh `main.py harvested` bỏ sót Alpha `1FKHyK6UZ4no8WtsmzPjlz`. | (a) Trong `_dedupe`, xóa rỗng `p_state["evaluation"] = None` và `p_state["simulation"] = None` trước khi gọi `persist(p_state)`; (b) Trong `service.py`, chỉ lưu simulation/evaluation khi ID khớp chính xác với candidate ID; (c) Trong `runtime.py:save_evaluation`, thực hiện `UPDATE` nếu bản ghi mới có trạng thái thành công hơn. |
| **8** | `src/brain_research/agents/alpha_agent.py` | `_resolve_thematic_fields` duyệt theo bảng chữ cái và lấy nhầm các trường `vector` (`anl4_adxqfv110_pu`, `anl4_adxqfv110_down`, `anl4_ads1detailafv110_estvalue`) đưa vào prompt $\rightarrow$ sập 4 mô phỏng trên WQ Brain với lỗi `Operator group_rank/max/ts_zscore does not support event inputs`. | Loại bỏ các trường có `data_type == "vector"` khỏi tập ứng viên ma trận liên tục trong `_is_invalid_thematic_field`; ưu tiên trường khớp keyword trước khi lấy trường chung category. |
| **9** | `src/brain_research/graph/nodes/evaluation_nodes.py`, `domain/models.py`, `graph/nodes/hypothesis_nodes.py` | (a) Phình to ngữ cảnh `reflection_directives` thành 45 đoạn văn lặp (>6,000 ký tự); (b) `fault_culprit` tách nhầm token cấm luôn `subindustry`, `sector`, `close`, `volume`, `vwap` vào `excluded_field_names`; (c) `target_intents` giới hạn cứng `max_length=8` gây kẹt 6 vòng Pydantic validation retry ở `hypothesis_agent` (mất 102s). | (a) Giới hạn `reflection_directives` tối đa 4 chỉ thị mới nhất và khử trùng lặp; (b) Bảo vệ các trường phân nhóm và thị trường cơ sở không bao giờ bị đưa vào `excluded_field_names`; (c) Thêm validator tự động cắt `target_intents[:8]` trong `models.py` và bổ sung hướng dẫn số lượng vào system prompt. |

---

## 2. Chi tiết Kế hoạch Triển khai 7 Bước (Step-by-Step Execution Plan)

### Phase 1: Bảo toàn Theme của `ResearchPacket` Mới tại `ResearchManager`
- **File mục tiêu:** `src/brain_research/application/manager.py` (dòng 1585–1605)
- **Hiện trạng:**
  ```python
  if target_theme_source and (
      not theme_stalled
      or (is_fresh_packet_exploration and not experiments)
  ):
  ```
  Khi vòng lặp Harvester hoặc các iteration sau trong cùng run đã có `len(experiments) > 0`, điều kiện `not experiments` trở thành `False`, khiến `theme_stalled` (vốn đếm thất bại từ lịch sử cũ) ghi đè theme của `ResearchPacket` mới vừa được `research_agent` tổng hợp.
- **Thay đổi chi tiết:**
  - Sửa điều kiện thành:
    ```python
    if target_theme_source and (
        not theme_stalled
        or is_fresh_packet_exploration
    ):
    ```
  - Đảm bảo khi `research_agent` vừa sinh ra một `ResearchPacket` mới (`is_fresh_packet_exploration=True`), `ResearchManager.allocate` giữ nguyên `packet.theme` và `packet.target_categories` / `packet.target_field_keywords`.
- **Dependencies:** Không.
- **Tiêu chí nghiệm thu Phase 1:** Test với `ResearchMemory` đã có $\ge 10$ thất bại ở `QUALITY_PROFITABILITY` và `experiments` của run hiện tại không rỗng (`len(experiments) == 5`), khi truyền `fresh_packet` mới có `theme="QUALITY_PROFITABILITY"`, `alloc.selected_theme` phải giữ nguyên `"QUALITY_PROFITABILITY"`.

---

### Phase 2: Bảo toàn `target_intents` của LLM và Cân bằng Cổng Hậu kiểm `ExpressionSemanticGate`
- **File mục tiêu:**
  1. `src/brain_research/graph/nodes/hypothesis_contract.py` (hàm `_align_hypothesis_to_allocation`, dòng 648–670)
  2. `src/brain_research/application/pipeline_contracts.py` (hàm `ExpressionSemanticGate.check`, dòng 1595–1625)
- **Hiện trạng:**
  - `_align_hypothesis_to_allocation` ghi đè `"target_intents": intents` (xóa mất 6 intents do LLM sinh ở `hypothesis_agent`).
  - `ExpressionSemanticGate.check` đánh trượt mọi biểu thức nếu thiếu bất kỳ phần tử nào trong `intent_map.required_intents` (`if missing_intents: blocking_gate = "REQUIRED_INTENT_COVERAGE"`), dẫn tới việc vứt bỏ biểu thức kinh tế của LLM và ép dùng fallback cơ học `-fb-` (`multiply(volume, returns)`, `group_zscore(adv20,country)`).
- **Thay đổi chi tiết:**
  1. Trong `_align_hypothesis_to_allocation`:
     - Lấy danh sách `llm_intents = list(getattr(hypothesis, "target_intents", []) or [])`.
     - Nếu giả thuyết vừa sinh cho packet hiện hành hoặc đã khớp theme, lọc qua `_catalog_backed_intents(catalog, llm_intents)` và **hợp nhất (merge)** với `intents` của allocation:
       `merged_intents = list(dict.fromkeys([*valid_llm_intents, *intents]))[:8]`.
  2. Trong `ExpressionSemanticGate.check` (`pipeline_contracts.py:1607-1622`):
     - Khi `len(intent_map.required_intents) > 1`: nếu biểu thức đã bao phủ **ít nhất 1 intent hợp lệ** (`len(covered_intents) >= 1`) và các trường sử dụng đều hợp lệ, chỉ ghi nhận thông tin chẩn đoán mà **không chặn cứng (`blocking_gate = None`)**, trừ khi contract thuộc chế độ bắt buộc đa danh mục đặc biệt (như `ANALYST_CONSENSUS` yêu cầu cả Analyst + News).
     - Khi biểu thức sử dụng trực tiếp các trường thuộc `structured_hypothesis.target_field_keywords` (hoặc `authoritative_bound_fields`), coi như đã thỏa mãn liên kết ngữ nghĩa thay vì báo `EXPRESSION_MISSING_ALL_INTENTS` chỉ vì thiếu biến seed tĩnh.
- **Dependencies:** Phase 1.
- **Tiêu chí nghiệm thu Phase 2:**
  - Giả thuyết từ LLM có `target_intents=["returns", "volatility", "volume", "analyst_estimates"]` không bị cắt cụt thành `["earnings"]` sau `_align_hypothesis_to_allocation`.
  - Biểu thức kết hợp `implied_volatility_mean_skew_30`, `avg_ebitda_quarterly_estimate`, `parkinson_volatility_30` hoặc `implied_volatility_mean_skew_1080`, `forward_price_1080`, `returns`, `volume` vượt qua `ExpressionSemanticGate.check` mà không bị thay thế bằng fallback cơ học `-fb-`.

---

### Phase 3: Đồng bộ `research_packet` khi Pivot Giả thuyết Sovereign tại `planner_agent`
- **File mục tiêu:** `src/brain_research/graph/nodes/planning_nodes.py` (dòng 63–105)
- **Hiện trạng:**
  - Khi `check_hypothesis_catalog_feasibility` trả về `False` (do chứa từ `"sovereign"`), `_planner_agent` gọi `pivot_hypothesis_to_catalog_domain`, cập nhật `hypothesis_card` và `current_hypothesis` (tạo ra `pivoted.card_hash` mới), nhưng **bỏ quên `current.research_packet`**.
  - Sang `expression_agent`, `validate_card_parity(card, structured_hypothesis, packet)` thấy `packet.hypothesis != card.statement` và `packet.card_hash != card.card_hash` nên chặn đứng 100% ứng viên (`CARD_PARITY:RESEARCH_PACKET_CARD_HASH_MISMATCH`).
- **Thay đổi chi tiết:**
  - Trong `planning_nodes.py:76-105`, khi tạo `updated_hyp` từ `pivoted`, đồng thời cập nhật `current.research_packet`:
    ```python
    updated_packet = (
        current.research_packet.model_copy(
            update={
                "hypothesis": pivoted.statement,
                "statement": pivoted.statement,
                "target_intents": list(pivoted.required_intents),
                "card_hash": pivoted.card_hash,
            }
        )
        if current.research_packet
        else None
    )
    ```
  - Lưu `updated_packet` vào cả `current` và `pivoted_update["research_packet"]`.
- **Dependencies:** Không.
- **Tiêu chí nghiệm thu Phase 3:** Khi một `hypothesis_card` chứa từ `"sovereign"` đi qua `_planner_agent`, `validate_card_parity(state["hypothesis_card"], structured_hypothesis=state["current_hypothesis"], packet=state["research_packet"]).passed` phải bằng `True`.

---

### Phase 4: Đồng bộ Contract Fields và Thu Hẹp Phạm Vi Bộ Lọc Structural Repeat vào đúng Giả Thuyết Hiện Hành
- **File mục tiêu:** `src/brain_research/application/generation.py` (dòng 2924–2938, 3176–3192, và 3550–3585)
- **Hiện trạng:**
  1. Ở dòng 3189, `IMMUTABLE OPPORTUNITY ALLOCATION CONTRACT` in ra `regular_allocation_candidate_fields`, trong đó có nhiều trường không nằm trong 20 trường của `prompt_fields` (`Allowed fields by Category`).
  2. **Bẫy lọc Structural Repeat:** `historical_structural_fingerprints` tích lũy bộ khung 3 toán tử ngoài (`group_neutralize(ts_decay_linear(subtract(...)))`) từ toàn bộ 50 biểu thức trong `excluded_expressions` của các run/đề tài cũ trong quá khứ. Khi một đề tài mới bắt đầu, 4 biểu thức rất tốt của LLM đều bị đánh trượt vì trùng bộ khung ngoài với quá khứ, ép vòng 1 của đề tài mới phải rơi vào bộ sinh fallback cơ học `-fb-`.
- **Thay đổi chi tiết:**
  1. Lọc `Candidate fields` hiển thị trong contract chỉ giữ các trường thực tế nằm trong `prompt_fields`:
     ```python
     prompt_field_set_lower = {str(f).lower() for f in prompt_fields}
     visible_allocation_candidate_fields = [
         f for f in regular_allocation_candidate_fields
         if str(f).lower() in prompt_field_set_lower
     ] or [
         str(f) for f in prompt_fields
         if str(f).lower() not in {"subindustry", "industry", "sector", "market", "exchange", "country", "currency"}
     ][:6]
     ```
  2. **Thu hẹp phạm vi `historical_structural_fingerprints`:** Chỉ tích lũy bộ khung toán tử từ các thí nghiệm trước đó (`prior_experiments`) thuộc phạm vi của chính giả thuyết/packet hiện hành (`is_matching_scope`).
     - `historical_fingerprints` (SHA-256 hash của toàn bộ biểu thức) vẫn kiểm tra đối với tất cả `excluded_expressions` để tránh lặp lại công thức giống hệt 100%.
     - Nhưng các biểu thức từ đề tài cũ không còn quyền cấm đoán bộ khung chuẩn `group_neutralize(ts_decay_linear(...))` của đề tài mới.
- **Dependencies:** Không.
- **Tiêu chí nghiệm thu Phase 4:**
  - Mọi trường liệt kê tại dòng `- Candidate fields:` trong `IMMUTABLE OPPORTUNITY ALLOCATION CONTRACT` đều nằm trong mục `Allowed fields by Category`.
  - Khi bắt đầu một đề tài/giả thuyết mới tinh, các biểu thức do LLM sinh ra có bộ khung chuẩn `group_neutralize(ts_decay_linear(subtract(...)))` không bị từ chối là `structural_repeat`, và không bị thay thế bằng fallback cơ học `-fb-`.

---

### Phase 5: Sửa Lỗi Định Tuyến Hậu Đánh Giá và Sửa Dứt Điểm Bug Lưu Trữ `save_evaluation` Sai Thời Điểm
- **File mục tiêu:**
  1. `src/brain_research/graph/nodes/decision_nodes.py` (dòng 1455–1560)
  2. `src/brain_research/graph/nodes/persistence_nodes.py` (dòng 359–442)
  3. `src/brain_research/graph/nodes/decision_promotion.py` (dòng 131–146)
  4. `src/brain_research/graph/nodes/expression_nodes.py` (dòng 2007–2020)
  5. `src/brain_research/application/service.py` (dòng 1150–1190)
  6. `src/brain_research/persistence/runtime.py` (dòng 866–889)
- **Hiện trạng:**
  1. Khi ứng viên cũ $A$ trượt nhưng có `cand_pnl > 1_000_000`, `decision_nodes.py` sinh $B_0$ nhưng giữ `simulation`/`evaluation` của $A$. Đồ thị chuyển nhầm $B_0$ chưa simulate vào `optimize_agent` $\rightarrow$ `robustness_agent`.
  2. Khi `dedupe` xử lý batch, nó gọi `persist(p_state)` để lưu candidate. Tại thời điểm đó `p_state["evaluation"]` vẫn mang kết quả thất bại của candidate vòng trước $\rightarrow$ `service.py:1180` lưu bản ghi `passed=0` cho candidate mới trước khi được mô phỏng. Sau đó khi candidate đạt `passed=True` thật sự (như `1FKHyK6UZ4no8WtsmzPjlz`), `runtime.py:save_evaluation` thấy bản ghi đã tồn tại nên bỏ qua không cập nhật, làm `main.py harvested` bỏ sót Alpha!
  3. `state["optimization_report"]` không bị xóa khi đổi candidate, làm các Alpha đạt `PASSED` thật sự sau đó nhảy cóc qua mặt `optimize_agent`, `robustness_agent`, và `promotion_agent`.
- **Thay đổi chi tiết:**
  1. **Trong `decision_nodes.py:1495-1560`:**
     - Khi đã quyết định `MUTATE_CANDIDATE` và gán `output["candidate"] = primary_candidate` ($B_0$ chưa mô phỏng), **bắt buộc đặt**:
       ```python
       output["simulation"] = None
       output["evaluation"] = None
       output["optimization_report"] = None
       output["robustness_report"] = None
       ```
  2. **Trong `expression_nodes.py:2007-2020` (`_dedupe`):**
     - Trước khi gọi `persist(p_state)`, xóa rỗng evaluation và simulation cũ:
       ```python
       p_state["evaluation"] = None
       p_state["simulation"] = None
       ```
  3. **Trong `service.py:1167-1183`:**
     - Chỉ lưu simulation và evaluation khi ID của chúng khớp chính xác với ID của candidate đang lưu:
       ```python
       if state.simulation is not None and getattr(state.simulation, "candidate_id", None) == state.candidate.candidate_id:
           self.repository.save_simulation(...)
       if state.evaluation is not None and getattr(state.evaluation, "candidate_id", None) == state.candidate.candidate_id:
           self.repository.save_evaluation(...)
       ```
  4. **Trong `runtime.py:866-889` (`save_evaluation`):**
     - Nếu đã có bản ghi nhưng bản ghi mới có `decision.passed == True` (hoặc cập nhật từ đánh giá thực tế), thực hiện `UPDATE` điểm số và cờ `passed` thay vì `return` bỏ qua.
  5. **Trong `persistence_nodes.py`:**
     - Kiểm tra `has_optimized` theo ID: `has_optimized = (isinstance(opt_rep, dict) and opt_rep.get("candidate_id") == current.candidate.candidate_id) or getattr(current.candidate, "is_optimized", False)`.
     - Trong `_route_after_optimize`: chỉ định tuyến sang `"robustness_agent"` khi ứng viên hiện hành đạt `current.evaluation is not None and current.evaluation.passed`. Nếu chưa đạt `passed`, quay về `"persist_memory"` để tiếp tục refine.
- **Dependencies:** Không.
- **Tiêu chí nghiệm thu Phase 5:**
  - Ứng viên mới sinh từ mutation luôn đi qua `persist_memory` $\rightarrow$ `static_validate` $\rightarrow$ `browser_simulate` $\rightarrow$ `evaluate`.
  - Không có bản ghi `evaluations` nào trong database bị ghi đè `passed=0` trước khi mô phỏng.
  - Candidate đạt chuẩn `passed=True` luôn được hiển thị trong `main.py harvested`.
  - Ứng viên đạt chuẩn IS mới sinh luôn được định tuyến đúng qua `optimize_agent` $\rightarrow$ `robustness_agent` $\rightarrow$ `promotion_agent`.

---

### Phase 6: Chặn Trường Vector, Dọn Dẹp Context Rot và Tự Động Cắt Tỉa `target_intents`
- **File mục tiêu:**
  1. `src/brain_research/agents/alpha_agent.py` (hàm `_resolve_thematic_fields`, dòng 720–755 và 809–835)
  2. `src/brain_research/graph/nodes/evaluation_nodes.py` (dòng 1306–1334 và 1465–1512)
  3. `src/brain_research/domain/models.py` (class `HypothesisFormulation`, dòng 280–310)
  4. `src/brain_research/graph/nodes/hypothesis_nodes.py` (dòng 855–865 và 1335–1345)
- **Hiện trạng:**
  1. `_resolve_thematic_fields` bốc các trường `vector` (`anl4_adxqfv110_*`, `anl4_ads1detailafv110_estvalue`) đưa vào prompt $\rightarrow$ WorldQuant Brain báo lỗi cứng vì toán tử liên tục không hỗ trợ event vector.
  2. `reflection_directives` tích tụ không giới hạn (45 đoạn văn lặp, >6,000 ký tự); `fault_culprit` cấm nhầm cả `subindustry`, `sector`, `close`, `volume`, `vwap` vào `excluded_field_names`.
  3. `HypothesisFormulation.target_intents` có `Field(max_length=8)` nhưng system prompt không nêu rõ và model không có validator cắt tỉa $\rightarrow$ Pydantic validation error khiến LLM bị gọi lại 6 lần liên tiếp (102s).
- **Thay đổi chi tiết:**
  1. **Trong `alpha_agent.py:_is_invalid_thematic_field`:**
     - Bổ sung `"vector"` vào danh sách loại trừ:
       `if dtype in {"event", "event_type", "event-type", "vector", "group", "classification"}: return True`.
     - Trong vòng lặp metadata, ưu tiên các trường có keyword match trước khi lấy các trường chỉ khớp category để tránh tình trạng các biến `anl4_*` chiếm hết chỗ theo thứ tự bảng chữ cái.
  2. **Trong `evaluation_nodes.py`:**
     - Tại dòng 1330–1335: Giới hạn `updated_directives` tối đa 4 chỉ thị mới nhất và khử trùng lặp câu.
     - Tại dòng 1475–1512: Bỏ qua các trường phân nhóm (`subindustry`, `sector`, `industry`, `market`, `exchange`, `country`, `currency`) và biến thị trường cơ sở (`close`, `open`, `high`, `low`, `volume`, `vwap`, `returns`, `adv20`, `cap`, `sharesout`) khi đưa vào `offending_fields` và `updated_excluded_fields`.
  3. **Trong `models.py` & `hypothesis_nodes.py`:**
     - Trong `HypothesisFormulation`, thêm `@field_validator("target_intents", mode="before")`: nếu danh sách có nhiều hơn 8 phần tử, tự động cắt `values[:8]` thay vì throw validation error.
     - Trong system prompt của `hypothesis_agent`, nêu rõ: `"Provide 2 to 6 target_intents (strictly at most 8)." `.
- **Dependencies:** Không.
- **Tiêu chí nghiệm thu Phase 6:**
  - Không có trường nào có `data_type == "vector"` xuất hiện trong `Allowed catalog fields` của `AlphaRefinementResponse`.
  - `reflection_directives` trong mọi vòng chạy không vượt quá 4 câu; các trường phân nhóm (`subindustry`, `sector`) không bao giờ bị xuất hiện trong `excluded_field_names`.
  - Cuộc gọi `ResearchHypothesisBatch` đạt kết quả hợp lệ ngay ở `attempt=0` (không còn tình trạng retry do quá 8 intents).

---

### Phase 7: Kiểm thử TDD Toàn diện & Khởi động lại Tiến trình Worker
- **File kiểm thử mới:** `tests/unit/test_trace_f1df1c5_remediation.py`
- **Quy trình thực hiện:**
  1. **Bước Red (Viết bộ unit test tái hiện chính xác toàn bộ các lỗi phát hiện qua kiểm toán Trace `f1df1c5faccb0be1ef93986cf2b39226`):**
     - `test_manager_preserves_fresh_packet_theme_when_run_has_prior_experiments`: Kiểm tra giữ nguyên theme mới khi đã có lịch sử thí nghiệm cũ.
     - `test_align_hypothesis_merges_llm_intents_with_theme_seeds`: Kiểm tra không xóa các intent do LLM sinh ra.
     - `test_expression_gate_allows_valid_llm_expression_without_mechanical_fallback`: Kiểm tra không ép dùng fallback `-fb-` khi công thức LLM hợp lệ AST.
     - `test_planner_sovereign_pivot_synchronizes_research_packet`: Kiểm tra card parity khi pivot giả thuyết sovereign.
     - `test_generation_contract_fields_aligned_with_visible_prompt`: Kiểm tra candidate fields trong contract nằm trong allowed fields.
     - `test_post_eval_routing_and_optimization_report_scoping`: Kiểm tra unsimulated candidate không bị đẩy vào optimizer/robustness, và candidate đạt chuẩn IS sau đó được tối ưu đúng.
     - `test_dedupe_persistence_does_not_corrupt_unsimulated_candidate_evaluation`: Kiểm tra `dedupe` không lưu `passed=0` cho candidate chưa mô phỏng, và kết quả `passed=True` sau đó được lưu đầy đủ vào SQLite.
     - `test_thematic_fields_excludes_vector_data_type`: Kiểm tra loại bỏ trường `vector` khỏi tập ma trận liên tục.
     - `test_reflection_directives_and_excluded_fields_bounded`: Kiểm tra không cấm nhầm grouping fields và giới hạn độ dài directives.
     - `test_hypothesis_target_intents_auto_truncation`: Kiểm tra validator tự động cắt `target_intents[:8]`.
  2. **Bước Green:** Lần lượt sửa code theo thứ tự từ Phase 1 đến Phase 6 cho đến khi toàn bộ các bài test mới và bộ test suite hiện có đều `PASSED`.
  3. **Bước Refactor & Verification:**
     - Chạy `uv run ruff check src tests main.py`
     - Chạy `uv run mypy src/brain_research main.py`
     - Chạy `uv run pytest tests/unit -m "not slow" -q`
  4. **Khởi động lại Worker:** Dừng tiến trình cũ (PID `884787`), kích hoạt lại vòng lặp nghiên cứu để nạp 100% mã nguồn mới vào RAM.
