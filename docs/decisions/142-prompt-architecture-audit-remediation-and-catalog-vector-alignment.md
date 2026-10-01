# 142. Khắc phục Kiểm toán Kiến trúc Prompt LLM và Đồng bộ Hóa Dữ liệu Vector & Operator Catalog

- **Trạng thái:** APPROVED  
- **Ngày quyết định:** 2026-09-30  
- **Mục tiêu:** Giải quyết triệt để 5 nhóm xung đột và phát hiện kiểm toán kiến trúc (`ecc:agent-architecture-audit`) trên toàn bộ 7 LLM nodes; đồng bộ hóa 100% giữa code xử lý prompt với [LLM_PROMPT_RULES.md](../dev_rules/LLM_PROMPT_RULES.md) và các knowledge base thực tế trong `data/` (đặc biệt là 1.387 trường kiểu `vector` và 66 toán tử chính thức trong `data/operators/operators.json`).  
- **Nguồn tham chiếu:**
  - `docs/dev_rules/LLM_PROMPT_RULES.md`
  - `docs/dev_rules/CLAUDE.md`
  - `docs/decisions/73-event-input-semantic-validation-and-batch-queue-sync.md`
  - `docs/decisions/135-information-retrieval-scaffolding-cleansing-and-structural-taxonomy-separation.md`
  - `docs/decisions/137-llm-prompt-context-purification-and-cross-node-datafield-coherence.md`
  - `data/operators/operators.json` & `data/operators/operators_snapshot.json`
  - `data/fields/catalog_snapshot.json`
  - `data/tutorials/markdown/understanding-data/vector-datafields.md`
- **Assumption:**
  - Danh mục trong `data/operators/operators.json` và `data/catalog_snapshot.json` là nguồn sự thật duy nhất (Single Source of Truth) của WorldQuant BRAIN API; mọi toán tử không nằm trong danh sách 66 toán tử này đều là toán tử ma (phantom operators) không tồn tại trên sàn.
  - Trường dữ liệu có `data_type == "vector"` bắt buộc phải đi qua toán tử chuyển đổi `vec_avg(x)` hoặc `vec_sum(x)` trước khi được truyền vào các toán tử ma trận (`matrix`) hoặc chuỗi thời gian (`time-series`).
- **Câu hỏi mở:** Không có.  
- **Người/agent tạo:** Codex (LangGraph & Quantitative Prompt Architect)  
- **Change log:** 2026-09-30 — Khởi tạo quyết định kiến trúc khắc phục toàn diện kiểm toán prompt LLM và đồng bộ catalog thực tế.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Sau đợt kiểm toán toàn diện 12 tầng kiến trúc agent (`ecc:agent-architecture-audit`) đối với toàn bộ các node giao tiếp LLM (`research_synthesis`, `research_lab`, `hypothesis_nodes`, `context_compiler`, `generation`, `alpha_agent`, `analysis`), hệ thống phát hiện 5 nhóm lỗi và xung đột nghiêm trọng:

1. **Xung đột trường kiểu `vector` (1.387 trường trong `data/catalog_snapshot.json`) và bẫy nhãn sai `GROUP_CLASSIFICATION`:**
   - Trong catalog snapshot thực tế, 31,8% số trường (1.387/4.367) có `data_type = "vector"`, trong đó có 537 trường `vector` có `is_event = False` (đặc biệt trong các danh mục `News`, `Analyst`, `Fundamental`).
   - Hàm `infer_field_nature` và `infer_field_handling_hint` trong `catalog_data.py` bỏ qua `data_type == "vector"`, hướng dẫn sai cho LLM rằng đây là `MARKET_DAILY` hoặc `FLOW_QUARTERLY` và gợi ý dùng trực tiếp `ts_decay_linear`, `ts_mean`, `rank`. Điều này vi phạm nghiêm trọng tài liệu WorldQuant `data/tutorials/markdown/understanding-data/vector-datafields.md` (yêu cầu phải dùng `vec_avg`/`vec_sum` để chuyển vector thành matrix).
   - Hàm `infer_field_nature` bắt từ khóa lỏng lẻo (`k in words`) khiến 35 trường không phải nhóm (như `exchange_rate_effect_on_cash`, `vwap_pre_market`, `actuals_reporting_currency`) bị gán nhãn sai thành `GROUP_CLASSIFICATION` và gợi ý LLM dùng làm phân nhóm trong `group_rank`.
   - `StrictAstPreflightValidator` chỉ kiểm tra `is_event` chứ không kiểm tra `data_type == "vector"` truyền vào toán tử ma trận, để lọt biểu thức lỗi lên sàn.

