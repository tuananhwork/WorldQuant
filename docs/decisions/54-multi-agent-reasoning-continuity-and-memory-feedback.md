# Quyết định Kiến trúc: Khắc phục Đứt gãy Luồng Tư duy Đa Tác tử (Multi-Agent Reasoning Continuity) và Đóng Kín Vòng lặp Phản hồi Bộ nhớ

**Mã quyết định:** 54-multi-agent-reasoning-continuity-and-memory-feedback  
**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-11  
**Mục tiêu:** Khắc phục triệt để sự đứt gãy luồng tư duy và dữ liệu giữa các node trong đồ thị LangGraph (Analyze / SynthesisReflection -> Research Decision -> Hypothesis Agent -> Planner Agent -> Expression Agent). Đảm bảo hệ thống ghi nhớ các thất bại trước đó, truyền chính xác giả thuyết mới sang bộ sinh alpha, và tự động loại bỏ các trường/cấu trúc gây cháy danh mục (outliers/unnormalized accounting metrics).  
**Nguồn tham chiếu:**  
- Langfuse trace ID: `b08eec14ab0ed29b484a2b1d3336d040` (Run `run-de9e0f0e-6676-403d-b570-18b81e5a578c`)  
- `docs/dev_rules/CLAUDE.md`  
- `docs/dev_rules/AI_DOCUMENT_RULES.md`  
- `docs/dev_rules/LLM_PROMPT_RULES.md`  
- `docs/decisions/README.md`  
**Assumption:**  
- Việc duy trì tính liên tục của ngữ cảnh (context continuity) giữa các tác tử mà không vi phạm quy tắc cấm hardcode sample alpha sẽ giúp LLM tự cải thiện qua từng vòng lặp (iterative self-improvement).  
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Codex  
**Change log:** 2026-09-11 — Khởi tạo quyết định kiến trúc nối liền mạch tư duy đa tác tử và vòng lặp phản hồi bộ nhớ.

---

## 1. Bối cảnh & Vấn đề Thực tế (Evidence from Langfuse Trace)

Trong phiên chạy `run-de9e0f0e-6676-403d-b570-18b81e5a578c` (Trace Langfuse `b08eec14ab0ed29b484a2b1d3336d040`), hệ thống tự động đã thực hiện 4 iterations với 23 lần mô phỏng, nhưng 100% đều thất bại nghiêm trọng (Sharpe -0.63, Drawdown 95.9%, Concentrated Weight 50%).

Khi mổ xẻ toàn bộ luồng gọi LLM và trạng thái State, phát hiện 4 điểm đứt gãy cốt tử:
1. **Disjointed Hypothesis Pivot:** Tại Step 2 (`llm:HypothesisFormulation`), LLM đã nhận định thất bại của EBIT và chuyển hướng sang giả thuyết mới (*Analyst Revision Herding and Fundamental Profitability Disconnect*). Tuy nhiên, hàm `normalize_hypothesis_formulation` ném `ValueError` vì LLM trích dẫn mã arXiv mới không nằm trong `dossier.claims` của bài báo cũ. `_hypothesis_agent` bắt `ValueError` này và âm thầm hủy bỏ toàn bộ giả thuyết mới, fallback về bài báo cũ (*LATAM AI Startups*).
2. **Broken Memory Loop (Rỗng Directives):** `_analyze` chỉ lấy phản hồi từ `last_reflection.next_actions`. Khi LLM để trống `next_actions: []`, toàn bộ kết luận phân tích nguyên nhân gốc rễ (`conclusion`, `evidence_summary`, `tags`) bị vứt bỏ. `reflection_directives` và `diagnostic_culprits` bị rỗng.
3. **Thiếu cơ chế Blacklist / Excluded Fields:** Không có cơ chế tự động đưa các trường gây sập danh mục do không chuẩn hóa (như raw `ebit`) vào `excluded_field_names` để ngăn `retrieve_semantic_fields` chọn lại chúng ở vòng tiếp theo. `_expression_agent` cũng không truyền `negative_constraints` hay `excluded_field_names` vào `alpha_agent.generate`.
4. **Universe Fallback Lỗi:** `_hypothesis_agent` hardcode fallback universe là `TOP500` thay vì `TOP3000`, làm trầm trọng hóa lỗi `CONCENTRATED_WEIGHT` trên các cổ phiếu vốn hóa lớn.
5. **Thiếu chỉ dẫn Scale-Normalization:** Prompt sinh alpha chưa có chỉ dẫn tổng quát về việc chuẩn hóa quy mô các biến kế toán tuyệt đối (EBIT, Sales, Assets) bằng mẫu số quy mô, dẫn đến LLM liên tục dùng `zscore(ebit)` gây tập trung 50% trọng số vào 1 cổ phiếu.

---

## 2. Quyết định Kiến trúc (Architectural Decisions)

### Quyết định 1: Chuẩn hóa Linh hoạt Trích dẫn trong `normalize_hypothesis_formulation`
- Trong `src/brain_research/application/hypothesis_planning.py`:
  - Khi `formulation.supporting_claim_ids` chứa các trích dẫn ngoại vi (external citations / novel claim IDs do LLM đề xuất khi pivot), không được ném `ValueError` làm sập giả thuyết.
  - Hệ thống sẽ giữ lại các claim hợp lệ từ dossier nếu có; nếu không, tự động liên kết với claim gốc của packet hoặc bảo lưu trích dẫn ngoại vi trong metadata mà vẫn phê duyệt giả thuyết mới.

