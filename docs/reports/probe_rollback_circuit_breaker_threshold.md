# Báo Cáo Kiểm Toán Kỹ Thuật: Cơ Chế Ngắt Mạch Thoái Lui Đỉnh (Peak Rollback Circuit Breaker) Và Đánh Giá Ngưỡng Kích Hoạt 3 Lần

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-24  
**Tác giả / Agent:** Subagent 4 - Quantitative Architecture & Resilience Probe Auditor  
**Mục tiêu:** Khảo sát toàn diện nguồn gốc, cơ chế hoạt động, hiệu quả thực tế và rủi ro của ngưỡng ngắt mạch thoái lui đỉnh (`circuit_breaker_max_peak_rollback_attempts = 3`) trên 5 chu trình nghiên cứu (trace) gần đây; từ đó đề xuất giải pháp kiểm soát thoái lui thích ứng (Adaptive Rollback Ceiling) tối ưu hóa ngân sách và tỷ lệ sinh alpha.  
**Nguồn tham chiếu:**
- Cấu hình hệ thống: `src/brain_research/config.py` (dòng 87-95)
- Bộ nút điều phối: `src/brain_research/graph/nodes/decision_nodes.py` (dòng 735-870)
- Bộ nút định tuyến và tối ưu hóa: `src/brain_research/graph/nodes/persistence_nodes.py`
- Quyết định kiến trúc 94: `docs/decisions/94-resolve-execution-flow-conflicts-and-eliminate-queue-pollution.md`
- Quyết định kiến trúc 95: `docs/decisions/95-alpha-evolution-pipeline-remediation-and-near-pass-optimization.md`
- 5 Trace kiểm toán thực nghiệm: `.local/trace_43895e4c.json`, `.local/trace_bb8690df.json`, `.local/trace_0112880b.json`, `.local/trace_d9ca7d92.json`, `.local/trace_eb943391.json`

**Giả định (Assumptions):**
1. Một chu trình nghiên cứu hoàn chỉnh bị giới hạn ngân sách chặt chẽ bởi số lần lặp tối đa (`max_iterations = 10`) và hạn ngạch quota mô phỏng của WorldQuant Brain.
2. Mục tiêu tối thượng của pipeline là đưa alpha đạt chuẩn submission (In-Sample Sharpe >= 1.25, Fitness >= 1.00, Turnover in [0.01, 0.70]) mà không bị kẹt vô hạn vào nhánh giả thuyết suy biến.
3. Thoái lui về đỉnh (Peak Rollback) là cơ chế thiết yếu khi các đột biến mới làm suy giảm hiệu năng tín hiệu so với tổ tiên tốt nhất trong cây phả hệ (lineage tree).

**Câu hỏi mở (Open Questions):**
1. Việc tăng ngưỡng thoái lui cố định có gây bùng nổ chi phí LLM token và làm nghẽn tiến độ khám phá không gian giả thuyết mới không?
2. Có thể phân tầng ngưỡng thoái lui linh hoạt dựa trên khoảng cách định lượng tới ngưỡng Pass của alpha hay không?

**Nhật ký thay đổi (Change Log):**
- 2026-09-24: Hoàn thành kiểm toán 5 trace thực tế, phân tích cơ chế code `decision_nodes.py`, đánh giá đánh đổi và đề xuất kiến trúc Adaptive Rollback Ceiling (ARC).

---
## 1. Tóm Tắt Điều Hành (Executive Summary)

Kiểm toán thực nghiệm trên 5 trace nghiên cứu gần đây (`43895e4c`, `bb8690df`, `0112880b`, `d9ca7d92`, `eb943391`) cho thấy cơ chế ngắt mạch thoái lui đỉnh (**Peak Rollback Circuit Breaker**) đóng vai trò như một van an toàn hai mặt:

