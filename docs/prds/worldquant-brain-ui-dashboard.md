# PRD — WorldQuant BRAIN Pipeline Visualizer & Management Dashboard

**Trạng thái:** DEPRECATED (2026-10-28) — UI Dashboard (`ui/`) ngừng phát triển; phát triển tập trung vào `src/brain_research/`.

**Ngôn ngữ tài liệu:** Tiếng Việt

**Tài liệu liên quan:** 
- `docs/prds/worldquant-brain-alpha.md`
- `docs/specs/worldquant-brain-system-architecture.md`
- `docs/specs/worldquant-brain-alpha-state-contract.md`
- `docs/specs/worldquant-brain-ui-dashboard.md`

**Ngày cập nhật:** 2026-08-27
**Mục tiêu:** Định nghĩa yêu cầu sản phẩm, phạm vi, ca sử dụng và tiêu chí chấp thuận cho giao diện người dùng (Web UI) nhằm trực quan hóa luồng vận hành LangGraph theo thời gian thực, quản trị vòng lặp nghiên cứu tự hành (Mission Control), khám phá phả hệ Alpha (Lineage Tree) và phân tích hiệu năng danh mục định lượng trên WorldQuant BRAIN.
**Nguồn tham chiếu:** Nhu cầu quản trị trực quan hệ thống Alpha Factory tự hành, kiến trúc LangGraph State Machine hiện hành và FastAPI Backend trong `src/brain_research/`.
**Assumption:**
- Người dùng truy cập UI cục bộ qua trình duyệt web trên cùng máy host hoặc mạng nội bộ an toàn.
- Backend FastAPI (`src/brain_research/api.py`) đóng vai trò máy chủ API và sự kiện (SSE / WebSocket).
- Khóa an toàn Submit (`AUTONOMOUS_SUBMIT_ENABLED`) và các rào chắn chính sách vẫn giữ quyền quyết định tối cao ở backend.
**Câu hỏi mở:**
- Phương án triển khai frontend: Web SPA độc lập (Next.js/React Flow) chạy cùng Docker Compose hay đóng gói static bundle phục vụ trực tiếp qua FastAPI.
- Tần suất cập nhật đồ thị thời gian thực (SSE throttle) để tránh quá tải trình duyệt khi chạy loop hàng ngàn iterations.
**Người/agent tạo:** AI Assistant
**Change log:**
- 2026-08-27 — Khởi tạo PRD cho hệ thống UI Visualizer & Management Dashboard.

---

## 1. Bối cảnh & Vấn đề Cần Giải Quyết

Hệ thống **WorldQuant BRAIN Autonomous Alpha Factory** hiện đã hoàn thiện phân hệ lõi bao gồm: thu thập nghiên cứu, sinh biểu thức LLM, biên dịch AST, kiểm tra trùng lặp, mô phỏng Direct API, đánh giá định lượng, phân tích bài học và lưu trữ checkpoint.

Tuy nhiên, việc điều khiển và giám sát hiện tại chủ yếu thông qua CLI (`main.py`) và logs văn bản, dẫn đến các hạn chế:
1. **Khó quan sát luồng quyết định phức tạp:** LangGraph workflow có hơn 15 nodes và nhiều rẽ nhánh điều kiện (`analyze`, `research_decision`, `mutate`, `modify_hypothesis`, `preflight`). Việc theo dõi trạng thái qua log dòng đơn gây khó khăn cho việc nắm bắt tiến trình tổng thể.
2. **Thiếu cái nhìn trực quan về phả hệ Alpha (Alpha Lineage):** Người dùng khó theo dõi sự tiến hóa của một Alpha từ ý tưởng gốc, qua các biến thể đột biến tham số/toán tử cho đến bản hoàn thiện.
3. **Thao tác điều khiển vận hành chưa thuận tiện:** Các thao tác quan trọng như Dừng khẩn cấp (Emergency Stop), Tạm dừng/Tiếp tục (Pause/Resume), Phê duyệt chính sách Submit (Policy Approval) và theo dõi Quota cần một giao diện tập trung (Mission Control Center).
4. **Phân tích hiệu năng định lượng chưa trực quan:** Các chỉ số như Sharpe, Fitness, Turnover, Train/Test gap và ma trận tương quan giữa các Alpha trong danh mục cần biểu đồ trực quan để hỗ trợ quyết định.

---

## 2. Mục tiêu Sản phẩm (Product Objectives)