### Quyết định 2: Đóng Kín Vòng lặp Phản hồi trong `_analyze` & State Management
- Trong `src/brain_research/graph/autonomous.py` (`_analyze`):
  - Nếu `next_actions` rỗng, tự động trích xuất insight từ `conclusion` và `evidence_summary` của `SynthesisReflection`.
  - Tự động nhận diện các trường gây lỗi nghiêm trọng (như `CONCENTRATED_WEIGHT` do unnormalized variables) từ `tags` và `fault_culprit`, nạp vào `diagnostic_culprits` và `excluded_field_names`.
- Trong `GraphState` và `GraphStateModel`:
  - Bổ sung `excluded_field_names: list[str]` vào GraphState để lưu vết các trường bị loại trừ qua các vòng lặp.
- Trong `_expression_agent`:
  - Truyền đầy đủ `negative_constraints` và `excluded_field_names` từ state vào `alpha_agent.generate`.

### Quyết định 3: Đồng bộ Ngữ cảnh Nghiên cứu khi Pivot
- Trong `_expression_agent`:
  - Khi giả thuyết được pivot (`current_hypothesis` mang nội dung mới khác bài báo cũ), `packet_to_use` phải đồng bộ hóa cả phần diễn giải và không để các trích dẫn cũ của bài báo không liên quan lấn át hướng đi mới của giả thuyết.

### Quyết định 4: Chuẩn hóa Fallback Universe thành `TOP3000`
- Trong `src/brain_research/graph/autonomous.py` (`_hypothesis_agent`):
  - Đổi fallback mặc định của `target_univ` từ `TOP500` sang `TOP3000`, bảo đảm tính đồng nhất với `expression_agent` và cấu hình `Settings`.

### Quyết định 5: Bổ sung Quy tắc Chuẩn hóa Quy mô (Scale-Normalization) vào System Prompt
- Trong `src/brain_research/application/generation.py`:
  - Bổ sung chỉ dẫn kỹ thuật trong phần `DYNAMIC SAFETY AND HYGIENE CONSTRAINTS`:
    `- Scale Normalization: When using absolute accounting or fundamental measures like ebit, sales, debt, assets, cashflow, net_income, or capex, always normalize by a scale denominator like assets, equity, sales, or cap, or use cross-sectional ratios/ranks to prevent large-cap outlier concentration.`
  - Tuân thủ 100% tiếng Anh kỹ thuật và nguyên tắc Generic, Zero Sample Bias theo `docs/dev_rules/LLM_PROMPT_RULES.md`.

### Quyết định 6: Ép kiểu Linh hoạt (String-to-List Coercion) trong `HypothesisFormulation`
- Trong `src/brain_research/domain/models.py` (`HypothesisFormulation.normalize_provider_shapes`):
  - Khi LLM trả về kiểu chuỗi (string) đơn lẻ hoặc chuỗi phân cách bởi dấu phẩy/chấm phẩy/xuống dòng cho các trường `list[str]` (như `falsification_criteria`, `assumptions`, `target_proxies`, `target_categories`, `target_field_keywords`, `supporting_claim_ids`, `target_intents`), tự động tách thành danh sách chuỗi `list[str]` thay vì để Pydantic ném `ValidationError`.
  - Triệt tiêu lỗi `structured completion did not match HypothesisFormulation` khi LLM sinh output hợp lệ nhưng định dạng chuỗi.

### Quyết định 7: Rào chắn Cú pháp Toán tử Làm mượt (Time-Series Smoothing Guard) trong `ExperimentPlanner`
- Trong `src/brain_research/application/planner.py` (`_get_catalog_smoothing_operators` và planning nhánh `HIGH_TURNOVER` / `SMOOTHING`):
  - `_get_catalog_smoothing_operators` chỉ được phép trả về các toán tử time-series bậc 2 (`op.min_args <= 2 <= op.max_args` và thuộc Category `Time Series` hoặc tiền tố `ts_`). Tuyệt đối không fallback về toàn bộ catalog dẫn đến chọn các toán tử nhóm như `group_rank`.
  - Khi tạo biểu thức làm mượt với tham số `window` (số nguyên lookback, ví dụ `8`), chỉ dùng toán tử time-series (như `ts_decay_linear`, `ts_mean`, `ts_decay_exp_window`). Tuyệt đối không cho phép tạo cú pháp không hợp lệ dạng `group_rank(expr, 8)` gây lỗi `Incompatible unit for input of group_rank at index 1`.

---

## 3. Kế hoạch Kiểm chứng & Acceptance Criteria

1. **Unit Tests**:
   - Test kiểm tra `normalize_hypothesis_formulation` không ném lỗi khi gặp external/pivoted claims.
   - Test kiểm tra `_analyze` trích xuất thành công `reflection_directives`, `diagnostic_culprits`, và `excluded_field_names` ngay cả khi `next_actions` rỗng.
   - Test kiểm tra `_expression_agent` truyền chính xác `excluded_field_names` và `negative_constraints` tới generator.
   - Toàn bộ test suite liên quan chạy PASS (`uv run pytest tests/unit -m "not slow" -q`).
2. **Quality & Linting**:
   - `uv run ruff check src tests main.py` PASS không lỗi.
   - `uv run mypy src/brain_research main.py` PASS không lỗi.
   - `uv run python -m compileall -q src tests main.py` PASS.
3. **Rollback Condition**:
   - Nếu việc nới lỏng trích dẫn làm sai lệch hợp đồng dữ liệu hoặc gây lỗi hồi quy trong LangGraph, hoàn nguyên về commit trước đó thông qua git revert.