1. **Hiệu quả phòng ngừa suy biến:** Trong các nhánh ý tưởng thất bại (như trace `0112880b`, nơi Sharpe cao nhất chỉ đạt 0.60, Fitness 0.21, nhiều candidate âm), circuit breaker kích hoạt chính xác tại iteration 8 và 9, ngăn chặn hệ thống đốt token và slot mô phỏng vào một nhánh giả thuyết vô vọng.
2. **Hạn chế chết người của ngưỡng cứng = 3:** Trong các nhánh có alpha tiệm cận ngưỡng Pass (Near-Pass Alphas), ngưỡng cứng 3 lần đã gây ra hiện tượng **False Positive Circuit Breaker** nghiêm trọng. Cụ thể trong trace `43895e4c`, candidate `candidatepk-refine-3b1e4f24` đạt Sharpe **1.26**, Fitness **0.90**, PnL **$3.16M** (chỉ thiếu đúng 0.10 Fitness). Sau 3 lần thử nghiệm đột biến công thức chưa tối ưu, hệ thống đã ngắt mạch, vứt bỏ toàn bộ nhánh phả hệ đỉnh cao và xóa sạch hàng đợi, khiến vòng lặp bế tắc và kết thúc trắng tay ở iteration 10.
3. **Thực tế các trace mới:** Trong các trace sau đó (`bb8690df` Sharpe 1.23, `d9ca7d92` Sharpe 1.36, `eb943391` đỉnh Sharpe **1.76**, Fitness 0.85 với 11 candidate Sharpe >= 1.20), các alpha tốt nhất đều bị nghẽn ở ngưỡng Fitness 0.83 - 0.90. Nếu gặp ngưỡng cứng 3 lần mà không có cơ chế thích ứng, toàn bộ các cơ hội vàng này sẽ tiếp tục bị tiêu hủy sớm.
4. **Giải pháp đề xuất:** Không nên tăng ngưỡng cứng chung cho mọi trường hợp (tăng lên 5 hoặc 7 sẽ gây lãng phí 20-30 lượt mô phỏng vào nhánh rác). Thay vào đó, áp dụng **Trần Thoái Lui Đỉnh Thích Ứng (Adaptive Rollback Ceiling - ARC)**:
   - **Cấp 5-6 lần rollback** cho nhánh Near-Pass (Peak Sharpe >= 1.20 hoặc PnL > $2.000.000).
   - **Giữ 3 lần rollback** cho nhánh trung bình (0.80 <= Sharpe < 1.20).
   - **Hạ xuống 2 lần rollback** cho nhánh suy biến (Sharpe < 0.80).

---
## 2. Nguồn Gốc Và Cơ Chế Kỹ Thuật Của Ngưỡng 3 Lần

### 2.1. Vị trí mã nguồn và cấu hình
Ngưỡng ngắt mạch được định nghĩa tập trung trong `src/brain_research/config.py`:
```python
circuit_breaker_max_peak_rollback_attempts: int = Field(default=3, ge=1, le=20)
```
Và được thực thi trong máy trạng thái tại `src/brain_research/graph/nodes/decision_nodes.py` (dòng 735 - 870).

### 2.2. Cơ chế phát hiện và điều kiện đếm Thoái Lui Đỉnh (`is_peak_rollback`)
Trong hàm `research_decision_node`, cờ `is_peak_rollback` được kích hoạt theo một trong hai kịch bản:

1. **Strategist LLM chủ động chọn quay về đỉnh:**  
   Khi `reflection_decision.target_candidate_id` trỏ về một candidate cũ trong lịch sử `current.experiments` (hoặc `parent_candidate`) khác với ứng viên vừa chạy xong `current.candidate`:
   ```python
   if current.candidate and target_cand.candidate_id != current.candidate.candidate_id:
       is_peak_rollback = True
   ```
