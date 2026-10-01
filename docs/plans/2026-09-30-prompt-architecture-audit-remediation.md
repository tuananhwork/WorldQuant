# Kế hoạch Triển khai: Khắc phục Kiểm toán Kiến trúc Prompt LLM & Đồng bộ Catalog (ADR-142)

- **Trạng thái:** ACTIVE  
- **Ngày cập nhật:** 2026-09-30  
- **Mục tiêu:** Thực thi đầy đủ các quyết định trong ADR-142 theo quy trình TDD (Red-Green-Refactor), giải quyết triệt để 5 nhóm xung đột giữa Prompt LLM, `LLM_PROMPT_RULES.md` và `data/`.  
- **Nguồn tham chiếu:**
  - `docs/decisions/142-prompt-architecture-audit-remediation-and-catalog-vector-alignment.md`
  - `docs/dev_rules/LLM_PROMPT_RULES.md`
  - `docs/dev_rules/CLAUDE.md`
- **Assumption:**
  - Các unit test hiện hữu có thể phụ thuộc vào một số toán tử trong `default_catalog()`; do đó khi làm sạch prompt và operator catalog, cần kiểm tra tương thích với bộ test hiện tại hoặc giữ lại alias kiểm thử ở tầng parser nhưng chặn tuyệt đối trong prompt injection.
- **Câu hỏi mở:** Không có.  
- **Người/agent tạo:** Codex  
- **Change log:** 2026-09-30 — Khởi tạo kế hoạch triển khai chi tiết theo фаz TDD.

---

## 1. Phạm vi Công việc (Scope & Slices)

### Slice 1: Chuẩn hóa `infer_field_nature`, `infer_field_handling_hint` và Kiểm định AST cho Trường `VECTOR`
- **Files:**
  - `src/brain_research/domain/catalog_data.py`
  - `src/brain_research/application/ast_validator.py`
  - `src/brain_research/domain/alpha.py`
- **Chi tiết kỹ thuật:**
  1. Trong `infer_field_nature(name, category, data_type)`:
     - Nếu `str(data_type or "").strip().lower() == "vector"`, trả về `"VECTOR_AGGREGATE"` ngay lập tức (trước khi xét tên biến), đảm bảo 100% trong số 1.387 trường `vector` không bị gán nhầm thành `MARKET_DAILY` hay `GROUP_CLASSIFICATION`.
     - Sửa nhánh `GROUP_CLASSIFICATION`: Chỉ trả về `"GROUP_CLASSIFICATION"` khi `cat_upper == "CLASSIFICATION"` hoặc `str(data_type or "").strip().lower() in {"group", "classification"}` hoặc `low in {"country", "exchange", "sector", "industry", "subindustry", "market", "currency"}` (khớp chính xác toàn bộ tên trường `low`, bỏ `k in words`). Nhờ đó 35 trường như `exchange_rate_effect_on_cash`, `vwap_pre_market`, `actuals_reporting_currency` không còn bị gán nhầm làm trường phân nhóm.
  2. Trong `infer_field_handling_hint(name, category, nature)`:
     - Bổ sung nhánh `if nature == "VECTOR_AGGREGATE": return "Vector data; aggregate into a continuous matrix series using vec_avg(x) or vec_sum(x) before applying time-series or cross-sectional operators"`.
     - Khử thiên kiến chỉ định toán tử cứng trong các nhánh còn lại của `infer_field_handling_hint` để tuân thủ `LLM_PROMPT_RULES.md` (mô tả đặc tính dữ liệu và yêu cầu chuẩn hóa thay vì ép buộc toán tử cố định).
  3. Trong `src/brain_research/domain/alpha.py`:
     - Loại bỏ `"ts_backfill"` khỏi `EVENT_CONVERTER_OPERATORS` (chỉ giữ `"days_from_last_change"`, `"group_backfill"`) và cập nhật thông điệp `remediation` tại dòng 663-667 để đồng bộ với ADR-73.
  4. Trong `src/brain_research/application/ast_validator.py`:
     - Bổ sung kiểm tra trong `StrictAstPreflightValidator`: Nếu một trường trong `catalog` có `data_type == "vector"` (và `is_event == False`) được truyền trực tiếp làm đối số cho toán tử ma trận/chuỗi thời gian (không phải `vec_avg`, `vec_sum` hoặc toán tử `vec_*`), trả về lỗi `INCOMPATIBLE_VECTOR_OPERATOR`.

### Slice 2: Hợp nhất Taxonomy Danh mục & Khử Thiên kiến Prompt (`LLM_PROMPT_RULES.md`)
- **Files:**
  - `src/brain_research/application/context_compiler.py`
  - `src/brain_research/application/generation.py`
  - `src/brain_research/agents/alpha_agent.py`
  - `src/brain_research/application/pipeline_contracts.py`
