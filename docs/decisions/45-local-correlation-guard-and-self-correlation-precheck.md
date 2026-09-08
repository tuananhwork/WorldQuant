# 45. Kích Hoạt Local Correlation Guard & Khắc Phục Lỗ Hổng Tiền Kiểm Self-Correlation

**Trạng thái:** ACCEPTED  
**Ngày cập nhật:** 2026-09-08  
**Tác giả:** Subagent  
**Mục tiêu:** Kích hoạt cơ chế tiền kiểm tương quan cục bộ (Local Correlation Guard), khắc phục các đoạn mã sơ khai (stub pass) trong so khớp AST với tập Alpha đã tương quan trong quá khứ, biến cảnh báo trùng lặp token trường thành chốt chặn cứng trước khi nộp, và nạp đầy đủ lịch sử Alpha đã nộp vào bộ nhớ tiền kiểm và portfolio promotion.

---

## 1. Bối cảnh & Vấn đề

Audit mã nguồn toàn diện cho thấy hệ thống có sẵn các thuật toán tính tương quan cấu trúc AST (`ASTDistanceCalculator`) và tương quan chuỗi PnL (`CorrelationEngine`, `LocalCorrelationProxy`, `PortfolioManager`), nhưng quá trình thực thi tự động (`autonomous.py`) gặp 4 lỗ hổng nghiêm trọng khiến Alpha vi phạm ngưỡng 0.70 self-correlation vẫn lọt qua:

1. **`ResearchMemory.is_known_correlated` bị stubbed**:
   - Ở nhánh so khớp phi-đẳng cấu (non-exact), mã nguồn chỉ thực hiện:
     ```python
     if max_corr >= threshold:
         pass
     return False, None, None
     ```
   - Hệ quả: Chỉ các biểu thức trùng khớp 100% fingerprint mới bị chặn. Các biến thể có độ tương đồng AST cao (>= 0.70) với Alpha đã bị WQ phạt 403 vẫn được cho phép đi tiếp.

2. **Chốt chặn `check_in_memory_decorrelation` trong `_browser_submit` không chặn nộp**:
   - Khi độ tương đồng Jaccard giữa các trường dữ liệu của candidate và tập Alpha đã nộp vượt ngưỡng (0.75), mã nguồn chỉ ghi `logger.warning` mà không dừng quy trình submit.

3. **`_promotion_agent` bỏ sót tập Alpha đã nộp trong cơ sở dữ liệu**:
   - Biến `existing_portfolio` chỉ được nạp từ `mem.experiments` của phiên chạy hiện tại (in-memory), hoàn toàn bỏ qua các Alpha đã nộp thành công lưu trong `SubmissionStore` / database.

4. **Lệch tên thuộc tính chuỗi lợi nhuận trong `get_signal_correlation_memory`**:
   - `SqlAlchemySubmissionStore` và `InMemorySubmissionStore` kiểm tra `rec.returns_series`, trong khi `SubmissionRecord` và bảng DB lưu trữ chuỗi thời gian dưới tên `pnl_series` (còn `returns` chỉ là số thực vô hướng).

---

## 2. Giải pháp Thực thi (Implementation Details)

### 2.1. `src/brain_research/domain/memory.py`
- Trong `ResearchMemory.is_known_correlated`:
  - Import hàm `compute_ast_similarity` từ `brain_research.domain.portfolio`.
  - Với mỗi bản ghi trong `self.known_correlations`, nếu có `expression`:
    - Tính `sim = compute_ast_similarity(expression, rec_expr)`.
    - Lấy `rec_corr = float(record.get("max_correlation") or record.get("correlation") or 1.0)`.
    - Nếu `sim >= threshold` và `rec_corr >= threshold`:
      - Trả về `True, rec_corr, corr_id` (ngăn chặn ngay lập tức ứng viên tương đồng cấu trúc AST với Alpha vi phạm).

### 2.2. `src/brain_research/graph/autonomous.py`
- Trong `_browser_submit`:
  - Đổi xử lý `if not decorr.passed:` thành chốt chặn dừng nộp:
    - Bắn sự kiện `SUBMISSION_PREFLIGHT_REJECTED` với `reason="CORRELATED_SUBMITTED_PORTFOLIO"`.
    - Đặt `output["status"] = RunStatus.FAILED.value` và kết thúc sớm (return output).
- Trong `_promotion_agent`:
  - Nhận tham số `submission_store: SubmissionStore | None = None`.
  - Truy vấn `submission_store.list_submitted()` để nạp toàn bộ biểu thức Alpha đã nộp vào `existing_portfolio`.
  - Đồng thời hydrate `portfolio_intelligence` từ `submission_store`.
- Trong `build_autonomous_graph`:
  - Truyền `store` vào `_promotion_agent(portfolio_intelligence, promotion_service, store)`.

### 2.3. `src/brain_research/persistence/submissions.py` & `src/brain_research/adapters/browser.py`
- Trong `get_signal_correlation_memory`:
  - Kiểm tra ưu tiên `hasattr(rec, "pnl_series") and rec.pnl_series`, nạp mảng PnL vào `SignalCorrelationMemory`.

---

## 3. Tiêu chí Chấp thuận (Acceptance Criteria)

1. `ResearchMemory.is_known_correlated` trả về `True, correlation, alpha_id` khi so sánh với một biểu thức có độ tương đồng AST >= 0.70.
2. `_browser_submit` phát sinh `SUBMISSION_PREFLIGHT_REJECTED` và trạng thái FAILED khi `check_in_memory_decorrelation` không đạt.
3. `_promotion_agent` kiểm tra novelty cấu trúc trên cả tập Alpha đã nộp từ trước.
4. `get_signal_correlation_memory` trích xuất đúng chuỗi `pnl_series`.
5. Bộ kiểm thử đơn vị nhanh (`uv run pytest tests/unit -m "not slow" -q`) chạy đạt 100%.