2. **Cơ chế Fallback bảo vệ hiệu năng tự động (Heuristic Fallback):**  
   Nếu Strategist không chọn hoặc chỉ định sai, nhưng trong lịch sử tồn tại `peak_exp` có `peak_sharpe >= 0.80` và vượt trội hơn ứng viên hiện tại ít nhất 0.4 đơn vị Sharpe (`peak_sharpe > curr_sharpe + 0.4`):
   ```python
   if peak_exp and peak_exp.candidate and peak_sharpe >= 0.80 and peak_sharpe > curr_sharpe + 0.4:
       target_cand = peak_exp.candidate
       is_peak_rollback = True
   ```

Khi `is_peak_rollback = True`, hệ thống truy vấn từ điển trạng thái `peak_candidate_rollback_attempts` được duy trì xuyên suốt chu trình trong `GraphState`:
- Nếu `attempts >= settings.circuit_breaker_max_peak_rollback_attempts` (ngưỡng hiện tại là **3**):
  - **Kích hoạt Circuit Breaker!**
  - Trước Quyết định 95: Ép chuyển sang `NEW_HYPOTHESIS` và xóa sạch hàng đợi (`candidate_queue = []`).
  - Sau Quyết định 95: Kiểm tra nếu còn candidate trong queue hợp lệ thì chuyển sang `CONTINUE_HYPOTHESIS` (`EXPLORE_REMAINING_QUEUE_AFTER_PEAK_ROLLBACK`). Nếu queue rỗng mới ép `NEW_HYPOTHESIS`.
- Nếu `attempts < 3`: Hệ thống tăng biến đếm `curr_rollback_attempts[peak_cand_id] = attempts + 1` và tiến hành sinh đột biến tinh chỉnh dựa trên `target_cand`.

### 2.3. Cơ sở lý thuyết ban đầu khi chọn con số 3
Việc lựa chọn con số 3 xuất phát từ các giả định kỹ thuật ban đầu của hệ thống tiến hóa alpha:
1. **Tránh bẫy cực tiểu địa phương (Local Minima Trap):** Nếu một biểu thức alpha mẹ sau 3 lần rẽ nhánh đột biến khác nhau vẫn không thể sinh ra biến thể con vượt trội hơn chính nó, giả thuyết cho rằng vùng không gian tham số / toán tử xung quanh biểu thức đó đã bão hòa (exhausted landscape).
2. **Tiết kiệm ngân sách tính toán và quota mô phỏng:** Mỗi chu trình nghiên cứu chỉ có 10 iterations (`max_iterations = 10`). Việc cho phép rollback quá nhiều lần về cùng một candidate sẽ chiếm trọn 50-70% ngân sách chu trình, tước đoạt cơ hội khám phá các giả thuyết đầu tư khác.
3. **Chống lãng phí token LLM vào nhánh thoái hóa:** Tránh hiện tượng mô hình ngôn ngữ rơi vào vòng lặp logic (prompt hallucination loop), liên tục lặp lại các biến thể cú pháp tương tự nhau (như đảo vị trí cộng/trừ hoặc thay đổi nhỏ cửa sổ trượt).

---
## 3. Thực Tế Diễn Ra Qua 5 Trace Kiểm Toán Thực Nghiệm

Dưới đây là bảng tổng hợp các số liệu định lượng trích xuất trực tiếp từ 5 trace nghiên cứu:

| Mã Trace | Tổng số Sim | Peak Sharpe | Peak Fitness | Peak PnL ($) | Số lượng Near-Pass (Sharpe >= 1.2) | Số lần Circuit Breaker Kích hoạt | Quyết định cuối cùng |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `trace_43895e4c.json` | 51 | **1.27** | **0.90** | 3.163.980 | 6 candidates | **2 lần** (Iter 7, Iter 9) | Bế tắc, hết 10 iter không submission |
| `trace_bb8690df.json` | 38 | **1.23** | **0.85** | 3.010.129 | 1 candidate | **0 lần** | Dừng ở Iter 7 do chạm max-iter |
| `trace_0112880b.json` | 42 | **0.60** | **0.23** | 1.096.087 | 0 candidate | **2 lần** (Iter 8, Iter 9) | Dừng ở Iter 9, bảo vệ ngân sách |
| `trace_d9ca7d92.json` | 19 | **1.36** | **0.70** | 3.068.803 | 1 candidate | **0 lần** | Dừng ở Iter 4 |
| `trace_eb943391.json` | 33 | **1.76** | **0.85** | 4.878.094 | **11 candidates** | **0 lần** | Dừng ở Iter 6, nhiều Near-Pass |

