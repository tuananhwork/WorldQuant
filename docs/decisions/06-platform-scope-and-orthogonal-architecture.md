# Quyết định Kiến trúc 06: Đóng Băng Phạm Vi Cấp Phép Nền Tảng và Kiến Trúc Trực Giao Động

**Trạng thái:** APPROVED  
**Ngày quyết định:** 2026-09-05  
**Mục tiêu:** Ghi nhận quyết định đóng băng phạm vi cấp phép nền tảng ở cấp độ Level GOLD (Region USA, Equity) và áp dụng kiến trúc chọn lọc trực giao hai tầng thay vì dùng câu cấm tiêu cực trong prompt.  
**Tác giả:** DeepSeek Harness Supervisor  

---

## 1. Bối cảnh
1. **Phạm vi nền tảng**: Tài khoản hiện tại đạt cấp độ **Level GOLD**. Nền tảng WorldQuant BRAIN từ chối cứng (HTTP 400) mọi yêu cầu mô phỏng ngoài `Region: USA` và `Instrument: EQUITY`.
2. **Bão hòa danh mục OS**: Tài khoản đã có 31 alpha OS tại USA. Các alpha mới sinh ra từ cùng một cấu trúc (đảo chiều giá ngắn hạn + tỉ số kế toán) liên tục bị từ chối tại Step 2 Submit do vượt ngưỡng tương quan tự thân (`SELF_CORRELATION > 0.70`).
3. **Thiết kế Prompt**: Không được inject các câu lệnh cấm tiêu cực (Negative Prohibition Prompting) như *"DO NOT use (open - close)"* vì sẽ tạo ra thiên kiến âm và làm tê liệt hệ thống khi tài khoản được nâng cấp mở rộng sau này.

---

## 2. Quyết định Kiến trúc

1. **Đóng băng phạm vi nền tảng (Level GOLD Freeze)**:
   - Khóa cấu hình mặc định tại `Region: USA`, `Instrument: EQUITY`, Universes: `TOP3000`, `TOP1000`, `TOP500`, `TOP200`.
   - Lập lộ trình mở rộng đa vùng cho tương lai: khi tài khoản lên **Consultant**, chỉ cần mở cấu hình môi trường (`WQB_SIMULATION_MATRIX`) mà không cần thay đổi logic ứng dụng.

2. **Tái cấu trúc Hàm chọn trường `_select_prompt_fields`**:
   - Loại bỏ hoàn toàn sự phụ thuộc vào `TOPIC_CLUSTERS` tĩnh và regex từ khóa thô sơ.
   - Chuyển sang trích xuất metadata động từ `catalog.fields`, tính độ liên quan ngữ nghĩa (Lexical/Semantic Relevance) với Research Packet, và lấy mẫu phân tầng đồng đều giữa các category.

3. **Kiến trúc Lọc Trực Giao Hai Tầng (Two-Stage Orthogonal Selection)**:
   - **Tầng 1 (Generation)**: LLM sinh tự do theo giả thuyết và bối cảnh danh mục động (không có lệnh cấm).
   - **Tầng 2 (Downstream Selection & Screening)**:
     - Lọc trùng lặp cấu trúc (AST / Token Jaccard Distance) với 31 alpha OS.
     - Lọc tương quan PnL tại chỗ (`LocalCorrelationProxy` với ngưỡng $
ho < 0.68$) trước khi gửi submit lên WQB.

4. **Tăng cường Độ bền Vận hành (Runtime Resilience)**:
   - Xử lý giới hạn tốc độ theo giờ của WQB (2.000 req/giờ) thông qua tự động chờ theo header `Retry-After`.
   - Nâng thời gian trễ Step 2 Submit lên 45–60 giây để máy chủ WQB kịp tính toán tương quan.
   - Đóng kín vòng lặp tự học: nạp toàn bộ danh sách `selfCorrelated.records` từ HTTP 403 vào `ResearchMemory.known_correlations`.
