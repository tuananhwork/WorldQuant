# Kế Hoạch & Instruction Prompt: Mô Hình Ước Lượng Tương Quan Tín Hiệu Offline (Signal Correlation Proxy & Memory)

**PRD/Spec tham chiếu:** [`docs/prds/worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md), [`docs/specs/worldquant-brain-submission-enhancements-spec.md`](../specs/worldquant-brain-submission-enhancements-spec.md)  
**Trạng thái:** READY_FOR_IMPLEMENTATION  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-08-27  
**Mục tiêu:** Xây dựng bộ lưu vết tương quan tín hiệu (Signal Correlation Memory) và mô hình ước lượng PnL Correlation offline (Factor Cosine / Spearman Correlation) để phát hiện và chặn các Alpha candidate có độ tương quan chuỗi thời gian $> 0.65$ trước khi thực hiện bước nộp bài trên WorldQuant Server (giải quyết triệt để lỗi `SELF_CORRELATION` Bước 2).  
**Assumptions:** Các Alpha có AST khác nhau vẫn có thể có độ tương quan chuỗi thời gian (Return Correlation) cực kỳ cao ($> 0.85$); kết quả mô phỏng PnL / vector return của Alpha đã nộp hoặc pass local simulation được lưu trữ trong DB / Memory Store.  
**Câu hỏi mở:** Có nên kết hợp chỉ số AST Jaccard làm Fast-pass filter trước khi tính Spearman Correlation vector hay không?  
**Tác giả:** AI Assistant  
**Change log:** 2026-08-27 — Khởi tạo Prompt chi tiết hướng dẫn agent lập trình triển khai Offline Signal Correlation Proxy.

---

## 📌 Prompt Dành Cho Agent Lập Trình (Copy nguyên văn phần dưới đây cho Agent tiếp theo)

```markdown
Bạn là một Agent lập trình Python chuyên nghiệp. Hãy triển khai Mô-đun Ước lượng Tương quan Tín hiệu Offline (Signal Correlation Memory & Return Proxy Engine) nhằm khắc phục tình trạng Alpha bị Server WorldQuant từ chối ở Bước 2 do lỗi `SELF_CORRELATION`.

### 1. Phạm vi & Tệp Cần Thay Đổi
- `src/brain_research/domain/models.py` (Bổ sung data structure cho Vector Return / Signal Correlation Memory)
- `src/brain_research/domain/portfolio.py` (Thêm logic tính toán Spearman / Pearson Return Correlation)
- `src/brain_research/application/portfolio.py` (Tích hợp Signal Correlation Memory và Offline Proxy Check)
- `src/brain_research/persistence/submissions.py` (Lưu trữ và truy vấn PnL / Vector returns của Alpha đã nộp)
- `tests/unit/test_signal_correlation_proxy.py` (Tạo mới unit test)

### 2. Yêu cầu Chi tiết

1. **Xây dựng Data Structure Signal Correlation Memory (`domain/models.py` & `domain/portfolio.py`):**
   - Định nghĩa `SignalReturnVector`: Chứa `alpha_id`, `expression`, `returns_series` (mảng NumPy / List[float] đại diện cho PnL/Return theo thời gian), `submitted_at`, `status`.
   - Xây dựng lớp `SignalCorrelationMemory`:
     - Quản lý danh sách các `SignalReturnVector` của Alpha đã duyệt / đã nộp bài.
     - Hàm `add_return_vector(alpha_id: str, expression: str, returns: List[float]) -> None`.
     - Hàm `get_all_vectors() -> List[SignalReturnVector]`.

2. **Phát triển Engine Tính Tương Quan PnL Offline (`domain/portfolio.py`):**
   - Xây dựng hàm `compute_pnl_correlation(returns_a: List[float], returns_b: List[float], method: str = "spearman") -> float`:
     - Sử dụng NumPy / SciPy (`scipy.stats.spearmanr` hoặc `np.corrcoef`) để tính toán hệ số tương quan chuỗi thời gian giữa 2 vector return.
     - Xử lý các trường hợp vector độ dài không đồng nhất hoặc chứa giá trị NaN / 0.
   - Thêm phương thức `check_signal_correlation(candidate_returns: List[float], memory: SignalCorrelationMemory, threshold: float = 0.65) -> CorrelationCheckResult`:
     - So sánh `candidate_returns` với tất cả các vector return trong `SignalCorrelationMemory`.
     - Nếu phát hiện bất kỳ Alpha nào trong memory có độ tương quan $> threshold$ (mặc định 0.65), trả về `is_decorrelated=False`, kèm `matched_alpha_id`, `correlation_score`, và lý do `SIGNAL_SELF_CORRELATION_EXCEEDED`.

3. **Tích hợp Offline Pre-flight Check vào PortfolioManager (`application/portfolio.py`):**
   - Cập nhật `PortfolioManager.evaluate_candidate_decorrelation(candidate, portfolio)`:
     - **Bước 1 (AST Fast Filter):** Kiểm tra AST Jaccard similarity. Nếu $> 0.85$, loại ngay lập tức.
     - **Bước 2 (Offline PnL Correlation Proxy):** Nếu candidate có dữ liệu vector returns từ local simulation / Brain extraction, gọi `check_signal_correlation` với ngưỡng $0.65$.
     - Chặn candidate ngay tại offline pre-flight trước khi gửi request Submit lên WorldQuant Server.

4. **Bổ sung Unit Tests (`tests/unit/test_signal_correlation_proxy.py`):**
   - Test 1: Cho 2 biểu thức AST khác nhau (`rank(close / open)` và `rank(close / ts_delay(close, 1))`) nhưng có vector returns tương quan 0.90 -> Hệ thống nhận diện và chặn thành công với lý do `SIGNAL_SELF_CORRELATION_EXCEEDED`.
   - Test 2: Cho 1 candidate có vector returns tương quan $0.35$ ($< 0.65$) với tập trong Memory -> Pass offline check.
   - Test 3: Đảm bảo khả năng xử lý vector chứa NaN hoặc độ dài khác nhau không gây crash.

### 3. Lệnh Kiểm Trả Độc Lập Sau Khi Hoàn Thành (Verification Commands)
Chạy chính xác các lệnh sau từ thư mục gốc repository:
```bash
uv run pytest tests/unit/test_signal_correlation_proxy.py -q
uv run pytest -q
uv run mypy src/brain_research
uv run ruff check src tests main.py
```
```