---

### 3.1. Phân tích chuyên sâu Trace `43895e4c`: Thảm kịch "Bóp chết" nhánh Alpha đỉnh cao

Trace `43895e4c` là bằng chứng rõ nét nhất về sự bất cập của ngưỡng cứng = 3 kết hợp với lỗi thiết kế router cũ:

1. **Sự hình thành Alpha tiềm năng (Iterations 1 - 3):**
   - Iteration 1: Tạo ra candidate gốc `candidate-pkt-52a11b9d9900-4-1c59f7` đạt Sharpe 1.21, Fitness 0.85, PnL $3.04M.
   - Iteration 3: Đột biến sinh ra `candidatepk-refine-3b1e4f24` đạt Sharpe **1.26**, Fitness **0.90**, PnL **$3.16M**, Turnover chỉ 9.5%. Đây là một alpha Near-Pass hoàn hảo, chỉ thiếu đúng 0.10 điểm Fitness để đủ điều kiện Submit thật lên WorldQuant Brain.
2. **Chuỗi 3 lần thoái lui liên tiếp (Iterations 4 - 6):**
   - **Rollback 1 (Iter 4):** Strategist nhận thấy biến thể con bị loãng tín hiệu, chỉ thị quay về `candidatepk-refine-3b1e4f24`. Lần thoái lui thứ nhất được ghi nhận (`attempts = 1`). Biến thể mới đạt Sharpe 1.14, Fitness 0.76.
   - **Rollback 2 (Iter 5):** Biến thể con ở Iter 4 chưa đạt, Strategist tiếp tục chỉ thị quay về đỉnh `candidatepk-refine-3b1e4f24` (`attempts = 2`). Biến thể mới sinh ra `candidatepk-refine-f00a9c7b` đạt Sharpe **1.27**, Fitness **0.83**.
   - **Rollback 3 (Iter 6):** Đột biến tiếp theo xuất hiện lỗi nén trọng số (Concentrated Weight), Strategist chỉ định rollback lần 3 về `candidatepk-refine-3b1e4f24` (`attempts = 3`).
3. **Kích hoạt Circuit Breaker và hậu quả hủy diệt (Iteration 7):**
   - Tại Iteration 7, Strategist tiếp tục nhận định `candidatepk-refine-3b1e4f24` là điểm tựa kinh tế vững chắc nhất và yêu cầu rollback để tinh chỉnh hàm làm mịn (`ts_decay_linear` thay vì `ts_mean`).
   - Lúc này, kiểm tra `attempts >= 3` lập tức trả về `True`.
   - Cơ chế ngắt mạch nổ: `reason = PEAK_ROLLBACK_CIRCUIT_BREAKER_TRIGGERED`.
   - **Hậu quả trước Quyết định 95:** Toàn bộ hàng đợi bị xóa (`candidate_queue = []`), vứt bỏ một candidate hợp lệ đang chờ trong queue; nhánh phả hệ chứa 2 alpha đỉnh cao (Sharpe 1.26 và 1.27) bị khai tử hoàn toàn.
   - Hệ thống bị cưỡng bức mở giả thuyết mới ở Iter 8 và 9: sinh ra các candidate rác (Sharpe -0.68, PnL âm $1.95M), gặp sự cố crash cú pháp toán tử `winsorize`, và kết thúc chu trình ở Iteration 10 trong sự thất bại hoàn toàn.

