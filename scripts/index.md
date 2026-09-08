# Scripts Catalog

Thư mục `scripts/` chứa các CLI scripts / tiện ích tự động hóa dùng chung được thiết kế để **tái sử dụng nhiều lần** trong quá trình vận hành, bảo trì và nghiên cứu Alpha.

---

## Danh mục Scripts

| Script | Tham số / Cách dùng | Mô tả ngắn |
| :--- | :--- | :--- |
| [`fetch_alphas.py`](./fetch_alphas.py) | `uv run python scripts/fetch_alphas.py <count> <type> [--json] [--output <path>]`<br>• `count`: Số lượng alpha cần lấy (nguyên dương)<br>• `type`: `submitted` (OS) hoặc `unsubmitted` (IS) | Lấy danh sách Alpha đã submit (`OS`) hoặc chưa submit (`IS`) trực tiếp từ WorldQuant BRAIN API, hỗ trợ phân trang, hiển thị chi tiết chỉ số (Sharpe, Fitness, Turnover, Return, Drawdown, Margin, PnL, Self-Correlation), biểu thức và xuất JSON. |
| [`prune_checkpoints.py`](./prune_checkpoints.py) | `uv run python scripts/prune_checkpoints.py [--db-path <path>] [--older-than-days <N>] [--include-workers] [--dry-run]` | Dọn dẹp các checkpoint cũ / worker checkpoint trong `.local/checkpoints.sqlite` và thực thi lệnh `VACUUM` để giải phóng dung lượng ổ đĩa. |

---

## Quy tắc quản lý Scripts

1. **Scripts tái sử dụng (Reusable Scripts):**
   - Đặt trong thư mục `scripts/`.
   - Có cấu trúc module chuẩn: `#!/usr/bin/env python3`, `argparse`, type hints, xử lý lỗi rõ ràng.
   - Bắt buộc cập nhật mục tương ứng trong file `scripts/index.md` kèm mô tả ngắn và cách dùng.
2. **Scripts tạm thời / Ad-hoc (Single-use Scripts):**
   - Đặt trong thư mục `.local/` (ví dụ: probe nhanh, migration tạm thời, check dữ liệu 1 lần).
   - Xóa / dọn dẹp ngay sau khi hoàn thành lượt tương tác để tránh gây rác repository.
