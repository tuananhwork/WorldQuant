# Kế Hoạch Triển Khai: Tối Đa Hóa Toàn Diện Ngân Sách Nghiên Cứu và Dỡ Bỏ Mọi Rào Chắn Giới Hạn Cứng (Plan 72)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-22  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Kế hoạch hành động để cập nhật cấu hình ngân sách, đồng bộ mã nguồn và khởi chạy lượt nghiên cứu tự hành với trần ngân sách mở rộng.  
**Nguồn tham chiếu:**
- `docs/decisions/72-comprehensive-budget-maximization-and-cap-unbounding.md`
- `docs/specs/72-comprehensive-budget-maximization-and-cap-unbounding-spec.md`
**Phạm vi tác động:**
- `.env`
- `src/brain_research/config.py`
- `src/brain_research/domain/manager.py`
- `src/brain_research/domain/models.py`
- `src/brain_research/graph/state.py`
- `docs/decisions/README.md`
- `tests/unit/`

---

## 1. Phân Kỳ Triển Khai (Implementation Phases)

### Phase 1: Cập Nhật Cấu Hình & Domain Models
1. **Nhiệm vụ 1.1**: Cập nhật file `.env` với các giá trị trần ngân sách tối đa.
2. **Nhiệm vụ 1.2**: Cập nhật giá trị mặc định trong `src/brain_research/config.py`.
3. **Nhiệm vụ 1.3**: Cập nhật giá trị mặc định trong `src/brain_research/domain/manager.py` và `src/brain_research/domain/models.py`.
4. **Nhiệm vụ 1.4**: Cập nhật `initial_state()` trong `src/brain_research/graph/state.py`.

### Phase 2: Kiểm Thử Đơn Vị & Linter
1. **Nhiệm vụ 2.1**: Chạy `uv run ruff check src tests main.py`.
2. **Nhiệm vụ 2.2**: Chạy `uv run pytest tests/unit -m "not slow" -q -o addopts=''`.

### Phase 3: Cam Kết Git & Khởi Chạy Lượt Nghiên Cứu Mới
1. **Nhiệm vụ 3.1**: Commit toàn bộ tài liệu và mã nguồn.
2. **Nhiệm vụ 3.2**: Khởi chạy `uv run python main.py run --loop --max-iterations 100` trong nền và theo dõi.
