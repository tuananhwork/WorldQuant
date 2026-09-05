# Quyết định Kiến trúc — Tích hợp Nhóm Dữ liệu Options và Đa dạng hóa Toán tử FASTEXPR Chuẩn mực

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-06  
**Mục tiêu:** Xử lý triệt để khoảng trống trường dữ liệu Options / Implied Volatility trong kho catalog, đồng thời thiết lập cơ chế đa dạng hóa toán tử bậc cao (Statistical Moments, Time Series Residuals, Non-linear Transformations) tuân thủ tuyệt đối nguyên tắc Expression-Neutrality (không tái kích hoạt lỗi Prompt Bias B-02).  
**Tài liệu liên quan:**
- Báo cáo audit Nhận định Vấn đề 5
- [`worldquant-brain-operator-debiasing-and-diversity.md`](./worldquant-brain-operator-debiasing-and-diversity.md)
- [`worldquant-brain-expression-neutral-generation.md`](../specs/worldquant-brain-expression-neutral-generation.md)
- [`worldquant-brain-data-field-enrichment-and-operator-diversity.md`](../specs/worldquant-brain-data-field-enrichment-and-operator-diversity.md)

**Assumption:**
1. WorldQuant BRAIN cung cấp các trường Options (IV, Skew, Ratio, Breakeven) dưới dạng dữ liệu ma trận (matrix) hàng ngày.
2. Việc đa dạng hóa toán tử phải diễn ra thông qua gợi ý kết hợp chéo (Cross-Dataset Guidance), kiểm soát chữ ký cú pháp (Arity & Syntax Guard), và đo lường AST Entropy/Diversity, chứ không dùng Prompt ép buộc danh sách khuôn mẫu.

**Câu hỏi mở:** Có cần phân tách thêm các kỳ hạn khác nhau của Options (ví dụ 60d, 90d, 180d) khi tích hợp sâu với OptionMetrics API hay không.  
**Người/agent tạo:** Architect Agent & Claude Code  
**Change log:** 2026-09-06 — Ban hành quyết định tích hợp dữ liệu Options và chuẩn hóa đa dạng hóa toán tử.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

1. **Thực trạng trường dữ liệu Options:**
   - Audit mã nguồn xác nhận: Mặc dù hệ thống đã có đầy đủ các nhóm `ANALYST_ESTIMATES`, `MICROSTRUCTURE_SHORT`, `NEWS_SENTIMENT`, và `FINANCIAL_RATIOS`, nhóm **Options & Implied Volatility hoàn toàn chưa có mặt trong `BRAIN_FIELDS_CATALOG`**.
   - Biểu thức sử dụng các trường như `iv_skew`, `call_breakeven`, `put_call_ratio` hiện tại sẽ bị `ExpressionCompiler` loại bỏ do vi phạm trường ngoài catalog.
2. **Nguy cơ từ giải pháp ép buộc Prompt (Prompt Bias Regression):**
   - Đề xuất *"Bắt buộc 1 batch sinh ra phải gồm 4 trường phái cố định: Logic & Trigger, Statistical Moments, Time Series Residuals, Non-linear Transformation"* trong System Prompt sẽ:
     - Tái kích hoạt lỗi **Prompt Bias B-02** (đã được ghi nhận và xóa bỏ trong ADR `worldquant-brain-operator-debiasing-and-diversity.md` và Spec `worldquant-brain-expression-neutral-generation.md`).
     - Khiến LLM rơi vào bẫy hình thức (canonical format trap), sinh biểu thức theo tên trường phái mà không phản ánh đúng giả thuyết kinh tế (`ResearchPacket.hypothesis`).
     - Đưa ra ví dụ sai cú pháp nghiêm trọng trên nền tảng WorldQuant Brain thật: `ts_regression(returns, mkt_returns, 60)` chứa trường không tồn tại `mkt_returns` và thiếu tham số lag/rettype.

---

## 2. Các phương án Cân nhắc (Tradeoffs Analysis)

