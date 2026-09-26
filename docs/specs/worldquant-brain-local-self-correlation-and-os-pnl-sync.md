# Đặc tả Kỹ thuật: Bộ Tính Self-Correlation Cục Bộ và Đồng Bộ Chuỗi Lợi Nhuận Danh Mục OS

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-26  
**Tác giả / Agent:** Lead Quantitative Architect & Platform Safety Specialist  
**Mục tiêu:** Quy định kiến trúc kỹ thuật, lược đồ cơ sở dữ liệu, hợp đồng API, công thức toán học và luồng tích hợp LangGraph cho cơ chế kiểm tra Self-Correlation cục bộ dựa trên chuỗi lợi nhuận theo ngày (Daily PnL) của các Alpha đã nộp (OS) trên WorldQuant Brain.  
**Nguồn tham chiếu:**
- `docs/decisions/112-local-self-correlation-engine-and-os-portfolio-synchronization.md`
- Trace ID: `8dc623db84eca25c35834aea71d97968` (Run ID: `run-92a46214-d017-43e9-8620-6d137183f90c`)
- `src/brain_research/adapters/direct_api.py`
- `src/brain_research/application/evaluator.py`
- `src/brain_research/graph/nodes/decision_promotion.py`

---

## 1. Tổng quan Kiến trúc (Architectural Overview)

WorldQuant Brain áp dụng quy tắc kiểm tra nghiêm ngặt: Một Alpha chỉ được chấp nhận nộp sàn nếu có hệ số tương quan lợi nhuận $ho < 0.70$ so với tất cả các Alpha đã nộp trước đó của tác giả.

Để ngăn ngừa triệt để lỗi **HTTP 403 Forbidden** và không làm lãng phí hạn ngạch nộp sàn hàng ngày, hệ thống chuyển dịch toàn bộ trách nhiệm kiểm tra Self-Correlation về phía client (Local Engine) thông qua việc:
1. Đồng bộ và lưu trữ cục bộ chuỗi Daily PnL của toàn bộ các Alpha OS đã nộp.
2. Tải chuỗi Daily PnL của Candidate Alpha ngay sau khi mô phỏng IS đạt chuẩn.
3. Tính toán tương quan Pearson chuỗi thời gian căn chỉnh theo ngày giao dịch thực tế.
4. Chặn nộp tự động nếu $ho_{\max} \ge 0.70$ và tự động kích hoạt xoay chuyển Hypothesis nếu cùng một đề tài liên tục gặp bão hòa tương quan.

```
+-----------------------------------------------------------------------------------+
|                            WORLDQUANT BRAIN API                                    |
+-----------------------------------------------------------------------------------+
       ^                                                                ^
       | 1. GET /users/self/alphas?stage=OS                             | 3. GET /alphas/{cand_id}/
       |    GET /alphas/{os_id}/recordsets/daily-pnl                    |    recordsets/daily-pnl
       v                                                                v
+------------------------------------+               +------------------------------+
| Local OS Alpha Daily PnL Cache     |               | Candidate Alpha Daily PnL    |
| (SQLite: known_os_daily_pnl)       |               | (In-Memory Series)           |
+------------------------------------+               +------------------------------+
       \                                                             /
        \                                                           /
         v                                                         v
   +---------------------------------------------------------------------+
   |           LocalCorrelationProxy: Date-Aligned Pearson Correlation   |
   |              rho_max = max_{os in OS} |Pearson(cand_pnl, os_pnl)|   |
   +---------------------------------------------------------------------+
                                     |
               +---------------------+---------------------+
               |                                           |
       rho_max < 0.70                              rho_max >= 0.70
               |                                           |
               v                                           v
   +-----------------------+                   +------------------------------------+
   | PASS LOCAL PRE-CHECK  |                   | FAIL LOCAL SELF-CORRELATION        |
   | -> submit_preflight   |                   | -> Abort Submit (No POST /submit)  |
   | -> POST /submit       |                   | -> Record in known_correlations    |
   +-----------------------+                   | -> If failures >= 2: Rotate Hypo   |
                                               +------------------------------------+
```

---

