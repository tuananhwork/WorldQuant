# Quyết định Kiến trúc 138: Bảo Toàn Ngữ Nghĩa Ý Tưởng Đa Tầng, Đồng Bộ Card Parity Khi Pivot và Khắc Phục Lỗi Định Tuyến Hậu Đánh Giá Sau Audit Trace f1df1c5faccb0be1ef93986cf2b39226

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-30  
**Tác giả / Agent:** Principal Quantitative Architect & Research Engineer  
**Mục tiêu:** Khắc phục triệt để các đứt gãy luồng thông tin và định tuyến sai lệch giữa các node sau kiểm toán thực nghiệm Trace `f1df1c5faccb0be1ef93986cf2b39226`:
1. **Bảo toàn Theme của Packet mới tại `ResearchManager`:** Không để cơ chế bandit `theme_stalled` dựa trên lịch sử thất bại cũ ghi đè chủ đề của các đề tài nghiên cứu mới tinh vừa tổng hợp.
2. **Bảo toàn `target_intents` của LLM và Cân bằng `ExpressionSemanticGate`:** Kết hợp intent của LLM với intent seed của theme trong `_align_hypothesis_to_allocation`, đồng thời cho phép cổng hậu kiểm chấp nhận biểu thức kinh tế của LLM khi phủ ít nhất 1 intent hợp lệ hoặc dùng các trường thuộc contract, chấm dứt việc vứt bỏ biểu thức tốt để thay bằng fallback cơ học (`-fb-`).
3. **Đồng bộ `research_packet` khi Pivot Sovereign tại `planner_agent`:** Cập nhật statement và card_hash mới vào packet khi pivot để tránh lỗi `CARD_PARITY:RESEARCH_PACKET_CARD_HASH_MISMATCH`.
4. **Đồng bộ Candidate fields hiển thị trong Prompt Contract:** Chỉ hiển thị các trường thuộc contract thực sự nằm trong 20 trường của `prompt_fields` và cập nhật đúng metadata quan sát.
5. **Khắc phục lỗi định tuyến Hậu Đánh Giá (`research_decision` $\rightarrow$ `optimize_agent` $\rightarrow$ `robustness_agent`):** Ngăn chặn việc chuyển nhầm ứng viên con chưa simulate vào optimize/robustness; reset `optimization_report` cũ để các Alpha đạt chuẩn In-Sample thật sự (`ZYAYGMn8`, `GrOrEvLO`) được tối ưu hóa đầy đủ trước khi nộp.
6. **Khắc phục bug lưu trữ `save_evaluation` trong `_dedupe` và `service.py`:** Loại bỏ việc lưu nhầm trạng thái đánh giá thất bại của vòng trước cho ứng viên mới chưa mô phỏng, và đảm bảo kết quả đạt chuẩn In-Sample (`passed=True`) được cập nhật đầy đủ vào cơ sở dữ liệu SQLite để CLI `main.py harvested` hiển thị chuẩn xác Alpha đột phá.
7. **Loại bỏ trường `vector` trong `_resolve_thematic_fields`:** Chặn triệt để các trường dữ liệu sự kiện broker-level (`anl4_adxqfv110_*`, `anl4_ads1detailafv110_estvalue`) khỏi tập ứng viên ma trận liên tục, tránh lỗi sập mô phỏng trên WQ Brain.
8. **Dọn dẹp Context Rot & Tự động Cắt tỉa `target_intents`:** Giới hạn `reflection_directives` $\le 4$ câu mới nhất, bảo vệ các trường phân nhóm không bị cấm oan vào `excluded_field_names`, và tự động cắt tỉa `target_intents[:8]` trong `HypothesisFormulation` để triệt tiêu các vòng retry Pydantic lãng phí.  
**Nguồn tham chiếu:**
- `docs/reports/audit-trace-f1df1c5faccb0be1ef93986cf2b39226.md`
- `docs/plans/2026-09-30-audit-remediation-trace-f1df1c5faccb0be1ef93986cf2b39226.md`
- `docs/decisions/136-trace-audit-remediation-runtime-hardening-and-routing-integrity.md`
- `docs/decisions/137-llm-prompt-context-purification-and-cross-node-datafield-coherence.md`  
**Phạm vi tác động:**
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

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua kiểm toán thực tế trên Trace `f1df1c5faccb0be1ef93986cf2b39226` (`run-7ddb5dba-88e0-4c76-8a67-645e30257af0`), dù bộ lọc rác `pv13_*` và footnote từ ADR-137 hoạt động hoàn hảo giúp 245 ứng viên sạch 100% cảnh báo `UNITS`, hệ thống vẫn gặp 5 đứt gãy luồng nghiêm trọng:
1. **Ép đổi Theme ở 20/31 vòng (64.5%):** `ResearchManager.allocate` kích hoạt `theme_stalled` dựa trên các thí nghiệm cũ trong quá khứ ngay khi `len(experiments) > 0`, ghi đè theme của các packet mới tinh từ `QUALITY_PROFITABILITY` hay `FUNDAMENTAL_VALUATION` sang `MACRO_CROSS_ASSET` hoặc `PRICE_MOMENTUM_REVERSAL`.
2. **Hạ cấp 25.8% biểu thức thành fallback cơ học (`-fb-`):** `_align_hypothesis_to_allocation` xóa toàn bộ intents do LLM hoạch định và thay bằng 1 intent seed tĩnh của theme. Cổng `ExpressionSemanticGate.check` lại bắt buộc 100% biểu thức phải chứa biến seed này, khiến 8 vòng bị vứt bỏ biểu thức kinh tế sâu sắc của LLM để thay bằng công thức cơ học 1-2 biến (`group_zscore(adv20,country)`, `multiply(volume,returns)`).
3. **Sập vòng Round #1 và #23 do lỗi Card Parity:** `planner_agent` phát hiện từ `"sovereign"` và pivot giả thuyết sang cổ phiếu đơn lẻ, nhưng chỉ cập nhật `hypothesis_card` mà quên cập nhật `research_packet`, khiến cổng hậu kiểm từ chối 100% biểu thức.
4. **Lãng phí ~25 phút và bỏ sót tối ưu hóa cho Alpha đạt chuẩn:** `research_decision` sinh ứng viên con mới tinh chưa simulate nhưng giữ nguyên `simulation` và `evaluation` có PnL cao của cha, khiến định tuyến đẩy nhầm ứng viên con vào `optimize_agent` và `robustness_agent`. Ngược lại, do `optimization_report` cũ không được xóa, 2 Alpha xuất sắc đạt chuẩn In-Sample (`ZYAYGMn8` Sharpe 1.70, PnL $5.98M và `GrOrEvLO` Sharpe 1.96, PnL $6.77M) bị nhảy cóc qua cả `optimize_agent` lẫn `robustness_agent`.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Bảo toàn Theme Packet Mới:** Trong `ResearchManager.allocate`, khi `is_fresh_packet_exploration=True` và `target_theme_source` hợp lệ, luôn bảo toàn theme của packet mới mà không để `theme_stalled` cũ chi phối.
2. **Bảo tồn Intent và Nới lỏng Kiểm tra Ngữ nghĩa Đa dạng:**
   - Trong `_align_hypothesis_to_allocation`, bảo toàn và hợp nhất (merge) các `target_intents` hợp lệ của LLM với seed intents của theme.
   - Trong `ExpressionSemanticGate.check`, chấp nhận biểu thức nếu bao phủ được ít nhất 1 intent hợp lệ hoặc sử dụng trực tiếp các trường nằm trong `structured_hypothesis.target_field_keywords` / `allocation_candidate_fields`.