2. **Bơm toán tử "ma" (Phantom Operators) vào Prompt và Default Catalog:**
   - [data/operators/operators.json](data/operators/operators.json) chỉ có đúng 66 toán tử chính thức.
   - `alpha_agent.py:1252` tiêm thẳng `ts_decay_exp_window` (không tồn tại trên sàn) vào `sys_prompt` hướng dẫn LLM. Khi LLM sinh ra, biểu thức lập tức bị lỗi.
   - `BRAIN_OPERATORS_CATALOG` trong `catalog_data.py` chứa 24 toán tử không có trên sàn (`ts_decay_exp_window`, `clip`, `ts_kurtosis`, `ts_theilsen`, `vector_neut`, `ts_min`, `ts_max`, `group_std_dev`...).

3. **Lệch pha phân loại danh mục (Category Taxonomy Mismatch):**
   - Trong `data/catalog_snapshot.json`, 7 danh mục chính thức là: `Analyst`, `Fundamental`, `Model`, `News`, `Option`, `Price Volume`, `Social Media`.
   - `context_compiler.py:3121-3159` và `pipeline_contracts.py:725-729, 1407-1442` lại kiểm tra các hằng số tự tạo (`FUNDAMENTAL_BASIC`, `PRICE_VOLUME`, `ANALYST_ESTIMATES`), thiếu hoàn toàn `FUNDAMENTAL`, `ANALYST`, `PRICE VOLUME`, `SOCIAL MEDIA`. Hệ quả: `build_dynamic_exploration_guidance` luôn fallback sai về `PRICE_VOLUME` ngay cả khi chỉ truyền trường `Fundamental`.

4. **Vi phạm Quy tắc Khử Thiên kiến và Mẫu Công thức (`LLM_PROMPT_RULES.md`):**
   - `generation.py:2651` và `3245` vẫn chứa mẫu cấm `add(abs(denom), eps)` với số `0.001` và `1.0`.
   - `context_compiler.py:3095` chỉ định công thức cưỡng bức ghép chuỗi `group_rank(..., subindustry) ... group_neutralize(..., subindustry)`.
   - `alpha_agent.py:1612, 2611` chứa chỉ dẫn sửa lỗi mang tính mớm bài `replace multiply(-1, x) with reverse(x)`.

5. **Hardcode Hằng số Chết (Magic Numbers) trong chuỗi Prompt:**
   - `generation.py:2010` hardcode `> 0.70`.
   - `generation.py:3223` và `alpha_agent.py:2471-2472` hardcode `10-30 days`, `10-20 days`, `5% - 15%`, `Fitness >= 1.00`.
   - Xung đột giữa `domain/alpha.py:303, 664` (coi `ts_backfill` là bộ chuyển đổi event) và `ast_validator.py` + ADR-73 (chặn `ts_backfill` trên event).

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Chuẩn hóa Xử lý Trường `VECTOR` và Sửa Cờ Phân nhóm `GROUP_CLASSIFICATION`
1. Trong `src/brain_research/domain/catalog_data.py`:
   - `infer_field_nature`: Nếu `data_type.lower() == "vector"`, ưu tiên trả về `"VECTOR_AGGREGATE"`.
   - Sửa logic nhận diện phân nhóm: Chỉ gán `GROUP_CLASSIFICATION` khi `data_type in {"group", "classification"}` hoặc tên trường khớp chính xác (`low in {"subindustry", "industry", "sector", "market", "exchange", "country"}`), loại bỏ hoàn toàn việc tìm kiếm substring lỏng lẻo `k in words`.
   - `infer_field_handling_hint`: Đối với trường có `nature == "VECTOR_AGGREGATE"` hoặc `data_type == "vector"`, phát sinh chỉ dẫn chuẩn hóa:
     `"Vector data; aggregate into a continuous matrix series using vec_avg(x) or vec_sum(x) before applying time-series or cross-sectional operators"`
