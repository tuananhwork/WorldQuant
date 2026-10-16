# Trace Patterns & Diagnostic Playbook

Tài liệu này tổng hợp các mẫu hình bất thường (failure patterns) phổ biến trong các Trace của WorldQuant Brain và quy trình xử lý chuẩn cho AI Agent.

---

## Pattern 1: Simulation Timeout (`BROWSER_TIMEOUT` / `UNKNOWN_EXTERNAL_RESULT`)

### Triệu chứng trong Trace
- Node `simulate_alpha:<id>` chạy đúng 301s (5 phút) và kết thúc với:
  ```json
  {
    "status": "UNKNOWN_EXTERNAL_RESULT",
    "alpha_id": null,
    "error_code": "BROWSER_TIMEOUT"
  }
  ```
- Node `evaluate_alpha:<id>` theo sau bị reject với lý do `['BROWSER_TIMEOUT']`.

### Nguyên nhân
1. Biểu thức FASTEXPR có độ phức tạp tính toán quá cao (ví dụ: nhiều hàm `ts_decay_linear` hoặc `group_rank` lồng nhau trên universe `TOP3000` với lookback dài 63-252 ngày).
2. WorldQuant Brain API backend bị quá tải tạm thời hoặc nghẽn hàng đợi simulation.

### Cách Agent chẩn đoán & xử lý
1. Chạy `uv run python scripts/observe_trace.py <OBS_ID> --full` để lấy biểu thức `expression`.
2. Dùng `uv run python scripts/validate_expression.py "<expression>"` để kiểm tra độ sâu AST, số phép toán nhóm và nested rank.
3. Đề xuất: Giảm lookback window hoặc đơn giản hóa biểu thức để giảm tải engine mô phỏng.

---

## Pattern 2: Circuit Breaker / Node Blocked (`status=BLOCKED`)

### Triệu chứng trong Trace
- Node `data_cartographer_agent` hoặc `persist_memory` trong `worldquant:iteration-X` có status `BLOCKED`.
- Các node tiếp theo trong chu trình không được thực thi.

### Nguyên nhân
1. Policy hoặc Safety Gate kích hoạt (ví dụ: chạm giới hạn quota ngày, policy validation fail).
2. Cartography Intent Resolution không tìm thấy datafield phù hợp trong catalog với concept đã đề xuất.

### Cách Agent chẩn đoán & xử lý
1. Dùng `uv run python scripts/observe_trace.py <TRACE_ID> --tree --depth 2` để xác định node bị chặn đầu tiên.
2. Soi output của node đó: `uv run python scripts/observe_trace.py <OBS_ID>`.
3. Kiểm tra trường `status_message` hoặc `error` để lấy nguyên nhân chi tiết.

---

## Pattern 3: Optimizer Stagnation (`INHERITED_VARIANTS_UNIMPROVED`)

### Triệu chứng trong Trace
- Node `optimizer:step:N` có status `INHERITED_VARIANTS_UNIMPROVED`.
- Sau 3-4 biến thể (v0, v1, v2, v3), Sharpe và Fitness của biến thể đều thấp hơn hoặc bằng candidate ban đầu.

### Nguyên nhân
- Không gian tham số hiện tại (decay, neutralization, window) đã chạm cực trị địa phương (local optimum) cho cấu trúc biểu thức đó.

### Cách Agent chẩn đoán & xử lý
1. Xem chi tiết các biến thể: `uv run python scripts/observe_trace.py <OBS_ID> --children`.
2. Kiểm tra `llm:AlphaRefinementResponse` kế tiếp để xem Agent có chuyển đổi cấu trúc (structural mutation) thay vì chỉ tinh chỉnh tham số hay không.

---

## Pattern 4: AST Syntax Repair Spike (`llm:SyntaxRepairResponse`)

### Triệu chứng trong Trace
- Xuất hiện nhiều node `llm:SyntaxRepairResponse` (ví dụ: 10-17 lần trong một trace).

### Nguyên nhân
- LLM sinh ra công thức chứa tên trường sai (hallucinated datafield) hoặc sai cú pháp hàm FASTEXPR, buộc hệ thống phải kích hoạt bộ sửa lỗi tự động.

### Cách Agent chẩn đoán & xử lý
1. Lọc các lần repair: `uv run python scripts/observe_trace.py <TRACE_ID> --tree --filter-name SyntaxRepair`.
2. Đọc input/output của 1 node repair để phát hiện trường dữ liệu nào bị hallucinate thường xuyên nhất.
