# Đặc tả Kỹ thuật — Làm giàu Kho Trường Dữ liệu (Options/IV) và Đa dạng hóa Toán tử FASTEXPR Chuẩn mực

**Trạng thái:** DRAFT — Chờ triển khai  
**Ngày cập nhật:** 2026-09-06  
**Mục tiêu:** Định nghĩa hợp đồng dữ liệu cho nhóm trường Options / Implied Volatility, chuẩn hóa quy tắc ghép cặp chéo đa trường phái dữ liệu (Cross-Dataset Pairing Guidance), và chuẩn hóa cú pháp toán tử bậc cao (Statistical Moments, Time Series Residuals, Non-linear Transformations) tuân thủ nguyên tắc Expression-Neutrality.  
**Nguồn tham chiếu:**
- Báo cáo Audit Nhận định Vấn đề 5
- Quyết định kiến trúc `docs/decisions/worldquant-brain-operator-debiasing-and-diversity.md`
- Quyết định kiến trúc `docs/decisions/worldquant-brain-data-field-enrichment-and-operator-diversity.md`
- Đặc tả kỹ thuật `docs/specs/worldquant-brain-expression-neutral-generation.md`
- Mã nguồn `src/brain_research/domain/catalog_data.py`, `alpha_agent.py`, `generation.py`

**Assumption:**
1. WorldQuant BRAIN cung cấp dữ liệu Options/Implied Volatility dưới dạng ma trận scalar (daily matrix) cho cổ phiếu thị trường Mỹ (Region USA, Equity).
2. Các toán tử `ts_regression`, `ts_skewness`, `ts_kurtosis`, `trade_when`, `signed_power`, `bucket` đã có sẵn trong nền tảng WorldQuant FASTEXPR nhưng yêu cầu đúng số lượng tham số (arity) và định dạng trường đầu vào.
3. Không ép buộc danh sách tên Archetype cố định vào Prompt để tránh tái phát lỗi Prompt Bias B-02.

**Câu hỏi mở:** Tỷ lệ phân bổ tối ưu giữa trường Price/Volume và trường Non-Price khi kích thước prompt bị giới hạn (`max_fields = 60`).  
**Người/agent tạo:** Architect Agent & Claude Code  
**Change log:** 2026-09-06 — Khởi tạo đặc tả kỹ thuật làm giàu trường dữ liệu và đa dạng hóa toán tử.

---

## 1. Mở rộng Data Catalog với Nhóm Options & Implied Volatility

### 1.1. Bổ sung DatasetCategory.OPTIONS
Trong `src/brain_research/domain/catalog_data.py`, bổ sung enum:
```python
class DatasetCategory(str, Enum):
    # ... existing categories
    OPTIONS = "OPTIONS"
```

### 1.2. Danh mục Trường Dữ liệu Mới (Options Fields Contract)
Bổ sung 6 trường dữ liệu chuẩn vào `BRAIN_FIELDS_CATALOG`:

| Tên trường (field_name) | Category | Kiểu dữ liệu | Unit | Mô tả | Toán tử đề xuất |
|---|---|---|---|---|---|
| `iv_skew` | `OPTIONS` | `matrix` | `dimensionless` | Implied volatility 30d skew (Put IV - Call IV) | `ts_mean`, `ts_zscore`, `group_rank` |
| `implied_volatility_call_30` | `OPTIONS` | `matrix` | `dimensionless` | 30-day at-the-money call implied volatility | `ts_rank`, `ts_delta`, `group_zscore` |
| `implied_volatility_put_30` | `OPTIONS` | `matrix` | `dimensionless` | 30-day at-the-money put implied volatility | `ts_rank`, `ts_delta`, `group_zscore` |
| `call_breakeven` | `OPTIONS` | `matrix` | `price` | Breakeven price for 30d ATM call options | `divide`, `subtract`, `ts_mean` |
| `put_call_ratio` | `OPTIONS` | `matrix` | `dimensionless` | Daily trading volume ratio of Put over Call | `ts_zscore`, `ts_rank`, `group_rank` |
| `option_volume` | `OPTIONS` | `matrix` | `volume` | Total options contract trading volume | `divide`, `ts_mean`, `ts_decay_linear` |

### 1.3. Cập nhật Extended Fields & Core Prompt Fields
- Thêm toàn bộ 6 trường trên vào `EXTENDED_DATASET_FIELDS` trong `src/brain_research/agents/alpha_agent.py`.
- Thêm toàn bộ 6 trường trên vào `CORE_PROMPT_FIELDS` trong `src/brain_research/application/generation.py`.
- Đảm bảo `_select_prompt_fields()` hỗ trợ phân nhóm `options` đồng đều trong vòng lặp round-robin theo category order.

---

## 2. Chuẩn hóa Cú pháp Toán tử Bậc cao và Phòng ngừa Lỗi FASTEXPR

Nhằm khắc phục hiện tượng LLM sinh biểu thức sai cú pháp (như ví dụ `ts_regression(returns, mkt_returns, 60)` hoặc thiếu đối số trong `trade_when`), đặc tả chuẩn hóa chữ ký và quy tắc biên dịch như sau:

