# Kế Hoạch & Instruction Prompt: Tối Ưu Hóa Tốc Độ Test Suite & Pytest Parallelization

**PRD/Spec tham chiếu:** [`docs/dev_rules/CLAUDE.md`](../dev_rules/CLAUDE.md), [`pyproject.toml`](../../pyproject.toml)  
**Trạng thái:** READY_FOR_IMPLEMENTATION  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-08-27  
**Mục tiêu:** Tối ưu hóa thời gian thực thi của bộ test suite (từ ~90s xuống < 20s), phân tách marker `slow` và kích hoạt `pytest-xdist` cho phép chạy song song.  
**Assumptions:** Các bài unit test hoàn toàn độc lập (isolated) và không tranh chấp tài nguyên SQLite/Memory khi chạy song song.  
**Câu hỏi mở:** Có nên thêm gói `pytest-xdist` vào `pyproject.toml` nhóm `dev` dependencies hay không?  
**Tác giả:** AI Assistant  
**Change log:** 2026-08-27 — Khởi tạo Prompt hướng dẫn agent triển khai tối ưu hóa Test Suite.

---

## 📌 Prompt Dành Cho Agent Lập Trình (Copy nguyên văn phần dưới đây cho Agent tiếp theo)

```markdown
Bạn là một Agent lập trình Python chuyên nghiệp. Hãy thực thi kế hoạch tối ưu hóa tốc độ chạy Test Suite theo các yêu cầu chi tiết dưới đây:

### 1. Phạm vi & Tệp Cần Thay Đổi
- `pyproject.toml`
- `tests/conftest.py`
- `tests/acceptance/` (Đánh dấu custom marker)
- `docs/dev_rules/CLAUDE.md` (Cập nhật câu lệnh test hướng dẫn)

### 2. Yêu cầu Chi tiết
1. **Cấu hình Pytest Markers & Options (`pyproject.toml` & `conftest.py`):**
   - Đăng ký custom marker trong `pyproject.toml`:
     ```toml
     [tool.pytest.ini_options]
     addopts = "-ra --strict-markers"
     markers = [
         "slow: mark test as slow running (acceptance/e2e tests)",
         "integration: mark test as requiring external services",
     ]
     ```
   - Đánh dấu `@pytest.mark.slow` cho các test case trong `tests/acceptance/` tiêu tốn > 0.5s.
2. **Thêm Dependency & Cấu hình Pytest Xdist (`pyproject.toml`):**
   - Bổ sung `pytest-xdist` vào danh sách `dev` dependencies của `pyproject.toml`.
   - Cấu hình cho phép chạy test song song `pytest -n auto` mà không gây lock conflict giữa các in-memory databases.
3. **Tối ưu Hóa Fixtures Tránh Re-initialization Trùng Lặp (`conftest.py`):**
   - Chuyển các fixtures đọc Catalog/Operators nặng từ `function` scope sang `session` scope.
   - Đảm bảo thời gian chạy `uv run pytest tests/unit -q` đạt dưới **10 giây**.
4. **Cập nhật Hướng dẫn Lệnh Chạy Test (`CLAUDE.md`):**
   - Cập nhật tài liệu hướng dẫn các lệnh test nhanh cho developer:
     - Test nhanh Unit: `uv run pytest tests/unit -m "not slow" -q`
     - Test song song toàn bộ: `uv run pytest -n auto -q`
### 3. Lệnh Kiểm Trả Độc Lập Sau Khi Hoàn Thành (Verification Commands)
Chạy chính xác các lệnh sau từ thư mục gốc repository:
```bash
uv sync --frozen --extra dev
uv run pytest tests/unit -m "not slow" -q
uv run pytest -q
uv run mypy src/brain_research
uv run ruff check src tests main.py
```
```