2. Trong `src/brain_research/application/ast_validator.py`:
   - Trong `StrictAstPreflightValidator`, bổ sung tiền kiểm tra AST: Nếu trường có `data_type == "vector"` được truyền trực tiếp vào toán tử chuỗi thời gian hoặc toán tử ma trận (`ts_*`, `rank`, `group_*`, arithmetic nhị phân với ma trận) mà không được bọc trong hàm tổng hợp vector (`vec_avg`, `vec_sum`), kích hoạt lỗi `INCOMPATIBLE_VECTOR_OPERATOR`.

### 2.2. Khai tử Toán tử Ma và Đồng bộ Hóa Toàn diện 66 Toán tử Chuẩn
1. Trong `src/brain_research/agents/alpha_agent.py:1252`:
   - Loại bỏ hoàn toàn `ts_decay_exp_window` khỏi `sys_prompt`; thay bằng các toán tử phi tuyến tính hợp lệ có trong 66 toán tử (`ts_regression, ts_rank, signed_power, ts_decay_linear`).
2. Trong `src/brain_research/domain/catalog_data.py`:
   - Dọn dẹp `BRAIN_OPERATORS_CATALOG`: Đồng bộ hóa 100% với 66 toán tử trong [data/operators/operators.json](data/operators/operators.json). Loại bỏ 24 toán tử không tồn tại trên sàn.
3. Trong `src/brain_research/application/context_compiler.py:2852-2869`:
   - Loại bỏ các toán tử không tồn tại (`group_std_dev`, `ts_min`, `ts_max`, `ts_median`) khỏi `PRIMITIVE_OPERATORS`.

### 2.3. Hợp nhất Taxonomy Danh mục giữa Sàn Thực tế và Bộ Biên dịch
1. Trong `src/brain_research/application/context_compiler.py:3112-3159` (`build_dynamic_exploration_guidance`):
   - Chuẩn hóa phân loại danh mục bằng hàm regex `re.sub(r"[^A-Z0-9]+", "_", cat.upper())`.
   - Bổ sung các danh mục thực tế của snapshot: `core_cats = {"FUNDAMENTAL", "FUNDAMENTAL_BASIC", "PRICE_VOLUME"}`.
   - Nhận diện đúng `ANALYST`, `OPTION`, `NEWS`, `MODEL`, `SOCIAL_MEDIA`.
2. Trong `src/brain_research/application/pipeline_contracts.py:725-729, 1386-1444`:
   - Mở rộng các tập kiểm tra danh mục để chấp nhận cả danh mục sàn thực tế (`FUNDAMENTAL`, `ANALYST`, `PRICE VOLUME`, `PRICE_VOLUME`, `OPTION`, `NEWS`, `SOCIAL MEDIA`, `SOCIAL_MEDIA`) song song với các nhãn phân nhóm con.
3. Trong `src/brain_research/application/generation.py:1526-1534` và `src/brain_research/application/context_compiler.py:2833-2841`:
   - Bổ sung `"Arithmetic": 4` vào `_category_priority` để nhóm toán tử số học trong [data/operators/operators.json](data/operators/operators.json) được phân hạng đúng.

### 2.4. Khử Mẫu Công thức và Hằng số Chết trong Prompt theo `LLM_PROMPT_RULES.md`
1. Trong `src/brain_research/application/generation.py:2651, 3245`:
   - Thay thế hoàn toàn đoạn text chứa `add(abs(denom), eps)` và `0.001` bằng lời gọi hàm chuẩn hóa `build_safe_denominator_directive()`.
2. Trong `src/brain_research/application/context_compiler.py:3095`:
   - Viết lại dòng hướng dẫn phân phối trọng số thành ngôn ngữ định lượng phi thiên vị, không chỉ định mẫu toán tử cưỡng bức:
     `"Ensure signals have balanced cross-sectional distributions across small, mid, and large caps by applying cross-sectional ranking or group neutralization. Normalize denominator fields cross-sectionally or use bounded ratios."`
