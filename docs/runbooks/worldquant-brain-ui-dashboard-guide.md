# Hướng dẫn Vận hành và Thao tác WorldQuant BRAIN UI Dashboard

**Trạng thái:** DEPRECATED (2026-10-28) — UI Dashboard (`ui/`) ngừng phát triển; vận hành qua CLI `main.py` và `docs/ops/worldquant-brain-runtime.md`.
**Ngày cập nhật:** 2026-08-25  
**Mục tiêu:** Cung cấp tài liệu hướng dẫn chi tiết quy trình khởi động, điều khiển và khai thác toàn bộ tính năng trên giao diện web WorldQuant BRAIN Visualizer & Management Dashboard.  
**Nguồn tham chiếu:**  
- `docs/prds/worldquant-brain-ui-dashboard.md` (PRD Dashboard UI/UX)
- `docs/specs/worldquant-brain-ui-dashboard.md` (Đặc tả kỹ thuật giao diện)
- `src/brain_research/ui/index.html` (Mã nguồn Frontend Single Page App)
- `src/brain_research/api.py` (FastAPI Control Plane & REST/SSE Endpoints)  
**Assumption:** Hệ thống chạy trên môi trường Python 3.14 quản lý bởi `uv`, FastAPI backend phục vụ tại `http://127.0.0.1:8000`.  
**Câu hỏi mở:** Không.  
**Người/agent tạo:** Claude Code  
**Change log:** 2026-08-25 — Khởi tạo hướng dẫn vận hành hoàn chỉnh cho 5 phân hệ giao diện và thanh điều khiển Mission Control.

---

## 1. Tổng quan Kiến trúc Giao diện

**WorldQuant BRAIN UI Dashboard** là giao diện điều hành tập trung (Mission Control) được thiết kế theo phong cách **Quant Terminal Dark Mode**, tối ưu hóa cho các nhà nghiên cứu định lượng (Quantitative Researchers) nhằm:
1. Giám sát thời gian thực luồng thực thi đồ thị trạng thái LangGraph (19 nodes, 21 edges).
2. Theo dõi phả hệ tiến hóa và đột biến biểu thức Alpha (Lineage Tree).
3. Đánh giá rủi ro và hiệu năng danh mục bằng các biểu đồ tương tác cao (PnL Equity Curve, 5-Axis Radar, Correlation Heatmap).
4. Tra cứu kho tri thức nghiên cứu và từ điển 66 toán tử FASTEXPR kèm hơn 4,500 trường dữ liệu thị trường.
5. Kiểm soát an toàn tối cao qua các cơ chế: Emergency Stop, Pause/Resume, và Submit Policy Gate.

---

## 2. Hướng dẫn Khởi động Hệ thống

### 2.1. Cài đặt môi trường và dependencies
Đảm bảo bạn đã đồng bộ môi trường bằng `uv`:
```bash
uv sync --frozen --extra dev
```

### 2.2. Khởi chạy FastAPI Server
Chạy lệnh khởi động máy chủ API và Web UI từ thư mục gốc của dự án:
```bash
uv run uvicorn brain_research.api:app --host 127.0.0.1 --port 8000 --reload
```