1. **Trực quan hóa Live Pipeline (Pipeline Visualizer):** Hiển thị trực quan toàn bộ sơ đồ DAG của LangGraph, cập nhật theo thời gian thực (Live state streaming) node đang chạy, node thành công, node bị lỗi/chặn và thông tin chi tiết từng bước.
2. **Trung tâm Điều khiển Tập trung (Mission Control):** Cung cấp giao diện 1-click để khởi chạy (Run once/Loop), Tạm dừng (Pause), Tiếp tục (Resume), Dừng khẩn cấp (Emergency Stop) và Bật/Tắt cổng an toàn Submit.
3. **Quản lý & Theo dõi Hạn ngạch (Quota & Budget Monitoring):** Hiển thị thanh tiến trình hạn ngạch mô phỏng trong ngày (Daily Simulation Quota), ngân sách thời gian chạy (Run duration budget), và trạng thái tài khoản.
4. **Khám phá Phả hệ & Biểu thức Alpha (Alpha Lab & Lineage Explorer):** Trực quan hóa cây phả hệ phát triển của Alpha, bộ tô màu cú pháp (Syntax Highlighter) cho biểu thức WorldQuant, so sánh diff giữa các phiên bản đột biến.
5. **Kho Trí thức & Bằng chứng Nghiên cứu (Research Knowledge Base):** Bảng tổng hợp các bài học rút ra (`ResearchFinding`), lý do từ chối thường gặp (`rejection_reasons`), và thống kê tần suất sử dụng hiệu quả của các Fields / Operators.
6. **Phân tích Hiệu năng Danh mục (Quant Portfolio Analytics):** Biểu đồ PnL, Drawdown, Radar Chart phân tích đa chỉ số và Heatmap ma trận tương quan giữa các Alpha đã được xác thực.

---

## 3. Đối tượng Sử dụng & Nguyên tắc Thiết kế (Design Principles)

- **Đối tượng:** Nhà nghiên cứu định lượng cá nhân (Quant Researcher) vận hành hệ thống trên máy local / home server.
- **Nguyên tắc thiết kế:**
  - **Dark Mode Quant Terminal:** Giao diện tối hiện đại, tinh gọn, mật độ thông tin cao (high information density), phong cách Bloomberg/TradingView terminal.
  - **Zero Security Friction:** Không lưu trữ thông tin nhạy cảm (secrets/cookies/passwords) trên client state hay LocalStorage.
  - **Resilient & Non-blocking:** UI mất kết nối backend phải tự động reconnect; không làm gián đoạn tiến trình đang chạy của worker nền.
  - **Clarity of Status:** Màu sắc chuẩn hóa rõ ràng: Đang chạy (Xanh dương nhấp nháy), Thành công (Xanh lá), Bị chặn/Chờ duyệt (Vàng hổ phách), Lỗi/Dừng (Đỏ).

---

## 4. Phạm vi Tính năng Chi tiết (Scope of Features)

### 4.1. Phân hệ 1: Mission Control (Bảng Điều khiển Trung tâm)
- **Status Banner:** Trạng thái tổng thể hệ thống (`RUNNING`, `PAUSED`, `EMERGENCY_STOPPED`, `IDLE`).
- **Nút điều khiển nhanh:**
  - `Start New Run` / `Start Loop` (với modal chọn source URIs, max iterations).
  - `Pause` / `Resume`.
  - `Emergency Stop` (Nút đỏ cảnh báo hai lớp xác nhận).
- **Policy Submit Gate Switch:**
  - Nút chuyển trạng thái kèm modal cảnh báo rủi ro tài khoản để cấp quyền duyệt Submit (`PolicyApproval`).
- **Quota & Telemetry Cards:**
  - Hạn ngạch mô phỏng ngày (vd: 42/100 simulations used).
  - Tỷ lệ Alpha đạt chuẩn (Pass Rate / Evaluation Yield).
  - Số lượng active workers & database connection status.

### 4.2. Phân hệ 2: Live Pipeline Visualizer (Đồ thị Luồng Trực quan)
- **Interactive DAG Canvas:**
  - Hiển thị đầy đủ 15+ nodes LangGraph: `load_policy`, `load_catalog`, `research_agent`, `research_manager`, `hypothesis_agent`, `planner_agent`, `expression_agent`, `static_validate`, `dedupe`, `browser_simulate`, `evaluate`, `analyze`, `research_decision`, `submit_preflight`, `browser_submit`, `reconcile`, `persist_memory`.
  - Hiệu ứng luồng dữ liệu chạy qua các cạnh (Animated Edges).
  - Thu phóng (Zoom), kéo thả (Pan), Mini-map điều hướng.
- **Node Detail Drawer (Bảng chi tiết nút):**
  - Click vào node bất kỳ hiển thị: Input Payload, Output Result, Thời gian xử lý, Lỗi (nếu có), Sự kiện Audit Event kèm SHA-256 Hash.

### 4.3. Phân hệ 3: Alpha Lab & Lineage Explorer (Phả hệ & Trình Soạn thảo Alpha)
- **Lineage Tree Visualizer:**
  - Biểu đồ cây thể hiện mối quan hệ: Ý tưởng gốc (Hypothesis) $\rightarrow$ Candidate v1 $\rightarrow$ Đột biến v2 (Toán tử khác) $\rightarrow$ Đột biến v3 (Tham số khác).
