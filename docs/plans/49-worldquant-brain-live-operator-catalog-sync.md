# Kế hoạch Đồng bộ Chuẩn Danh mục Toán tử WorldQuant Brain từ API Trực tiếp (Không Hardcode)

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-09  
**Mục tiêu:** Xóa bỏ hoàn toàn các siêu dữ liệu sai lệch bị gán tĩnh (như `trade_when` lookback, `ts_regression(..., lag=1)`), đồng bộ hóa trực tiếp toàn bộ 66 toán tử và định nghĩa chính thức từ WorldQuant Brain API (`GET /operators`), chuẩn hóa bộ phân tích arity tự động từ `definition` API mà không hardcode theo quy tắc `docs/dev_rules/LLM_PROMPT_RULES.md`.

---

## 1. Bối cảnh & Vấn đề Kỹ thuật (Context & Findings)

1. **Sai lệch Chữ ký trong Hệ thống**:
   - `trade_when`: Bị gán signature `trade_when(condition, alpha, exit_condition_or_lookback)` và ép kiểm tra tham số thứ 3 là lookback integer (> 0). Trên thực tế, WorldQuant API định nghĩa `trade_when(x, y, z)` với `z` là điều kiện thoát lệnh boolean. Việc truyền `60` hay `20` làm `z=true` vĩnh viễn, dẫn tới vị thế bị đóng thành `NaN` và sinh ra metrics **Full 0**.
   - `ts_regression`: Bị gán signature `ts_regression(y, x, d, lag=1)`, khiến LLM hiểu nhầm tham số thứ 4 là loại kết quả (`rettype`), dẫn tới việc truyền 4 tham số vị trí sai quy cách và bị WQB API từ chối (`Invalid number of inputs : 3, should be exactly 2 input(s)`).

2. **Cơ chế Đồng bộ Hóa Live từ API**:
   - WorldQuant Brain cung cấp endpoint chuẩn `GET /operators` trả về đầy đủ `name`, `category`, `definition`, `description`, `documentation`.
   - Bộ phân tích `_operator_specs` và `_parse_signature_arity` cần chuẩn hóa tự động để phân giải chính xác `min_args` và `max_args` trực tiếp từ chuỗi `definition` của API (ví dụ `ts_regression(y, x, d, lag = 0, rettype = 0)` $\rightarrow$ 3 đến 5 args; `trade_when(x, y, z)` $\rightarrow$ 3 args) mà không bị ghi đè bởi bảng tĩnh sai lệch.

---

## 2. Tiêu chí Chấp nhận (Acceptance Criteria)

1. **Dynamic Synchronization**:
   - Lệnh `python main.py catalog sync --operators-only --force-operators` hoặc phương thức `sync_operators(force_refresh=True)` tải trực tiếp 66 toán tử từ `GET /operators` của WQB API và lưu trữ snapshot sạch tại `.local/artifacts/operators_snapshot.json`.
2. **Dynamic Signature & Arity Parsing**:
   - `_parse_signature_arity` tự động bóc tách từ `definition` thật của WQB (làm sạch tiền tố/hậu tố như `, x + y`).
   - `ts_regression` có chữ ký `ts_regression(y, x, d, lag = 0, rettype = 0)` với arity `min_args=3, max_args=5`.
   - `trade_when` có chữ ký `trade_when(trigger, alpha, exit)` với arity `min_args=3, max_args=3`.
3. **Local AST Guardrails Update**:
   - Cập nhật `src/brain_research/domain/alpha.py`: Loại bỏ quy tắc xem tham số 3 của `trade_when` là lookback integer. Cảnh báo/từ chối khi tham số thứ 3 của `trade_when` là hằng số nguyên dương khác `-1`.
4. **LLM Prompt Purity (`LLM_PROMPT_RULES.md`)**:
   - Không chứa bất kỳ công thức sample alpha hay hardcode mẫu công thức.
   - Chuỗi định dạng toán tử đưa vào prompt phản ánh chính xác `definition` từ WorldQuant Brain API.
5. **Test Suite Verification**:
   - Toàn bộ unit tests liên quan đến catalog, generation, AST validation vượt qua 100%.