### 2.3. Truy cập Giao diện
Mở trình duyệt web bất kỳ (Chrome, Edge, Brave, Firefox) và truy cập:
👉 **[http://127.0.0.1:8000](http://127.0.0.1:8000)** hoặc **[http://127.0.0.1:8000/ui](http://127.0.0.1:8000/ui)**

---

## 3. Hướng dẫn Thao tác Chi tiết theo Phân hệ

```
+-------------------------------------------------------------------------------+
|                      MISSION CONTROL STATUS & ACTION BAR                      |
+-------------------------------------------------------------------------------+
| [Tab 1: Pipeline] [Tab 2: Alpha Lab] [Tab 3: Analytics] [Tab 4: KB] [Tab 5: Logs] |
+-------------------------------------------------------------------------------+
|                                                                               |
|                             ACTIVE TAB CONTENT VIEW                           |
|                                                                               |
+-------------------------------------------------------------------------------+
```

### 3.1. Thanh Điều khiển Trung tâm (Mission Control Header)
Nằm cố định ở đầu màn hình, cung cấp các chỉ số đo lường tức thì và các nút hành động cấp cao:

1. **Telemetry & Hạn ngạch (Quota Gauges):**
   - **Daily Quota (`42 / 100`):** Hiển thị số lượt mô phỏng WorldQuant đã thực hiện trong ngày so với giới hạn an toàn 100 lượt/ngày. Có thanh tiến độ trực quan.
   - **Alpha Yield (`18.5%`):** Tỷ lệ phần trăm các biểu thức Alpha vượt qua bộ lọc kiểm định.
   - **Budget Left (`14,200s`):** Ngân sách thời gian nghiên cứu tự hành còn lại trong phiên.
   - **System Status Badge:** Nhãn trạng thái hệ thống (`SYSTEM RUNNING`, `SYSTEM PAUSED`, hoặc `SYSTEM EMERGENCY_STOP`).
   - **SSE Live Indicator:** Đèn tín hiệu xanh lá nhấp nháy xác nhận kết nối luồng sự kiện Server-Sent Events đang hoạt động.

2. **Các nút tác vụ điều khiển:**
   - **`Theme Switcher (Sun/Moon)`:** Chuyển đổi liền mạch giữa **Dark Mode** (Quant Terminal tối cao cấp) và **Light Mode** (Giao diện ban ngày sáng rõ, độ tương phản cao), tự động lưu trạng thái vào `localStorage`.
   - **`New Run` (Nút xanh dương):** Mở hộp thoại khởi tạo phiên nghiên cứu mới:
     - Chọn chế độ: **Single Run** (chạy 1 lượt) hoặc **Autonomous Loop** (chạy lặp tự hành kèm số vòng lặp tối đa).
     - Nhập danh sách URL nghiên cứu hợp lệ (Allowlisted Source URIs: arXiv, SSRN, ...).
     - Bấm **Launch Pipeline** để bắt đầu.
   - **`Pause / Resume` (Nút xám):** Tạm dừng hoặc tiếp tục các tác vụ nghiên cứu nền mà không làm mất trạng thái.
   - **`Submit Gate: GATED / APPROVED` (Nút vàng):** Khóa an toàn ngăn việc tự động gửi lệnh lên WorldQuant thật. Bấm vào để mở modal xác nhận phê duyệt chính sách (`Policy Approval`).
   - **`E-Stop` (Nút đỏ):** Nút dừng khẩn cấp lập tức ngắt toàn bộ worker và đóng băng mọi tác vụ mạng/mô phỏng.

3. **Hệ thống Trợ năng Tương tác (Tooltips & Toasts):**
   - **Smart Tooltips:** Rê chuột (hover) vào bất kỳ thành phần nào (nút điều khiển, thẻ chỉ số, thanh hạn ngạch, tab danh mục, node DAG) để xem hộp chú giải tiếng Việt giải thích ý nghĩa tham số và hướng dẫn thao tác tức thì.
   - **Non-blocking Toast Notifications:** Các thao tác sao chép hash, công thức, chuyển bước hoặc đổi trạng thái hiển thị thông báo toast trượt mượt mà ở góc dưới phải màn hình.

---

### 3.2. Tab 1: Live Pipeline Visualizer (Đồ thị DAG Thời gian thực)

*Trực quan hóa đồ thị máy trạng thái LangGraph gồm 19 Nodes và 21 Edges.*

1. **Điều hướng trên Canvas:**
   - **Kéo thả chuột (Pan):** Nhấp giữ chuột trái vào vùng trống trên canvas và kéo để di chuyển khung nhìn mượt mà.
   - **Phóng to / Thu nhỏ (Zoom):** Bấm nút **Zoom In (+)** hoặc **Zoom Out (-)** ở thanh công cụ góc phải.
   - **Reset View:** Bấm nút **Maximize/Reset** để đưa tỉ lệ canvas về mặc định (`1.0x`).
   - **Chạy thử chuyển bước (`Simulate Step`):** Bấm nút này để chạy demo trực quan hóa luồng kích hoạt từng bước qua 19 nodes trên canvas.

2. **Kiểm tra Chi tiết Node (Slide-Over Drawer):**
   - **Nhấp chuột vào bất kỳ node nào** trên sơ đồ (ví dụ: `expression_agent`, `browser_simulate`, `evaluate`).
   - Ngăn trượt bên phải xuất hiện hiển thị:
     - **Tên Node & Phân loại:** (agent, validation, simulation, evaluation, v.v.).
     - **Trạng thái thực thi & Thời gian chạy:** (ví dụ `SUCCEEDED`, `1,420 ms`).
     - **Input Payload JSON:** Xem toàn bộ tham số đầu vào (candidate ID, biểu thức, universe, settings). Bấm nút **Copy** để sao chép JSON.
     - **Output Result JSON:** Dữ liệu kết quả đầu ra (Sharpe, Fitness, Turnover, Margin).
     - **Audit Hash (SHA-256):** Bấm vào mã băm để sao chép chữ ký kiểm toán phục vụ truy xuất nguồn gốc.
   - Bấm nút **&times;** ở góc trên drawer để đóng lại.

---

### 3.3. Tab 2: Alpha Lab & Lineage Tree (Phả hệ & Đột biến Alpha)

*Nơi phân tích chuỗi tiến hóa phả hệ từ ý tưởng sơ khởi đến biểu thức tối ưu.*

1. **Lựa chọn Alpha:** Sử dụng menu dropdown ở góc phải để chọn ứng viên Alpha cần xem xét (ví dụ: `cand-9f8a2b-v3`).
2. **Ancestry & Mutation Timeline:**
   - Hiển thị từng bước đột biến theo các phiên bản:
     - **Version 1:** Biểu thức ban đầu (`close / ts_mean(close, 20)`) &rarr; Kèm lý do bị loại: `Fail: LOW_SHARPE, HIGH_TURNOVER`.
     - **Version 2:** Thêm toán tử phân vị `ts_rank(..., 5)` &rarr; Cải thiện Sharpe lên 1.42.
     - **Version 3 (Validated Pass):** Tinh chỉnh chu kỳ lookback thành 10 ngày &rarr; Đạt Sharpe 1.88, Fitness 1.65, Turnover 28%.
3. **Cú pháp FASTEXPR Syntax Colorizer:**
   - Hộp hiển thị biểu thức toán học với màu sắc chuẩn Quant:
     - **Màu xanh da trời (`#38bdf8`):** Các toán tử chuỗi thời gian & nhóm (`ts_rank`, `ts_mean`, `group_neutralize`, `ts_decay_linear`).
     - **Màu xanh ngọc (`#34d399`):** Các trường dữ liệu thị trường (`close`, `volume`, `subindustry`, `pe`).
     - **Màu vàng hổ phách (`#fbbf24`):** Tham số số học và lookback windows (`10`, `20`, `5`).
     - **Màu xám sáng (`#94a3b8`):** Dấu ngoặc và toán tử số học (`(`, `)`, `/`, `,`).
   - Bấm nút **Copy Expression** để sao chép nhanh công thức vào clipboard.
4. **Bảng so sánh Tối ưu hóa (Optimization Impact):**
   - Xem mức độ cải thiện của Version 3 so với Version 1: Sharpe tăng `+63.5%`, Fitness tăng `+94.1%`, và Turnover giảm `-67.4%`.

---

### 3.4. Tab 3: Quant Portfolio Analytics (Báo cáo Định lượng & Rủi ro)

*Cung cấp toàn bộ Tearsheet định lượng cho danh mục Alpha đã được chấp thuận.*

1. **Thẻ đo lường cốt lõi (Scorecard):**
   - **Sharpe Ratio (`2.45`):** Đạt ngưỡng tối thiểu (`>= 1.25`).
   - **Fitness Score (`2.18`):** Đạt ngưỡng tối thiểu (`>= 1.00`).
   - **Annualized Return (`+24.5%`):** Lợi nhuận hàng năm quy đổi trong cửa sổ 5 năm In-Sample.
   - **Turnover (`21.0%`):** Nằm trong giới hạn chi phí giao dịch an toàn (`<= 70%`).
   - **Max Drawdown (`-6.8%`):** Mức sụt giảm vốn tối đa trong điều kiện căng thẳng.
   - **Margin (`15 bps`):** Biên lợi nhuận trên mỗi đơn vị khối lượng giao dịch.
2. **Biểu đồ Lợi nhuận tích lũy (PnL Cumulative Equity Curve):**
   - Biểu đồ đường ECharts tương tác mô phỏng đường cong vốn qua 252 ngày giao dịch. Rê chuột vào từng ngày để xem giá trị NAV chi tiết.
3. **Biểu đồ Radar 5 Trục (Multi-Axis Scorecard):**
   - So sánh trực quan giữa Alpha Candidate mới và Baseline trên 5 tiêu chí:
     - Profitability (Sharpe/Fitness)
     - Liquidity & Turnover
     - Stability (Max Drawdown)
     - Executability (Margin bps)
     - Portfolio Independence (Độ độc lập danh mục)
4. **Ma trận Nhiệt Tương quan (Correlation Heatmap Matrix):**
   - Bảng nhiệt ma trận tương quan chéo giữa các Alpha trong danh mục.
   - Màu xanh lá thể hiện tương quan thấp/nghịch đảo (tốt cho đa dạng hóa), màu đỏ cảnh báo tương quan cao (&gt; 0.70).
5. **Nút Refresh Analytics:** Bấm nút để tải lại toàn bộ dữ liệu danh mục mới nhất từ API `/api/portfolio/summary`.

---

### 3.5. Tab 4: Research Knowledge Base & Operator Catalog (Kho Tri thức)

*Nơi tra cứu các bài học máy học tự động và toàn bộ từ điển hàm WorldQuant BRAIN.*

1. **Bảng Bài học Nghiên cứu (Synthesized Research Findings):**
   - Xem các quy luật được hệ thống tự đúc kết sau các lần mô phỏng thất bại.
   - Các cột: Finding ID, Hypothesis Ref, Observation & Pattern, Actionable Recommendation, Confidence Score, Evidence Trials.
   - **Tìm kiếm tức thì:** Gõ từ khóa vào ô tìm kiếm (ví dụ: `turnover`, `smoothing`, `pe`, `subindustry`) để lọc kết quả theo thời gian thực.
2. **Từ điển Toán tử & Trường dữ liệu (WorldQuant Catalog Explorer):**
   - Bấm nút chuyển đổi giữa **Operators (66 toán tử)** và **Data Fields (4,500+ trường)**.
   - Mỗi thẻ hiển thị: Chữ ký hàm (`ts_decay_linear(x, d)`), nhóm danh mục (Time Series, Cross Sectional, Group, Math), diễn giải thuật toán và biểu thức mẫu thực tế.

---

### 3.6. Tab 5: Run History & Audit Logs (Nhật ký Chạy)

1. Hiển thị bảng tổng hợp mọi phiên nghiên cứu (`Run ID`, `Status`, `Policy Version`, `Started At`, `Completed At`).
2. **Nút `Inspect`:** Nhấp vào nút này ở một phiên bất kỳ để nạp toàn bộ dữ liệu, phả hệ và đồ thị của phiên đó lên màn hình chính.

---

## 4. Xử lý Sự cố & Câu hỏi Thường gặp (FAQ)

### 4.1. Biểu đồ bị co nhỏ hoặc không hiển thị khi mới mở trang?
- **Giải pháp:** Chỉ cần bấm chuyển sang Tab 3 (**Quant Portfolio Analytics**), hệ thống đã tích hợp cơ chế tự động `resizeCharts()` sau 60ms để căn chỉnh kích thước biểu đồ vừa vặn 100% khung hình.

### 4.2. Đèn tín hiệu SSE báo "Reconnecting..." hoặc "Offline"?
- **Nguyên nhân:** Kết nối mạng cục bộ bị gián đoạn hoặc tiến trình FastAPI vừa khởi động lại.
- **Xử lý:** Cơ chế SSE tự động thử kết nối lại với thuật toán Exponential Backoff. Hoặc bạn có thể bấm F5 / Refresh trình duyệt.

### 4.3. Nút Submit Gate có an toàn để sử dụng không?
- **Quy tắc an toàn:** Hệ thống luôn mặc định ở chế độ `GATED` (Safe Mode / Simulated). Việc bấm xác nhận phê duyệt chính sách trong modal chỉ được khuyến nghị khi tài khoản WorldQuant đã được cấu hình đầy đủ thông tin xác thực và đã qua kiểm duyệt rủi ro.

---

## 5. Tiêu chuẩn Kiểm định & Verification Commands

Để đảm bảo toàn bộ mã nguồn Backend API và giao diện UI luôn vượt qua kiểm tra chất lượng:

```bash
# 1. Chạy toàn bộ 157 unit/acceptance tests
uv run pytest -q

# 2. Kiểm tra định dạng và chuẩn mã nguồn PEP 8
uv run ruff check src tests main.py

# 3. Kiểm tra kiểu tĩnh nghiêm ngặt
uv run mypy src/brain_research
```
