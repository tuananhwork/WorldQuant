# Kế hoạch Triển khai Khắc phục Lệch Chỉ số Iteration, Bổ sung CLI Theme và Tích hợp Paper Rotation Memory

**Trạng thái:** APPROVED  
**Ngày tạo:** 2026-09-09  
**Mục tiêu:** Khắc phục tính tất định của hypothesis span đầu tiên khi chạy `uv run python main.py run` bằng cách:
1. Chuẩn hóa chỉ số vòng lặp 0-indexed (`iteration-1` map thành index 0).
2. Thêm cờ `--theme` vào CLI `main.py run` để người dùng chủ động chỉ định theme.
3. Nạp `ResearchMemory` và `Cartography` trước khi chọn theme và build research packet, tự động truyền `seen_titles` để xoay vòng bài báo arXiv.

---

## 1. Phạm vi & Tác động

- **Files sửa đổi:**
  - `main.py`: Thêm `--theme` vào parser lệnh `run`, truyền `theme` vào `service.run_once` và `service.run_loop`.
  - `src/brain_research/application/service.py`:
    - Chuẩn hóa `iter_num` từ `iteration_id` sang 0-indexed (`iteration-1` -> 0).
    - Di chuyển việc nạp `ResearchMemory` và `Cartography` lên trước bước chọn theme.
    - Truyền `cartography` vào `ThemeSelector.select_next_theme`.
    - Trích xuất `seen_titles` / `seen_ids` từ hypotheses và findings trong memory, truyền vào `_build_research_packet`.
- **Files kiểm thử:**
  - `tests/unit/test_theme_and_paper_rotation.py`: Bổ sung các unit test kiểm chứng logic.

---

## 2. Tiêu chí nghiệm thu (Acceptance Criteria)

- [AC-1]: `main.py run --help` hiển thị tùy chọn `--theme`. Khi truyền `--theme volume_liquidity`, `service.run_once` nhận được theme này.
- [AC-2]: Khi `iteration_id="iteration-1"`, `iter_num` được chuẩn hóa thành `0`. Theme mặc định là `ANALYST_SENTIMENT` và arXiv start là `0`.
- [AC-3]: `_run_once` nạp `load_research_memory()` trước khi tạo packet. Khi memory chứa tiêu đề bài báo, `seen_titles` được truyền vào `_build_research_packet` để không lặp lại bài báo cũ.
- [AC-4]: Toàn bộ test unit, `ruff check`, `mypy` vượt qua mà không gây regression.

---

## 3. Rủi ro & Kế hoạch Rollback

- **Rủi ro:** Khi database rỗng (chưa có memory), việc nạp `load_research_memory()` có thể trả về dictionary rỗng hoặc None.
  - *Giải pháp phòng ngừa:* Xử lý phòng thủ (`memory_data.get("hypotheses", []) or []`, fallback an toàn).
- **Rollback:** Khôi phục trạng thái commit trước đó của `main.py` và `src/brain_research/application/service.py`.