- **Expression Inspector & Diff Viewer:**
  - Tô màu cú pháp các thành phần: Toán tử (Operators: `ts_rank`, `group_rank`), Dữ liệu đầu vào (Data Fields: `close`, `volume`), Tham số thời gian.
  - So sánh trực quan (Side-by-side diff) giữa phiên bản cũ và mới khi thực hiện mutation.

### 4.4. Phân hệ 4: Quant Performance & Portfolio Analytics
- **Performance Tearsheet:**
  - Thẻ chỉ số: Sharpe Ratio, Fitness, Annualized Return, Turnover, Max Drawdown, Margin.
  - Phân tích chênh lệch Train / Test (In-sample vs Out-of-sample).
- **Portfolio Correlation Heatmap:**
  - Ma trận tương quan giữa các Alpha trong danh mục hiện tại để chống chồng chéo rủi ro.
- **Radar Chart:**
  - Đánh giá chất lượng toàn diện của Alpha theo 5 trục: Sinh lời, Tính thanh khoản, Độ ổn định, Khả năng thực thi và Tính độc lập.

### 4.5. Phân hệ 5: Research Knowledge Base (Bộ nhớ Tri thức)
- **Findings Table:**
  - Danh sách bài học đúc kết được tự động trích xuất từ các vòng lặp thất bại/thành công.
  - Lọc theo tag, thể loại dữ liệu hoặc nhóm toán tử.
- **Catalog Explorer:**
  - Tra cứu nhanh 4.500+ Data fields và 66 Operators kèm mô tả, kiểu dữ liệu và số lượng tham số.

---

## 5. Ngoài Phạm vi (Out-of-Scope)

1. **Xác thực Người dùng Đa tầng (Multi-tenancy / OAuth2):** Phiên bản hiện tại phục vụ nghiên cứu đơn người dùng (Single-tenant local instance), không xây dựng hệ thống phân quyền phức tạp.
2. **Can thiệp Sửa trực tiếp Memory Đang chạy:** UI chỉ gửi lệnh điều khiển cấp độ Run (Pause/Resume/Stop), không can thiệp sửa trực tiếp giá trị biến nội tại của State Machine trong lúc đang chạy.
3. **Bypass Captcha / Cloudflare UI:** UI không cung cấp công cụ tự động bypass captcha mà dựa hoàn toàn vào Direct API adapter và cơ chế báo trạng thái `AUTH_REQUIRED` để người dùng xử lý thủ công.

---

## 6. Tiêu chí Chấp thuận (Acceptance Criteria)

- [ ] **AC-1 (Hiển thị Luồng Sống):** Khi một Run hoặc Loop được kích hoạt, UI hiển thị đồ thị LangGraph và cập nhật trạng thái node đang hoạt động theo thời gian thực qua SSE với độ trễ $< 500\text{ms}$.
- [ ] **AC-2 (Điều khiển Khẩn cấp):** Khi bấm nút `Emergency Stop`, hệ thống gửi request `POST /control/emergency-stop` và hiển thị cờ cảnh báo đỏ ngay lập tức; các worker ngừng thực thi bước tiếp theo.
- [ ] **AC-3 (Kiểm soát Submit An toàn):** Cổng chuyển đổi Submit bị khóa mặc định. Nút chỉ kích hoạt sau khi người dùng xác nhận modal cảnh báo và gửi request `POST /control/policy-approval`.
- [ ] **AC-4 (Chi tiết Nút & Audit Log):** Bấm vào bất kỳ node nào trên đồ thị hiển thị đầy đủ payload JSON, thời lượng và mã băm SHA-256 của sự kiện kiểm toán liên quan.
- [ ] **AC-5 (Tra cứu Phả hệ Alpha):** Người dùng có thể xem lại cây đột biến của một candidate cụ thể và xem sự khác biệt biểu thức (diff).
- [ ] **AC-6 (Khả năng Phục hồi Kết nối):** Nếu mất kết nối mạng cục bộ với backend, UI hiển thị thông báo "Reconnecting..." và tự động đồng bộ lại trạng thái ngay khi có kết nối trở lại mà không cần tải lại trang.

---

## 7. Rủi ro & Giải pháp Giảm thiểu

| Rủi ro | Mức độ | Giải pháp giảm thiểu |
| :--- | :--- | :--- |
| **Quá tải trình duyệt do stream sự kiện liên tục** | Trung bình | Áp dụng cơ chế Throttling / Debouncing ở SSE receiver (tối đa 10 updates/giây); chỉ truyền delta state thay vì full dump. |
| **Lộ thông tin API Keys / Credentials qua UI** | Cao | Backend tuyệt đối lọc bỏ các trường nhạy cảm (`secret_key`, `password`, `cookie`) khỏi tất cả API endpoints trả về cho UI. |
| **Bấm nhầm nút Submit hoặc Dừng khẩn cấp** | Trung bình | Áp dụng hộp thoại xác nhận 2 bước (Confirmation Modal) với mô tả rủi ro rõ ràng cho các tác vụ nhạy cảm. |
