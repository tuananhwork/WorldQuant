# Đặt tả Kỹ thuật: Cấu hình hóa các Tham số Đánh giá & Mô phỏng WorldQuant (Configurable Evaluation & Simulation Settings Spec)

- **Trạng thái**: Draft / Sẵn sàng Triển khai
- **Ngày cập nhật**: 2026-08-31
- **Mục tiêu**: Loại bỏ toàn bộ các giá trị gán cứng (hardcode) và ngưỡng cố định (limit values) trong codebase liên quan đến tham số mô phỏng WQ (truncation, pasteurization, nanHandling), ngưỡng đánh giá (turnover, sharpe, fitness), giới hạn AST depth và rate-limiting, chuyển thành các biến cấu hình động quản lý tập trung qua `Settings` (`src/brain_research/config.py`).
- **Tác giả / Agent**: DeepSeek Harness (DSH Audit Agent)
- **Tài liệu tham chiếu**:
  - `docs/prds/worldquant-brain-alpha.md`
  - `docs/plans/worldquant-brain-alpha.md`
  - `src/brain_research/config.py`
  - `src/brain_research/adapters/direct_api.py`
  - `src/brain_research/domain/promotion.py`

---

## 1. Phạm vi & Đặt tả Chi tiết (Scope & Requirements)

### Tác vụ 1: Cấu hình hóa Tham số Mô phỏng WQ (Simulation Parameter Defaults)
- **Hiện trạng**: `DEFAULT_WQB_SETTINGS` trong `src/brain_research/adapters/direct_api.py` gán cứng các tham số:
  - `truncation: 0.08`
  - `pasteurization: "ON"`
  - `unitHandling: "VERIFY"`
  - `nanHandling: "OFF"`
  - `maxTrade: "OFF"`
  - `maxPosition: "OFF"`
  - `language: "FASTEXPR"`
- **Yêu cầu Refactor**:
  - Thêm các trường cấu hình vào `Settings` (`src/brain_research/config.py`):
    - `wqb_default_truncation: float = Field(default=0.08, ge=0.0, le=1.0)`
    - `wqb_default_pasteurization: str = Field(default="ON")`
    - `wqb_default_unit_handling: str = Field(default="VERIFY")`
    - `wqb_default_nan_handling: str = Field(default="OFF")`
    - `wqb_default_max_trade: str = Field(default="OFF")`
    - `wqb_default_max_position: str = Field(default="OFF")`
  - Đảm bảo `BrainDirectApiAdapter` tạo mặc định dựa trên `self.settings` thay vì hằng số tĩnh.

### Tác vụ 2: Tập trung hóa Ngưỡng Đánh giá Alpha (Evaluation Thresholds)
- **Hiện trạng**:
  - `max_turnover = 0.70` bị viết cứng trong `promotion.py`, `analysis.py`, `planner.py`, `generation.py`.
  - `min_sharpe = 1.25` và `min_fitness = 0.70` bị hardcode ở nhiều luồng prompt và phân tích.
  - `threshold = 0.70` (tương quan) được gán làm default argument ở `memory.py`, `portfolio.py`, `robustness.py`.
- **Yêu cầu Refactor**:
  - Đảm bảo `config.py` khai báo đầy đủ:
    - `evaluation_max_turnover: float | None = Field(default=0.70, ge=0.0, le=1.0)`
    - `evaluation_min_sharpe: float | None = Field(default=1.25, ge=0.0, le=10.0)`
    - `evaluation_min_fitness: float | None = Field(default=0.70, ge=0.0, le=10.0)`
    - `evaluation_max_correlation: float = Field(default=0.70, ge=0.0, le=1.0)`
  - Thay thế các số hằng số `0.70`, `1.25` trong logic kiểm tra bằng việc đọc trực tiếp từ `self.settings` hoặc đối tượng `EvaluationPolicy`.

### Tác vụ 3: Cấu hình hóa Tần suất API & Phân trang (Rate Limiting & Pagination)
- **Hiện trạng**:
  - `submit_delay_seconds = 30.0` bị hardcode trong `direct_api.py`.
  - `max_pages = 10` & `limit = 50` trong `fetch_submitted_alphas()`.
- **Yêu cầu Refactor**:
  - Bổ sung vào `Settings`:
    - `wqb_submit_delay_seconds: float = Field(default=30.0, ge=0.0, le=300.0)`
    - `wqb_reconciliation_max_pages: int = Field(default=10, ge=1, le=100)`
    - `wqb_reconciliation_page_size: int = Field(default=50, ge=1, le=100)`
  - Đọc các trường này trong `BrainDirectApiAdapter`.

---

## 2. Tiêu chí Nghiệm thu (Acceptance Criteria)

1. **Không còn Hằng số Ẩn (No Magic Numbers)**: Các số `0.08`, `0.70`, `1.25`, `30.0` trong logic điều phối và đánh giá được quản lý tập trung trong `config.py`.
2. **Khả năng Override qua Environment Variable**: Người dùng có thể thay đổi các giá trị này qua file `.env` (ví dụ: `EVALUATION_MAX_TURNOVER=0.50` hay `WQB_DEFAULT_TRUNCATION=0.05`).
3. **Tương thích Ngược (Backward Compatibility)**: Tất cả các giá trị mặc định được giữ nguyên như hiện tại để không làm vỡ các unit tests và acceptance tests sẵn có.
4. **Pass 100% Test Suite**:
   - `uv run pytest -q`
   - `uv run ruff check src tests main.py`
   - `uv run python -m compileall -q src tests main.py`

---

## 3. Nhật ký Thay đổi (Change Log)

- **2026-08-31**: Khởi tạo tài liệu đặc tả kỹ thuật Refactor sau khi thực hiện Audit codebase.
