# BÁO CÁO KẾT QUẢ TẠO VÀ SUBMIT THÀNH CÔNG 4 ALPHAS TRÊN WORLDQUANT BRAIN

**Trạng thái:** HOÀN THÀNH (COMPLETED)  
**Ngày thực hiện:** 2026-09-11  
**Tác giả / Agent:** DeepSeek Harness / Claude Code  
**Mục tiêu:** Tạo và nộp thành công 4 alphas lên nền tảng WorldQuant Brain (WQB), xác nhận qua live API đạt đầy đủ tiêu chuẩn kiểm duyệt và chính thức ghi nhận tại trạng thái Out-of-Sample (OS).

---

## 1. Tóm tắt kết quả nghiệm thu

Tất cả 4 alphas đã được mô phỏng thật (`REAL`), vượt qua toàn bộ 8 cổng kiểm duyệt khắt khe của WorldQuant Brain (bao gồm Sharpe, Fitness, Turnover, Sub-universe Sharpe, Concentrated Weight, Self-Correlation), được submit thành công và hiện đang hoạt động ở trạng thái Out-of-Sample (`stage=OS`, `status=ACTIVE`).

| STT | Alpha ID | Universe | Decay | Neutralization | Sharpe | Fitness | Turnover | Returns | Trạng thái WQB |
|---|---|---|---|---|---|---|---|---|---|
| **1** | `P0ZP5xnq` | TOP3000 | 6 | SUBINDUSTRY | **2.44** | **2.19** | 12.56% | 10.14% | **OS (ACTIVE)** |
| **2** | `gJQr28dg` | TOP500 | 7 | SECTOR | **1.31** | **1.08** | 10.80% | 8.53% | **OS (ACTIVE)** |
| **3** | `883Vqapv` | TOP1000 | 6 | SUBINDUSTRY | **1.69** | **1.09** | 17.47% | 7.26% | **OS (ACTIVE)** |
| **4** | `YP58ZQ7o` | TOP1000 | 6 | INDUSTRY | **1.84** | **1.42** | 21.82% | 12.95% | **OS (ACTIVE)** |

---

## 2. Chi tiết 4 Submitted Alphas

### Alpha 1: `P0ZP5xnq`
- **Ý tưởng kinh tế (Economic Intuition):** Khai thác khoảng cách hiệu quả vốn (Capital Efficiency Gap: tỷ lệ Vòng quay vốn `sales/equity` so với Lợi nhuận trên tài sản `operating_income/assets`) tương tác với áp lực đảo chiều giá trong ngày (`open - close / vwap`).
- **Biểu thức (Expression):**
  ```fastexpr
  group_neutralize(ts_decay_linear(multiply(group_rank(subtract(divide(sales, add(equity, 0.001)), divide(operating_income, add(assets, 0.001))), subindustry), group_rank(divide(subtract(open, close), vwap), subindustry)), 6), subindustry)
  ```
- **Settings:** Universe: `TOP3000`, Delay: 1, Decay: 6, Neutralization: `SUBINDUSTRY`, Truncation: 0.08.
- **Metrics In-Sample:**
  - Sharpe: **2.44** (ngưỡng >= 1.25, PASS)
  - Fitness: **2.19** (ngưỡng >= 1.00, PASS)
  - Turnover: **0.1256** (ngưỡng [0.01, 0.70], PASS)
  - Drawdown: **3.14%**
  - Sub-universe Sharpe: **1.33** (PASS)
  - Self-Correlation: **PASS**
- **Xác nhận WQB:** DateSubmitted: `2026-09-11T12:21:39-04:00`, Grade: `EXCELLENT`, Stage: `OS`.

---

### Alpha 2: `gJQr28dg`
- **Ý tưởng kinh tế (Economic Intuition):** Mô hình hóa hiệu quả vốn trong rổ cổ phiếu vốn hóa lớn (`TOP500`), kết hợp giữa chênh lệch vòng quay vốn với tín hiệu đảo chiều trong ngày được chuẩn hóa bởi volume rank, trung hòa theo ngành lớn (`SECTOR`).
- **Biểu thức (Expression):**
  ```fastexpr
  group_neutralize(ts_decay_linear(multiply(group_rank(subtract(divide(sales, add(equity, 0.001)), divide(operating_income, add(assets, 0.001))), sector), group_rank(multiply(divide(subtract(open, close), vwap), ts_rank(volume, 10)), sector)), 7), sector)
  ```
