# Quyết định Kiến trúc (Decision 32): Chuẩn hóa Toán tử Densify, Phân loại Lỗi Simulation & Xử lý Graceful Orphaned Experiments

- **Trạng thái:** APPROVED  
- **Ngày cập nhật:** 2026-09-07  
- **Người đề xuất:** Lead Quantitative Architect (WorldQuant BRAIN Platform)  
- **Mục tiêu:** Giải quyết dứt điểm 3 điểm nghẽn nghiêm trọng trong pipeline tự trị WorldQuant BRAIN: (1) Hợp đồng toán tử 'densify' và quy tắc kiểm tra AST Unit tĩnh; (2) Phân loại chính xác lỗi Simulation (Server Error vs Network Timeout) giúp vòng lặp nghiên cứu không bị dừng oan; (3) Triệt tiêu warning spam do bản ghi thực nghiệm mồ côi và cung cấp công cụ dọn dẹp cơ sở dữ liệu.  
- **Khu vực tác động:**
  - `src/brain_research/domain/alpha.py` (AST Validator, ExpressionCompiler)
  - `src/brain_research/domain/catalog_data.py` (Operators Catalog)
  - `src/brain_research/application/context_compiler.py` (Prompt Assembly)
  - `src/brain_research/adapters/direct_api.py` (Simulation Polling)
  - `src/brain_research/graph/autonomous.py` (Autonomous Multi-fidelity Graph)
  - `src/brain_research/persistence/runtime.py` (Repository & Research Memory)
  - `main.py` (CLI Maintenance Tools)
- **Nguồn tham chiếu:**
  - `docs/specs/worldquant-brain-densify-unit-validation-and-simulation-error-resilience.md`
  - `docs/plans/worldquant-brain-densify-unit-validation-and-simulation-error-resilience.md`
  - `docs/dev_rules/AI_DOCUMENT_RULES.md`
- **Assumption:**
  - Toán tử `densify` trên WorldQuant FastExpr đòi hỏi đối số phân nhóm (`Unit[Group:1]`), không áp dụng cho ma trận liên tục.
  - Lỗi biên dịch cú pháp hoặc đơn vị phía WorldQuant API là lỗi tất định của alpha candidate, không phải lỗi bất định hạ tầng.
- **Câu hỏi mở:** Không có.
- **Change log:** 2026-09-07 — Phê duyệt Decision 32 thống nhất cơ chế kiểm tra tĩnh, phân loại lỗi simulation và dọn dẹp memory.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong quá trình vận hành nghiên cứu alpha tự trị liên tục (Continuous Autonomous Research Loop), hệ thống đã phát sinh 3 vấn đề gây lãng phí tài nguyên và làm nghẽn luồng xử lý:

1. **Vấn đề 1: Sai lệch Hợp đồng Toán tử 'densify' & Thiếu Kiểm tra AST Unit Tĩnh:**
   - Trong catalog mẫu và prompt trước đây, `densify` bị gán ví dụ sai lầm là `densify(pe)`. LLM suy luận sai rằng `densify` dùng để lấp đầy dữ liệu tài chính bị khuyết (fundamental backfill).
   - Khi gửi biểu thức như `densify(pe)` hoặc `densify(fn_accrued_liab)` lên WorldQuant BRAIN, server lập tức từ chối với lỗi:
     `"Incompatible unit for operator 'densify': expected Unit[Group:1], got continuous matrix"`.
   - Do thiếu chốt chặn AST Static Unit Validation ở máy local, các biểu thức sai này vẫn được gửi lên sàn, làm tiêu tốn lãng phí hạn ngạch API hàng ngày (Daily Simulation Quota).

2. **Vấnned 2: Nhập nhằng trong Phân loại Lỗi Simulation (Error Misclassification):**
   - Khi WorldQuant API trả về HTTP 400 hoặc JSON payload có `status='ERROR'` (do lỗi cú pháp, incompatible units hoặc trường dữ liệu không hợp lệ), hệ thống trong một số nhánh đã phân loại nhầm thành `UNKNOWN_EXTERNAL_RESULT` hoặc đặt trạng thái run là `NEEDS_REVIEW`.
   - Trạng thái `UNKNOWN_EXTERNAL_RESULT` vốn được thiết kế riêng cho sự cố bất định về mạng/timeout nhằm ngăn chặn việc submit trùng lặp. Việc gán nhầm lỗi biên dịch của server thành `UNKNOWN_EXTERNAL_RESULT` đã làm đóng băng toàn bộ vòng lặp tự trị, ngăn cản worker xử lý các candidate tiếp theo trong hàng đợi.

