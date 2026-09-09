# Quyết định 50: Chẩn đoán Định lượng Negative Return Drift và Cơ Chế Bảo Vệ Ngắt Exploration Jump Khi Tín Hiệu Âm Sâu

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-09  
**Mục tiêu:** Thiết lập cơ chế chẩn đoán định lượng objective trong phản hồi Prompt LLM khi tín hiệu bị trôi dạt lợi nhuận âm sâu (Negative Return Drift / Inverted Directional Exposure), bổ sung tư duy kinh tế 2 chiều (Dual-Sided Economic Intuition) cho Hypothesis Agent, và đặt rào chắn (Guardrail) ngắt bẫy tích tụ lỗi cơ học của Exploration Jump trong Control Plane theo đúng quy chuẩn `docs/dev_rules/LLM_PROMPT_RULES.md`.  
**Nguồn tham chiếu:**
- Trace Langfuse: `worldquant:autonomous_run: 01345665b4d97c711027ac53b2d4297d` (Run ID: `run-228dea20-217a-446a-a3a4-ca3b5b5b9d00`)
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `src/brain_research/application/generation.py`
- `src/brain_research/graph/autonomous.py`
- `src/brain_research/application/planner.py`
- `src/brain_research/domain/transformations.py`
**Assumption:**
- Tín hiệu định lượng có Sharpe âm sâu (ví dụ: Sharpe <= -0.50 hoặc <= -1.0) và tỷ suất sinh lời âm mạnh mang hàm lượng thông tin dự báo lớn (predictive power) nhưng bị đặt ngược chiều kinh tế so với hiện tượng thị trường thực tế (contrarian anomaly vs. momentum/squeeze expectation).
- Việc báo cáo trung thực hiện tượng định lượng Negative Drift mà không mớm công thức hay toán tử (Non-prescriptive) giúp LLM tự do tư duy và tái cấu trúc biểu thức mà hoàn toàn không vi phạm quy tắc cấm sample alpha và cấm prescriptive remediation của `LLM_PROMPT_RULES.md`.
- Khi tín hiệu cơ sở đã bị âm sâu, tiếp tục đột biến cơ học bằng cách nhân nối tiếp (`multiply`) với các trường kế toán không âm `days_from_last_change` chỉ làm phóng đại thua lỗ và lãng phí vòng lặp mô phỏng.
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Architect Agent & Claude Code  
**Change log:** 2026-09-09 — Khởi tạo Decision Record 50 sau kiểm toán trace `01345665b4d97c711027ac53b2d4297d`.

---

## 1. Bối cảnh và Vấn đề Thực tế (Empirical Audit)

Trong phiên chạy tự động thực tế (`worldquant:autonomous_run: 01345665b4d97c711027ac53b2d4297d`, Run ID: `run-228dea20-217a-446a-a3a4-ca3b5b5b9d00`), hệ thống trải qua 10 lượt đánh giá (`evaluate`) với hiện tượng điểm số bị âm rất nặng:

- **Candidate #7** (`candidate-8fd650bc-c830-41d0-8a8f--4-04ae6f`):
  - Biểu thức: `group_zscore(multiply(ts_rank(news_short_interest, 10), rank(pv13_com_page_rank)), pv13_hierarchy_min10_industry_3000_513_sector)`
  - Kết quả: **Sharpe -1.50**, Fitness -0.60, Returns **-14.45%**, Turnover 88.96%, Drawdown 32.91%, PnL **-$3,017,330**.
- **Candidate #6** (Jump 1: nhân thêm `days_from_last_change(accrued_liabilities_total)`):
  - Kết quả: **Sharpe -1.80**, Fitness -0.79, Returns **-17.58%**, PnL **-$3,670,379**.
- **Candidate #5** (Jump 2: nhân thêm `days_from_last_change(accrued_liabilities_total_2)`):
  - Kết quả: **Sharpe -1.79**, Fitness -0.79, Returns **-17.85%**, PnL **-$3,727,652**.
- **Candidate #4** (Jump 3: nhân thêm `days_from_last_change(accumulated_amortization_customer_intangibles)`):
  - Kết quả: **Sharpe -1.85**, Fitness -0.84, Returns **-18.96%**, PnL **-$3,958,377**.
- **Candidate #3**: **Sharpe -0.64**, Returns -10.98%, PnL **-$2,297,178**.