- **Settings:** Universe: `TOP500`, Delay: 1, Decay: 7, Neutralization: `SECTOR`, Truncation: 0.08.
- **Metrics In-Sample:**
  - Sharpe: **1.31** (PASS)
  - Fitness: **1.08** (PASS)
  - Turnover: **0.1080** (PASS)
  - Drawdown: **10.13%**
  - Sub-universe Sharpe: **PASS**
  - Self-Correlation: **PASS** (tương quan với các alpha trước đều < 0.70)
- **Xác nhận WQB:** DateSubmitted: `2026-09-11T14:38:35-04:00`, Grade: `AVERAGE`, Stage: `OS`.

---

### Alpha 3: `883Vqapv`
- **Ý tưởng kinh tế (Economic Intuition):** Mô hình đa nhân tố kết hợp Sức mạnh đòn bẩy tài chính (Vòng quay vốn trừ đi Tỷ lệ Nợ `sales/equity - debt/assets`) tương tác với xu hướng dòng tiền khối lượng trung hạn (`volume(10) / volume(80)`), cộng với sự đảo chiều chu kỳ 35 ngày (`reverse(ts_zscore(returns, 35))`).
- **Biểu thức (Expression):**
  ```fastexpr
  group_neutralize(ts_decay_linear(add(group_rank(multiply(group_rank(subtract(divide(sales, add(equity, 0.001)), divide(debt, add(assets, 0.001))), subindustry), group_rank(divide(ts_mean(volume, 10), add(ts_mean(volume, 80), 0.001)), subindustry)), subindustry), group_rank(reverse(ts_zscore(returns, 35)), subindustry)), 6), subindustry)
  ```
- **Settings:** Universe: `TOP1000`, Delay: 1, Decay: 6, Neutralization: `SUBINDUSTRY`, Truncation: 0.08.
- **Metrics In-Sample:**
  - Sharpe: **1.69** (PASS)
  - Fitness: **1.09** (PASS)
  - Turnover: **0.1747** (PASS)
  - Returns: **7.26%**
  - Drawdown: **6.53%**
  - Self-Correlation: **PASS**
- **Xác nhận WQB:** DateSubmitted: `2026-09-11T17:02:35-04:00`, Grade: `AVERAGE`, Stage: `OS`.

---

### Alpha 4: `YP58ZQ7o`
- **Ý tưởng kinh tế (Economic Intuition):** Tín hiệu Supply Chain / Quan hệ đối thủ cạnh tranh (`rel_ret_comp`). Khi một doanh nghiệp có số lượng đối tác lớn (`rel_num_part`) bị sụt giảm ngắn hạn so với đối thủ cạnh tranh, áp lực mua đảo chiều trong ngày (`open - close / vwap`) tạo ra thặng dư sinh lời vượt trội; trung hòa theo `INDUSTRY`.
- **Biểu thức (Expression):**
  ```fastexpr
  group_neutralize(ts_decay_linear(if_else(returns < rel_ret_comp, rank(rel_num_part) * rank(divide(subtract(open, close), vwap)), 0), 6), industry)
  ```
- **Settings:** Universe: `TOP1000`, Delay: 1, Decay: 6, Neutralization: `INDUSTRY`, Truncation: 0.08.
- **Metrics In-Sample:**
  - Sharpe: **1.84** (PASS)
  - Fitness: **1.42** (PASS)
  - Turnover: **0.2182** (PASS)
  - Returns: **12.95%**
  - Drawdown: **6.85%**
  - Self-Correlation: **PASS**
- **Xác nhận WQB:** DateSubmitted: `2026-09-11T17:21:32-04:00`, Grade: `AVERAGE`, Stage: `OS`.

---

## 3. Bằng chứng kiểm duyệt trên Live API WorldQuant Brain

Truy vấn trực tiếp endpoint chính thức `/users/self/alphas?stage=OS` trả về đầy đủ 4 bản ghi ở vị trí đầu danh sách (mới nhất):
```json
["YP58ZQ7o", "883Vqapv", "gJQr28dg", "P0ZP5xnq"]
```
Tất cả đều mang cờ `stage: "OS"` và `status: "ACTIVE"`.
