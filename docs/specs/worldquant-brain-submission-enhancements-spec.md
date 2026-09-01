# Đặc Tả Kỹ Thuật: Nâng Cấp Tự Động Submit 2-Bước & Xử Lý Tương Quan Alpha (Submission & Decorrelation Enhancements Spec)

**Plan tham chiếu:** [`docs/plans/prompt-implement-submission-enhancements.md`](../plans/prompt-implement-submission-enhancements.md)  
**Trạng thái:** READY_FOR_IMPLEMENTATION  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-08-31  
**Tác giả:** DeepSeek Harness / Autonomous Quant Agent  
**Change log:** 2026-08-31 — Khởi tạo đặc tả kỹ thuật chi tiết nâng cấp quy trình Submit 2-Bước, gia hạn Auth Session, phân loại yếu tố tài chính (Factor Taxonomy) và đồng bộ SQLite Persistence.

---

## 1. Phạm Vi & Hợp Đồng Kỹ Thuật (Scope & Technical Contracts)

Tài liệu này quy định 4 hạng mục nâng cấp mã nguồn cốt lõi trong hệ thống `brain_research` nhằm tự động hóa 100% quy trình submit Alpha lên Out-of-Sample (OS) mà không cần can thiệp thủ công:

1. **Nâng cấp `BrainDirectApiAdapter.submit()`**: Quản lý quy trình Submit 2-step (kích hoạt kiểm tra server -> chờ 30 giây -> submit bước 2) kèm cơ chế chủ động khôi phục phiên Auth HTTP 403.
2. **Bộ phản hồi Tương quan (`CorrelationFeedbackParser` & Adaptive Sweeping)**: Trích xuất các Alpha OS bị đụng độ tương quan và hệ số tương quan từ response WQ Submit (khi gặp `SELF_CORRELATION: FAIL`), chủ động điều chỉnh `decay` và `neutralization`.
3. **Phân loại nhóm Yếu tố Tài chính (`FundamentalFactorTaxonomy`) trong `AlphaAgent`**: Ép buộc đa dạng hóa giữa các họ biến đòn bẩy, dòng tiền, hiệu quả vận hành và tài sản để tránh đụng độ portfolio OS.
4. **Chuẩn hóa SQLite Persistence (`submission_operations`)**: Lưu trữ và truy vấn đầy đủ các bản ghi submit bao gồm `alpha_id`, `stage`, `date_submitted`, `sharpe`, `fitness`, `turnover`, `returns` vào SQLite DB.

---

## 2. Đặc Tả Chi Tiết Từng Module

### 2.1. Module 1: Submit 2-Step & Auth Expiry Renewal

* **Tệp chỉnh sửa**: `src/brain_research/adapters/direct_api.py`
* **Mục tiêu**:
  * Đảm bảo hàm `submit(request)` thực hiện đủ 2 bước POST lên `/alphas/{alpha_id}/submit`.
  * Bước 1: POST payload rỗng `{}` -> Nhận response khởi tạo kiểm tra (trả về trạng thái IS/checks).
  * Chờ 30 giây (WQ server thực hiện tính toán `SELF_CORRELATION`).
  * Chủ động gia hạn cookie session thông qua `self._client()` hoặc refresh auth nếu nhận HTTP 403.
  * Bước 2: POST lại payload rỗng `{}` lần 2 để hoàn tất xác nhận chuyển Alpha lên giai đoạn `OS`.
  * Reconcile chi tiết qua `GET /alphas/{alpha_id}` và trả về `SubmissionRecord` chuẩn trạng thái `SUCCEEDED` / `FAILED`.

```python
# Contract mẫu cho submit() nâng cấp
def submit(self, request: SubmissionRequest) -> SubmissionRecord:
    ...
    # Bước 1: Request submit ban đầu
    resp1 = self._api_post(client_ctx, f"/alphas/{request.alpha_id}/submit", {})
    
    # Bước 2: Chờ 30s tính toán correlation
    time.sleep(30)
    
    # Bước 3: Renew auth client & gửi Submit bước 2
    with self._client() as refreshed_client:
        resp2 = self._api_post(refreshed_client, f"/alphas/{request.alpha_id}/submit", {})
        reconciled = self._fetch_alpha_details(refreshed_client, request.alpha_id)
        
        # Xác minh stage == 'OS' hoặc dateSubmitted is not None
        ...
```

