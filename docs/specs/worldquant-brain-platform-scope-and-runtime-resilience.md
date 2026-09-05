# Đặc tả kỹ thuật — Giới Hạn Cấp Phép Nền Tảng và Độ Bền Vận Hành Thời Gian Thực

**Trạng thái:** DRAFT  
**Ngày cập nhật:** 2026-09-05  
**Mục tiêu:** Đóng băng phạm vi cấp phép nền tảng ở cấp độ Level GOLD (giới hạn ở Region USA, Instrument EQUITY), đồng thời tăng cường độ bền vận hành: xử lý giới hạn tốc độ WQB (Hourly Rate Limit 429), điều chỉnh độ trễ Step 2 Submit, và đóng kín vòng lặp tự học từ phản hồi tương quan 403.  
**Nguồn tham chiếu:** `src/brain_research/adapters/direct_api.py`; `src/brain_research/config.py`; `src/brain_research/benchmark/memory.py`; Live WQB API responses.  
**Assumption:** Tài khoản hiện tại đạt chuẩn Level GOLD. Khi nâng cấp lên Consultant, cấu hình `wqb_simulation_matrix` sẽ được cập nhật để mở rộng sang các Region khác mà không cần thay đổi kiến trúc mã nguồn.  
**Câu hỏi mở:** Có nên tự động tạm dừng (pause) worker khi gặp header `Retry-After` lớn hơn 30 phút hay tiếp tục backoff luân phiên.  
**Người/agent tạo:** DeepSeek Harness Supervisor  
**Change log:** 2026-09-05 — Khởi tạo đặc tả đóng băng cấp phép và độ bền vận hành.

---

## 1. Đóng Băng Phạm Vi Cấp Phép Nền Tảng (Level GOLD Freeze)

### 1.1. Hiện trạng Cấp phép Nền tảng
Qua kiểm định trực tiếp trên API `https://api.worldquantbrain.com` với phiên tài khoản hiện hành:
* **Cấp độ tài khoản**: **GOLD** (`level: "GOLD"`).
* **Vùng khả dụng (Regions)**: Chỉ duy nhất **`USA`** được chấp thuận (HTTP 201). Mọi vùng khác (`EUR`, `ASI`, `CHN`, `JPN`, `GLB`, `GBR`) đều bị máy chủ WQB từ chối cứng với lỗi:
  `HTTP 400: {"settings":{"region":["Region X is not available."]}}`.
* **Loại tài sản (Instrument Types)**: Chỉ duy nhất **`EQUITY`** được cấp phép. `CRYPTO` bị từ chối (`HTTP 400: Instrument type CRYPTO is not available`).
* **Universes khả dụng trong USA**: `TOP3000`, `TOP1000`, `TOP500`, `TOP200`.

### 1.2. Chính sách Đóng Băng (Scope Freezing Policy)
1. **Đóng băng cấu hình Matrix**:
   * Cấu hình mặc định của `wqb_simulation_matrix` chỉ kích hoạt các cấu hình thuộc:
     `region: "USA"`, `instrumentType: "EQUITY"`, `universe in ["TOP3000", "TOP1000", "TOP500", "TOP200"]`.
   * Tạm thời vô hiệu hóa việc thử nghiệm tự động trên các vùng EUR/ASI/Crypto cho đến khi tài khoản chính thức được WorldQuant thăng cấp lên **Consultant**.
2. **Kế hoạch Mở rộng (Roadmap)**:
   * Khi tài khoản lên Consultant: Cập nhật cấu hình môi trường `.env` (`WQB_SIMULATION_MATRIX`), hệ thống tự động kích hoạt đa vùng mà không cần sửa đổi mã nguồn ứng dụng.

---

## 2. Xử Lý Giới Hạn Tốc Độ Nền Tảng (Hourly Rate Limit & Leaky Bucket)