3. Trong `src/brain_research/application/generation.py:2010`:
   - Thay `(> 0.70)` bằng chỉ báo động từ chính sách hoặc mô tả định tính: `"Observed turnover is high and exceeds active policy limits"`.
4. Trong `src/brain_research/application/generation.py:3223` và `src/brain_research/agents/alpha_agent.py:2471-2472`:
   - Loại bỏ các con số cứng `(10-30 days)`, `(10-20 days)`, `(5% - 15%)`, `Fitness >= 1.00`, chuyển thành chỉ dẫn định tính dựa trên chu kỳ thông tin báo cáo BCTC và chính sách hiện hành.
5. Trong `src/brain_research/agents/alpha_agent.py:1612, 2611`:
   - Viết lại chỉ dẫn sửa lỗi AST Depth thành:
     `"AST DEPTH EXCEEDED: Flatten redundant outer wrappers while strictly preserving denominator protection on all divide() calls."`
6. Trong `src/brain_research/domain/alpha.py:301-307, 663-667`:
   - Loại bỏ `ts_backfill` khỏi `EVENT_CONVERTER_OPERATORS`, sửa remediation message để đồng bộ với ADR-73 và `ast_validator.py`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - 100% trường dữ liệu kiểu `vector` (1.387 trường trong catalog) được hướng dẫn chính xác cách sử dụng (`vec_avg`/`vec_sum`), triệt tiêu hoàn toàn các lỗi crash do gọi toán tử ma trận trên dữ liệu vector.
  - Chấm dứt 100% tình trạng LLM bị mớm toán tử ma không tồn tại (`ts_decay_exp_window`), giải phóng tài nguyên token khỏi các vòng lặp repair vô ích.
  - Khắc phục triệt để tình trạng lệch pha taxonomy, đảm bảo các trường `Fundamental` và `Analyst` được phân loại và định tuyến chính xác trong `ContextCompiler` và `PipelineContracts`.
  - Toàn bộ prompt tuân thủ tuyệt đối quy chuẩn [LLM_PROMPT_RULES.md](../dev_rules/LLM_PROMPT_RULES.md).
- **Rủi ro & Biện pháp giảm thiểu:**
  - Việc siết chặt AST validator đối với trường `vector` có thể từ chối các biểu thức cũ dùng trực tiếp trường vector mà không có `vec_avg`. Điều này là chủ đích mong muốn (fail-closed) để ngăn biểu thức lỗi gửi lên sàn.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Kiểm tra phân loại trường Vector & Group:**
   - 100% trong số 1.387 trường vector có `handling_hint` chứa `vec_avg` hoặc `vec_sum`.
   - 35 trường non-group (như `exchange_rate_effect_on_cash`, `vwap_pre_market`) không còn bị gán nhãn `GROUP_CLASSIFICATION`.
2. **Kiểm tra toán tử:**
   - Không còn bất kỳ chuỗi `ts_decay_exp_window` nào trong các prompt `sys_prompt` hay `user_prompt`.
   - `BRAIN_OPERATORS_CATALOG` đồng bộ với 66 toán tử trong `data/operators/operators.json`.
3. **Kiểm tra Taxonomy:**
   - `build_dynamic_exploration_guidance` khi chạy với các trường `Fundamental` từ `catalog_snapshot.json` phải nhận diện đúng `FUNDAMENTAL` và không fallback về `PRICE_VOLUME`.
4. **Kiểm tra Quy tắc Prompt:**
   - Không còn chuỗi `add(abs(denom), eps)` hay magic number `0.001`, `0.70` trong system prompt.
5. **Chạy toàn bộ Unit Tests & Test Suite:**
   - `uv run pytest tests/unit -m "not slow" -q` đạt 100% pass.
   - `uv run ruff check src tests main.py` sạch sẽ không có lỗi linting.
   - `uv run mypy src/brain_research main.py` đạt chuẩn type checking.
