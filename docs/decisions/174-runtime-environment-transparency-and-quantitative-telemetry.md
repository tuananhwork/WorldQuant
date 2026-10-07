# Quyết định Kiến trúc 174: Minh bạch hóa Môi trường Thực thi và Phản hồi Toàn phổ Định lượng (Runtime Environment Transparency & Full-Spectrum Quantitative Telemetry)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** AI Agent  
**Mục tiêu:** Nâng cao năng lực tự chẩn đoán và tự sinh giải pháp tối ưu alpha của LLM mà tuyệt đối không mớm bài hay vi phạm quy tắc LLM prompt; bổ sung 3 lớp ngữ cảnh khách quan: (1) Thông số môi trường thực thi (Simulation Runtime Parameters), (2) Phản hồi định lượng toàn phổ (Full-Spectrum Empirical Telemetry bao gồm book size, position counts, concentration, sub-universe Sharpe, margin, drawdown), và (3) Metadata tần suất cập nhật dữ liệu (Update Frequency / Cadence).  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/173-decoupled-research-manager-dataset-sampler-and-planner-pass-through.md`
- Trace audit `3991531d52f9d428426aa383c29d4308` / Run `run-8dc7aa35-319f-402e-b1ee-cf1fb012ca89`
**Phạm vi tác động:**
- `src/brain_research/application/generation/formatting.py`
- `src/brain_research/application/generation/feedback.py`
- `src/brain_research/application/generation/generator.py`
- `src/brain_research/application/context_compiler.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua kiểm toán toàn diện trên 35 alphas của run `run-8dc7aa35-319f-402e-b1ee-cf1fb012ca89`, hệ thống đạt 71.4% Sharpe dương (đỉnh 0.77), kiểm soát turnover tốt (~20%), nhưng 100% alphas chưa vượt ngưỡng nộp (`Sharpe >= 1.25`, `Fitness >= 1.00`). Các lỗi kiểm tra tập trung vào:
- `CONCENTRATED_WEIGHT` (51.4%): Trọng số dồn cục bộ vào vài mã cực đoan, chỉ có ~340/3000 mã mang vị thế.
- `LOW_SUB_UNIVERSE_SHARPE` (57.1%): Tín hiệu thiếu tính bền bỉ qua các nhóm vốn hóa.
- `LOW_FITNESS` (100%): Tỷ suất lợi nhuận hàng năm mỏng (3.5% - 6.1%), margin chỉ đạt 2 - 5 bps.

### Điểm gãy cốt lõi:
1. **Mù thông số môi trường thực thi (Execution Environment Blindness)**:
   - Simulator áp dụng portfolio linear decay (`decay = 10`), delay = 1, truncation = 0.08. LLM không được thông báo các thông số khách quan này, dẫn đến việc LLM tiếp tục bọc thêm decay ngoài cùng khiến tín hiệu bị làm mượt hai lần (double decay) và mất độ nhạy.
2. **Phản hồi chẩn đoán dạng Hộp đen (Black-box Failure Feedback)**:
   - Khi một ứng viên thất bại, phản hồi gửi cho LLM chỉ là các nhãn trừu tượng như `FAILED: LOW_SHARPE, CONCENTRATED_WEIGHT`.
   - LLM không được cung cấp các chỉ số đo lường thực tế từ WorldQuant Brain payload: số lượng mã Long/Short (`longCount: 173, shortCount: 171`), mức độ tập trung đỉnh (`concentration: 0.25 vs limit: 0.10`), biên lợi nhuận (`margin: 2.09 bps`), và phân bổ Sharpe trên sub-universe.
   - Thiếu số liệu thực nghiệm, LLM buộc phải suy đoán mò trong các vòng tinh chỉnh (refinement).
3. **Thiếu vắng metadata tần suất dữ liệu (Frequency / Cadence Metadata)**:
   - LLM nhìn thấy tên trường nhưng không biết trường đó cập nhật hàng ngày (`MARKET_DAILY`) hay hàng quý (`FLOW_QUARTERLY`), dẫn đến việc phối hợp sai lệch giữa biến số phản ánh dòng tiền chậm và biến động thị trường nhanh.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