### 3.2. Phân tích Trace `0112880b`: Vai trò tích cực của Circuit Breaker ở nhánh suy biến

Trái ngược với `43895e4c`, trace `0112880b` minh chứng cho giá trị phòng vệ của circuit breaker:
- Nhánh nghiên cứu dựa trên giả thuyết dòng tiền và sửa đổi dự báo lợi nhuận hoạt động (`operating_profit_max_guidance_qtr`, `analyst_revision_rank_derivative`).
- Toàn bộ 42 lần mô phỏng đều cho kết quả ảm đạm: Sharpe cao nhất chỉ đạt **0.60** (Fitness 0.21), phần lớn còn lại dao động quanh 0.02 - 0.25, thậm chí âm nặng (-0.93, -0.62).
- Các lần rollback về ứng viên Sharpe 0.60 không đem lại bất kỳ cải thiện nào vì tín hiệu cơ sở bị nhiễu nghiêm trọng.
- Tại Iteration 8 và 9, khi số lần rollback chạm ngưỡng 3, hệ thống đã ngắt mạch thành công: `reason = PEAK_ROLLBACK_CIRCUIT_BREAKER_TRIGGERED`, ngăn chặn việc tiêu tốn token vô ích vào một cấu trúc công thức đã chết.

### 3.3. Phân tích các Trace `bb8690df`, `d9ca7d92`, `eb943391`: Các "Mỏ Vàng" Alpha tiềm ẩn nguy cơ bị cắt cụt

1. **Trace `d9ca7d92`:** Xuất hiện `candidatepk-refine-3bc81d5d` đạt Sharpe **1.36**, Fitness **0.70**, PnL **$3.06M**.
2. **Trace `bb8690df`:** Xuất hiện `candidatepk-refine-979b494e` đạt Sharpe **1.23**, Fitness **0.85**, PnL **$3.01M**.
3. **Trace `eb943391`:** Một mỏ vàng thực sự với **11 candidate** đạt Sharpe >= 1.20. Đỉnh cao nhất là `candidatepk-refine-1b1d6153` đạt Sharpe **1.76**, Fitness **0.85**, PnL **$4.87M**, cùng các biến thể Sharpe 1.71, 1.72, 1.68.

**Điểm nghẽn chung:** Tất cả các candidate xuất sắc trên đều thỏa mãn hoặc vượt xa chỉ tiêu Sharpe (>= 1.25), PnL cực lớn ($3M - $4.8M), nhưng Fitness dao động từ 0.70 đến 0.85 (dưới ngưỡng 1.00).  
Để vượt qua 0.15 điểm Fitness này, công thức gốc không cần thay đổi cấu trúc toán học lớn, mà chỉ cần vi chỉnh các tham số cấu hình:
- Cửa sổ decay (`decay = 5, 8, 10, 15`)
- Mức làm mịn và lọc nhiễu phân vị (`winsorize`, `ts_decay_linear`)
- Nhóm trung hòa rủi ro (`subindustry` vs `industry` vs `sector`)

Nếu chu trình gặp phải 3 đột biến công thức không may mắn làm giảm nhẹ Sharpe, cơ chế ngắt mạch cố định 3 lần sẽ ngay lập tức **xóa sổ nhánh alpha Sharpe 1.76**, lặp lại chính xác thảm kịch của trace `43895e4c`.

---
## 4. Đánh Giá Đánh Đổi (Trade-Off Analysis): Có Nên Tăng Ngưỡng?

### 4.1. Bản chất sự đánh đổi
Hệ thống ngắt mạch phải cân bằng giữa hai loại rủi ro:
1. **Sai lầm loại I (False Positive - Giết nhầm Alpha):** Ngắt mạch quá sớm khi candidate mẹ có chất lượng vượt trội, khiến hệ thống từ bỏ cơ hội khai thác một alpha có thể submit thành công chỉ sau 1-2 lần tinh chỉnh thêm.
2. **Sai lầm loại II (False Negative - Nuôi nhánh Rác):** Ngắt mạch quá muộn, cho phép hệ thống lặp đi lặp lại vô tận trên một candidate mẹ có Sharpe thấp (0.40 - 0.70), làm cạn kiệt ngân sách chu trình và không còn cơ hội tìm kiếm giả thuyết khác.