3. **Vấn đề 3: Ô nhiễm Log và Thiếu Cơ chế Dọn dẹp Bản ghi Mồ côi (Orphaned Experiments):**
   - Khi cơ sở dữ liệu thực hiện dọn dẹp các checkpoint hoặc ứng viên cũ, các bản ghi `ExperimentRecord` bị mất tham chiếu tới `CandidateRecord`.
   - Hàm `load_research_memory()` liên tục phát ra cảnh báo `logger.warning("Missing candidate join for historical experiment...")` hàng trăm lần mỗi chu kỳ nạp memory, gây ô nhiễm log nghiêm trọng và làm chậm hiệu năng I/O.

---

## 2. Các Phương án Cân nhắc & Đánh đổi (Tradeoffs & Alternatives)

### Vấn đề 1: Xử lý Toán tử 'densify'
- **Phương án A (Chỉ sửa Prompt):** Nhắc LLM không dùng `densify` cho biến liên tục.
  - *Nhược điểm:* LLM có xác suất hallucinate; không ngăn được lỗi lọt qua nếu LLM vô tình sinh ra.
- **Phương án B (Chặn tĩnh AST + Sửa Catalog & Prompt - Được chọn):**
  - Cập nhật đúng chữ ký `densify(group)` trong catalog và prompt; làm rõ `ts_backfill(x, d)` / `group_backfill(x, group)` cho dữ liệu ma trận.
  - Thêm quy tắc AST Unit Validation tại `ExpressionCompiler.validate()` để chặn đứng biểu thức sai ngay tại local trước khi gửi request mạng.
  - *Ưu điểm:* Tiết kiệm 100% quota API, phản hồi lỗi tức thì cho candidate generator.

### Vấn đề 2: Phân loại Lỗi Simulation
- **Phương án A (Retry tự động khi gặp status='ERROR'):**
  - *Nhược điểm:* Vô ích vì lỗi cú pháp/unit từ server là lỗi tất định; retry chỉ gây lãng phí quota và nguy cơ bị rate-limit.
- **Phương án B (Tách bạch dứt khoát Server Error vs Timeout - Được chọn):**
  - `status='ERROR'` / HTTP 400 -> Đánh dấu Candidate là `REJECTED_EARLY` / `FAILED`, lưu chi tiết mã lỗi vào feedback memory, duy trì Run là `RUNNING` và chuyển sang candidate tiếp theo.
  - Timeout polling / rớt mạng -> Đánh dấu `UNKNOWN_EXTERNAL_RESULT`, dừng an toàn để chạy reconciliation probe.
  - *Ưu điểm:* Vòng lặp tự trị tiếp tục hoạt động mượt mà, đồng thời bảo đảm an toàn tuyệt đối khi gặp sự cố mạng thật sự.

### Vấn đề 3: Xử lý Bản ghi Mồ côi
- **Phương án A (Tự động xóa ngầm khi nạp memory):**
  - *Nhược điểm:* Biến hàm đọc (read-only query) thành hàm ghi (side-effect mutation), tiềm ẩn lỗi tranh chấp ghi (write lock) khi nhiều worker cùng đọc.
- **Phương án B (Graceful Read Fallback + CLI Explicit Purge - Được chọn):**
  - Khi nạp memory: xử lý êm dịu (`logger.debug`), trả về đối tượng fallback chuẩn (`is_orphaned=True`).
  - Cung cấp hàm `purge_orphaned_experiments()` và lệnh CLI `main.py prune-orphaned-experiments` để dọn dẹp chủ động.
  - *Ưu điểm:* Đảm bảo tính bất biến khi đọc, khử triệt để log spam, và cung cấp công cụ bảo trì DB an toàn.

