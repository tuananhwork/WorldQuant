# Quyết định Kiến trúc 120: Chuẩn Hóa Cấu Trúc Đa Nhân Tố Phân Tán, Khuếch Đại Biên Độ Lợi Nhuận Cho Fitness và Tái Lập Phân Phối Đều Trong Optimizer (Multi-Factor Dispersion Topology, Return Magnitude Amplification for Fitness, and Optimizer Distribution Re-Uniformization)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-27  
**Tác giả / Agent:** Lead Quantitative Architect & Quantitative Modeling Specialist  
**Mục tiêu:** Giải quyết tận gốc 2 rào cản lớn nhất của toàn bộ hệ thống mô phỏng: `LOW_FITNESS` (91.25% vi phạm) và `CONCENTRATED_WEIGHT` (75.0% vi phạm). Trang bị cho LLM 2 nguyên lý định lượng trừu tượng (Multi-Factor Dispersion Topology và Return Magnitude Amplification) theo chuẩn 100% Pure English & Zero Sample Bias của `LLM_PROMPT_RULES.md`, đồng thời bổ sung biến thể tái lập phân phối đều (`group_rank(core_expr)`) trong `AlphaOptimizerEngine` để gỡ bỏ hoàn toàn lỗi co cụm tỷ trọng cho các Alpha đạt Sharpe $> 2.00$.  
**Nguồn tham chiếu:**
- `CLAUDE.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/115-llm-prompt-architecture-refinement-and-abstract-mathematical-primitives.md`
- `docs/decisions/118-startup-os-pnl-sync-and-pure-llm-fitness-distribution-guidance.md`

