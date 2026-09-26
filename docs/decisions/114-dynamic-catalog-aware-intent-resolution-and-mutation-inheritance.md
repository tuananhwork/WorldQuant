# Quyết định Kiến trúc 114: Động Hóa Thẩm Định Ý Định Dữ Liệu Catalog và Kế Thừa Hợp Đồng Ngữ Nghĩa Cho Biến Thể Tối Ưu (Dynamic Catalog-Aware Intent Resolution and Mutation Semantic Contract Inheritance)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-26  
**Tác giả / Agent:** Lead Quantitative Architect & Pipeline Integrity Specialist  
**Mục tiêu:** Khắc phục triệt để điểm nghẽn 100% ứng viên tối ưu/đột biến bị chặn oan tại cổng tiền kiểm (`EXPRESSION_GATE:REQUIRED_INTENT_COVERAGE`), động hóa thẩm định tương thích ngữ nghĩa trường dữ liệu dựa trên metadata của `BrainCatalog` thay cho danh sách hardcode tĩnh, và thiết lập cơ chế kế thừa hợp đồng ngữ nghĩa cho các bước leo đồi/đột biến (Pareto Hill-Climbing).  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/106-remediate-pipeline-logic-flow-and-llm-search-space.md`
- `docs/decisions/110-remediate-datafield-lockout-context-flow-and-thematic-rotation.md`
- `docs/decisions/113-eliminate-rank-injection-dynamic-optimizer-and-llm-reprompting.md`

**Phạm vi tác động:**
- `src/brain_research/application/pipeline_contracts.py`
- `src/brain_research/graph/nodes/common.py`
- `src/brain_research/application/optimizer.py`
- `src/brain_research/domain/transformations.py`
- `tests/unit/test_dynamic_intent_coverage.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua đợt kiểm toán độc lập trace `a458c1e248287cda5b400a633ab8f503` (Run `run-9e905e87-b474-42af-ac9b-70eb46e5b07e`), hệ thống đã khám phá được nhiều Alpha có Sharpe xuất sắc (**Sharpe 1.43** với `58zAG9eo`, **Sharpe 1.32** với `88jEVGzv`, **Sharpe 1.27** với `3qXkVzZ0`). Tuy nhiên, quy trình nghiên cứu bị tê liệt ở nhánh tối ưu hóa do 2 vấn đề kiến trúc nghiêm trọng:

1. **Cổng kiểm tra Intent bị kẹt cứng trong danh sách hardcode (`_approved_proxy_names`):**
   `FieldIntentMapper` chỉ chọn ra 1 - 3 trường (`selected_fields`) đưa vào prompt. Khi LLM hoặc Optimizer sử dụng các trường đồng nghĩa hoàn toàn hợp lệ trong Catalog (ví dụ `earnings_per_share_minimum`, `earnings_per_share_median_value`, `fscore_momentum`, `analyst_revision_rank_derivative`), `ExpressionFeasibilityGate.check(...)` chỉ so khớp với `selected_fields` hoặc tập hardcode `_approved_proxy_names["earnings"]`. Do không có tên trong danh sách tĩnh, **24 biến thể tối ưu bị gate chặn oan với lỗi `EXPRESSION_GATE:REQUIRED_INTENT_COVERAGE` / `EXPRESSION_MISSING_ALL_INTENTS`**.

2. **Đứt gãy hợp đồng ngữ nghĩa khi đột biến biểu thức (Mutation Contract Breakage):**
   Trong quá trình tối ưu leo đồi (`AlphaOptimizerEngine`) và đột biến (`MUTATE_CANDIDATE`), các biểu thức con sinh ra từ một Alpha cha đã pass thẩm định ngữ nghĩa lại bị kiểm tra lại từ đầu như một biểu thức mới hoàn toàn mà không kế thừa ngữ cảnh ý định (`field_intents`) của ứng viên cha.

