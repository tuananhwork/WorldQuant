# Quyết Định Kiến Trúc #189: Điều Chỉnh Giới Hạn Mô Phỏng Đồng Thời Khớp Hạn Ngạch Sàn WorldQuant Brain (2 Simulations) & Triệt Tiêu Nghẽn HTTP 429

**Trạng thái:** ACCEPTED  
**Ngày cập nhật:** 2026-10-07  
**Phạm vi:** Runtime Config, Direct API Adapter, Simulation Pool, Rate Pacing, Live Probe  
**Tác giả:** Brain Autonomous Research Platform  

---

## 1. Bối cảnh & Vấn đề Thực Tế (Live Telemetry & Probe Evidence)

Trong quá trình thực thi vòng lặp nghiên cứu (`uv run python main.py run --loop --max-iterations 5`), runtime liên tục xuất hiện chuỗi log cảnh báo lỗi HTTP 429:
```text
Rate limited (429) on POST /simulations; sleeping 30.0s before retry (attempt 1/5)...
Rate limited (429) on POST /simulations; sleeping 30.0s before retry (attempt 2/5)...
Rate limited (429) on POST /simulations; sleeping 30.0s before retry (attempt 3/5)...
...
Simulation timed out for candidate candidatepk-refine-23265d1f: browser operation timed out
```

### Kết Quả Thực Nghiệm Trực Tiếp (Live API Probe):
Một probe trực tiếp trên tài khoản cấp độ `GOLD` của WorldQuant Brain đã được thực hiện bằng cách gửi tuần tự các lệnh `POST /simulations`:
1. **Simulation #1 (`rank(open)`):** HTTP 201 Created (`Location: .../23UztvdF44Bs9v4Z4JpQcU5`).
2. **Simulation #2 (`rank(volume)`):** HTTP 201 Created (`Location: .../Pt2IH6QT51t8SIOSp7FqKw`).
3. **Simulation #3 (`rank(high)`):** **HTTP 429 Too Many Requests** với phản hồi nguyên gốc từ sàn:
   ```json
   {"detail":"CONCURRENT_SIMULATION_LIMIT_EXCEEDED"}
   ```

### Kết Luận Từ Dữ Liệu Sàn:
- Sàn WorldQuant Brain áp đặt hạn mức cứng: **Tối đa 2 simulations đồng thời (in-flight) trên cụm máy chủ**.
- Bất kỳ request thứ 3 nào gửi lên trong khi 2 simulations trước chưa hoàn tất đều bị từ chối với lỗi `CONCURRENT_SIMULATION_LIMIT_EXCEEDED`.
- Cấu hình cũ mặc định (`wqb_max_concurrent_simulations = 10`, `max_concurrent_simulations = 10`, `optimizer_parallel_simulations = 4`, `stagger = 0.5s`) dẫn đến việc 4 workers cùng gửi lệnh trong vòng 1.5s, làm 2 workers sau bị dính phạt ngủ 30s x 4 lần, ăn cạn deadline 120s dẫn đến `BrowserOperationTimeoutError` oan uổng.

---

## 2. Quyết Định Kiến Trúc & Thiết Kế Giải Pháp

### A. Chuẩn hóa Trần Concurrency Về Đúng Hạn Ngạch Sàn (Cap = 2)
1. **`src/brain_research/config.py`:**
   - `wqb_max_concurrent_simulations`: Điều chỉnh từ 10 xuống **2**.
   - `max_concurrent_simulations`: Điều chỉnh từ 10 xuống **2**.
   - `optimizer_parallel_simulations`: Điều chỉnh từ 4 xuống **2**.
   - Bổ sung trường cấu hình chính quy `wqb_simulation_stagger_delay_seconds: float = Field(default=1.5, ge=0.0, le=30.0)`.

### B. Cơ Chế Điều Độ Sliding Window Trong `simulate_batch`
- Với batch 4 candidate: Hệ thống chạy song song đúng **2** candidate.
- Áp dụng giãn cách `stagger_delay = 1.5s` giữa 2 worker khởi tạo để tránh burst API gateway.
- Ngay khi 1 candidate hoàn tất mô phỏng, slot trống được giải phóng và candidate thứ 3 lập tức được nạp vào, tiếp theo là candidate thứ 4.
- Tổng thời gian hoàn tất 4 candidate được rút ngắn từ ~160s (do dính phạt 429) xuống còn ~60-70s (mượt mà, 0 lần 429).

### C. Tách Biệt Deadline Chờ Slot Khỏi Deadline Polling Mô Phỏng
- Trong `simulate()`: Không để thời gian chờ hàng đợi/backoff trừ vào thời gian chờ sàn tính toán.
- Sau khi `POST /simulations` thành công và nhận được `sim_id`, đồng hồ `deadline` của vòng lặp polling được thiết lập lại đầy đủ (`poll_timeout` mặc định 300s).

### D. Nhận Diện & Xử Lý Tối Ưu Lỗi `CONCURRENT_SIMULATION_LIMIT_EXCEEDED`
- Khi gặp HTTP 429 có chứa `CONCURRENT_SIMULATION_LIMIT_EXCEEDED`, log chẩn đoán chính xác nguyên nhân thay vì log mơ hồ.
- Điều chỉnh thời gian chờ thích ứng linh hoạt thay vì bị kẹt trong thundering herd.

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **Config Invariants:**
   - `Settings().wqb_max_concurrent_simulations == 2`.
   - `Settings().max_concurrent_simulations == 2`.
   - `Settings().optimizer_parallel_simulations == 2`.
   - `Settings().wqb_simulation_stagger_delay_seconds == 1.5`.
2. **Adapter Execution:**
   - `simulate_batch` mặc định chỉ chạy tối đa 2 workers song song.
   - Polling deadline được khởi tạo lại sau khi nhận `sim_id` thành công.
3. **Test Suite & Type Checking:**
   - Tất cả các unit test hiện tại và mới vượt qua 100%.
   - `uv run ruff check src tests main.py` đạt 0 cảnh báo.
   - `uv run mypy src/brain_research main.py` không phát sinh lỗi.