### 2.1. Điểm nghẽn Rate Limit
* WQB áp dụng giới hạn theo giờ: **2.000 requests / giờ** (`ratelimit-limit: 2000`).
* Khi chạm ngưỡng, máy chủ trả về `HTTP 429 API rate limit exceeded` kèm header `Retry-After` (tính bằng giây).
* Hiện tại mã nguồn ném ngay ngoại lệ `QuotaExceededError` làm gián đoạn luồng công việc thay vì chờ đợi có trật tự.

### 2.2. Giải pháp Kỹ thuật
* **Adaptive Inter-request Delay**: Trong `BrainDirectApiAdapter`, đảm bảo khoảng cách tối thiểu giữa các lệnh gọi API tuần tự từ 0.5s đến 1.0s (Leaky Bucket rate pacing).
* **Retry-After Backoff Handler**: Khi gặp `HTTP 429`:
  * Đọc giá trị header `Retry-After`.
  * Nếu `Retry-After le 120s`: Tự động `sleep` và thử lại request một lần trước khi ném lỗi.
  * Nếu `Retry-After > 120s`: Báo cáo trạng thái `RunStatus.RATE_LIMITED` và kích hoạt cơ chế chờ dài an toàn (safe backoff).

---

## 3. Hoàn Thiện Quy Trình Submit Hai Bước (Two-Step Submission Robustness)

### 3.1. Độ trễ Tính toán Tương quan Máy chủ
* Bước 1: `POST /alphas/{id}/submit` đưa alpha vào hàng đợi tính toán `SELF_CORRELATION`.
* Bước 2: `POST /alphas/{id}/submit` lần hai để xác nhận chuyển sang trạng thái `OS`.
* **Vấn đề**: Giá trị mặc định `submit_delay_seconds = 30.0s` thường chưa đủ cho các universe lớn (`TOP3000`).
* **Giải pháp**:
  * Tăng thời gian chờ mặc định `submit_delay_seconds` lên **45.0s – 60.0s**.
  * Bổ sung cơ chế thăm dò kiểm tra: trước khi gửi Step 2, thực hiện `GET /alphas/{id}` kiểm tra xem bài kiểm tra `SELF_CORRELATION` đã có kết quả khác `PENDING` hay chưa.

---

## 4. Đóng Kín Vòng Lặp Tự Học từ Phản Hồi 403 (Closed-Loop Correlation Feedback)

### 4.1. Khai thác Payload 403
Khi Step 2 bị từ chối do trùng tương quan (`SELF_CORRELATION: FAIL`), WQB trả về payload:
```json
{
  "is": {
    "checks": [{"name": "SELF_CORRELATION", "result": "FAIL", "value": 0.8264}],
    "selfCorrelated": {
      "records": [["gJjVXQo0", null, "EQUITY", "USA", "TOP3000", 0.8264, ...]]
    }
  }
}
```

### 4.2. Lưu trữ vào ResearchMemory
* Trích xuất danh sách tất cả các bản ghi trong `selfCorrelated.records`:
  * `correlated_alpha_id` (ví dụ `gJjVXQo0`).
  * `correlation_value` (ví dụ `0.8264`).
  * `target_candidate_id` và `expression`.
* Lưu ngay vào `ResearchMemory.known_correlations` và cơ sở dữ liệu persistence.
* Cập nhật bản đồ `cartography` để hạ điểm ưu tiên cho toàn bộ vùng không gian tín hiệu liên quan.

---

## 5. Tiêu chí Chấp nhận (Acceptance Criteria) & Kiểm thử
1. **Scope Enforcement**: Chế độ mặc định chỉ chạy trên Region USA và Equity, không gửi request mô phỏng đến các vùng chưa cấp phép.
2. **Rate Limit Resilience**: Khi mock phản hồi 429 có `Retry-After: 5`, adapter tự động chờ và retry thành công mà không làm crash luồng chạy.
3. **Correlation Feedback Ingestion**: Sau một phản hồi submit HTTP 403 có `selfCorrelated.records`, bảng `known_correlations` trong `ResearchMemory` tăng thêm bản ghi tương ứng.