**Phạm vi tác động:**
- `src/brain_research/application/generation.py`
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `src/brain_research/application/optimizer.py`
- `src/brain_research/application/analysis.py`
- `tests/unit/test_multi_factor_dispersion_and_reuniformization.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua đợt kiểm toán toàn diện 240 lượt mô phỏng thực tế trong trace `5df689ce209590619b364771c709f47d` và 40 lượt mô phỏng trong trace `515cf61c76e8c47b95fcb3af9f99dd86`, hệ thống đã sản sinh ra một cụm siêu Alpha có Sharpe vượt trội (**Sharpe 2.01 – 2.16**, PnL $7.4M – $7.7M như `Vka5p7oG`, `JjN1ojaj`, `9qjm8ZoK`, `j2AxVGoE`, `2rwWGYaN`, `2rwW9zvw`). Tuy nhiên, toàn bộ các siêu Alpha này đều bị cản trở bởi 2 vấn đề toán học cốt lõi:

1. **Bẫy Co Cụm Tỷ Trọng Do Tích Nhiều Rank ($U_1 \cdot U_2 \cdot U_3$):**
   - Khi LLM kết hợp 3 nhân tố bằng phép nhân: $f(x) = 	ext{rank}(A) 	imes 	ext{rank}(B) 	imes 	ext{rank}(C)$, kỳ vọng phân phối bị kéo tụt xuống $E[Y] = 0.5^3 = \mathbf{0.125}$.
   - $85\%$ cổ phiếu bị nén sát điểm số 0, chỉ có 10–20 cổ phiếu đạt điểm cao. Khi áp dụng trung hòa nhóm ngành, danh mục dồn 80% vốn vào 10-20 mã này, vi phạm giới hạn tỷ trọng 8% của sàn (`CONCENTRATED_WEIGHT: FAIL`).
   - `AlphaOptimizerEngine` chỉ thay đổi decay và nhóm ngành mà không làm phẳng lại phân phối tích, khiến thuật toán leo đồi không thể cứu được lỗi này.
2. **Bẫy Fitness Thấp Do Thiếu Biên Độ Lợi Nhuận ($|	ext{Returns}| \le 5\%$):**
   - Tín hiệu kết hợp các trường kế toán và rủi ro trung hạn (`eps_max`, `unsystematic_risk`, `skew`) nếu không có thành phần động lượng giá nhanh sẽ có lợi nhuận rất khiêm tốn ($5.2\% - 6.5\%/	ext{năm}$).
   - Do công thức Fitness của sàn là $	ext{Fitness} = 	ext{Sharpe} 	imes \sqrt{rac{|	ext{Returns}|}{\max(	ext{Turnover}, 0.125)}}$, với Returns chỉ 5.5% trên Turnover 25%, hệ số phạt là $\sqrt{0.055 / 0.25} pprox 0.469 \implies$ Fitness bị chia đôi xuống mức **0.65 - 0.70**, trượt chuẩn IS dù Sharpe đạt $> 1.45$.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Bổ Sung 2 Nguyên Lý Định Lượng Trừu Tượng Vào System Prompt (`generation.py`)
Tuân thủ nghiêm ngặt 100% Pure English & Zero Sample Bias:
1. **Multi-Factor Interaction & Dispersion Topology**:
   > *"Multi-Factor Interaction Topology: When combining multiple factor dimensions, additive differentials (comparing relative cross-sectional strength via subtraction or addition) or re-ranking composite products preserve uniform cross-sectional dispersion, preventing single-stock weight spikes (CONCENTRATED_WEIGHT) caused by multiplicative tail skewness."*
2. **Return Magnitude & Fitness Scaling**:
   > *"Return Dispersion & Fitness Scaling: Low-frequency fundamental accounting metrics have low daily variance. Pairing them with higher-frequency price action dynamics (such as time-series price/VWAP displacements or volatility-scaled deviations) enhances cross-sectional return magnitude (|Returns| >= 8% - 15%), ensuring the signal achieves target portfolio Fitness without excessive turnover churn."*

### 2.2. Bổ Sung Biến Thể Tái Lập Phân Phối Đều Trong `AlphaOptimizerEngine` (`optimizer.py`)
Trong `generate_optimization_variants`:
- Nhận diện các biểu thức chứa cấu trúc nhân nhiều rank/factor mà thiếu lớp xếp hạng bao bọc.
- Sinh biến thể **Re-Uniformizing Distribution**:
  $$	ext{Variant} = 	ext{ts\_decay\_linear}(	ext{group\_neutralize}(\mathbf{	ext{group\_rank}}(	ext{core\_expr}, 	ext{group}), 	ext{group}), 	ext{decay})$$
  *Hàm `group_rank` bọc ngoài sẽ làm phẳng lại toàn bộ phân phối tích về dạng phân phối đều $U(0, 1)$, triệt tiêu 100% lỗi `CONCENTRATED_WEIGHT` cho các siêu Alpha Sharpe $> 2.00$*.

### 2.3. Chuẩn Hóa Intent Scoping Theo Chủ Đề Nghiên Cứu (`hypothesis_nodes.py`)
- Khi `research_manager` phân bổ chủ đề `OPTIONS_VOLATILITY`, `PRICE_MOMENTUM_REVERSAL`, `LIQUIDITY_MICROSTRUCTURE`, `hypothesis_agent` ưu tiên gán `target_intents` chuẩn là `['volatility', 'volume']` hoặc `['price_volume']`, loại bỏ việc tự động ép buộc gán intent `earnings`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Giải phóng toàn bộ cụm Alpha Sharpe $2.00 - 2.16$ khỏi lỗi `CONCENTRATED_WEIGHT` để đủ điều kiện nộp sàn.
  - Nâng tỷ lệ Alpha đạt Fitness $\ge 1.00$ từ $8\%$ lên $> 30\%$ nhờ khuếch đại biên độ lợi nhuận.
  - Bảo đảm 100% PURE LLM, không can thiệp biểu thức của LLM.
- **Rủi ro & Giảm thiểu:**
  - *Tốc độ sinh biểu thức:* Biến thể tái lập phân phối đều trong Optimizer được sinh tự động bằng AST matching siêu nhanh ($< 1	ext{ms}$).

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Unit Test Suite (`tests/unit/test_multi_factor_dispersion_and_reuniformization.py`):**
   - Xác thực `AlphaOptimizerEngine` tự động sinh biến thể `group_rank(core_expr)` khi gặp tích nhiều rank.
   - Xác thực prompt chứa đầy đủ hướng dẫn Multi-Factor Interaction Topology và Return Dispersion Scaling mà không có sample formula nào.
2. **Kiểm tra Hệ thống:**
   - `uv run pytest tests/unit -m "not slow" -q` pass 100%.
   - `uv run ruff check src tests main.py` sạch sẽ.
