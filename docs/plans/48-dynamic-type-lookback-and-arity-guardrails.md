# Kế hoạch Xử lý Triệt để Lỗi Type Mismatch, Lookback Constraints và Operator Arity Mismatch

**Trạng thái:** DRAFT -> APPROVED
**Ngày cập nhật:** 2026-09-09
**Mục tiêu:** Giải quyết triệt để 3 nhóm lỗi kỹ thuật gây thất bại liên tiếp trong trace 7b3e0e965b0ff6618afd12dc997f08a6 bằng kiến trúc dynamic, data-driven và error reflection loop: (1) Type Mismatch với Event Data, (2) Lookback Constraint Violation, (3) Operator Arity & Signature Mismatch.
**Nguồn tham chiếu:** Trace audit `worldquant:autonomous_run: 7b3e0e965b0ff6618afd12dc997f08a6`, `docs/decisions/README.md`, `docs/dev_rules/CLAUDE.md`, `docs/dev_rules/LLM_PROMPT_RULES.md`.
**Assumption:** BrainCatalog chứa metadata đầy đủ về operators (min_args, max_args, signature) và data fields (data_type, is_event). Local AST check chặn được 100% các lỗi cú pháp/arity/kiểu trước khi dispatch HTTP request lên WorldQuant Brain.
**Câu hỏi mở:** Không có.
**Người/agent tạo:** Lead System Architect
**Change log:** 2026-09-09 — Khởi tạo kế hoạch và phân bổ 3 subagent chuyên trách.

---

## 1. Bối cảnh & Vấn đề thực tế

Trong trace `worldquant:autonomous_run: 7b3e0e965b0ff6618afd12dc997f08a6`, hệ thống gặp chuỗi 37 lần mô phỏng thất bại liên tiếp trên WorldQuant Brain API, dẫn đến cạn kiệt candidate và kích hoạt `ABANDON`. Phân tích RCA chỉ ra 3 nguyên nhân:
1. **Type Mismatch với Event Data**: LLM đưa các trường dạng `EVENT` (như `fn_comp_*`, `equity_awards_*`, `nonvested_*`) vào các hàm toán tử Time-Series / Cross-Sectional không hỗ trợ event inputs (`ts_decay_linear`, `ts_covariance`, `ts_zscore`, `ts_corr`, `ts_quantile`, `group_zscore`, `signed_power`, `greater`, `less`).
2. **Lookback Constraint Violation**: Agent sinh `ts_regression(..., 15, 0)`, trong đó đối số cuối bị WQ Brain engine map thành thuộc tính lookback và báo lỗi: *"Got invalid value '0' for attribute 'lookback', should be a positive integer"*. Lỗi này chưa được phản hồi vào prompt của LLM.
3. **Operator Arity & Signature Mismatch**: Agent truyền sai số lượng đối số cho các toán tử bậc 3 hoặc bậc 2 (`trade_when`, `hump`, `bucket`, `ts_regression`) do prompt chưa cung cấp đầy đủ Signature và thông tin đối số, đồng thời bộ Local AST Validator chưa kiểm tra chặt chẽ arity theo catalog bounds.

---

## 2. Phạm vi & Thiết kế Kiến trúc Giải pháp

Giải pháp gồm 3 khối độc lập (Vertical Slices), được phân chia cho 3 Subagent:

### Slice 1 (Subagent 1): Dynamic Type & Event Compatibility Engine
- **Phạm vi**: `src/brain_research/domain/alpha.py`, `src/brain_research/application/ast_validator.py`, `src/brain_research/domain/catalog_data.py`.
- **Cơ chế**:
  - Không hardcode danh sách trường! Lấy thuộc tính `is_event` và `data_type` động từ `BrainCatalog`.
  - Trong `ExpressionCompiler._validate_cached`: Xây dựng quy tắc Dynamic Type Inference:
    - Nếu một toán tử thuộc nhóm không hỗ trợ Event inputs (Time-Series, Cross-Sectional Moment, Relational comparison...), kiểm tra xem input operand có suy diễn ra kiểu `EVENT` hay không.
    - Lưu ý: Nếu trường Event đã được bọc qua toán tử biến đổi (chẳng hạn `ts_backfill(event_field, lookback)` -> trả về Matrix hoặc `days_from_last_change(event_field)`), thì kết quả trở thành Matrix/Continuous hợp lệ! Nhưng nếu trường Event đứng trần hoặc bị lồng trực tiếp vào toán tử TS/CS mà chưa qua converter, hoặc nếu toán tử WQ Brain từ chối cả event đã backfill, gắn cờ lỗi rõ ràng: `SEMANTIC_EVENT_TYPE_INCOMPATIBLE`.
  - Cung cấp test cases toàn diện trong `tests/unit/test_ast_event_type_validation.py`.