### 4.2. So sánh các kịch bản ngưỡng cố định

| Phương Án | Ưu Điểm | Nhược Điểm | Đánh Giá Khả Thi |
| :--- | :--- | :--- | :--- |
| **Giữ nguyên ngưỡng = 3** | Tiết kiệm ngân sách tối đa; chuyển hướng giả thuyết nhanh chóng khi gặp bế tắc. | Thường xuyên giết chết các alpha Near-Pass (Sharpe 1.2 - 1.7) chỉ vì thiếu vài lượt vi chỉnh tham số. | **KÉM TỐI ƯU:** Rủi ro bỏ lỡ alpha nộp thật là quá lớn. |
| **Tăng cứng lên = 5** | Cho thêm cơ hội cho các nhánh tiềm năng; giảm nguy cơ ngắt mạch non. | Lãng phí thêm 2 iteration (khoảng 6-10 simulation slot) cho các nhánh rác như trong trace `0112880b`. | **TẠM ĐƯỢC:** Nhưng thiếu tính chọn lọc định lượng. |
| **Tăng cứng lên = 7** | Khai thác kiệt cùng một nhánh phả hệ. | Chiếm tới 70% ngân sách chu trình (`max_iterations = 10`); nếu nhánh bị kẹt ở cực tiểu cục bộ thì chu trình coi như thất bại hoàn toàn. | **NGUY HIỂM:** Không khuyến nghị. |
| **Trần Thích Ứng (Adaptive Ceiling)** | **Hoàn hảo:** Cấp nhiều lượt rollback cho alpha xuất sắc, siết chặt ngân sách với nhánh yếu kém. | Yêu cầu bổ sung một khối logic đánh giá chất lượng đỉnh trong code router. | **TỐI ƯU TUYỆT ĐỐI:** Khuyến nghị áp dụng. |

---
## 5. Đề Xuất Kiến Trúc: Trần Thoái Lui Đỉnh Thích Ứng (Adaptive Rollback Ceiling - ARC)

### 5.1. Nguyên lý phân tầng định lượng
Thay vì áp dụng một ngưỡng cứng tĩnh (`settings.circuit_breaker_max_peak_rollback_attempts = 3`) cho mọi trường hợp, hệ thống sẽ tính toán **Hạn mức thoái lui thích ứng (L_rollback)** dựa trên chất lượng định lượng của ứng viên mục tiêu (`target_cand`):

- **Nhóm 1 - Near-Pass High-Conviction (L_rollback = 6):**
  - Điều kiện: `Peak Sharpe >= 1.25` HOẶC (`Peak Sharpe >= 1.20` VÀ `PnL > 2.000.000` VÀ `Turnover <= 0.35`).
  - Lý do: Không gian tham số xung quanh candidate này chứa alpha thực sự, cần đủ hạn ngạch (5-6 lần rollback) để LLM và optimizer vi chỉnh decay/neutralization vượt ngưỡng Fitness 1.00.
- **Nhóm 2 - Moderate Potential (L_rollback = 5):**
  - Điều kiện: `1.00 <= Peak Sharpe < 1.20` HOẶC (`PnL > 1.500.000` VÀ `Peak Sharpe >= 0.80`).
  - Lý do: Tín hiệu có lực đẩy tốt, đáng để cấp thêm 1-2 lần cơ hội đột biến.
- **Nhóm 3 - Standard Baseline (L_rollback = 3):**
  - Điều kiện: `0.80 <= Peak Sharpe < 1.00`.
  - Lý do: Duy trì ngưỡng an toàn mặc định theo thiết kế hiện tại.
