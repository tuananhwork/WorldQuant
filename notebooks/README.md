# 📊 Research Database Analytics & Notebooks

Thư mục chứa các Jupyter Notebook phục vụ phân tích dữ liệu (EDA), đánh giá hiệu năng pipeline nghiên cứu alpha, và trực quan hóa cơ sở dữ liệu của dự án WorldQuant Brain Autonomous Research.

---

## 📁 Danh sách Notebooks

### 1. `01_database_eda_and_visualization.ipynb`
- **Mục tiêu**: Phân tích toàn diện cơ sở dữ liệu (`data/brain-research.db`, `data/checkpoints.sqlite`, `data/research_cache.sqlite`).
- **Nội dung phân tích & Trực quan hóa**:
  1. **Tổng quan Cấu trúc & Bảng DB**: Thống kê số lượng bản ghi và schema trên toàn bộ 18 bảng.
  2. **Alpha Research Conversion Funnel**: Phễu chuyển đổi từ giả thuyết nghiên cứu (614) ➔ Alpha candidates (3,362) ➔ Backtest mô phỏng (3,719) ➔ Alpha đạt chuẩn chính sách (50) ➔ Nộp thành công trên nền tảng (8).
  3. **Phân phối Chỉ số Mô phỏng (Full-Spectrum Metrics)**: Phân phối đa chiều của Sharpe, Fitness, Returns, Turnover, Drawdown, Margin.
  4. **Phân tích Nguyên nhân Thất bại (Policy Gating & Failure Modes)**: Thống kê và trực quan hóa các rào cản chính (`LOW_FITNESS`, `LOW_SHARPE`, `CONCENTRATED_WEIGHT`, `LOW_SUB_UNIVERSE_SHARPE`).
  5. **Hiệu năng theo Nhóm Nhân tố (Factor Families)**: So sánh Sharpe/Fitness giữa `MACRO_CROSS_ASSET`, `PRICE_MOMENTUM_REVERSAL`, `QUALITY_PROFITABILITY`, `VOLUME_LIQUIDITY`, v.v.
  6. **Telemetry Điều phối LangGraph Agent**: Đếm tần suất thực thi của các node trong đồ thị LangGraph và sự kiện kiểm toán (`audit_events`).
  7. **Theo dõi Danh mục Ngoài Mẫu (Out-of-Sample OS Tracking)**: Đường cong PnL tích lũy của 92 Alpha được phê duyệt qua 1,236 ngày giao dịch.
  8. **LangGraph Durable Checkpoints**: Thống kê checkpoints và kênh trạng thái (channels) từ `data/checkpoints.sqlite`.

---

## 🚀 Hướng dẫn Chạy Notebook

Khởi chạy Jupyter Lab hoặc Notebook thông qua môi trường `uv`:

```bash
# Khởi chạy Jupyter Lab
uv run jupyter lab

# Hoặc thực thi lại toàn bộ notebook và lưu kết quả:
uv run jupyter nbconvert --to notebook --execute notebooks/01_database_eda_and_visualization.ipynb --inplace
```