---

## 3. Quyết định Kiến trúc Chốt (Architectural Decisions)

1. **Hợp đồng Toán tử `densify` & AST Unit Rule:**
   - Khẳng định `densify` chỉ nhận đối số `Unit[Group:1]`.
   - Cập nhật `catalog_data.py` với chữ ký `densify(group)`, ví dụ `densify(subindustry)`.
   - Cập nhật prompt context compiler chỉ dẫn dùng `ts_backfill(x, d)` hoặc `group_backfill(x, group)` cho dữ liệu ma trận.
   - Bổ sung quy tắc AST Unit Validation chặn `densify(<matrix_field>)` với mã lỗi `SEMANTIC_DENSIFY_UNIT_MISMATCH`.

2. **Phân định Chuẩn mực Lỗi Simulation:**
   - Server trả về `status in {"ERROR", "FAILED"}` -> Candidate chuyển sang `REJECTED_EARLY` / `FAILED`, lưu trữ error message phục vụ LLM reflection, Run duy trì `RUNNING` để router LangGraph xử lý các candidate còn lại.
   - Chỉ giữ `UNKNOWN_EXTERNAL_RESULT` cho các trường hợp hết hạn polling (`BrowserOperationTimeoutError`) hoặc mất kết nối mạng.

3. **Graceful Memory Loading & Cơ chế Sanitizer:**
   - Trong `load_research_memory()`: Bãi bỏ `logger.warning`, thay thế bằng fallback model `is_orphaned=True` được gán cờ minh bạch.
   - Bổ sung phương thức `purge_orphaned_experiments()` tại Repository và tích hợp lệnh CLI dọn dẹp bảo trì `main.py prune-orphaned-experiments`.

---

## 4. Tác động Kiến trúc & Hệ quả (Consequences)

### Tác động Tích cực:
- **Tiết kiệm Quota & Tăng Tốc độ Vòng lặp:** Loại bỏ hoàn toàn các request simulation không hợp lệ do lỗi `densify`, tiết kiệm 100% quota lãng phí cho các lỗi này.
- **Tăng tính Ổn định Tự trị (Loop Resilience):** Vòng lặp nghiên cứu tự động không còn bị treo hay dừng đột ngột khi một candidate trong batch gặp lỗi cú pháp từ sàn WorldQuant.
- **Vệ sinh Hệ thống & Hiệu năng Cao:** Log vận hành sạch sẽ, không còn warning spam, giảm độ trễ truy vấn memory và duy trì cơ sở dữ liệu tinh gọn.

### Tác động Cần lưu ý:
- Cần đồng bộ hóa metadata của các trường phân nhóm mới trong catalog để tránh trường hợp AST Validator chặn nhầm các trường nhóm hợp lệ.

---

## 5. Kế hoạch Kiểm chứng & Tiêu chí Chấp nhận

1. **Unit Test AST Validator:** Kiểm tra biểu thức `densify(pe)` bị chặn với `SEMANTIC_DENSIFY_UNIT_MISMATCH`, trong khi `densify(subindustry)` và `ts_backfill(pe, 250)` hợp lệ.
2. **Integration Test Simulation Router:** Giả lập phản hồi `status='ERROR'` từ WorldQuant API, kiểm chứng Candidate chuyển thành `REJECTED_EARLY` và Run tiếp tục chạy candidate tiếp theo thành công.
3. **Database Memory & Prune Test:** Tạo dữ liệu `ExperimentRecord` không có `CandidateRecord`, xác nhận `load_research_memory()` không in warning spam, và hàm `purge_orphaned_experiments()` xóa chính xác số lượng bản ghi mồ côi.

---

## 6. Kế hoạch Rollback & An toàn

- Toàn bộ thay đổi về AST Validation tuân thủ cơ chế fail-closed an toàn. Nếu cần nới lỏng tạm thời cho custom catalog, có thể kiểm soát qua cờ `WQB_STRICT_UNIT_VALIDATION`.
- Thao tác dọn dẹp cơ sở dữ liệu luôn thực thi trong transaction nguyên tử (Atomic Database Transaction) và có cờ xác nhận `--confirm` trước khi xóa thực tế.
