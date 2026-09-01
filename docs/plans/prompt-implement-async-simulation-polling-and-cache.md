# Kế Hoạch & Instruction Prompt: Tối Ưu Hóa Async Simulation Polling & Cache Fingerprint

**PRD/Spec tham chiếu:** [`docs/prds/worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md), [`docs/specs/worldquant-brain-alpha-adapter-contracts.md`](../specs/worldquant-brain-alpha-adapter-contracts.md)  
**Trạng thái:** READY_FOR_IMPLEMENTATION  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-08-27  
**Mục tiêu:** Giảm độ trễ chờ mô phỏng, quản lý hiệu quả hạn ngạch QuotaGuard bằng cơ chế Polling bất đồng bộ (Async Polling) và Cache kết quả simulation theo AST Fingerprint.  
**Assumptions:** Direct API WorldQuant (`api.worldquantbrain.com`) trả về Location header hoặc alpha ID để polling kết quả; AST Fingerprint của các biểu thức tương đương toán học là trùng khớp 100%.  
**Câu hỏi mở:** Nên lưu Simulation Cache ở memory, SQLite hay PostgreSQL checkpoint?  
**Tác giả:** AI Assistant  
**Change log:** 2026-08-27 — Khởi tạo Prompt hướng dẫn agent triển khai Async Simulation Polling và Simulation Cache.

---

## 📌 Prompt Dành Cho Agent Lập Trình (Copy nguyên văn phần dưới đây cho Agent tiếp theo)

```markdown
Bạn là một Agent lập trình Python chuyên nghiệp. Hãy triển khai giải pháp Tối ưu hóa Polling mô phỏng (Async Polling) và Caching kết quả Simulation theo các yêu cầu chi tiết dưới đây:

### 1. Phạm vi & Tệp Cần Thay Đổi
- `src/brain_research/adapters/direct_api.py`
- `src/brain_research/agents/browser_agent.py`
- `src/brain_research/persistence/postgres_checkpoint.py` (hoặc module cache tương ứng)
- `tests/unit/test_simulation_cache_and_polling.py` (Tạo mới)

### 2. Yêu cầu Chi tiết
1. **Xây dựng Simulation Result Cache (`direct_api.py` & `persistence`):**
   - Trước khi gửi request POST `/simulations` lên WorldQuant BRAIN, tính toán `ast_fingerprint` của candidate expression.
   - Kiểm tra xem `ast_fingerprint` + `settings_hash` đã tồn tại trong local cache / DB checkpoint hay chưa.
   - Nếu đã có kết quả cached (và còn hạn sử dụng < 30 ngày), trả về ngay `SimulationResult` từ cache mà không gọi API WorldQuant (tiết kiệm 100% latency & simulation quota).

2. **Tối ưu Hóa Exponential Backoff Async Polling (`direct_api.py`):**
   - Nâng cấp cơ chế Polling trạng thái simulation từ server WorldQuant:
     - Khởi tạo poll interval `1.0s`.
     - Tăng interval theo lũy thừa đến tối đa `5.0s` (`backoff_factor=1.5`).
     - Áp dụng `timeout_seconds=120` để chủ động hủy request bị treo phía server.
   - Hỗ trợ phương thức `simulate_batch(requests: list[SimulationRequest])` xử lý gửi song song các request simulation (nằm trong ngưỡng cho phép của QuotaGuard).

3. **Bổ sung Unit Tests (`tests/unit/test_simulation_cache_and_polling.py`):**
   - Test case 1: Gửi 2 request có biểu thức tương đương AST -> request 2 lấy kết quả từ Cache mà không trigger API call.
   - Test case 2: Polling simulation trả về kết quả đúng sau khi trải qua các nhịp status `PENDING` -> `RUNNING` -> `COMPLETED`.
   - Test case 3: Hạn ngạch QuotaGuard được trừ đúng số lần simulation thực tế (không trừ cho cached requests).

### 3. Lệnh Kiểm Trả Độc Lập Sau Khi Hoàn Thành (Verification Commands)
Chạy chính xác các lệnh sau từ thư mục gốc repository:
```bash
uv run pytest tests/unit/test_simulation_cache_and_polling.py -q
uv run pytest -q
uv run mypy src/brain_research
uv run ruff check src tests main.py
```
```