### Các nguyên nhân gốc rễ (Root Causes):
1. **Nghịch đảo chiều kinh tế (Sign Inversion / Directional Bias)**:
   Agent giả định hiện tượng "Short Squeeze" (kỳ vọng cổ phiếu có lượng short interest tăng đột biến sẽ có asymmetric positive returns do short sellers buộc phải cover). Tuy nhiên, trên thị trường chứng khoán thực tế (anomaly Short Interest), các cổ phiếu bị bán khống nhiều thường có rủi ro cơ bản hoặc suy thoái tài chính nghiêm trọng. Đặt trọng số dương cho `news_short_interest` khiến danh mục đi Long các mã suy yếu và Short các mã lành mạnh, tạo ra tỷ suất sinh lời âm sâu liên tục (-14% đến -19%).
2. **Thiếu vắng phản hồi định lượng về Negative Return Drift**:
   Hệ thống phản hồi hiện tại (`_format_compact_experiment_feedback` trong `generation.py`) chỉ xếp chung mọi thất bại Sharpe vào nhãn `[FAILED - Low Sharpe]: sub-threshold Sharpe. Explore distinct hypotheses...`. LLM hoàn toàn không được cung cấp thông tin định lượng rằng tín hiệu đang có tương quan âm rất mạnh (Negative Drift) để tự suy luận về khả năng nghịch đảo cơ chế (Contrarian vs Momentum).
3. **Bẫy tích lũy sai lầm của `EXPLORATION_JUMP`**:
   Khi Candidate #7 thất bại nặng (Sharpe -1.50), bộ điều phối LangGraph kích hoạt `EXPLORATION_JUMP`. Thuật toán jump lại lấy nguyên xi biểu thức âm cơ sở và liên tiếp nhân cơ học (`multiply`) với các biến kế toán `days_from_last_change` lấy theo thứ tự bảng chữ cái. Vì `days_from_last_change` luôn không âm, phép nhân này không thể đảo chiều kinh tế mà chỉ làm giật cục danh mục và đẩy Sharpe âm sâu hơn (-1.50 -> -1.80 -> -1.85).
4. **Vi phạm `CONCENTRATED_WEIGHT` do dữ liệu mạng lưới thưa**:
   Các trường như `pv13_com_page_rank` có độ phủ rất thấp (chỉ khoảng 25 mã), dẫn đến danh mục chỉ có 25 long / 27 short, không thể phân tán rủi ro và bị sàn từ chối thẳng thừng.

---

## 2. Các phương án cân nhắc (Tradeoffs Analysis)

### Phương án A: Hardcode ép đảo dấu công thức (Hardcoded Negation Rule)
- *Ý tưởng:* Thêm rule: nếu gặp `short_interest` hoặc nếu Sharpe < 0 thì tự động nhân `-1` hoặc bọc `-group_zscore`.
- *Đánh giá:* **BÁC BỎ HOÀN TOÀN.** Vi phạm nghiêm trọng Nguyên tắc 2 của `LLM_PROMPT_RULES.md` (cấm hardcode sample alpha, cấm can thiệp biểu thức cưỡng bức, phá vỡ tính tự do sáng tạo).

### Phương án B: Giữ nguyên hiện trạng, chỉ tăng số lượng mutation
- *Ý tưởng:* Để MCTS tự mò mẫm qua nhiều thế hệ hơn.
- *Đánh giá:* **KHÔNG HIỆU QUẢ.** Trong trace thực tế, hệ thống đã lãng phí 4 vòng chạy liên tiếp (-$3M đến -$4M) vì bẫy Jump cơ học cứ tiếp tục nhân thêm biến kế toán vào tín hiệu âm.

### Phương án C: Kiến trúc 3 Trụ Cột theo `LLM_PROMPT_RULES.md` (LỰA CHỌN)
- *Trụ cột 1 (Prompt Diagnostic):* Bổ sung phản hồi chẩn đoán định lượng objective (Negative Return Drift Diagnostic Cue) khi Sharpe <= -0.50 trong `generation.py`. Nêu rõ hiện tượng tương quan âm cross-sectional và đánh đổi lý thuyết (Contrarian vs Momentum) mà không mớm công thức.
- *Trụ cột 2 (Hypothesis Guidance):* Nâng cấp prompt `hypothesis_agent` trong `autonomous.py` yêu cầu phân tích kinh tế 2 chiều (Informed Directional Pressure vs Behavioral Overreaction/Squeeze).
- *Trụ cột 3 (Control Plane Guardrails):* Ngắt bẫy `EXPLORATION_JUMP` trong `autonomous.py`/`planner.py` khi Sharpe <= -0.50 (chuyển sang `NEW_HYPOTHESIS` hoặc `SYNTHESIS_REFLECTION`); bổ sung chẩn đoán độ phủ thưa khi dính lỗi `CONCENTRATED_WEIGHT`.
- *Đánh giá:* **TỐI ƯU TUYỆT ĐỐI.** Tuân thủ 100% Pure English, Zero Sample Hardcoding, Dynamic Policy, bảo toàn quyền tự do sáng tạo của LLM và bảo vệ tài nguyên mô phỏng.