### Slice 2 (Subagent 2): Lookback & Numeric Attribute Semantic Validator & Error Reflection Loop
- **Phạm vi**: `src/brain_research/domain/alpha.py`, `src/brain_research/application/generation.py`, `src/brain_research/agents/alpha_agent.py`.
- **Cơ chế**:
  - Tại AST Validator: Kiểm tra ngữ nghĩa tham số lookback cho các hàm Time Series.
    - Cụ thể với `ts_regression(y, x, d, lag)` hoặc bất kỳ toán tử TS nào có tham số lookback/window/lag: Nếu tham số đó là literal integer <= 0, báo lỗi ngay tại AST: `SEMANTIC_LOOKBACK_POSITIVE_REQUIRED` (*"Lookback/window attributes must be positive integers (>= 1)"*).
  - Tại Error Reflection & LLM Feedback (`generation.py` / `build_remediation_feedback`):
    - Trích xuất lỗi từ phản hồi simulation của WQ Brain (nhận dạng regex `invalid value "0" for attribute "lookback"` hoặc lỗi event inputs).
    - Tự động tổng hợp thành directive khách quan trong tiếng Anh: *"Recent platform constraint: Operators requiring lookback/window attributes (e.g. ts_regression) require positive integers (>= 1). Never pass 0 as lookback."*
  - Test cases trong `tests/unit/test_lookback_validation_and_reflection.py`.

### Slice 3 (Subagent 3): Operator Signature & Arity Enrichment in Prompt & Strict AST Arity Guard
- **Phạm vi**: `src/brain_research/application/generation.py`, `src/brain_research/domain/catalog_data.py`, `src/brain_research/domain/alpha.py`.
- **Cơ chế**:
  - Đảm bảo `BRAIN_OPERATORS_CATALOG` có signature và arity chính xác 100% cho các toán tử bậc cao: `trade_when(condition, alpha, exit_lookback)` (3-4 args), `hump(x, threshold)` (1-2 args), `ts_regression(y, x, d, lag)` (3-4 args).
  - Trong `_format_prompt_operators`: Hiển thị rõ ràng signature chuẩn và số lượng đối số trong Prompt gửi tới LLM. Không bao giờ hiển thị tên hàm trơ trụi mà không có signature.
  - Trong `ExpressionCompiler._validate_cached`: Siết chặt kiểm tra arity `min_args <= count <= max_args` cho mọi operator call, nếu vi phạm sinh lỗi `ARITY_MISMATCH` chi tiết nêu rõ số args nhận được vs số args mong đợi.
  - Test cases trong `tests/unit/test_operator_arity_and_prompt_signatures.py`.

---

## 3. Tiêu chí Chấp thuận (Acceptance Criteria)

1. **Local Pre-Validation chặn 100%**:
   - Biểu thức có event input không hợp lệ bị từ chối ngay ở local AST với lỗi `SEMANTIC_EVENT_TYPE_INCOMPATIBLE`.
   - Biểu thức có `lookback <= 0` (như `ts_regression(..., 15, 0)`) bị từ chối ở local AST với lỗi `SEMANTIC_LOOKBACK_POSITIVE_REQUIRED`.
   - Biểu thức sai arity (ví dụ `trade_when` 2 đối số) bị từ chối ở local AST với lỗi `ARITY_MISMATCH`.
2. **Prompt Enrichment**:
   - Prompt gửi cho LLM hiển thị đầy đủ signature chính thức và chỉ dẫn về kiểu dữ liệu (chỉ dẫn 100% tiếng Anh kỹ thuật, tuân thủ `docs/dev_rules/LLM_PROMPT_RULES.md`).
   - Phản hồi lỗi từ WQ Brain được bóc tách và chuyển thành reflection directives khách quan.
3. **Chất lượng mã nguồn & Kiểm thử**:
   - Mọi unit test mới pass 100%. Toàn bộ test suite `uv run pytest tests/unit -m "not slow" -q` pass.
   - `uv run ruff check src tests main.py` sạch 100%.
   - `uv run mypy src/brain_research main.py` sạch 100%.

---

## 4. Kế hoạch Phân công 3 Subagents

- **Subagent 1 (Type Compatibility)**: Phụ trách Slice 1 (Dynamic Type & Event Compatibility Engine + Tests).
- **Subagent 2 (Lookback & Reflection)**: Phụ trách Slice 2 (Lookback AST Validator & Error Reflection Loop + Tests).
- **Subagent 3 (Signature & Arity)**: Phụ trách Slice 3 (Operator Signature Enrichment in Prompt & Strict AST Arity Guard + Tests).
