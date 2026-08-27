# Tổng quan Kiến trúc & Luồng Vận hành — WorldQuant BRAIN Autonomous Alpha Factory

**PRD tham chiếu:** [`worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md)
**Tài liệu liên quan:** [`worldquant-brain-alpha-adapter-contracts.md`](worldquant-brain-alpha-adapter-contracts.md), [`worldquant-brain-ui-api.md`](../worldquant_api/worldquant-brain-ui-api.md)
**Trạng thái:** ACTIVE
**Ngôn ngữ:** Tiếng Việt
**Ngày cập nhật:** 2026-08-27
**Mục tiêu:** Mô tả kiến trúc tổng thể, tiến độ dự án và luồng vận hành khép kín của hệ thống nghiên cứu Alpha định lượng tự động cho WorldQuant BRAIN ở góc độ thiết kế kiến trúc hệ thống.
**Tác giả:** AI Assistant
**Change log:** 2026-08-27 — Khởi tạo tài liệu tổng quan kiến trúc hệ thống và luồng vận hành sau khi tích hợp và kiểm chứng thành công Direct API Adapter trên môi trường thực tế.

---

## 1. Tổng quan Hệ thống & Triết lý Thiết kế

WorldQuant BRAIN Autonomous Alpha Factory là một hệ sinh thái phần mềm tự động hóa toàn bộ chu trình nghiên cứu, phát triển, kiểm thử và đánh giá các biểu thức Alpha định lượng (Quantitative Trading Signals) trên nền tảng **WorldQuant BRAIN**.

### Triết lý thiết kế cốt lõi:
1. **Safety-First (An toàn là trên hết):** Hệ thống không bao giờ tự ý gửi lệnh Submit thật nếu chưa vượt qua toàn bộ các tầng kiểm tra chất lượng, kiểm định overfitting và sự phê duyệt chính sách của người dùng.
2. **Deterministic & Reproducible (Tính nhất quán & Tái lập):** Mọi ý tưởng nghiên cứu, prompt LLM, biểu thức toán học và kết quả mô phỏng đều được băm (hash SHA-256) và gắn nhãn phiên bản để có thể truy vết và tái hiện chính xác 100%.
3. **Contract-Bound & Type-Safe (Ràng buộc theo hợp đồng):** Các tác nhân (Agents) và dịch vụ bên ngoài chỉ giao tiếp thông qua các Schema dữ liệu chuẩn hóa, có cơ chế cách ly lỗi và timeout độc lập.
4. **Resilient 24/7 Execution (Khả năng vận hành bền bỉ):** Toàn bộ trạng thái của hệ thống được lưu vết theo từng bước (Checkpointing), hỗ trợ dừng khẩn cấp, tạm dừng, tiếp tục và tự phục hồi sau sự cố mà không làm mất dữ liệu.

---

## 2. Trạng thái & Tiến độ Dự án Hiện tại

| Phân hệ / Mục tiêu | Mức độ hoàn thiện | Kết quả thực tế đạt được |
| :--- | :--- | :--- |
| **Pipeline Nghiên cứu & Định lượng** | 100% (Hoàn thành) | Tích hợp thu thập nguồn dữ liệu học thuật/tài chính, LLM sinh biểu thức Alpha có cấu trúc. |
| **Trình biên dịch & Kiểm tra cú pháp (AST)** | 100% (Hoàn thành) | Nạp và xác thực trực tiếp với danh mục **4.545 trường dữ liệu** và **66 toán tử** của WorldQuant BRAIN. |
| **Tầng giao tiếp Nền tảng (Direct API)** | 100% (Hoàn thành) | Chuyển đổi thành công sang Direct HTTP API; thực hiện mô phỏng thật và trích xuất chỉ số trực tiếp từ server WorldQuant. |
| **Đánh giá & Chống Overfitting** | 100% (Hoàn thành) | Kiểm tra đa chỉ số (Sharpe, Fitness, Turnover, Margin, Drawdown) và kiểm định nghiêm ngặt chênh lệch Train/Test. |
| **Lưu trữ, Checkpointing & Vận hành CLI** | 100% (Hoàn thành) | Hỗ trợ lưu trữ bền vững (PostgreSQL / SQLite), quản lý Lease đa worker, công cụ CLI quản trị hoàn chỉnh. |
| **Kiểm thử & Khóa an toàn Submit** | Giai đoạn xác minh (Live Pilot) | 81/81 kiểm thử tự động đạt chuẩn; cổng Submit tự động tiếp tục được khóa an toàn theo đúng chính sách. |

---

## 3. Kiến trúc Hệ thống Đa tầng (Multi-Layer Architecture)

Hệ thống được tổ chức thành 5 tầng kiến trúc độc lập, phân tách rõ ràng trách nhiệm:

```text
┌─────────────────────────────────────────────────────────────────────────────┐
│                      1. TẦNG QUẢN TRỊ & GIAO DIỆN                           │
│     CLI Controls (Doctor / Run / Worker / Pause / Emergency Stop / Report)   │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                       │
┌──────────────────────────────────────▼──────────────────────────────────────┐
│                    2. TẦNG ĐIỀU PHỐI (ORCHESTRATION LAYER)                  │
│       LangGraph State Machine • Checkpoint Saver • Worker Lease Manager      │
└──────────────┬───────────────────────────────────────────────┬──────────────┘
               │                                               │
┌──────────────▼──────────────────────────────┐ ┌──────────────▼──────────────┐
│  3. TẦNG NGHIÊN CỨU & SINH ALPHA (AI/LLM)    │ │ 4. TẦNG TƯƠNG TÁC WORLDQUANT  │
│  - Research Agent (Source & Citation)       │ │ - Auth & Session Resolver   │
│  - Alpha Agent (Hypothesis & Expression)    │ │ - Direct API Client (HTTPX) │
│  - Static Compiler & AST Validator          │ │ - Live Catalog Synchronizer │
│  - Deduplication & Mutation Engine          │ │ - Simulation Poller Engine  │
└─────────────────────────────────────────────┘ └─────────────────────────────┘
                                       │
┌──────────────────────────────────────▼──────────────────────────────────────┐
│                 5. TẦNG ĐÁNH GIÁ, AN TOÀN & LƯU TRỮ (EVIDENCE)              │
│  - Evaluation Policy (Sharpe / Fitness / Turnover / Train-Test Gap)         │
│  - Quota Guard (Hạn ngạch ngày) • Circuit Breaker • Emergency Stop          │
│  - SQLite / PostgreSQL Persistence • Immutable Audit Event Log              │
└─────────────────────────────────────────────────────────────────────────────┘
```

### 3.1. Tầng Điều phối & Quản lý Trạng thái (Orchestration Layer)
- Được xây dựng trên mô hình **State Machine (LangGraph)**, điều phối một trạng thái dữ liệu có kiểu định danh bất biến (`GraphStateModel`) đi qua từng nút xử lý.
- Mỗi nút nhận trạng thái đầu vào, thực hiện biến đổi, ghi nhận sự kiện kiểm toán (`AuditEvent`) có mã băm liên kết (Hash Chain), và chuyển tiếp trạng thái đầu ra.
- Cho phép lưu lại tiến trình (Checkpoint) sau mỗi bước để có thể khôi phục ngay lập tức nếu tiến trình bị ngắt quãng.

### 3.2. Tầng Nghiên cứu & Trí tuệ Định lượng (Research & Alpha Intelligence)
- **Research Agent:** Thu thập ý tưởng từ các tài liệu kinh tế, bài báo khoa học và hướng dẫn của WorldQuant, đóng gói thành *Research Packet* có nguồn trích dẫn và nhãn thời gian rõ ràng để chống rò rỉ dữ liệu tương lai (Look-ahead bias).
- **Alpha Agent:** Sử dụng mô hình ngôn ngữ lớn (LLM) để chuyển hóa ý tưởng thành giả thuyết định lượng và biểu thức Alpha cụ thể.
- **Trình biên dịch tĩnh (AST Compiler):** Kiểm tra tính hợp lệ về số lượng tham số, kiểu dữ liệu và miền giá trị của biểu thức toán học dựa trên danh mục thực tế của WorldQuant trước khi tốn tài nguyên mô phỏng.
- **Deduplication Engine:** Tính toán *Fingerprint* toán học để loại bỏ các biểu thức tương đương hoặc bị trùng lặp với lịch sử đã chạy.

### 3.3. Tầng Tương tác Nền tảng (Platform Integration Layer)
- Sử dụng **Direct API Client** kết nối trực tiếp với cổng API của WorldQuant (`https://api.worldquantbrain.com`):
  - Đồng bộ danh mục Live Operators và Data Fields.
  - Gửi yêu cầu mô phỏng trực tiếp (`POST /simulations`).
  - Lắng nghe và polling tiến độ xử lý nền của máy chủ WorldQuant.
  - Trích xuất kết quả đo lường chính thức (Authoritative Metrics) ngay khi hoàn tất.

### 3.4. Tầng Đánh giá & Rào chắn An toàn (Evaluation & Policy Gatekeeper)
- So khớp kết quả mô phỏng với các tiêu chuẩn định lượng khắt khe: Sharpe Ratio, Fitness, Turnover, Drawdown, Margin và độ lệch giữa tập Train (In-Sample) và Test (Out-of-Sample).
- Phát hiện hiện tượng Overfitting hoặc vi phạm các rào chắn kiểm tra nội bộ của WorldQuant (`HIGH_TURNOVER`, `LOW_SHARPE`, `CONCENTRATED_WEIGHT`,...).

### 3.5. Tầng Lưu trữ & Bằng chứng Thực nghiệm (Persistence & Evidence Layer)
- Lưu trữ toàn diện lịch sử các lần chạy (`runs`), vòng lặp (`iterations`), ứng viên (`candidates`), kết quả mô phỏng (`simulations`), và quyết định đánh giá (`evaluations`).
- Lưu lại snapshot toàn vẹn của kết quả trả về từ API nhằm phục vụ công tác đối soát và cải tiến giả thuyết.

---

## 4. Luồng Vận hành Chính của Hệ thống (End-to-End Workflow)

Chu trình tự động hoàn chỉnh từ lúc khởi chạy một lượt nghiên cứu đến khi lưu trữ kết quả diễn ra tuần tự qua các giai đoạn sau:

```text
  [ START ]
      │
      ▼
 1. Nạp Chính sách (load_policy) ──────► Kiểm tra hạn ngạch, cấu hình an toàn & ngân sách
      │
      ▼
 2. Nạp Danh mục (load_catalog) ──────► Đồng bộ 4.500+ fields & operators từ WorldQuant API
      │
      ▼
 3. Thu thập Nghiên cứu (research) ───► Trích xuất claim, ý tưởng tài chính & gắn timestamp
      │
      ▼
 4. Sinh Biểu thức (alpha_agent) ─────► LLM sinh biểu thức Alpha có cấu trúc
      │
      ▼
 5. Kiểm tra Tĩnh (static_validate) ──► Kiểm tra AST toán tử, số tham số & cú pháp hợp lệ
      │
      ▼
 6. Kiểm tra Trùng lặp (dedupe) ──────► Tính Fingerprint; loại bỏ nếu trùng biểu thức cũ
      │
      ▼
 7. Mô phỏng Trực tiếp (simulation) ──► Gửi POST /simulations ➔ Polling kết quả server WQB
      │
      ▼
 8. Đánh giá Alpha (evaluate) ────────► Chấm điểm Sharpe/Fitness; kiểm tra Overfitting
      │
      ▼
 9. Điều phối Hàng đợi (improve/queue)► Đưa alpha tốt vào hàng chờ; tạo đột biến nếu cần
      │
      ▼
10. Rào chắn Submit (preflight) ──────► Kiểm tra điều kiện Submit (Mặc định: Gated an toàn)
      │
      ▼
11. Lưu trữ & Khép vòng (persist) ────► Lưu Checkpoint, Audit Trail & cập nhật Scorecard
      │
      ▼
   [ END ]
```

### Chi tiết các bước chuyển trạng thái:

1. **Khởi tạo & Nạp Chính sách (`load_policy`):**
   - Xác thực phiên làm việc (Cookie / Token), kiểm tra hạn ngạch mô phỏng còn lại trong ngày (`QuotaGuard`).
   - Thiết lập ngân sách token LLM, chi phí tối đa và thời gian chạy.

2. **Đồng bộ Danh mục Nền tảng (`load_catalog`):**
   - Nạp toàn bộ danh mục trường dữ liệu (Close, Volume, Fundamentals, Analyst Data,...) và các hàm toán tử khả dụng của tài khoản WorldQuant.

3. **Tổng hợp Nguồn Nghiên cứu (`research_agent`):**
   - Đọc các tài liệu nghiên cứu cho phép, tạo ra gói bằng chứng *Research Packet* làm ngữ cảnh đầu vào cho mô hình AI.

4. **Sinh Biểu thức Alpha (`expression_agent`):**
   - Mô hình AI kết hợp ý tưởng nghiên cứu với danh mục toán tử để tạo ra một danh sách các ứng viên Alpha tiềm năng.

5. **Kiểm tra Cú pháp Tĩnh (`static_validate`):**
   - Phân tích cây cú pháp trừu tượng (AST) của từng biểu thức. Biểu thức sai số lượng tham số hoặc sai tên trường dữ liệu sẽ bị chặn ngay tại chỗ, giúp tiết kiệm 100% hạn ngạch mô phỏng.

6. **Chống Trùng lặp (`dedupe`):**
   - Chuẩn hóa biểu thức về dạng chính tắc và tính mã băm. Nếu biểu thức đã từng được thử nghiệm trước đây, hệ thống sẽ bỏ qua.

7. **Mô phỏng Trực tiếp trên WorldQuant (`browser_simulate` / `direct_api`):**
   - Gửi yêu cầu mô phỏng với đầy đủ tham số cấu hình (Region, Universe, Delay, Neutralization, Truncation,...).
   - Hệ thống giữ kết nối và polling trạng thái tính toán từ backend WorldQuant cho tới khi hoàn tất.

8. **Đánh giá Chất lượng (`evaluate`):**
   - Trích xuất toàn bộ chỉ số hiệu năng thực tế.
   - Kiểm tra các tiêu chuẩn: Sharpe có vượt ngưỡng tối thiểu không, Fitness có đạt yêu cầu không, Turnover có nằm trong vùng cho phép không, và tỷ lệ suy giảm hiệu năng giữa tập Train và Test có bị vượt trần quy định không.

9. **Lưu trữ & Audit Trail (`persist_memory`):**
   - Ghi lại toàn bộ lịch sử ra quyết định, cập nhật bảng thành tích Alpha và giải phóng tài nguyên.

---

## 5. Cơ chế An toàn & Quản trị Rủi ro

Hệ thống được trang bị 4 lớp phòng thủ an toàn:

1. **Hạn ngạch Hàng ngày (`QuotaGuard`):** Giới hạn số lượt mô phỏng tối đa trong một ngày (ví dụ: tối đa 50 lượt/ngày) để tránh tình trạng spam API hoặc vi phạm chính sách của WorldQuant.
2. **Dừng Khẩn cấp (`EmergencyStop` & `PauseControl`):** Cho phép người vận hành tạo cờ dừng (`main.py emergency-stop` hoặc `main.py pause`) để ngắt ngay lập tức mọi hoạt động gửi request ra bên ngoài mà không làm hỏng tiến trình đang xử lý dở dang.
3. **Chống Overfitting Đa tầng:** Bắt buộc Alpha phải có đầy đủ chỉ số trên cả tập kiểm thử độc lập (Test/Holdout set). Nghiêm cấm việc chọn Alpha chỉ dựa trên kết quả quá khứ cục bộ (In-Sample).
4. **Khóa Submit Tự động (Submission Gate):** Tính năng gửi Alpha vào tài khoản WorldQuant chính thức (`AUTONOMOUS_SUBMIT_ENABLED`) luôn được đặt ở trạng thái tắt theo mặc định và chỉ được kích hoạt khi có sự phê duyệt chủ động từ người dùng.

---

## 6. Lộ trình Phát triển Tiếp theo

1. **Tối ưu hóa Chiến lược Sinh Alpha:** Tinh chỉnh prompt và áp dụng các kỹ thuật biến đổi toán học (Decay, Neutralization, Smoothing) để giảm tỷ lệ Turnover và tăng Fitness cho các Alpha được sinh ra.
2. **Chạy Pilot Vận hành Liên tục (72h Sandbox Run):** Kích hoạt Worker chạy nền liên tục trong chế độ tự động nghiên cứu nhằm đánh giá độ ổn định của hệ thống trong thời gian dài.
3. **Thẩm định Quy trình Submit:** Kiểm chứng đầy đủ hợp đồng ghi nhận nộp Alpha trên môi trường thử nghiệm có kiểm soát trước khi mở cổng tự động nộp bài chính thức.