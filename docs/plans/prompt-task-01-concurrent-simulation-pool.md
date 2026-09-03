# Kế Hoạch & Prompt Triển Khai: Concurrent Simulation & Batch Fan-Out Worker Pool

**PRD/Spec tham chiếu:** [`docs/prds/worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md), [`docs/specs/worldquant-brain-system-architecture.md`](../specs/worldquant-brain-system-architecture.md)  
**Trạng thái:** READY_FOR_IMPLEMENTATION  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-08-27  
**Mục tiêu (Target):** Nâng cấp pipeline thực thi từ tuần tự từng Alpha sang cơ chế thực thi song song (Concurrent Batch Simulation / Fan-out Worker Pool), tận dụng đồng thời nhiều slot simulation của WorldQuant BRAIN API/CDP, giảm 60-80% thời gian chạy cho mỗi đợt nghiên cứu.  
**Assumptions:** API/CDP adapter có khả năng quản lý đồng thời nhiều simulation ID; tài khoản BRAIN có hạn mức slot simulation đồng thời (thường từ 2-5 slots); các candidate trong cùng 1 batch hoàn toàn độc lập về mặt biểu thức.  
**Câu hỏi mở:** Xử lý điều phối giới hạn tốc độ (rate limit) thế nào khi 1 slot bị trả về HTTP 429 mà các slot khác vẫn đang chạy?  
**Tác giả:** AI Architecture Agent  
**Change log:** 2026-08-27 — Khởi tạo task specification chi tiết để bàn giao agent triển khai độc lập.

---

## 📌 Hướng Dẫn & Prompt Cho Agent Lập Trình (Copy phần dưới cho Agent thực hiện)

Bạn là một Senior Python / Distributed Systems Engineer. Hãy triển khai cơ chế **Concurrent Simulation & Batch Worker Pool** cho hệ thống nghiên cứu Alpha theo các yêu cầu chi tiết dưới đây:

### 1. Mục Tiêu Cụ Thể (Task Target)
- Hiện tại, đồ thị LangGraph (`src/brain_research/graph/autonomous.py`) và browser agent xử lý từng Alpha Candidate theo một chuỗi tuần tự nghiêm ngặt (Sinh 1 candidate -> Static Validate -> Dedupe -> Backtest -> Evaluate). Khi backtest tốn từ 30s - 2 phút, quy trình 100 alpha mất nhiều giờ.
- **Mục tiêu:** Cho phép sinh một lô candidate (`batch_size`), thực hiện kiểm tra tĩnh/dedupe hàng loạt, sau đó điều phối backtest song song qua một Worker Pool có giới hạn concurrency (`max_concurrent_simulations`, cấu hình qua environment/settings). Thu thập kết quả bất đồng bộ và đồng bộ hóa lại state trước bước phân tích.

### 2. Phạm Vi & Các Tệp Cần Thay Đổi
- `src/brain_research/config.py` (Thêm cấu hình concurrency: `max_concurrent_simulations`, `simulation_batch_size`)
- `src/brain_research/adapters/direct_api.py` và `src/brain_research/adapters/browser.py` (Nâng cấp hàm submit/poll hỗ trợ concurrent batch với asyncio / threadpool)
- `src/brain_research/graph/state.py` (Mở rộng state hỗ trợ `candidate_batch: list[AlphaCandidate]`, `simulation_batch: list[SimulationResult]`)
- `src/brain_research/graph/autonomous.py` (Cập nhật node `browser_simulate` hoặc xây dựng sub-graph fan-out / fan-in)
- `tests/unit/test_concurrent_simulation_pool.py` (Tạo mới bộ test bao phủ)

### 3. Yêu Cầu Kỹ Thuật Chi Tiết
1. **Quản lý Concurrency & Worker Pool (`direct_api.py` / `adapters`):**
   - Xây dựng phương thức `simulate_batch(candidates: list[AlphaCandidate], settings: dict, max_concurrency: int = 3) -> list[SimulationResult]`.
   - Sử dụng `asyncio.Semaphore` hoặc `concurrent.futures.ThreadPoolExecutor` có kiểm soát số worker tối đa.
   - Mỗi worker thực hiện: Gửi simulation request -> Lấy simulation ID -> Polling kiểm tra trạng thái đến khi hoàn tất hoặc timeout -> Parse metrics.
   - Hỗ trợ cơ chế Idempotency: Kiểm tra `SimulationCache` trước khi gọi API thật. Nếu candidate đã có trong cache, trả về ngay lập tức mà không chiếm slot concurrency.

2. **Xử lý Lỗi & Backoff Độc Lập Giữa Các Slot:**
   - Nếu 1 candidate bị lỗi syntax hoặc 500 từ máy chủ WQB, không được làm gián đoạn các candidate còn lại trong batch.
   - Nếu phát hiện tín hiệu `RATE_LIMITED` (429), áp dụng exponential backoff cho toàn bộ pool và tạm dừng đẩy slot mới.

3. **Tích hợp vào LangGraph Workflow (`autonomous.py`):**
   - Node `expression_agent` sinh một danh sách ứng viên (`candidate_queue`).
   - Node `static_validate` và `dedupe` lọc hàng loạt.
   - Node `browser_simulate` nhận danh sách các candidate hợp lệ và gọi `simulate_batch`.
   - Kết quả được gộp về `experiments` và đưa sang `evaluate` xử lý theo batch.

4. **Kiểm Thử (Unit Tests - `tests/unit/test_concurrent_simulation_pool.py`):**
   - Test mô phỏng chạy batch 5 candidates với mock adapter có độ trễ: đảm bảo tổng thời gian chạy xấp xỉ thời gian của 1 request chia theo concurrency factor.
   - Test cô lập lỗi: 1 candidate bị timeout/fail không ảnh hưởng 4 candidates thành công khác.
   - Test cache hit: Candidate đã có trong `SimulationCache` không phát sinh request qua network.

### 4. Lệnh Kiểm Tra Bắt Buộc (Verification Commands)
```bash
uv run pytest tests/unit/test_concurrent_simulation_pool.py -q
uv run pytest tests/unit -m "not slow" -q
uv run mypy src/brain_research
uv run ruff check src tests main.py
```
