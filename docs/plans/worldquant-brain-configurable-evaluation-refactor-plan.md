# Kế hoạch Triển khai: Refactor Cấu hình Tham số Đánh giá & Mô phỏng WorldQuant (Configurable Evaluation Refactor Plan)

- **Trạng thái**: Draft / Sẵn sàng Triển khai
- **Ngày cập nhật**: 2026-08-31
- **Mục tiêu**: Hướng dẫn chi tiết từng bước (step-by-step) cho Agent thực thi việc refactor chuyển các hằng số gán cứng trong codebase thành các trường cấu hình động trong `Settings`.
- **Tác giả / Agent**: DeepSeek Harness (DSH Audit Agent)
- **Đặc tả liên quan**: `docs/specs/worldquant-brain-configurable-evaluation-and-sim-settings-spec.md`

---

## 📌 Hướng dẫn cho Agent Thực thi (Instructions for Execution Agent)

Vui lòng thực hiện theo từng Pha (Phase) dưới đây. Sau khi hoàn thành mỗi pha, hãy chạy lệnh kiểm thử được chỉ định trước khi chuyển sang pha tiếp theo.

---

### Phase 1: Nâng cấp `Settings` (`src/brain_research/config.py` & `.env.example`)
1. **Mở file `src/brain_research/config.py`**:
   - Khai báo thêm các trường cấu hình mới vào class `Settings`:
     ```python
     # Simulation Defaults
     wqb_default_truncation: float = Field(default=0.08, ge=0.0, le=1.0)
     wqb_default_pasteurization: str = Field(default="ON")
     wqb_default_unit_handling: str = Field(default="VERIFY")
     wqb_default_nan_handling: str = Field(default="OFF")
     wqb_default_max_trade: str = Field(default="OFF")
     wqb_default_max_position: str = Field(default="OFF")

     # Evaluation Thresholds
     evaluation_max_correlation: float = Field(default=0.70, ge=0.0, le=1.0)

     # API Rate Limit & Pagination
     wqb_submit_delay_seconds: float = Field(default=30.0, ge=0.0, le=300.0)
     wqb_reconciliation_max_pages: int = Field(default=10, ge=1, le=100)
     wqb_reconciliation_page_size: int = Field(default=50, ge=1, le=100)
     ```
2. **Cập nhật file `.env.example`**:
   - Thêm các biến mẫu tương ứng với giá trị mặc định.
3. **Kiểm thử Phase 1**:
   - `uv run pytest tests/unit/test_config.py -q` (nếu có) hoặc `uv run pytest tests/unit/test_direct_api.py -q`.

---

### Phase 2: Refactor Direct API Adapter (`src/brain_research/adapters/direct_api.py`)
1. **Cập nhật `DEFAULT_WQB_SETTINGS`**:
   - Thay thế các số/chuỗi cứng trong `DEFAULT_WQB_SETTINGS` bằng hàm hoặc thuộc tính truy vấn từ `self.settings`.
2. **Cập nhật `submit_delay_seconds`**:
   - Sử dụng `settings.wqb_submit_delay_seconds`.
3. **Cập nhật `fetch_submitted_alphas`**:
   - Thay thế `max_pages = 10` và `limit = 50` bằng `self.settings.wqb_reconciliation_max_pages` và `self.settings.wqb_reconciliation_page_size`.
4. **Kiểm thử Phase 2**:
   - `uv run pytest tests/unit/test_direct_api.py -q`

---

### Phase 3: Refactor Evaluation & Promotion Thresholds
1. **File `src/brain_research/domain/promotion.py`**:
   - Cập nhật `PromotionRules` để lấy `max_turnover`, `min_sharpe`, `min_fitness` từ `Settings` hoặc đối tượng policy truyền vào thay vì mặc định tĩnh `0.70` / `1.25`.
2. **File `src/brain_research/application/evaluator.py` & `robustness.py`**:
   - Thay thế các default argument `threshold = 0.70` bằng việc nhận giá trị từ `settings.evaluation_max_correlation`.
3. **Kiểm thử Phase 3**:
   - `uv run pytest tests/unit/test_self_correlation_decorrelation.py tests/unit/test_submission_enhancements.py -q`

---

### Phase 4: Kiểm thử Toàn bộ & Dọn dẹp Code (Final Verification)
Chạy bộ kiểm thử toàn diện:
```bash
uv run pytest tests/unit/ -q
uv run ruff check --fix src tests main.py
uv run python -m compileall -q src tests main.py
```

---

## 📋 Danh sách Lệnh Kiểm thử Cuối cùng (Verification Commands)
- `uv run pytest tests/unit/test_direct_api.py tests/unit/test_planner_dynamic_selection.py tests/unit/test_self_correlation_decorrelation.py tests/unit/test_submission_enhancements.py -q`
- `uv run ruff check src tests main.py`
- `uv run python -m compileall -q src tests main.py`