Tuyệt đối tuân thủ **`LLM_PROMPT_RULES.md`**:
- **100% Standard Technical English**.
- **Zero Sample Alphas / Không gợi ý công thức mẫu**.
- **Không chỉ định toán tử hay giải pháp cưỡng bức** (không khuyên "dùng toán tử X", "bỏ toán tử Y").
- **Cung cấp dữ liệu môi trường và số đo khách quan (Objective Telemetry)** để LLM tự đóng vai trò chuyên gia lượng hóa và tự quyết định cấu trúc biểu thức.

### Cấu trúc 3 Lớp Ngữ Cảnh Bổ Sung:

#### Lớp 1: Bổ sung Simulation Runtime Environment Context vào Generation Prompt
Trong `formatting.py` / `generator.py`:
Truyền khách quan các thông số cấu hình của nền tảng:
```text
SIMULATION RUNTIME ENVIRONMENT:
- Target Universe: {universe}
- Execution Latency: Delay = {delay} trading day(s)
- Capital Truncation: Max position bound = {truncation}
- Execution Engine Decay: Portfolio-level linear smoothing of {decay} trading days is applied automatically by the backtest engine.
```

#### Lớp 2: Bổ sung Full-Spectrum Quantitative Telemetry vào Reflection / Remediation Feedback
Trong `feedback.py`:
Khi candidate có kết quả mô phỏng, trích xuất và hiển thị bảng đo lường toàn diện từ WorldQuant API:
```text
PRIOR SIMULATION EMPIRICAL TELEMETRY:
- Core Metrics:
  * Sharpe: {sharpe} (Threshold: >= {min_sharpe})
  * Fitness: {fitness} (Threshold: >= {min_fitness})
  * Annualized Return: {returns}%
  * Turnover: {turnover}% (Threshold Range: {min_turnover}% - {max_turnover}%)
  * Profit Margin: {margin} bps
  * Max Drawdown: {drawdown}%
- Portfolio Breadth & Holdings:
  * Active Book: {long_count} Longs, {short_count} Shorts
  * Peak Weight Concentration: {concentration_value} (Safety Bound: <= {concentration_limit})
  * Sub-Universe Sharpe: {sub_universe_sharpe} (Threshold: >= {sub_universe_limit})
- Diagnostic Status:
  * Failed Checks: [{failed_checks}]
```

#### Lớp 3: Bổ sung Metadata Tần Suất & Bản Chất Dữ Liệu vào Catalog Field Formatting
Trong `formatting.py`:
Định dạng metadata trường dữ liệu bổ sung rõ thuộc tính `update_frequency` và `nature` từ `CatalogField`:
```text
- {field_name} [category={cat}, type={type}, nature={nature}, update_frequency={freq}, description={desc}]
```

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

### Tích cực:
1. **Tuân thủ 100% LLM Prompt Rules**: Không mớm bài, không thiên kiến toán tử, bảo lưu 100% tính sáng tạo và tự do của LLM.
2. **Khai mở năng lực tự suy luận của LLM**: Cung cấp bức tranh thực tế đầy đủ nhất (độ tập trung vị thế, số mã nắm giữ, margin, decay sàn) giúp LLM tự phát hiện nguyên nhân gốc rễ và tự tìm lời giải toán học tối ưu.
3. **Cải thiện độ nhạy và biên lợi nhuận**: LLM nhận biết được tự động decay của sàn và bản chất tần suất trường dữ liệu, tự giác tránh over-smoothing và kết hợp nhịp nhàng các biến số.

### Rủi ro & Biện pháp kiểm soát:
- **Token overhead**: Việc bổ sung thông số môi trường và số đo thực nghiệm làm tăng khoảng 80-120 tokens mỗi prompt.
  - *Kiểm soát*: Định dạng ngắn gọn, chuẩn bảng biểu kỹ thuật, không chèn câu từ dài dòng.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **English Purity & No Sample Alpha**:
   - Tất cả chuỗi mới đều là tiếng Anh kỹ thuật 100%.
   - Không chứa bất kỳ công thức mẫu hay tên toán tử gợi ý sửa đổi nào.
2. **Test Coverage**:
   - Viết unit test trong `tests/unit/test_runtime_telemetry_prompt_adr174.py` kiểm chứng sự hiện diện của các khối thông số môi trường, số đo thực nghiệm, và tính tuân thủ `LLM_PROMPT_RULES.md`.
3. **Trace Verification**:
   - Chạy 1 lượt nghiên cứu thực tế mới, audit trace trên Langfuse để xác nhận LLM nhận đầy đủ telemetry và tự đưa ra giải pháp toán học.