| Tiêu chí | Phương án A: Ép buộc 4 Archetype cứng trong System Prompt | Phương án B: Giữ nguyên hiện trạng, không thêm Options | Phương án C: Bổ sung Options vào Catalog + Cross-Dataset Guidance + AST Diversity Guard (SELECTED) |
|---|---|---|---|
| **Làm giàu trường dữ liệu** | Không giải quyết được (vẫn thiếu Options). | Kém (bỏ qua toàn bộ dữ liệu biến động phái sinh). | **Xuất sắc**: Thêm đầy đủ 6 trường Options chuẩn vào Catalog. |
| **Tính trung lập của Prompt (Debiasing)** | **Kém (Vi phạm)**: Tái phát lỗi Prompt Bias B-02. | Trung lập nhưng thiếu sót. | **Xuất sắc**: Giữ prompt biểu thức trung lập, chỉ thêm hướng dẫn ghép cặp chéo đa lĩnh vực. |
| **Độ chính xác cú pháp FASTEXPR** | Nguy cơ lỗi cao (ví dụ `mkt_returns` và thiếu arity). | Kiểm soát cú pháp tốt. | **Xuất sắc**: Có Arity Guard và example chuẩn cho `ts_regression`, `trade_when`, `signed_power`. |
| **Tính đa dạng biểu thức thực tế** | Đa dạng gượng ép, dễ sai lệch economic intuition. | Bị co cụm vào Price/Volume nếu hypothesis hẹp. | **Toàn diện**: Đo lường bằng AST Entropy và theo dõi `structural_diversity` sau khi sinh. |

---

## 3. Quyết định Kiến trúc Chốt (Architectural Decision)

1. **Mở rộng `BRAIN_FIELDS_CATALOG` với `DatasetCategory.OPTIONS`:**
   - Tích hợp 6 trường Options cốt lõi: `iv_skew`, `implied_volatility_call_30`, `implied_volatility_put_30`, `call_breakeven`, `put_call_ratio`, `option_volume`.
   - Khai báo đúng `data_type="matrix"`, đơn vị và toán tử đề xuất.
   - Bổ sung vào `EXTENDED_DATASET_FIELDS` (`alpha_agent.py`) và `CORE_PROMPT_FIELDS` (`generation.py`).
2. **Cập nhật Hướng dẫn Khám phá Ghép cặp Chéo (Cross-Dataset Exploration Guidance):**
   - Trong System Prompt, hướng dẫn LLM phối hợp chéo giữa các nhóm trường Alternative Data (Estimates, Sentiment, Short, Options) với các tín hiệu Price/Volume, tránh việc chỉ bám theo từ khóa hẹp của hypothesis.
   - **Tuyệt đối không ép buộc tên gọi Archetype cứng** trong System Prompt nhằm tuân thủ Spec `worldquant-brain-expression-neutral-generation.md`.
3. **Chuẩn hóa Cú pháp Toán tử Bậc cao và Arity Guard:**
   - Đảm bảo `ts_regression` luôn có từ 3 đến 4 tham số, thay thế `mkt_returns` giả định bằng biểu thức thị trường hợp lệ (`group_mean(returns, 1, market)`).
   - Đảm bảo `trade_when` có đủ 3 tham số `(condition, signal, exit_condition)`.
4. **Giám sát Đa dạng Hóa sau khi Sinh (Post-Generation Diversity Monitoring):**
   - Nâng cấp `assess_expression_diversity()` để ghi nhận độ phủ trường phi giá và tỷ lệ đa dạng cấu trúc AST trong mỗi đợt sinh alpha.

---

## 4. Tác động Kiến trúc & Rủi ro (Impact & Mitigation)

- **Tác động:** Không gian tìm kiếm alpha mở rộng sang thị trường phái sinh (Volatility Risk Premia, Hedging Demand, Implied Volatility Skew). Tỷ lệ đa dạng trường dữ liệu tăng lên đáng kể.
- **Rủi ro:** Khi chạy chế độ mock/synthetic data hoặc ở các region không có dữ liệu Options (ngoài USA), việc gọi các trường Options có thể không có dữ liệu.
- **Biện pháp giảm thiểu:** Cấu hình category `OPTIONS` tương thích với Region USA Equity (Level GOLD scope). Cơ chế stratified sampling trong `_select_prompt_fields()` chỉ chọn các trường có trong active catalog.