---

## 3. Quyết định Chốt (Final Decision)

Chấp thuận và áp dụng toàn diện **Kiến trúc 3 Trụ Cột**:

1. **Phản hồi Chẩn đoán Định lượng Âm Sâu (Objective Negative Drift Cue)**:
   - Tại `src/brain_research/application/generation.py`: Khi `sharpe <= -0.50`, định dạng phản hồi:
     ```text
     - [FAILED - Severe Negative Return Drift (Sharpe: {sharpe:.2f})]: (Prior signal in this theme) ->
       Diagnostic Analysis: The signal generated persistent inverse cross-sectional returns with significant negative drift. In quantitative factor testing, a large negative Sharpe typically indicates that the empirical anomaly operates contrarian to the modeled directional orientation (e.g., informed short-side information dominance vs. squeeze expectations). Consider re-evaluating whether the underlying economic mechanism should be framed as momentum or contrarian.
     ```
   - Khi dính lỗi `CONCENTRATED_WEIGHT` hoặc long/short count < 30:
     ```text
     - [FAILED - Extreme Weight Concentration (Sharpe: {sharpe:.2f})]: (Prior signal in this theme) ->
       Diagnostic Analysis: Signal failed CONCENTRATED_WEIGHT limits (low active stock coverage). The utilized dataset fields may have high sparsity across the target universe. Consider combining with broad-coverage fundamental or price-volume indicators.
     ```
2. **Tư duy Kinh tế Hai Chiều cho Giả Thuyết (Dual-Sided Economic Intuition)**:
   - Tại `src/brain_research/graph/autonomous.py` (System prompt của `hypothesis_agent`): Bổ sung yêu cầu đánh giá đa chiều:
     ```text
     When evaluating sentiment, borrow dynamics, or analyst revisions, explicitly assess the dual economic forces: Informed Directional Pressure (fundamental decay where high metric predicts underperformance) versus Behavioral Overreaction / Constraints (where extreme levels induce mean-reversion). Formulate the hypothesis with a clear directional thesis and cross-sectional holding horizon.
     ```
3. **Rào chắn Ngắt Jump Mù Quáng (Control Plane Jump Guardrail)**:
   - Tại `src/brain_research/graph/autonomous.py` và `src/brain_research/application/planner.py`:
   - Nếu candidate thất bại có `sharpe <= -0.50`, **ngăn chặn kích hoạt `EXPLORATION_JUMP`** nhân nối tiếp biến kế toán; thay vào đó định tuyến sang `ExperimentDecision.NEW_HYPOTHESIS` để LLM tái cấu trúc lại giả thuyết từ đầu, triệt tiêu chuỗi sụt giảm lặp lại.

---

## 4. Tác động Kiến trúc và Rủi ro (Impact & Risks)

- **Tác động:**
  - Tiết kiệm 30-50% số lượt mô phỏng vô ích khi rơi vào giả thuyết ngược chiều.
  - LLM nhận được tín hiệu chẩn đoán chuẩn xác để tự đảo chiều tư duy kinh tế (từ Long sang Short các mã rủi ro) mà không cần can thiệp code cưỡng bức.
  - Ngắt hoàn toàn hiện tượng "bão hòa âm" (Sharpe -1.50 -> -1.80 -> -1.85).
- **Rủi ro & Biện pháp giảm thiểu:**
  - *Rủi ro:* Prompt quá dài làm tăng token.
  - *Giảm thiểu:* Giữ directive ngắn gọn, súc tích (<= 4 dòng), chỉ kích hoạt khi `sharpe <= -0.50`.

---

## 5. Kế hoạch Kiểm chứng và Rollback

- **Kiểm chứng:**
  - Viết bộ unit test `tests/unit/test_negative_drift_and_jump_guardrails.py` kiểm thử:
    1. Hàm `_format_compact_experiment_feedback` sinh đúng Negative Return Drift directive khi Sharpe <= -0.50 và không sinh khi Sharpe dương/nhỏ.
    2. Hàm sinh đúng Concentrated Weight coverage directive khi có lỗi `CONCENTRATED_WEIGHT`.
    3. Bộ lập lịch / router trong `autonomous.py` chặn `EXPLORATION_JUMP` khi candidate có Sharpe <= -0.50 và định tuyến sang `NEW_HYPOTHESIS`.
    4. Toàn bộ prompt sinh ra là 100% tiếng Anh kỹ thuật chuẩn, zero Vietnamese, zero sample formula.
  - Chạy `pytest`, `ruff`, và `mypy` đạt 100% clean.
- **Rollback:**
  - Khôi phục commit qua Git nếu phát sinh hồi quy ngoài mong muốn.