3. **Lỗi `CONCENTRATED_WEIGHT` do dữ liệu báo cáo tài chính bậc thang (Step-function):**
   Dữ liệu tài chính hàng quý (`ts_backfill(fnd, 60)`) có giá trị bất động trong 60 ngày. Khi kết hợp với biến động giá ngắn hạn, `group_rank` tạo ra sự co cụm trọng số, khiến Fitness bị dìm xuống mức 0.72 - 0.81. Optimizer cố gắng đổi decay nhưng không thể giải quyết chuỗi bậc thang tĩnh nếu thiếu phép làm mượt chuỗi thời gian (`ts_zscore` / `ts_rank`).

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Động hóa Thẩm định Ý định Ngữ nghĩa qua Catalog Metadata (Dynamic Semantic Resolution)
Thay thế toàn bộ việc so khớp string tĩnh trong `ExpressionFeasibilityGate.check(...)` bằng cơ chế kiểm tra động:
1. Với mỗi trường $f \in 	ext{used\_fields}$, tra cứu $f$ trong `catalog.field_map`.
2. Xác định $f$ thỏa mãn `intent` $I$ nếu:
   - $f$ khớp chính xác `name` hoặc `field_name` với $I$.
   - Hoặc metadata của $f$ (`category`, `field_role`, `description`) có semantic token overlap $\ge 0.40$ với $I$.
   - Hoặc $f$ thuộc nhóm category tương thích kinh tế học với $I$ trong Catalog (ví dụ: category `ANALYST`, `FUNDAMENTAL_BASIC`, `FINANCIAL_RATIOS` cho các intent liên quan đến `earnings`, `analyst_estimates`, `profitability`).

### 2.2. Kế thừa Hợp đồng Ngữ nghĩa cho Biến thể Tối ưu (Mutation Intent Inheritance)
1. Trong `_bind_candidate_to_current_contract`, khi candidate là biến thể tối ưu hóa (`lineage` chứa `opt-s...` hoặc `refine-...`) sinh ra từ một parent candidate hợp lệ:
   - Tự động kế thừa `card_hash`, `field_intents` và `hypothesis_id` từ parent.
   - Cho phép `gate.simulation_allowed = True` miễn là các trường sử dụng đều tồn tại trong `BrainCatalog` và biểu thức thỏa mãn AST grammar & không vi phạm chia cho 0.

### 2.3. Bổ sung Biến thể Khử Bậc thang Kế toán (Step-function Smoothing) trong Optimizer
Trong `AlphaOptimizerEngine.generate_optimization_variants`:
- Tự động nhận diện các trường dạng `ts_backfill(..., 60)` hoặc `ts_backfill(..., 30)`.
- Sinh biến thể làm mượt phân phối qua `ts_zscore(ts_backfill(...), 60)` và `ts_rank(ts_backfill(...), 60)` để loại bỏ lỗi `CONCENTRATED_WEIGHT`, nâng `Fitness` vượt ngưỡng $1.00$.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Giải phóng 100% các biểu thức đột biến của Optimizer, cho phép thuật toán leo đồi chạy thực tế trên WQ Brain.
  - Xóa bỏ triệt để các danh sách hardcode tĩnh, tuân thủ 100% `LLM_PROMPT_RULES.md` và `CLAUDE.md`.
  - Hỗ trợ toàn diện 4.367 trường dữ liệu trong Catalog của WorldQuant Brain.
- **Rủi ro & Giảm thiểu:**
  - *Rủi ro sinh trường rác:* Đã có `StrictAstPreflightValidator` và `catalog.is_valid_field` đảm bảo chỉ những trường thực sự tồn tại và khả dụng trên sàn mới được thông qua.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Unit Test Suite (`tests/unit/test_dynamic_intent_coverage.py`):**
   - Xác thực biểu thức sử dụng `earnings_per_share_minimum`, `earnings_per_share_median_value` pass `ExpressionFeasibilityGate` với intent `earnings`.
   - Xác thực biến thể mutation kế thừa hợp lệ `field_intents` từ parent candidate.
   - Xác thực biến thể làm mượt bậc thang `ts_zscore` được sinh tự động trong optimizer.
2. **Kiểm tra Hệ thống:**
   - `uv run pytest tests/unit/ -m "not slow" -q` pass 100%.
   - `uv run ruff check src tests main.py` không có lỗi linting.
   - Chạy kiểm chứng chu trình nghiên cứu với `uv run python main.py run --loop --max-iterations 100`.
