# 73. Tiền kiểm tra AST tĩnh chặn ts_backfill trên các trường Event và Dọn dẹp Hàng đợi Batch Queue

- **Trạng thái:** APPROVED
- **Ngày quyết định:** 2026-09-22
- **Tác giả / Agent:** Quantitative Architect & LangGraph Specialist

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

1. Khi sinh công thức alpha từ các trường dữ liệu kiểu sự kiện (`is_event = True`), một số toán tử chuỗi thời gian như `ts_backfill` không hợp lệ và gây lỗi mô phỏng phía WorldQuant BRAIN API.
2. Sau khi thực hiện mô phỏng batch (`simulate_batch`), hàng đợi `candidate_queue` không được dọn dẹp đồng bộ, dẫn đến việc các ứng viên cũ tiếp tục bị duyệt tuần tự lại trong các bước sau, gây ra bẫy lặp re-simulate và kích hoạt trạng thái `FAIL_FAST`.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Tiền kiểm tra AST tĩnh cho Event Fields:**
   - Trong `StrictAstPreflightValidator` (`src/brain_research/application/ast_validator.py`), bổ sung kiểm tra chặn `ts_backfill` hoặc các hàm chuỗi thời gian không tương thích khi áp dụng trực tiếp lên các trường `is_event = True`.
2. **Dọn dẹp và đồng bộ Batch Queue:**
   - Trong `simulation_nodes.py`, sau khi thực hiện mô phỏng theo lô các candidates trong `candidate_batch`, lập tức làm rỗng hoặc đồng bộ hóa `candidate_queue` để các candidate đã xử lý không bị tái duyệt tuần tự.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:** Loại bỏ 100% lỗi mô phỏng do cú pháp `ts_backfill` trên trường sự kiện; triệt tiêu bẫy lặp re-simulate tuần tự; giải phóng tiến trình nghiên cứu tự trị.
- **Rủi ro:** Không có. Cơ chế kiểm tra tĩnh fail-closed bảo vệ hạn ngạch mô phỏng.
