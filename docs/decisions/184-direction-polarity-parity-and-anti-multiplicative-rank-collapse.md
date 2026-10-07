# Quyết định Kiến trúc 184: Đồng Bộ Hóa Chiều Dấu Kinh Tế Lượng và Phòng Chống Suy Biến Phân Vị Đa Biến (Directional Polarity Parity & Anti-Multiplicative Rank Collapse)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Khắc phục triệt để hai điểm gãy toán học tại `ExpressionAgent` phát hiện qua kiểm toán Trace `1c0272417178be2d8af3555d10d9a7b8` (khiến biểu thức đạt Sharpe âm `-0.47` và lệch tỷ trọng vị thế nghiêm trọng 1040 Long / 692 Short dù DataCartographer đã cấp phát đủ 100% trường): (1) Thiết lập nguyên lý kinh tế lượng khách quan về quy ước mua/bán của Simulator (Long top decile, Short bottom decile) và hướng dẫn LLM về tính nhất quán của chiều dấu (`Directional Polarity`), triệt tiêu việc bọc `reverse` kép làm đảo ngược PnL thành âm; (2) Thiết lập nguyên lý bảo toàn không gian xác suất phân vị (Anti-Multiplicative Rank Collapse Guard) cảnh báo hiện tượng tích nhiều phân vị (`Rank_A * Rank_B * Rank_C`) làm dồn 80% khối lượng xác suất về 0, hướng dẫn LLM phối hợp đa nhân tố bằng các cấu trúc bảo toàn phân phối (như cộng dồn hoặc lọc điều kiện) mà tuyệt đối không mớm bài hay chỉ định toán tử cụ thể.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/174-runtime-environment-transparency-and-quantitative-telemetry.md`
- `docs/decisions/181-data-cartographer-autonomous-tool-harness.md`
- Forensic trace audit `1c0272417178be2d8af3555d10d9a7b8` / Run `run-3aeeed39-70c6-428a-a4d0-0b658789404f`
**Phạm vi tác động:**
- `src/brain_research/application/generation/generator.py`
- `src/brain_research/application/generation/feedback.py`
- `tests/unit/test_polarity_and_rank_multiplication_adr184.py`

---

## 1. Bối cảnh & Vấn đề Thực Tế (Context & Empirical Evidence)

### 1.1. Bằng chứng kiểm toán từ Trace `1c0272417178be2d8af3555d10d9a7b8`
Tại Trace `1c027241`, sau khi `DataCartographerAgent` hoạt động xuất sắc, cấp phát trọn vẹn 100% các trường dữ liệu cần thiết (`implied_volatility_call_30`, `parkinson_volatility_30`, `volume`, `anl4_afv4_dts_spe`, `cap`), biểu thức sinh ra bởi `ExpressionAgent` lại cho kết quả:
- **Sharpe Ratio**: **`-0.47`** (Âm)
- **Annualized Return**: **`-3.88%`** (Lỗ)
- **Danh mục bị lệch méo**: **1,040 Longs / 692 Shorts** (Lệch tới 348 mã)
- **Vi phạm tiêu chuẩn**: `LOW_SUB_UNIVERSE_SHARPE`, `LOW_SHARPE`, `LOW_FITNESS`

### 1.2. Mổ xẻ 2 Điểm Gãy Toán Học
1. **Xung đột Chiều Dấu Kinh Tế Lượng (Double Inversion)**:
   - Giả thuyết phát biểu: Cổ phiếu có biến động ngụ ý cao bất thường so với biến động thực tế (`VRP = IV - Realized > 0`) sẽ **giảm giá (underperform)**.
   - LLM tính hiệu số vế trong: `subtract(IV, Realized)` $ightarrow$ Cổ phiếu VRP cao nhận rank cao.
   - User Prompt gửi dòng: `Alpha Implication: Direction=NEGATIVE`.
   - System Prompt gửi câu: *"To invert ranking polarity, use operator 'reverse(x)'"*.
   - LLM nghe theo và bọc `reverse` ở ngoài cùng!
   - Tuy nhiên, trong quy ước của Simulator WorldQuant Brain: Nền tảng mặc định **Long các cổ phiếu có điểm số cao nhất và Short các cổ phiếu có điểm số thấp nhất**.
   - Việc LLM vừa tự lập luận chiều underperformance vừa bọc `reverse` đã tạo ra hiện tượng **Đảo Dấu Kép (Double Inversion)**, biến việc bán khống cổ phiếu rủi ro thành mua vào cổ phiếu đang giảm giá, kéo toàn bộ PnL xuống dốc âm (`-3.88%`).