### 2.1. Toán tử Hồi quy Chuỗi thời gian: `ts_regression`
- **WorldQuant FASTEXPR Signature:** `ts_regression(y, x, d, lag=0)` (3 đến 4 tham số).
- **Quy tắc đầu vào:**
  - $y$: Biến phụ thuộc (ma trận chuỗi thời gian, ví dụ `returns`).
  - $x$: Biến độc lập (ma trận chuỗi thời gian). **LƯU Ý:** Không có trường `mkt_returns` trên WorldQuant Brain. Nếu muốn hồi quy theo thị trường, $x$ phải là biểu thức hợp lệ: `group_mean(returns, 1, market)` hoặc `adv20`.
  - $d$: Cửa sổ quan sát (số nguyên dương $ge 5$, ví dụ 20, 60).
  - $lag$: Độ trễ (mặc định 0).
- **Mẫu chuẩn:** `ts_regression(returns, group_mean(returns, 1, market), 60, 0)` hoặc `ts_regression(returns, adv20, 20, 0)`.

### 2.2. Toán tử Điều kiện & Khớp lệnh: `trade_when`
- **WorldQuant FASTEXPR Signature:** `trade_when(x, y, z)` (3 đến 4 tham số).
- **Quy tắc đầu vào:**
  - $x$: Điều kiện mở vị thế (boolean matrix, ví dụ `greater(volume, adv20)`).
  - $y$: Giá trị tín hiệu / Alpha position (ma trận scalar, ví dụ `subtract(close, vwap)`).
  - $z$: Điều kiện thoát vị thế (boolean matrix hoặc -1 nếu giữ nguyên theo chu kỳ).
- **Mẫu chuẩn:** `trade_when(greater(volume, adv20), group_rank(returns), -1)`.

### 2.3. Toán tử Thống kê Bậc cao: `ts_skewness` & `ts_kurtosis`
- **Signatures:** `ts_skewness(x, d)`, `ts_kurtosis(x, d)`.
- **Quy tắc đầu vào:** $x$ là ma trận biến thiên (thường là `returns` hoặc `volume`), $d$ là lookback window $ge 10$ ngày (để đảm bảo bậc tự do thống kê).
- **Mẫu chuẩn:** `group_rank(ts_skewness(returns, 60))`.

### 2.4. Toán tử Biến đổi Phi tuyến: `signed_power` & `bucket`
- **Signatures:**
  - `signed_power(x, exp)`: $exp$ là số thực dương (thường là 0.5 hoặc 2.0). Bảo toàn dấu của $x$.
  - `bucket(x, buckets)`: Phân chia biến liên tục thành $N$ khoảng rời rạc (ví dụ 5, 10).
- **Mẫu chuẩn:** `signed_power(group_rank(iv_skew), 0.5)`, `bucket(group_rank(returns), 10)`.

---

## 3. Cơ chế Khám phá Đa Dạng Hóa (Expression-Neutral & Cross-Dataset Guidance)

### 3.1. Hướng dẫn Phối hợp Chéo Dataset (Cross-Dataset Pairing Guidance)
Trong System Prompt (`src/brain_research/application/generation.py`), thay vì ép buộc danh sách 4 archetype cứng (vi phạm nguyên tắc de-biasing), bổ sung hướng dẫn ghép cặp đa lĩnh vực:
```text
CROSS-DATASET EXPLORATION GUIDANCE:
Combine alternative data fields (Analyst Estimates, News Sentiment, Short Interest, Options/IV) with price/volume technical drivers.
Aim for cross-sectional signals that derive predictive power from fundamental revisions, sentiment shifts, or volatility anomalies, rather than pure price momentum alone.
```

### 3.2. Đo lường Đa dạng Hóa sau khi Sinh (`assess_expression_diversity`)
Cập nhật `assess_expression_diversity()` trong `alpha_agent.py` để trả về các chỉ số giám sát chi tiết:
- `field_coverage_ratio`: Tỷ lệ biểu thức sử dụng trường dữ liệu phi giá (Non-Price).
- `category_count`: Số lượng danh mục dữ liệu khác nhau xuất hiện trong batch.
- `structural_diversity`: Tỷ lệ các cấu trúc AST độc nhất (phân biệt giữa Logic, Moments, Residuals, Transforms, và Linear Smoothing).

---

## 4. Acceptance Criteria (Tiêu chí Nghiệm thu)

1. **Catalog Integrity:**
   - `DatasetCategory.OPTIONS` tồn tại và chứa đầy đủ 6 trường dữ liệu mới.
   - `default_catalog()` nạp thành công 6 trường Options và validate hợp lệ biểu thức chứa các trường này qua `ExpressionCompiler`.
2. **Prompt Stratification:**
   - `_select_prompt_fields()` tự động chọn và đưa ít nhất 1-2 trường Options vào danh sách `Allowed fields` khi chạy trong phiên nghiên cứu.
3. **FASTEXPR Syntax Validity:**
   - Cú pháp `ts_regression` có đủ tối thiểu 3 đối số, không chứa token không xác định như `mkt_returns`.
   - Cú pháp `trade_when` có đủ 3 đối số.
4. **De-biasing Compliance:**
   - Prompt không chứa câu lệnh bắt buộc danh sách archetype cố định.
   - Mọi unit test kiểm tra prompt neutrality tiếp tục PASS 100%.