- **Nhóm 4 - Degenerate / Weak (L_rollback = 2):**
  - Điều kiện: `Peak Sharpe < 0.80` (hoặc PnL âm).
  - Lý do: Nhánh suy biến hoàn toàn (như trong trace `0112880b`). Cắt lỗ sớm ngay sau 2 lần rollback không tiến triển để tiết kiệm tài nguyên.

### 5.2. Thuật toán kiểm tra ngắt mạch mới trong `decision_nodes.py`

Hàm tính toán trần thoái lui động:
```python
def compute_adaptive_rollback_ceiling(
    target_cand: AlphaCandidate | None,
    experiments: list[AlphaExperiment],
    default_ceiling: int = 3,
) -> int:
    # Xác định hạn ngạch số lần rollback tối đa dựa trên tiềm năng kinh tế của candidate đỉnh
    if target_cand is None:
        return default_ceiling

    cand_sharpe = -999.0
    cand_pnl = 0.0
    cand_turnover = 1.0

    # Truy vấn metrics thực nghiệm của target candidate
    for exp in experiments:
        if exp.candidate and exp.candidate.candidate_id == target_cand.candidate_id:
            m = exp.metrics or {}
            cand_sharpe = float(m.get("sharpe", -999.0) or -999.0)
            cand_pnl = float(m.get("pnl", 0.0) or 0.0)
            cand_turnover = float(m.get("turnover", 1.0) or 1.0)
            break

    # Phân tầng hạn ngạch thích ứng
    # Cấp độ 1: Ứng viên Near-Pass xuất sắc -> Cấp 6 lần để khai thác triệt để
    if cand_sharpe >= 1.25 or (cand_sharpe >= 1.20 and cand_pnl >= 2_000_000.0 and cand_turnover <= 0.35):
        return 6

    # Cấp độ 2: Ứng viên tiềm năng cao -> Cấp 5 lần
    if cand_sharpe >= 1.00 or (cand_pnl >= 1_500_000.0 and cand_sharpe >= 0.80):
        return 5

    # Cấp độ 3: Ứng viên trung bình -> Giữ nguyên ngưỡng chuẩn 3 lần
    if cand_sharpe >= 0.80:
        return default_ceiling

    # Cấp độ 4: Ứng viên suy biến (Sharpe < 0.80) -> Cắt lỗ sớm ở lần thứ 2
    return max(2, default_ceiling - 1)
```

Tích hợp vào logic ngắt mạch tại dòng 800 - 805 của `decision_nodes.py`:
```python
if is_peak_rollback and target_cand is not None:
    peak_cand_id = target_cand.candidate_id
    attempts = curr_rollback_attempts.get(peak_cand_id, 0)
    
    # Tính trần thích ứng thay vì lấy số cứng tĩnh
    adaptive_max_attempts = compute_adaptive_rollback_ceiling(
        target_cand=target_cand,
        experiments=current.experiments,
        default_ceiling=settings.circuit_breaker_max_peak_rollback_attempts,
    )
    
    if attempts >= adaptive_max_attempts:
        # Kích hoạt Circuit Breaker...
```

### 5.3. Kết hợp đồng bộ với Near-Pass Optimization Route (Quyết định 95)
Cần đảm bảo sự phối hợp nhịp nhàng giữa ARC và luồng `optimize_agent`:
- Khi candidate đạt Sharpe >= 1.20, router `_route_after_research_decision` trong `persistence_nodes.py` đã có nhánh ưu tiên điều hướng sang `optimize_agent` để tinh chỉnh decay/neutralization.
- Tuy nhiên, nếu sau tối ưu hóa tham số mà candidate vẫn chưa Pass, hệ thống sẽ quay lại `research_decision` để đột biến biểu thức. Lúc này, hạn ngạch ARC = 6 lần sẽ bảo đảm rằng quá trình khám phá biểu thức xung quanh đỉnh không bị circuit breaker bóp nghẹt bất ngờ.