---

### 2.2. Module 2: Bóc Tách Phản Hồi Tương Quan & Sweeping

* **Tệp chỉnh sửa**: `src/brain_research/adapters/direct_api.py` & `src/brain_research/domain/models.py`
* **Data Model**:
  ```python
  @dataclass(frozen=True)
  class CorrelationFeedback:
      alpha_id: str
      max_correlation: float
      correlated_alpha_ids: List[str]
      raw_json: dict
  ```
* **Luồng xử lý**:
  * Khi `resp.status_code == 403` hoặc `SELF_CORRELATION` trả về `result == "FAIL"`, bóc tách danh sách các Alpha ID bị trùng từ `selfCorrelated.records`.
  * Nếu một Alpha bị trượt do `SELF_CORRELATION` nhưng thỏa mãn tiêu chuẩn IS (Sharpe ≥ 1.25, Fitness ≥ 1.0), hệ thống đưa candidate này vào cơ chế **Adaptive Sweeping**:
    * Thử nghiệm gia tăng mốc `decay` (ví dụ: `5` -> `15` -> `35`).
    * Chuyển đổi neutralization (ví dụ: `SUBINDUSTRY` -> `INDUSTRY` hoặc ngược lại).

---

### 2.3. Module 3: Phân Loại Factor Taxonomy Trong Generator

* **Tệp chỉnh sửa**: `src/brain_research/agents/alpha_generation.py` (hoặc module sinh alpha tương ứng)
* **Quy định Taxonomy**:
  ```python
  FUNDAMENTAL_TAXONOMY = {
      "leverage_assets": ["divide(liabilities, assets)", "divide(working_capital, assets)", "divide(retained_earnings, assets)"],
      "cashflow_profit": ["divide(capex, equity)", "divide(cashflow_op, assets)", "divide(ebitda, assets)", "divide(gross_profit, assets)"],
      "efficiency_turnover": ["divide(inventory, equity)", "divide(sales, assets)", "divide(sales, liabilities)"],
  }
  ```
* **Quy tắc sinh Alpha**:
  * Generator bắt buộc phải chọn đại diện luân phiên từ cả 3 nhóm tài chính trên thay vì lặp lại cùng một mẫu số (chẳng hạn như `/ cap` hoặc `/ equity`).
  * Kết hợp với tín hiệu giá phân tán ngắn hạn (ví dụ: `divide(subtract(open, close), add(subtract(high, low), 0.001))`).

---

### 2.4. Module 4: SQLite Database Persistence & Schema

* **Tệp chỉnh sửa**: `src/brain_research/adapters/db.py` (hoặc repository lưu trữ SQLite của dự án)
* **Cấu trúc bảng `submission_operations`**:
  Đảm bảo các bản ghi Submit lưu trữ đầy đủ các cột:
  * `operation_key` (TEXT PRIMARY KEY)
  * `alpha_id` (TEXT)
  * `status` (TEXT: SUCCEEDED, FAILED, BLOCKED)
  * `stage` (TEXT: IS, OS)
  * `date_submitted` (TEXT / DATETIME)
  * `sharpe` (REAL)
  * `fitness` (REAL)
  * `turnover` (REAL)
  * `returns` (REAL)
  * `expression` (TEXT)
  * `created_at` (DATETIME)

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **Test Submit 2-Step**: `pytest` kiểm tra mock request submit 2 bước thành công và có retry gia hạn cookie khi gặp 403.
2. **Test Parsed Correlation**: Hàm bóc tách log lỗi 403 trích xuất được hệ số correlation và danh sách Alpha ID trùng.
3. **Test Generator Diversity**: Hàm generator tạo ra các candidates trải rộng trên 3 nhóm trong `FUNDAMENTAL_TAXONOMY`.
4. **Test Clean Execution**: Tất cả kiểm tra chất lượng code (`uv run pytest -q`, `uv run ruff check src tests main.py`, `uv run python -m compileall -q src tests main.py`) đều xanh (PASS).