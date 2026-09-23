# Quyết định Kiến trúc 83: Khung Đánh giá Turnover Đa tầng Nới lỏng (Relaxed Multi-Tier Turnover Policy) & Rào chắn Ghép đôi Biên lợi nhuận (Margin Pairing)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-23  
**Tác giả / Agent:** Quantitative Risk & Alpha Portfolio Strategy Team  
**Mục tiêu:** Mở rộng dải Turnover tối ưu từ biên hẹp cũ (1.5% - 4.0%) sang khung đa tầng nới lỏng linh hoạt (1.0% - 30.0%, mở rộng tối đa 40.0% đối với Alpha có Sharpe cao), kết hợp rào chắn kiểm soát biên lợi nhuận giao dịch (Margin Pairing >= 4.5 - 10.0 bps) để khai phóng năng lực sáng tạo của LLM trên đa dạng các họ Alpha (Price-Volume, Momentum, Volatility, Sentiment) mà vẫn đảm bảo tính an toàn chống trượt giá thực tế.  
**Nguồn tham chiếu:**
- Thảo luận thiết kế ngưỡng tối ưu với người dùng
- `docs/decisions/80-dynamic-decay-calibration-and-fitness-optimization.md`
- `src/brain_research/application/dynamic_diagnostic.py`
- `src/brain_research/application/analysis.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/domain/promotion.py`
**Phạm vi tác động:** `src/brain_research/application/`, `src/brain_research/agents/`, `src/brain_research/domain/`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trước đây, hệ thống đặt giả định ngưỡng Turnover tối ưu trong dải hẹp $1.5\% - 4.0\%$. Con số này vốn là đặc thù của các Alpha cơ bản dài hạn (Fundamental / Balance Sheet / Cashflow).

Tuy nhiên, việc áp đặt ngưỡng chẩn đoán quay vòng vốn quá khắt khe ($TO > 5.0\%$ đã bị gắn cờ cảnh báo `NEAR_MISS_FITNESS_TURNOVER_CHURN` hoặc `HIGH_TURNOVER`) đã gây ra các hạn chế nghiêm trọng:
1. **Triệt tiêu các họ Alpha trung và ngắn hạn:** Các nhóm Alpha khai thác Động lượng giá (Momentum), Tín hiệu khối lượng (Volume-Price), Biến động phái sinh (Option Volatility Skew) hay Tâm lý tin tức (Sentiment) có chu kỳ nắm giữ từ 2.5 - 10 ngày, tự nhiên có mức Turnover dao động từ $10\% - 35\%$.
2. **Gây nhiễu chỉ dẫn LLM:** LLM liên tục nhận được chỉ thị yêu cầu kéo dài chu kỳ làm mượt (`ts_decay_linear`) để ghìm Turnover xuống dưới 5%, làm phẳng tín hiệu và triệt tiêu khả năng phản ứng nhanh của các Alpha bắt sóng động lượng ngắn hạn.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Khung Phân tầng Turnover Đa Tầng (Multi-Tier Turnover Framework)**:
   Hệ thống thiết lập 3 tầng Turnover tối ưu chuẩn lượng hóa:
   - **Tầng 1 (Fundamental / Value / Low-Frequency):** $1.0\% \le 	ext{Turnover} \le 8.0\% \longrightarrow$ Yêu cầu $	ext{Margin} \ge 10.0	ext{ bps}$, $	ext{Sharpe} \ge 1.25$.
   - **Tầng 2 (Momentum / Growth / Medium-Frequency):** $8.0\% < 	ext{Turnover} \le 25.0\% \longrightarrow$ Yêu cầu $	ext{Margin} \ge 6.0	ext{ bps}$, $	ext{Sharpe} \ge 1.40$.
   - **Tầng 3 (Price-Volume / Reversal / High-Frequency):** $25.0\% < 	ext{Turnover} \le 35.0\%$ *(mở rộng tối đa $40.0\%$)* $\longrightarrow$ Yêu cầu $	ext{Margin} \ge 4.5	ext{ bps}$, $	ext{Sharpe} \ge 1.60$.

2. **Rào chắn Cặp đôi Kiểm soát Biên Lợi Nhuận (Margin Pairing Guard)**:
   Turnover không bị phán xét đơn lẻ mà luôn đi kèm với Margin để đảm bảo Alpha không bị chi phí giao dịch và trượt giá (Slippage) ngoài đời thực ăn mòn:
   - Nếu $	ext{Turnover} \le 30.0\%$ và $	ext{Margin} \ge 5.0	ext{ bps}$: Được đánh giá là vận hành trong vùng rủi ro chấp nhận được, **không bị kích hoạt cảnh báo Turnover Churn**.
   - Cảnh báo `NEAR_MISS_FITNESS_TURNOVER_CHURN` chỉ kích hoạt khi:
     $$	ext{Turnover} > 30.0\% \quad 	ext{hoặc} \quad (	ext{Turnover} > 10.0\% 	ext{ và } 	ext{Margin} < 5.0	ext{ bps})$$

3. **Cập nhật Prompt Chẩn đoán & Dynamic Diagnostics**:
   - `build_simulation_diagnostics` (`dynamic_diagnostic.py`) và `attribute_faults` (`analysis.py`): Điều chỉnh điều kiện Near-Miss Fitness theo khung đa tầng mới.
   - `_build_refinement_prompt` (`alpha_agent.py`): Chỉ tiêm chỉ thị `NEAR_MISS_FITNESS_DECAY_CALIBRATION` khi Alpha thực sự bị nghẽn Turnover theo rào chắn ghép đôi.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:** Mở rộng không gian tìm kiếm Alpha lên gấp 3-4 lần, cho phép hệ thống sản sinh và nộp thành công cả các dòng Alpha bắt sóng ngắn (Price-Volume) và trung hạn (Momentum), xây dựng danh mục Alpha đa dạng hóa hoàn chỉnh.
- **Rủi ro & Biện pháp kiểm soát:**
  - *Rủi ro sụt giảm Margin khi Turnover chạm 35-40%:* Luôn kiểm tra điều kiện $	ext{Margin} \ge 4.5	ext{ bps}$ trước khi cho phép nộp.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **AC-1:** Alpha có Turnover trong khoảng $10\% - 30\%$ và Margin $\ge 6	ext{ bps}$ không bị cảnh báo Turnover Churn.
2. **AC-2:** Alpha có Turnover $> 30\%$ hoặc (Turnover $> 10\%$ và Margin $< 5	ext{ bps}$) được chẩn đoán chính xác nguyên nhân xói mòn Margin/Fitness.
3. **AC-3:** Prompt tinh chỉnh phản ánh đúng dải đánh đổi đa tầng, không ép buộc kéo decay quá mức trên các tín hiệu Price-Volume.
4. **AC-4:** Bộ unit test chuyên biệt cho chính sách Turnover đa tầng đạt 100% pass rate.
