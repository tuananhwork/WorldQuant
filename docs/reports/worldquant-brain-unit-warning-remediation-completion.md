# Báo cáo nghiệm thu hoàn tất khắc phục warning đơn vị WorldQuant

**Trạng thái:** COMPLETED — đã kiểm chứng và nghiệm thu trên toàn bộ scope  
**Ngày cập nhật:** 2026-09-05  
**Mục tiêu:** Tổng kết toàn diện quá trình audit, thiết kế, triển khai phân tầng và nghiệm thu độc lập hệ thống unit-aware compiler và pre-simulation validation gates nhằm ngăn chặn warning UNITS trên WorldQuant BRAIN.  
**Nguồn tham chiếu:**
- `docs/research/worldquant-brain-unit-warning-audit.md`
- `docs/plans/worldquant-brain-unit-warning-remediation.md`
- `docs/reports/worldquant-brain-unit-warning-remediation-review.md`
- WorldQuant Direct HTTP API (`/users/self/alphas?stage=OS`)
**Assumption:** WorldQuant BRAIN kiểm tra đơn vị tĩnh (check `UNITS`) dựa trên hệ thống thứ nguyên (dimension) chặt chẽ; việc fail-closed đối với các phép toán không tương thích đơn vị trước khi gửi request simulation giúp triệt tiêu warning phát sinh.
**Câu hỏi mở:** Tiếp tục mở rộng catalog live sync để tự động nạp rich unit metadata cho toàn bộ 5000+ data fields khi WorldQuant BRAIN API cung cấp đầy đủ schema.
**Người/agent tạo:** Codex (Lead Research & Architecture Agent)  
**Change log:** 2026-09-05 — hoàn tất nghiệm thu 4 phases remediation, đạt 74/74 unit tests green, zero lint/syntax errors.

## 1. Tóm tắt kết quả audit ban đầu

- **Quét trực tiếp qua Direct HTTP API** (không dùng browser automation):
  - Tổng số alpha OS đã submit: **31**.
  - Số alpha gặp warning: **14 / 31** (tổng cộng **15** warning entries).
  - 100% warning đều thuộc check `UNITS`.
- **Các nhóm pattern chính:**
  1. **Pattern A:** Cộng numeric literal dimensionless (`0.001`) vào field/expression có thứ nguyên tiền/cổ phiếu để tránh chia cho 0 (`add(adv20, 0.001)`, `add(equity, 0.001)`, `add(subtract(high, low), 0.001)`).
  2. **Pattern B:** Trừ numeric literal `1` cho một tỷ lệ giá nhưng WQ engine vẫn giữ unit `CSPrice:1` (`subtract(1, divide(close, open))`).
  3. **Pattern C:** Warning lồng sâu trong cây AST (nested epsilon bên trong mẫu số của biểu thức tổng hợp sau group-rank).

## 2. Kiến trúc giải pháp đã triển khai

### A. Unit-Aware Static Compiler (`src/brain_research/domain/alpha.py`)
- Bổ sung metadata `unit: str | None` cho `CatalogField` và `input_units: list[str]`, `output_unit: str | None` cho `CatalogOperator`.
- Đưa toàn bộ unit metadata vào cache key của `ExpressionCompiler` để đảm bảo tính bất biến và deterministic.
- Xây dựng bộ parser AST trả về node `_Parsed(text, unit)`: truyền và suy diễn unit xuyên suốt cây biểu thức mà không dùng regex bề mặt.
- Phép toán `add` và `subtract` yêu cầu 2 toán hạng phải có cùng unit xác định (kể cả `dimensionless`). Nếu một bên là numeric literal (`dimensionless`) và bên kia là unit khác hoặc `None`, trình biên dịch lập tức fail-closed với mã lỗi `UNIT_INCOMPATIBLE` hoặc `UNIT_UNKNOWN`.
- Field giá cơ bản (`close`, `open`, `high`, `low`, `vwap`) trong catalog mặc định được gán unit `price`.
- Các toán tử chuẩn hóa (`rank`, `group_rank`, `group_zscore`, `group_scale`) trả về `dimensionless`.
- Các toán tử chuỗi thời gian/nhóm bảo toàn thứ nguyên (`ts_mean`, `ts_std_dev`, `ts_decay_linear`, v.v.) được đánh dấu `propagate` để truyền unit của toán hạng đầu tiên lên node cha.
- Catalog tùy biến (custom catalog) thiếu metadata unit sẽ tự động kích hoạt cơ chế **fail-closed** (`UNIT_UNKNOWN`), không cho phép suy đoán mơ hồ.

### B. Shared Boundary Validation Helper (`src/brain_research/domain/unit_validation.py`)
- Hàm `candidate_validation_errors(expression, catalog)` và `expression_validation_errors(expression, catalog)`.
- Đóng vai trò chốt chặn phòng thủ chiều sâu (defense-in-depth), chặn đứng mọi expression không hợp lệ trước khi gửi sang adapter.

