# Kế Hoạch & Prompt Triển Khai: Quantitative Feature Importance & Alpha Sub-Component Diagnosis

**PRD/Spec tham chiếu:** [`docs/prds/worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md), [`docs/reports/worldquant-brain-simulation-failure-analysis.md`](../reports/worldquant-brain-simulation-failure-analysis.md)  
**Trạng thái:** READY_FOR_IMPLEMENTATION  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-08-27  
**Mục tiêu (Target):** Xây dựng module chẩn đoán định lượng sâu (Quantitative Feature Importance & Sub-component Diagnosis), bóc tách từng thành phần con và trường dữ liệu trong biểu thức Alpha để xác định chính xác đâu là nguồn sinh lợi nhuận (Signal driver) và đâu là thành phần gây nhiễu (Noise generator), chấm dứt việc LLM phải "đoán mò định tính" khi phân tích thất bại.  
**Assumptions:** Kết quả simulation từ WorldQuant BRAIN cung cấp chuỗi PnL theo năm/tháng, drawdown curve, turnover, correlation matrix; hoặc hệ thống có thể chạy ablation test (bóc tách từng phần) trên sub-expressions.  
**Câu hỏi mở:** Có nên thực hiện ablation test bằng cách giả lập simulation cho từng vế con của biểu thức khi gặp alpha phức tạp không?  
**Tác giả:** AI Architecture Agent  
**Change log:** 2026-08-27 — Khởi tạo task specification chi tiết để bàn giao agent triển khai độc lập.

---

## 📌 Hướng Dẫn & Prompt Cho Agent Lập Trình (Copy phần dưới cho Agent thực hiện)

Bạn là một Quantitative Researcher / Diagnostic Engineer. Hãy xây dựng module **Quantitative Feature Importance & Alpha Diagnosis** cho hệ thống nghiên cứu Alpha theo các yêu cầu chi tiết dưới đây:

### 1. Mục Tiêu Cụ Thể (Task Target)
- Hiện tại, khâu phân tích (`analyze` node, `FindingSynthesizer`, `ExperimentAnalyzer`) chỉ dựa vào các con số tổng quát (Sharpe ratio, Turnover, Returns) và để LLM "phỏng đoán văn học" lý do tại sao công thức không hiệu quả. Ví dụ: Với biểu thức `add(ts_rank(close, 10), ts_rank(volume, 5))`, hệ thống không biết do vế `close` hay vế `volume` làm tăng turnover hoặc kéo tụt Sharpe.
- **Mục tiêu:** Xây dựng module phân tích định lượng vi mô (`AlphaDiagnosticEngine`):
  - **Decomposition / Ablation Analysis:** Tách biểu thức phức hợp thành các thành phần con độc lập (Sub-signals).
  - **Chẩn đoán chu kỳ thời gian (Sub-period Stability):** Phát hiện hiện tượng "Alpha chết sau năm 2020" hoặc chỉ ăn may trong giai đoạn Covid 2020-2021.
  - **Xác định thủ phạm gây lỗi (Fault Attribution):** Chỉ rõ chính xác toán tử hoặc trường dữ liệu nào là nguyên nhân trực tiếp vi phạm Turnover, Margin hoặc Max Drawdown.

### 2. Phạm Vi & Các Tệp Cần Thay Đổi
- `src/brain_research/application/analysis.py` (Mở rộng `ExperimentAnalyzer` và `FindingSynthesizer` với logic chẩn đoán định lượng vi mô)
- `src/brain_research/domain/evaluation.py` (Thêm các cấu trúc dữ liệu chẩn đoán: `DiagnosticReport`, `SubperiodPerformance`, `ComponentAttribution`)
- `src/brain_research/domain/transformations.py` (Thêm hàm trích xuất sub-expressions phục vụ cho kiểm tra thành phần)
- `src/brain_research/graph/autonomous.py` (Node `analyze` nạp `DiagnosticReport` vào state)
- `tests/unit/test_quantitative_feature_importance.py` (Tạo mới bộ test bao phủ)

### 3. Yêu Cầu Kỹ Thuật Chi Tiết
1. **Phân Tích Cấu Trúc Biểu Thức & Phân Rã Thành Phần (Ablation Decomposition):**
   - Xây dựng phương thức:
     ```python
     def decompose_signal_components(expression: str) -> list[str]:
         # e.g., "add(ts_rank(volume, 5), group_rank(close, sector))"
         # -> ["ts_rank(volume, 5)", "group_rank(close, sector)"]
         ...
     ```
   - Phân loại vai trò của từng thành phần:
     - **Core Alpha Driver:** Thành phần mang lại thông tin chính.
     - **Normalizer / Filter:** Thành phần làm mịn hoặc khử tương quan ngành (group_rank, ts_decay_linear).
     - **Noise / Toxic Denominator:** Thành phần gây bất ổn định (ví dụ chia cho số gần 0 hoặc chia cho `cap`).

2. **Chẩn Đoán Độ Bền Vững Chu Kỳ (Sub-Period Breakdown):**
   - Từ dữ liệu lợi nhuận hàng năm (`yearly_stats` hoặc PnL chuỗi thời gian trả về từ WQB simulation):
     - Tính tỷ lệ phần trăm số năm có Sharpe dương (`positive_years_ratio`).
     - Đo lường độ suy giảm hiệu suất (Decay Rate): So sánh Sharpe của 3 năm gần nhất với các năm trước đó.
     - Đánh dấu cờ: `STATIONARY_SIGNAL`, `DECAYING_SIGNAL`, hoặc `LUCKY_SPIKE` (lợi nhuận chỉ tập trung vào 1-2 tháng đột biến).

3. **Tạo Báo Cáo Chẩn Đoán Cấu Trúc Cho Feedback Prompt (`analysis.py`):**
   - `FindingSynthesizer` không sinh nhận xét chung chung mà sinh định dạng có cấu trúc rõ ràng:
     ```text
     QUANTITATIVE DIAGNOSTIC REPORT:
     - Root-cause attribution: High turnover is driven by sub-term 'ts_rank(volume, 5)' (Daily turnover contribution ~ 82%).
     - Stability flag: DECAYING_SIGNAL (Sharpe in 2023-2024 dropped to 0.45 vs 1.80 in 2018-2020).
     - Actionable prescription: Replace 'volume' with 'ts_mean(volume, 20)' or apply 'ts_decay_linear(..., 10)'.
     ```

4. **Kiểm Thử (Unit Tests - `tests/unit/test_quantitative_feature_importance.py`):**
   - Test phân tách thành phần: Phân rã chính xác các biểu thức lồng nhau 2-3 tầng thành các sub-signals độc lập.
   - Test phát hiện suy giảm chu kỳ (Decay Detection): Đưa vào dữ liệu mô phỏng có Sharpe giảm mạnh ở các năm gần đây, đảm bảo engine gắn cờ `DECAYING_SIGNAL`.
   - Test chỉ định đúng nguyên nhân lỗi (Fault Attribution): Xác định chính xác vế gây lỗi turnover cao trong biểu thức cộng/nhân.

### 4. Lệnh Kiểm Tra Bắt Buộc (Verification Commands)
```bash
uv run pytest tests/unit/test_quantitative_feature_importance.py -q
uv run pytest tests/unit -m "not slow" -q
uv run mypy src/brain_research
uv run ruff check src tests main.py
```