3. **Đồng bộ Card Parity khi Pivot:** Trong `_planner_agent`, đồng bộ `statement` và `card_hash` mới vào `current.research_packet` ngay khi hàm `pivot_hypothesis_to_catalog_domain` được gọi.
4. **Đồng bộ Hiển thị Contract trong Prompt:** Chỉ liệt kê các `Candidate fields` thực tế nằm trong 20 trường của `prompt_fields` tại mục `IMMUTABLE OPPORTUNITY ALLOCATION CONTRACT`, và ghi nhận đúng `selected_prompt_fields` sau khi ghép `prompt_contract_fields`.
5. **Chuẩn hóa Định tuyến Hậu Đánh Giá:**
   - Khi `research_decision` thực hiện `MUTATE_CANDIDATE`, reset `simulation = None`, `evaluation = None`, `optimization_report = None` để ứng viên mới đi qua `static_validate` $\rightarrow$ `browser_simulate` $\rightarrow$ `evaluate`.
   - Trong `_route_after_research_decision`, chỉ định tuyến sang `optimize_agent` khi `evaluation` thuộc về chính ứng viên hiện tại và ứng viên đó chưa từng tối ưu (`opt_rep.candidate_id != candidate.candidate_id`).
   - Trong `_route_after_optimize`, chỉ chuyển tiếp sang `robustness_agent` khi ứng viên đã đạt chuẩn sàn (`current.evaluation.passed == True`).
6. **Thu hẹp Phạm vi Bộ Lọc Structural Repeat vào đúng Giả Thuyết Hiện Hành:**
   - Trong `AlphaGenerator.generate`, `historical_structural_fingerprints` (bộ khung 3 toán tử ngoài) chỉ được tích lũy từ các thí nghiệm trước đó (`prior_experiments`) thuộc phạm vi của chính giả thuyết/packet hiện hành (`is_matching_scope`).
   - Không còn việc 50 biểu thức cũ từ các đề tài/chủ đề trong quá khứ (`excluded_expressions`) cấm oan bộ khung chuẩn `group_neutralize(ts_decay_linear(...))` của đề tài mới, chấm dứt hoàn toàn việc ép vòng đầu tiên của packet mới phải rơi vào bộ sinh fallback cơ học `-fb-`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:** Nâng cao tỷ lệ chấp nhận biểu thức LLM từ 61.3% lên >90%, chấm dứt hoàn toàn việc hạ cấp biểu thức xuống fallback cơ học vô nghĩa `-fb-`, loại bỏ lỗi `CARD_PARITY_CARD_HASH_MISMATCH`, tiết kiệm ~25 phút chờ API lãng phí mỗi cycle, và đảm bảo 100% các alpha vượt qua IS (`PASSED`) đều được kiểm thử độ bền tham số (Robustness) và tối ưu hóa trước khi nộp.
- **Rủi ro & Giảm thiểu:** Nới lỏng `ExpressionSemanticGate` có thể làm lọt biểu thức không chứa intent nào nếu không có ràng buộc trường. Giảm thiểu bằng cách kiểm tra: nếu không phủ intent, bắt buộc biểu thức phải chứa ít nhất 1 trường thuộc `target_field_keywords` của giả thuyết.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

- Viết bộ unit test `tests/unit/test_trace_f1df1c5_remediation.py` bao phủ toàn bộ 5 nhóm thay đổi trên.
- Đảm bảo 100% test suite đơn vị hiện hành pass (`uv run pytest tests/unit -m "not slow" -q`).
- Kiểm tra linter `uv run ruff check src tests main.py` và type checking `uv run mypy src/brain_research main.py` đạt 0 lỗi.