## 2. Chi tiết Hợp đồng API WorldQuant Brain (API Contracts)

### 2.1. Lấy danh sách Alpha đã nộp (OS Stage)
- **Phương thức:** `GET`
- **Path:** `/users/self/alphas?stage=OS&limit=100&offset=0`
- **Headers:** Đầy đủ cookie xác thực từ `BrainAuthSession`.
- **Dữ liệu trích xuất:** Danh sách `id`, `name`, `dateSubmitted`, `settings`, `is.sharpe`, `is.fitness`.

### 2.2. Lấy chuỗi PnL từng ngày của Alpha (Daily PnL Recordset)
- **Phương thức:** `GET`
- **Path:** `/alphas/{alpha_id}/recordsets/daily-pnl`
- **Phản hồi mẫu:**
  ```json
  {
    "schema": {
      "name": "daily-pnl",
      "title": "Daily PnL",
      "properties": [
        {"name": "date", "title": "Date", "type": "date"},
        {"name": "pnl", "title": "PnL", "type": "amount"}
      ]
    },
    "records": [
      ["2019-01-02", -5173.0],
      ["2019-01-03", 46562.0],
      ["2019-01-04", 20320.0],
      ["2019-01-07", -42406.0],
      ["2019-01-08", 13931.0]
    ]
  }
  ```
- **Đặc tính kỹ thuật:**
  - Thời gian phản hồi: $pprox 100 - 250	ext{ ms}$.
  - Không tiêu tốn hạn ngạch Submission.
  - Áp dụng được cho cả Alpha đã nộp (OS) và Alpha vừa mô phỏng xong (IS).

---

## 3. Lược đồ Cơ sở Dữ liệu Cục bộ (Persistence Schema)

Bổ sung bảng `known_os_daily_pnl` trong cơ sở dữ liệu lưu trữ (`data/brain-research.db` và SQLite checkpoints):

```sql
CREATE TABLE IF NOT EXISTS known_os_daily_pnl (
    alpha_id VARCHAR(64) PRIMARY KEY,
    name VARCHAR(255),
    expression TEXT NOT NULL,
    date_submitted TIMESTAMP,
    region VARCHAR(32) DEFAULT 'USA',
    universe VARCHAR(32) DEFAULT 'TOP3000',
    sharpe FLOAT,
    fitness FLOAT,
    turnover FLOAT,
    returns FLOAT,
    daily_pnl_json TEXT NOT NULL, -- JSON format: {"2019-01-02": -5173.0, "2019-01-03": 46562.0, ...}
    trading_days_count INTEGER NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_os_pnl_date_submitted ON known_os_daily_pnl(date_submitted);
CREATE INDEX IF NOT EXISTS idx_os_pnl_region_universe ON known_os_daily_pnl(region, universe);
```

---

## 4. Công thức Toán học & Thuật toán Tính Tương quan (Mathematical Formulation)

### 4.1. Căn chỉnh ngày giao dịch (Trading Days Inner Join)
Giả sử Candidate Alpha $X$ có tập ngày giao dịch $T_X = \{d_{X,1}, d_{X,2}, \dots, d_{X,M}\}$ và Alpha OS $Y$ có tập ngày $T_Y = \{d_{Y,1}, d_{Y,2}, \dots, d_{Y,K}\}$.
Tập ngày giao dịch chung:
$$T = T_X \cap T_Y = \{t_1, t_2, \dots, t_N\}$$
Yêu cầu an toàn thống kê: $N \ge 252$ ngày (tương đương 1 năm giao dịch).

### 4.2. Hệ số tương quan Pearson
Chuỗi lợi nhuận theo ngày tương ứng trên tập ngày chung:
$$x = [X(t_1), X(t_2), \dots, X(t_N)]$$
$$y = [Y(t_1), Y(t_2), \dots, Y(t_N)]$$

Giá trị trung bình mẫu:
$$ar{x} = rac{1}{N} \sum_{i=1}^N x_i, \quad ar{y} = rac{1}{N} \sum_{i=1}^N y_i$$

Phương sai mẫu:
$$\sigma_x^2 = \sum_{i=1}^N (x_i - ar{x})^2, \quad \sigma_y^2 = \sum_{i=1}^N (y_i - ar{y})^2$$