- **Chi tiết kỹ thuật:**
  1. Trong `src/brain_research/application/context_compiler.py`:
     - Tại `build_dynamic_exploration_guidance` (dòng 3099-3159): Chuẩn hóa tên category bằng `re.sub(r"[^A-Z0-9]+", "_", raw_cat).strip("_")`. Mở rộng `core_cats = {"FUNDAMENTAL", "FUNDAMENTAL_BASIC", "PRICE_VOLUME"}`. Mở rộng `canonical_order` bao gồm cả `"OPTION"`, `"OPTIONS"`, `"NEWS"`, `"NEWS_SENTIMENT"`, `"ANALYST"`, `"ANALYST_ESTIMATES"`, `"SOCIAL_MEDIA"`, `"MODEL"`, `"MICROSTRUCTURE_SHORT"`. Khi chỉ có `FUNDAMENTAL` trong context, `core_desc` phải hiển thị `"FUNDAMENTAL"` thay vì fallback sai về `"PRICE_VOLUME"`.
     - Tại `build_abstract_operator_grammar_and_intuition` (dòng 3095): Loại bỏ mẫu công thức ghép cứng `by applying group_rank(..., subindustry) on interaction terms before temporal decay and group_neutralize(..., subindustry)`, thay bằng hướng dẫn nguyên lý cân bằng phân phối tiết diện chung.
     - Tại `PRIMITIVE_OPERATORS` (dòng 2852-2869): Loại bỏ `group_std_dev`, `ts_min`, `ts_max`, `ts_median` (không có trong 66 toán tử của `data/operators/operators.json`).
     - Tại `_category_priority` (dòng 2833-2841): Thêm `"Arithmetic": 4`.
  2. Trong `src/brain_research/application/generation.py`:
     - Tại `_category_priority` (dòng 1526-1534): Thêm `"Arithmetic": 4`.
     - Tại `_field_priority` (dòng 1730-1742): Bổ sung các danh mục chuẩn từ snapshot (`"FUNDAMENTAL": 1`, `"PRICE VOLUME": 2`, `"OPTION": 3`, `"ANALYST": 4`, `"NEWS": 6`, `"SOCIAL MEDIA": 7`, `"MODEL": 8`).
     - Tại `synthesize_remediation_directives` (dòng 2010): Thay `Observed turnover is high (> 0.70)` bằng `"Observed turnover is high and exceeds active policy limits"`.
     - Tại `_build_system_prompt` (dòng 2651) và `generate` (dòng 3245): Thay thế chuỗi chứa mẫu cấm `add(abs(denom), eps)` và `0.001` bằng `build_safe_denominator_directive()`.
     - Tại `metric_optimization_guidance` (dòng 3223): Loại bỏ các con số cứng `(1-5 days)`, `(>25%)`, `(10-30 days)`, `(10-20 days)`, `(5% - 15%)`, `Fitness >= 1.00`.
  3. Trong `src/brain_research/agents/alpha_agent.py`:
     - Tại `_build_refinement_prompt` (dòng 1252): Xóa bỏ toán tử ma `ts_decay_exp_window` khỏi danh sách gợi ý.
     - Tại dòng 1278-1279: Khử mẫu công thức `subtract(A, B) -> subtract(B, A)` thành hướng dẫn đảo cực toán học tổng quát.
     - Tại dòng 1612 và 2611: Khử mẫu `replace multiply(-1, x) with reverse(x) or remove nested group_scale inside group_neutralize` thành `"Flatten redundant outer wrappers and simplify nested scaling layers while strictly preserving denominator protection on all divide() calls."`
     - Tại `_execute_modeler_refinement` (dòng 2471-2472): Loại bỏ các con số cứng `(1-5 days)`, `(10-30 days)`, `(10-20 days)`, `(5% - 15%)`, `Fitness >= 1.00`.
  4. Trong `src/brain_research/application/pipeline_contracts.py`:
     - Tại dòng 725-729 và 1386-1444: Bổ sung `"FUNDAMENTAL"`, `"ANALYST"`, `"PRICE VOLUME"`, `"PRICE_VOLUME"`, `"SOCIAL MEDIA"`, `"SOCIAL_MEDIA"`, `"OPTION"`, `"MODEL"` vào các tập đối chiếu category.

---

## 2. Tiêu chí Nghiệm thu & Kiểm thử TDD (Acceptance Criteria)

1. Viết tệp kiểm thử `tests/unit/test_adr142_prompt_audit_remediation.py` kiểm chứng toàn bộ 5 nhóm phát hiện trước khi sửa code (Red phase).
2. Triển khai code tối thiểu để toàn bộ test trong `tests/unit/test_adr142_prompt_audit_remediation.py` pass (Green phase).
3. Chạy toàn bộ unit test suite (`uv run pytest tests/unit -m "not slow" -q`), linter (`uv run ruff check src tests main.py`), và type-check (`uv run mypy src/brain_research main.py`).
4. Thực hiện kiểm toán độc lập (Audit gate) đối chiếu lại với `LLM_PROMPT_RULES.md` và `data/`.

---

## 3. Điều kiện Dừng & Rollback (Rollback / Stop Conditions)

- Nếu thay đổi danh mục toán tử hoặc AST validator làm gãy các hợp đồng kiểm thử hồi quy hiện hữu, giữ tương thích ở tầng biên dịch nội bộ cho các bài test giả lập nhưng đảm bảo 100% prompt gửi tới LLM và validator trên catalog thực tế tuân thủ nghiêm ngặt 66 toán tử chuẩn và quy tắc vector.