2. **Suy Biến Tích Phân Vị (Quantile Multiplication Collapse)**:
   - LLM kết hợp 3 nhân tố bằng phép nhân lồng nhau:
     `multiply(group_rank(VRP, ind), multiply(group_rank(Dispersion, ind), group_rank(Volume, ind)))`
   - Về mặt lý thuyết xác suất: Khi nhân 3 biến ngẫu nhiên độc lập đều trên đoạn $[0, 1]$, giá trị kỳ vọng là $E[U_1 U_2 U_3] = 0.5^3 = 0.125$.
   - **Hơn 80% cổ phiếu trong vũ trụ TOP3000 bị dồn về điểm số 0**. Danh mục bị xé rách tính đối xứng (chỉ còn 692 vị thế Short so với 1040 Longs), gây sụp đổ hiệu quả trên các rổ vốn hóa (`LOW_SUB_UNIVERSE_SHARPE`).

---

## 2. Quyết định Kiến trúc: Chuẩn Hóa Context & Bổ Sung Nguyên Lý Đại Số Khách Quan

Tuyệt đối tuân thủ **`LLM_PROMPT_RULES.md`**:
- 100% tiếng Anh kỹ thuật định lượng chuyên ngành.
- Zero Sample Alphas / Không đưa ra công thức mẫu.
- Không chỉ định toán tử (không khuyên "dùng toán tử X", "bỏ toán tử Y").
- Cung cấp **Nguyên lý Môi trường Thực thi (Execution Convention)** và **Nguyên lý Xác suất Phân vị (Quantile Algebra Primitives)** để LLM tự giác tính toán.

### 2.1. Chuẩn Hóa Quy Ước Chiều Dấu của Simulator trong Prompt (Directional Convention)
Bổ sung vào phần hướng dẫn thực thi của System Prompt (`generator.py`):
```text
SIMULATOR PORTFOLIO EXECUTION & POLARITY CONVENTION:
- Directional Mechanism: The backtest simulator universally allocates Long capital (positive portfolio weights) to equities with the HIGHEST algebraic signal scores, and Short capital (negative portfolio weights) to equities with the LOWEST algebraic signal scores.
- Polarity Alignment: When an economic hypothesis asserts that equities with high factor X will UNDERPERFORM (e.g. overvalued, distressed, or speculative bubble assets), the algebraic signal must be structured such that high factor X results in a LOW numerical score. Ensure the final signal polarity consistently rewards expected outperformers with top-decile scores without redundant compounding inversions.
```

### 2.2. Bổ Sung Nguyên Lý Bảo Toàn Không Gian Xác Suất Phân Vị (Quantile Algebra)
Bổ sung vào khối nguyên lý toán học trừu tượng (`ABSTRACT_MATH_PRIMITIVES` / `generator.py`):
```text
QUANTILE SPACE CONSERVATION & ANTI-DEGENERACY:
- Product Degeneracy Warning: Multiplying multiple normalized uniform rank variables sequentially (Rank_A * Rank_B * Rank_C) concentrates distribution mass exponentially toward zero (expectation 0.5^k), severely distorting portfolio tail breadth and creating asymmetric Long/Short position counts.
- Balanced Multi-Factor Combination: When interacting multiple orthogonal factor dimensions, utilize algebraic combinations that conserve cross-sectional dispersion across both tails (such as additive normalization, conditional regime gating, or residualized relative spreads) to maintain balanced portfolio breadth across sub-universes.
```

---

## 3. Tác Động Hệ Thống & Lợi Ích (Impact & Benefits)

1. **Khắc Phục Dứt Điểm Sharpe Âm do Ngược Chiều**: LLM hiểu rõ quy ước thực thi của sàn, tự giác điều chỉnh cấu trúc dấu đồng nhất, đưa PnL trở lại chiều tăng trưởng dương.
2. **Bảo Toàn Đối Xứng Long/Short**: Triệt tiêu hiện tượng lệch 350 mã cổ phiếu giữa hai vế Long và Short, đưa số lượng vị thế về thế cân bằng ~1,500 Long / 1,500 Short, giải quyết dứt điểm lỗi `LOW_SUB_UNIVERSE_SHARPE`.
3. **Tuyệt Đối Tuân Thủ Prompt Rules**: Hoàn toàn là tri thức toán học lượng hóa và kinh tế vi mô khách quan, không mớm bài, không can thiệp code Python.

---

## 4. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

- [ ] Toàn bộ chuỗi ngữ cảnh bổ sung là 100% tiếng Anh kỹ thuật định lượng chuẩn.
- [ ] Không có bất kỳ biểu thức mẫu cụ thể hay công thức cứng nhắc nào trong prompt.
- [ ] Unit tests trong `tests/unit/test_polarity_and_rank_multiplication_adr184.py` kiểm chứng sự hiện diện và tính tuân thủ linter của các khối nguyên lý mới.
- [ ] `uv run ruff check src tests main.py` đạt 100% clean.