Nếu $\sigma_x^2 = 0$ hoặc $\sigma_y^2 = 0$, định nghĩa $ho(x, y) = 0.0$.
Ngược lại:
$$ho(x, y) = rac{\sum_{i=1}^N (x_i - ar{x})(y_i - ar{y})}{\sqrt{\sigma_x^2 \cdot \sigma_y^2}}$$

### 4.3. Chỉ số tương quan tối đa với Danh mục (Portfolio Maximum Correlation)
Với tập hợp danh mục $M$ Alphas OS trong tài khoản $\mathcal{P}_{	ext{OS}} = \{Y_1, Y_2, \dots, Y_M\}$:
$$ho_{\max}(X) = \max_{j=1}^M |ho(X, Y_j)|$$
$$	ext{Correlated Alpha ID} = rg\max_{j=1}^M |ho(X, Y_j)|$$

---

## 5. Tích hợp Luồng LangGraph & State Machine

### 5.1. Vị trí Gating trong Luồng
1. **Sau node `evaluate` / `robustness_agent`**:
   - Khi Alpha đạt trạng thái `EVALUATION_PASSED` và `qualified_for_promotion`.
2. **Tại `submit_preflight` & `browser_submit`**:
   - Gọi `adapter.check_candidate_decorrelation(candidate_alpha_id, threshold=0.70)`.
   - Nếu $ho_{\max} \ge 0.70$:
     - Ghi nhận `AuditDecision`: `SUBMISSION_BLOCKED: LOCAL_SELF_CORRELATION_FAIL`.
     - Cập nhật thông tin vào `known_correlations` trong `GraphState`.
     - Chuyển `candidate_readiness.eligible_for_submit = False`.
     - Dừng luồng nộp sàn mà **hoàn toàn không kích hoạt lệnh `POST /submit`**.

### 5.2. Chính sách Xoay chuyển Đề tài Nghiên cứu (Hypothesis Fast-Rotation Policy)
```python
def check_hypothesis_correlation_saturation(
    hypothesis_id: str,
    recent_experiments: list[CandidateExperiment],
    max_correlated_failures_allowed: int = 2,
) -> bool:
    """Kiểm tra xem một Hypothesis có đang bị bão hòa tương quan với danh mục OS hay không."""
    corr_failures = [
        exp for exp in recent_experiments
        if exp.candidate.hypothesis_id == hypothesis_id
        and any("SELF_CORRELATION" in r or "CORRELATED" in r for r in (exp.rejection_reasons or []))
    ]
    return len(corr_failures) >= max_correlated_failures_allowed
```
Khi hàm trả về `True`:
- `research_manager` gắn cờ `hypothesis.status = SATURATED_IN_PORTFOLIO`.
- Xóa toàn bộ hàng đợi candidate của Hypothesis đó.
- Lập tức kích hoạt `research_agent` sinh Hypothesis mới thuộc lĩnh vực trực giao.

---

## 6. Kế hoạch Kiểm chứng & Đo lường (Verification & Testing Plan)

1. **Unit Test cho `LocalCorrelationProxy`**:
   - Test căn chỉnh ngày khi 2 chuỗi PnL có các ngày lệch nhau.
   - Test trường hợp một chuỗi có phương sai bằng 0 (hằng số PnL).
   - Test với dữ liệu thực nghiệm: Alpha `omLJz21b` so với `Wj723qRZ` cho ra $ho pprox 0.838 - 0.857 > 0.70$ (Fail).
2. **Integration Test cho `BrainDirectApiAdapter.sync_os_daily_pnl`**:
   - Mock API endpoint `/users/self/alphas?stage=OS` và `/alphas/{id}/recordsets/daily-pnl`.
   - Kiểm tra khả năng lưu trữ vào SQLite và truy xuất cache khi không có mạng.
3. **End-to-End Safety Gate Test**:
   - Chạy kịch bản Candidate Alpha có tương quan 0.85 với Alpha OS.
   - Khẳng định 100% không phát sinh network call đến `POST /alphas/{id}/submit`.