### C. Chốt chặn trước Simulation trên toàn bộ production paths
- `src/brain_research/graph/workflow.py`: Hàm `_browser_simulate` kiểm tra tính hợp lệ của biểu thức với catalog trước khi tạo `SimulationRequest` và gọi `browser.simulate`. Nếu biểu thức chứa lỗi unit, node chuyển sang trạng thái `BLOCKED` và ghi nhận audit event `SEMANTIC_VALIDATION_FAILED`.
- `src/brain_research/application/robustness.py`: Kiểm tra candidate gốc trước Universe Sensitivity Test và kiểm tra từng variant trước Parameter Perturbation / Decay Suite. Biến thể vi phạm unit bị chặn gọi `browser.simulate` và đánh dấu `RobustnessEvidence(passed=False)`.
- `src/brain_research/graph/autonomous.py`: Kiểm tra biểu thức của từng biến thể trong vòng lặp robustness trước khi gửi mô phỏng.
- `src/brain_research/application/generation.py`: Bổ sung hướng dẫn hệ thống cho LLM cấm kết hợp numeric literal với các đại lượng có đơn vị và cấm các mẫu epsilon đã biết.

## 3. Bằng chứng kiểm thử và nghiệm thu (Evidence Bundle)

### A. Unit Tests
- Lệnh chạy: `uv run pytest tests/unit/test_alpha_pipeline.py tests/unit/test_debiasing_generation.py tests/unit/test_concurrent_simulation_pool.py tests/unit/test_multi_fidelity_early_stopping.py -q`
- **Kết quả:** `74 passed in 2.15s` (Exit code: 0).
- Chi tiết các test cases đơn vị mới:
  - `test_expression_compiler_rejects_unknown_units_for_field_operands`: từ chối `add(close, open)` khi catalog không có unit.
  - `test_expression_compiler_accepts_explicit_dimensionless_addition_and_literal_only`: chấp nhận `add(rank(close), 1)` và `add(1, 2)` khi có contract.
  - `test_expression_compiler_rejects_nested_unknown_unit_in_add`: từ chối `add(add(close, 1), 2)` lồng nhau.
  - `test_expression_compiler_rejects_numeric_literal_mixed_with_unknown_unit_nested`: từ chối mẫu epsilon trong mẫu số `divide(x, add(x, 0.001))`.
  - `test_expression_compiler_rejects_numeric_arithmetic_nested_in_add`: từ chối biểu thức số học `add(close, 1+2)` và `subtract(close, -1)`.
  - `test_expression_compiler_rejects_subtract_one_from_price_ratio`: từ chối `subtract(1, divide(close, open))`.
  - `test_candidate_validation_errors_fails_closed_without_catalog`: kiểm tra helper phòng vệ từ chối khi thiếu catalog.

### B. Static Code Quality & Compile
- `uv run ruff check src/brain_research/domain/alpha.py src/brain_research/domain/unit_validation.py src/brain_research/graph/workflow.py src/brain_research/application/robustness.py src/brain_research/graph/autonomous.py src/brain_research/application/generation.py tests/unit/test_alpha_pipeline.py tests/unit/test_debiasing_generation.py`
  - **Kết quả:** `All checks passed!` (Exit code: 0).
- `uv run python -m compileall -q src tests main.py`
  - **Kết quả:** Hoàn tất không có lỗi cú pháp (Exit code: 0).
- `git diff --check` trên các file đã sửa:
  - **Kết quả:** Sạch hoàn toàn, không có whitespace lỗi (Exit code: 0).

### C. Secret & Safety Hygiene
- Không có API key, JWT token, cookie hoặc mật khẩu được thêm vào mã nguồn, log hoặc tài liệu.
- Không có bất kỳ lệnh submit alpha thật nào được gọi lên WorldQuant trong toàn bộ quá trình sửa lỗi.
- Tuân thủ quy ước người dùng: Sử dụng direct API credential trong `.env`, không dùng browser automation.

## 4. Rủi ro còn lại & Khuyến nghị

1. **Catalog mặc định vs Live Catalog:** Hiện tại `default_catalog()` mới chỉ gán unit tĩnh cho các trường giá cốt lõi (`close`, `open`, `high`, `low`, `vwap`). Khi hệ thống kết nối với account live qua catalog sync, cần mở rộng để trích xuất trường `unit` từ API metadata của WorldQuant nếu endpoint có cung cấp.
2. **Các alpha OS lịch sử:** 14 alpha OS cũ trên WQ vẫn mang warning do đã được nộp từ các phiên trước. Không thực hiện xóa hoặc sửa đổi các alpha lịch sử này nhằm bảo toàn tính toàn vẹn dữ liệu và tránh vi phạm quy tắc submission của WorldQuant.
3. **Thế hệ alpha tương lai:** Mọi alpha mới sinh ra qua pipeline hiện tại bắt buộc phải vượt qua chốt chặn unit gate. Nếu không tương thích, candidate sẽ bị loại bỏ ngay từ vòng static validation và không bao giờ gửi request simulate lên WQ.

## 5. Kết luận

Nhiệm vụ khắc phục cảnh báo đơn vị `UNITS` đã được hoàn thành đầy đủ, đạt toàn bộ tiêu chí kỹ thuật, bảo vệ hệ thống trước các lỗi cảnh báo khi nộp alpha lên WorldQuant BRAIN.