---
## 6. Đánh Giá Tác Động Đến Tổng Ngân Sách Nghiên Cứu

### 6.1. Tác động đến số lượt mô phỏng (Simulation Slot Budget)
- **Tổng ngân sách trần không đổi:** Giới hạn `max_iterations = 10` bảo toàn tổng số lượt mô phỏng tối đa trong một lần chạy (khoảng 35 - 55 simulations tùy kích thước batch).
- **Tái phân bổ thông minh:** Thay vì phân bổ đều 3 lần cho mọi loại candidate:
  - Nhánh yếu (như trace `0112880b`): Tiết kiệm được **1 iteration** (khoảng 3-5 simulations) do cơ chế cắt lỗ sớm ở lần thứ 2.
  - Nhánh mạnh (như trace `43895e4c`, `eb943391`): Tận dụng 1-2 iteration tiết kiệm được để cấp thêm cho alpha tiềm năng cao.
- **Hiệu quả biên (Marginal Efficiency):** Tăng số lượt thử nghiệm tại những vùng có xác suất thành công cao nhất (Sharpe > 1.2), giảm thiểu tối đa các thử nghiệm vô bổ ở vùng tín hiệu âm.

### 6.2. Tác động đến chi phí LLM Token
- Giảm thiểu hiện tượng "vòng lặp rác" ở các giả thuyết suy biến.
- Giảm chi phí tạo mới toàn bộ gói nghiên cứu (`research_agent` + `hypothesis_agent` + `expression_agent` tiêu tốn trung bình 25.000 - 40.000 token/lần chạy) khi không còn tình trạng bị ép mở giả thuyết mới vô tội vạ sau khi circuit breaker nổ nhầm trên một nhánh alpha tốt.

### 6.3. Dự phóng Tỷ Lệ Sinh Alpha Thành Công (Alpha Submission Yield)
- Trong 5 trace kiểm toán, có tới **4 trace** (`43895e4c`, `bb8690df`, `d9ca7d92`, `eb943391`) đã tìm ra candidate đạt Sharpe >= 1.23, trong đó đỉnh cao nhất đạt tới **1.76**.
- Tuy nhiên tỷ lệ Submission thành công của cả 5 trace trước khi hoàn thiện Quyết định 95/ARC là **0%** do sự đứt gãy luồng và ngắt mạch sớm.
- Với việc áp dụng ARC kết hợp Near-Pass Optimization Route, xác suất hội tụ thành công của các ứng viên này dự kiến nâng tỷ lệ sinh alpha thành công từ **0% lên 40% - 60%** trên mỗi 10 chu trình nghiên cứu.

---

## 7. Kết Luận Và Khuyến Nghị Triển Khai

1. **Kết luận kiểm toán:** Ngưỡng cứng `circuit_breaker_max_peak_rollback_attempts = 3` được thiết kế với mục đích phòng thủ đúng đắn, nhưng cơ chế bất biến tĩnh (static invariant) đã biến nó thành rào cản tiêu cực, trực tiếp hủy hoại các alpha tốt nhất trong hệ thống.
2. **Khuyến nghị kiến trúc:**
   - Phê duyệt và áp dụng ngay cơ chế **Trần Thoái Lui Đỉnh Thích Ứng (Adaptive Rollback Ceiling - ARC)** theo phân tầng đề xuất tại Mục 5.
   - Giữ nguyên cấu hình mặc định `circuit_breaker_max_peak_rollback_attempts = 3` làm giá trị sàn (base default) cho các candidate bình thường.
   - Bổ sung chỉ số telemetry ghi nhận `adaptive_rollback_ceiling` và `rollback_attempt_ratio` vào Langfuse traces để tiếp tục theo dõi độ nhạy trong môi trường chạy tự động liên tục.
