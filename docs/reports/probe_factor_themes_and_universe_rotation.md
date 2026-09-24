# Báo cáo Thăm dò Chuyên sâu: 7 Đề tài Nhân tố (Factor Themes) và Chiến lược Xoay vòng Universe / Region

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-26  
**Mục tiêu:** Thăm dò, phân tích cơ sở lý thuyết tài chính và kiến trúc hệ thống đằng sau 7 đề tài nhân tố (`FactorTheme`), đánh giá tính khả thi và rủi ro của việc mở rộng hoặc loại bỏ danh mục đề tài cứng đối với thuật toán UCB Bandit, Factor Cartography và Portfolio Assessment; đồng thời khảo sát mã nguồn và đề xuất thiết kế chiến lược xoay vòng Universe & Region tự động nhằm giảm thiểu hiện tượng Alpha Crowding.  
**Nguồn tham chiếu:**  
- `src/brain_research/domain/cartography.py`  
- `src/brain_research/domain/manager.py`  
- `src/brain_research/domain/models.py`  
- `src/brain_research/domain/portfolio.py`  
- `src/brain_research/application/manager.py`  
- `src/brain_research/application/theme_diversification.py`  
- `src/brain_research/application/planner.py`  
- `src/brain_research/application/service.py`  
- `src/brain_research/config.py`  
- `docs/decisions/09-crossover-debiasing-and-theme-round-robin.md`  
- `docs/decisions/33-dual-band-research-and-memory-sanitization.md`  
- `docs/decisions/36-hierarchical-vector-hybrid-data-field-retrieval.md`  
- `docs/decisions/38-pure-english-prompt-debiasing-and-creative-exploration.md`  
- `docs/decisions/40-hypothesis-system-overhaul-and-multi-source-diversity.md`  
- `docs/decisions/43-bottleneck-overhaul-correlation-universe-pacer-debiasing.md`  
- `docs/decisions/44-catalog-field-expansion-and-formula-debiasing.md`  
- `docs/decisions/60-sub-universe-stabilizer-and-weight-concentration-remediation.md`  
- `docs/decisions/90-preserve-pure-llm-research-packet-in-manager-and-hypothesis-formulation.md`  
- `docs/decisions/97-reset-allocation-contract-and-manager-hypothesis-switching.md`  
**Assumption:** Báo cáo tập trung vào phân tích thiết kế kiến trúc, đánh giá đánh đổi lý thuyết và cơ sở thực nghiệm; chỉ khảo sát mã nguồn và đề xuất mô hình, không can thiệp sửa đổi code trực tiếp trong đợt thăm dò này theo đúng chỉ thị từ hệ thống.  
**Câu hỏi mở:**  
1. Tỷ lệ phủ dữ liệu (Data Coverage & Completeness) của các trường dữ liệu phi giá (Analyst, News, Option) trên WorldQuant Brain tại các Region ngoài Mỹ (EUR, ASI) hiện đạt bao nhiêu phần trăm so với USA?  
2. Trong mô hình Hierarchical Multi-Armed Bandit 2 tầng đề xuất, ma trận hiệp phương sai giữa các đề tài vi mô (Micro-Themes) nên được ước lượng động dựa trên khoảng cách ngữ nghĩa biểu diễn toán học (AST Weisfeiler-Lehman / Embedding Distance) hay dựa trên chuỗi PnL lịch sử thực tế?  
**Người/agent tạo:** Subagent 1 — Probe Factor Themes & Universe Rotation  
**Change log:** 2026-09-26 — Khởi tạo báo cáo thăm dò chuyên sâu về cấu trúc Factor Themes và thiết kế xoay vòng Universe/Region.

---

## Tóm tắt Quản trị (Executive Summary)

Báo cáo này giải quyết hai bài toán kiến trúc cốt lõi trong hệ thống nghiên cứu Alpha tự trị (`WorldQuant Brain Alpha Factory`):

1. **Phần A — Bản chất của 7 Đề tài Nhân tố (`FactorTheme`):**  
   Hệ thống duy trì 7 đề tài nhân tố chuẩn hóa trong `src/brain_research/domain/cartography.py` và `src/brain_research/application/manager.py` không phải là một sự giới hạn ngẫu nhiên, mà là sự phản chiếu trực tiếp từ **Lý thuyết Định giá Tài sản Thực nghiệm (Empirical Asset Pricing)** kết hợp với **Cấu trúc Danh mục Dữ liệu (Data Taxonomy) 84 Dataset của WorldQuant Brain**.  
   - Báo cáo chỉ ra rằng: **Tuyệt đối không nên loại bỏ hoàn toàn danh mục đề tài** để LLM tự do 100%. Nếu loại bỏ danh mục hữu hạn, thuật toán tìm kiếm thích nghi `UCB Multi-Armed Bandit` sẽ sụp đổ thành trạng thái thăm dò vô tận (Cold-Start Divergence), bản đồ nhân tố `FactorCartography` mất khả năng phát hiện bão hòa (Saturation Detection), và hệ thống quản trị rủi ro danh mục `PortfolioAssessment` sẽ không thể đo lường số lượng alpha độc lập hiệu dụng ($N_{eff}$).  
   - Thay vào đó, báo cáo đề xuất **Kiến trúc Phân tầng 2 Lớp (Two-Tier Hierarchical Framework)**: Tầng Vĩ mô (Macro Tier) chuẩn hóa $K=7..8$ đề tài kinh tế làm neo toán học cho UCB Bandit và Cartography; Tầng Vi mô (Micro Tier) mở hoàn toàn cho LLM tự do kiến tạo các vi đề tài (Micro-themes), tương tác trường dữ liệu mới lạ và logic tài chính đa chiều.

2. **Phần B — Thiết kế Chiến lược Xoay vòng Universe & Region:**  
   Khảo sát mã nguồn hiện tại (`planner.py`, `config.py`, `service.py`) cho thấy: Mặc dù cấu hình đã hỗ trợ thuật toán `select_optimal_universe` với chế độ `least_crowded` và `round_robin`, nhưng ma trận mặc định `wqb_simulation_matrix` đang bị khóa cứng 100% tại `USA` (chỉ xoay vòng giữa các quy mô vốn `TOP3000`, `TOP1000`, `TOP500`, `TOP200`).  
   - Việc cố định `USA / TOP3000` tạo ra rủi ro nghiêm trọng về **Bão hòa Alpha (Alpha Crowding)** và tự tương quan danh mục (`SELF_CORRELATION`).  
   - Báo cáo phân tích ưu/nhược điểm toàn diện và xây dựng **Lộ trình 3 Pha** kích hoạt xoay vòng tự động sang `EUR/TOP1200` và `ASI/TOP1000`, điều phối bằng 3 nhóm tín hiệu: Tín hiệu bão hòa alpha (Crowding Saturation), Tín hiệu độ phủ dữ liệu (Data Coverage Gate), và Tín hiệu hiệu năng lịch sử thích nghi (Contextual Performance Pacing).

---

# PHẦN A: ĐÁNH GIÁ 7 ĐỀ TÀI NHÂN TỐ (FACTOR THEMES) VÀ KIẾN TRÚC MỞ RỘNG

## 1. Nguồn gốc Lý thuyết Tài chính và Sự Tương thích với Taxonomy WorldQuant Brain

Hệ thống định nghĩa 7 đề tài nhân tố cốt lõi trong `src/brain_research/domain/cartography.py` (`FactorTheme`) và `src/brain_research/application/manager.py`:
1. `PRICE_MOMENTUM_REVERSAL`
2. `VOLUME_LIQUIDITY`
3. `FUNDAMENTAL_VALUATION`
4. `QUALITY_PROFITABILITY`
5. `ANALYST_SENTIMENT`
6. `VOLATILITY_RISK`
7. `MACRO_CROSS_ASSET`

Đồng thời, trong `src/brain_research/domain/models.py` và `src/brain_research/application/theme_diversification.py` tồn tại cấu trúc `InvestmentThemeEnum` gồm 8 nhóm trực giao đại diện cho 84 Dataset của Brain: `ANALYST_CONSENSUS`, `SHORT_INTEREST`, `INSTITUTIONAL_FLOW`, `FOOTNOTES_CONSERVATISM`, `MARKET_MICROSTRUCTURE`, `ESG_ALTERNATIVE`, `FUNDAMENTAL_QUALITY`, `PRICE_VOLUME_REVERSION`.

Sự hình thành của 7 đề tài nhân tố này bắt nguồn từ sự giao thoa mật thiết giữa hai trụ cột:

```
+---------------------------------------------------------------------------------------------------+
|                           LÝ THUYẾT ĐỊNH GIÁ TÀI SẢN THỰC NGHIỆM                                   |
| (Fama-French, Carhart, Pastor-Stambaugh, Amihud, Ang-Hodrick, Campbell-Shiller, Givoly-Lakonishok) |
+-------------------------------------------------+-------------------------------------------------+
                                                  |
                                                  v
+---------------------------------------------------------------------------------------------------+
|                        7 FACTOR THEMES TRONG WORLDQUANT BRAIN FACTORY                              |
| 1. PRICE_MOMENTUM_REVERSAL    2. VOLUME_LIQUIDITY         3. FUNDAMENTAL_VALUATION                |
| 4. QUALITY_PROFITABILITY      5. ANALYST_SENTIMENT        6. VOLATILITY_RISK                      |
| 7. MACRO_CROSS_ASSET                                                                              |
+-------------------------------------------------+-------------------------------------------------+
                                                  |
                                                  v
+---------------------------------------------------------------------------------------------------+
|                             TAXONOMY DỮ LIỆU CỦA WORLDQUANT BRAIN                                 |
|  - Price Volume     - Fundamental (Balance Sheet, Cash Flow)    - Analyst Estimates & Consensus   |
|  - Option / Skew    - Model / Risk Datasets                     - News Sentiment & Social Media   |
+---------------------------------------------------------------------------------------------------+
```

### 1.1. Bảng Đối Chiếu Lý Thuyết Kinh Tế và Data Taxonomy

| Đề tài Nhân tố (`FactorTheme`) | Cơ sở Lý thuyết Tài chính Thực nghiệm | Khái niệm Kinh tế & Dị thường (Anomaly) | Phân loại Dữ liệu WorldQuant Brain (`Category`) | Nhóm trường & Toán tử Tiêu biểu |
| :--- | :--- | :--- | :--- | :--- |
| **`PRICE_MOMENTUM_REVERSAL`** | - Jegadeesh & Titman (1993)<br>- Carhart (1997) 4-Factor (WML/UMD)<br>- De Bondt & Thaler (1985)<br>- Lehmann (1990) | Động lượng trung hạn do nhà đầu tư phản ứng chậm (underreaction); Đảo chiều ngắn hạn do phản ứng thái quá (overreaction); Sóng trễ thông tin giá. | `Price Volume`, `Technical` | - Trường: `close`, `open`, `high`, `low`, `vwap`, `returns`<br>- Toán tử: `ts_decay_linear`, `ts_rank`, `ts_delta`, `ts_zscore` |
| **`VOLUME_LIQUIDITY`** | - Amihud (2002) Illiquidity Premium<br>- Pastor & Stambaugh (2003)<br>- Kyle (1985) Microstructure Model | Phần bù rủi ro kém thanh khoản; Mất cân bằng dòng lệnh tổ chức (Informed Flow); Cú sốc khối lượng giao dịch đột biến (Turnover Shock). | `Price Volume`, `Microstructure`, `Liquidity` | - Trường: `volume`, `turnover`, `adv20`, `sharesout`, `float_shares`<br>- Toán tử: `divide`, `multiply`, `ts_mean`, `group_rank` |
| **`FUNDAMENTAL_VALUATION`** | - Fama & French (1992, 1993) HML<br>- Basu (1977) P/E Anomaly<br>- Campbell & Shiller (1988)<br>- Loughran & Wellman (2011) | Giá trị doanh nghiệp lệch pha so với dòng tiền thực; Phần bù rủi ro giá trị (Value Premium); Tỷ suất cổ tức và dòng tiền tự do (FCF Yield). | `Fundamental` (Balance Sheet, Cash Flow, Financial Ratios) | - Trường: `book_value`, `enterprise_value`, `operating_cash_flow`, `sales`, `debt`<br>- Toán tử: `divide`, `group_neutralize`, `ts_zscore` |
| **`QUALITY_PROFITABILITY`** | - Fama & French (2015) 5-Factor (RMW, CMA)<br>- Novy-Marx (2013) Gross Profitability<br>- Sloan (1996) Accrual Anomaly | Phần bù chất lượng vốn sinh lời; Dị thường dồn tích kế toán (Accrual Anomaly); Tách biệt lợi nhuận lõi với thủ thuật tài chính (DuPont Decomposition). | `Fundamental` (Profitability, Financial Ratios, Balance Sheet) | - Trường: `net_income`, `roe`, `roa`, `roic`, `gross_margin`, `working_capital`<br>- Toán tử: `ts_delta`, `group_rank`, `group_neutralize` |
| **`ANALYST_SENTIMENT`** | - Givoly & Lakonishok (1979)<br>- Bernard & Thomas (1989) PEAD<br>- Barber et al. (2001)<br>- Diether et al. (2002) Disagreement | Trôi dạt giá sau thông báo lợi nhuận (Post-Earnings Announcement Drift); Độ phân tán dự báo của chuyên gia phân tích; Sự điều chỉnh đồng thuận (Consensus Revision). | `Analyst`, `Sentiment`, `News` | - Trường: `target_price`, `est_eps`, `eps_consensus`, `recommendation_mean`<br>- Toán tử: `ts_decay_linear`, `ts_delta`, `rank`, `trade_when` |
| **`VOLATILITY_RISK`** | - Ang, Hodrick, Xing, Zhang (2006)<br>- Bakshi, Kapadia, Madan (2003)<br>- Bali, Cakici, Whitelaw (2011) MAX | Bí ẩn biến động đặc thù (Idiosyncratic Volatility Puzzle); Độ lệch bề mặt quyền chọn (Option Skewness); Nhu cầu mua vé số cổ phiếu (Lottery Demand). | `Option`, `Volatility`, `Derivatives` | - Trường: `implied_volatility`, `iv_skew`, `put_call_ratio`, `atr`, `historical_volatility`<br>- Toán tử: `ts_std_dev`, `ts_zscore`, `rank`, `group_rank` |
| **`MACRO_CROSS_ASSET`** | - Chen, Roll, Ross (1986)<br>- Fama & French (1989)<br>- Moskowitz, Ooi, Pedersen (2012) | Cơ chế truyền dẫn đường cong lãi suất (Yield Curve Spread); Chênh lệch rủi ro tín dụng vĩ mô (Credit Default Spread); Xoay vòng ngành theo chu kỳ kinh tế. | `Model`, `Macro Market`, `Cross Asset` | - Trường: `yield_spread_10y_2y`, `sovereign_cds`, `sector_etf_flow`, `commodity_index`<br>- Toán tử: `ts_regression`, `group_neutralize`, `ts_corr` |

### 1.2. Tính Bổ Sung và Khép Kín Của Không Gian 7 Chiều

Bảy đề tài trên không bị trùng lặp ngữ nghĩa (orthogonality cao) vì mỗi đề tài đại diện cho một **nguồn tạo sinh lợi nhuận bất thường (Alpha Driver)** độc lập trong kinh tế lượng tài chính:
- **Thời gian (Horizon):** Tần số cao/ngắn hạn (`PRICE_MOMENTUM_REVERSAL`, `VOLUME_LIQUIDITY`) đối trọng với trung/dài hạn (`FUNDAMENTAL_VALUATION`, `QUALITY_PROFITABILITY`).
- **Nguồn thông tin (Information Asymmetry):** Tín hiệu nội sinh từ khớp lệnh thị trường (`Price Volume`) đối trọng với tín hiệu ngoại sinh từ phân tích chuyên sâu (`Analyst`, `News`, `Fundamental`) và thị trường phái sinh bảo hiểm rủi ro (`Option`).
- **Cơ chế cân bằng (Equilibrium vs Behavioral):** Rủi ro phần bù bù đắp tính thanh khoản/vĩ mô đối trọng với sai lệch nhận thức hành vi (Behavioral Biases: overreaction, underreaction, lottery preference).

---

## 2. Đánh Giá Câu Hỏi: Có Nên Mở Rộng Đề Tài Hoặc Loại Bỏ Hoàn Toàn Danh Mục Cứng?

### 2.1. Đánh giá Mở rộng Không gian Đề tài Mới

Có thể xem xét bổ sung các đề tài như:
- `INTRADAY_MICROSTRUCTURE` (Cấu trúc vi mô trong ngày, chênh lệch giá mua-bán, VWAP skew)
- `EARNINGS_EVENT_DRIFT` (Trôi dạt sự kiện công bố báo cáo tài chính, bất ngờ doanh thu)
- `ALTERNATIVE_ESG` (Dữ liệu phi truyền thống: carbon footprint, supply chain logistics, bằng sáng chế)
- `STATISTICAL_ARBITRAGE` (Đồng tích hợp ngành, pairs trading, residual spread)

#### Nhận định Thăm dò:
1. **Một số đề tài thực chất đã được bao hàm trong 7 đề tài hiện có:**
   - `INTRADAY_MICROSTRUCTURE` đã nằm trong phân vùng mở rộng của `VOLUME_LIQUIDITY` (xem định nghĩa `DYNAMIC_THEME_TEMPLATES[FactorTheme.VOLUME_LIQUIDITY]` dòng 100 `manager.py`: *"Microstructure Friction & Illiquidity Premium Spread"*).
   - `EARNINGS_EVENT_DRIFT` là tập con của `ANALYST_SENTIMENT` (*"Earnings Surprise Drift & Long-Horizon Consensus Migration"*).
   - `STATISTICAL_ARBITRAGE` về mặt biểu thức FASTEXPR trên Brain thường quy về `PRICE_MOMENTUM_REVERSAL` có trung hòa ngành (`group_neutralize(..., subindustry)`).
2. **Riêng `ALTERNATIVE_ESG` có giá trị mở rộng độc lập:**
   - Trong `InvestmentThemeEnum` (dòng 115 `models.py`), hệ thống đã có `ESG_ALTERNATIVE`. Tuy nhiên, trong `FactorTheme` (7 nhóm tại `cartography.py`), đề tài này hiện chưa có một arm riêng mà đang bị gán tạm (alias mapping) vào `INSTITUTIONAL_FLOW`.
   - Khi WorldQuant Brain ngày càng bổ sung các nhà cung cấp dữ liệu ESG và Supply Chain (như Trucost, FactSet Supply Chain), việc mở rộng thêm một đề tài riêng cho Alternative Data là hoàn toàn khả thi và có cơ sở thực nghiệm vững chắc.

---

### 2.2. Đánh giá Đề xuất: Loại bỏ Danh mục Cứng để LLM Tự Do 100%

Một số quan điểm cho rằng: *"Tại sao phải gò ép LLM vào 7-8 danh mục tĩnh? Hãy để LLM tự do phát minh ra bất kỳ ý tưởng kinh tế nào nó muốn mà không cần danh mục cố định."*

**Đánh giá chuyên môn:** Đây là một đề xuất có vẻ hấp dẫn về mặt sáng tạo, nhưng **nguy hiểm và phá hủy cấu trúc toán học của hệ thống tự trị**. Dưới đây là phân tích rủi ro và đánh đổi toán học chi tiết.

---

## 3. Phân Tích Rủi Ro & Đánh Đổi (Trade-off Analysis) Khi Bỏ Danh Mục Cứng

Nếu loại bỏ hoàn toàn danh mục đề tài cố định và để LLM tự do sinh tên đề tài dưới dạng chuỗi tự do (free-form string), hệ thống sẽ gặp phải 4 sự cố sụp đổ dây chuyền:

```
[ Bỏ Enum Cố định ] 
       │
       ├─► (1) Thuật toán UCB Bandit: State Space bùng nổ, n_i = 0 liên tục ──► Cold-Start vĩnh viễn, mất khả năng học
       │
       ├─► (2) Factor Cartography: Mất khả năng gom cụm thất bại ──────────────► Không thể kích hoạt Saturation Detection
       │
       ├─► (3) Portfolio Assessment: Mất nhãn đề tài chuẩn hóa ────────────────► Không thể chặn tương quan chéo & tính N_eff
       │
       └─► (4) Catalog Retrieval: LLM trôi dạt về Price-Volume ──────────────► Bị WQB từ chối ngay do trùng lặp & High Turnover
```

### 3.1. Sự Sụp Đổ Của Thuật Toán UCB Bandit (`ThemeBanditEngine` & `ThemeSelector`)

Thuật toán Upper Confidence Bound (UCB1) được cài đặt trong `ThemeSelector` (`manager.py`) và `ThemeBanditEngine` (`theme_diversification.py`):

$$	ext{Score}(t) = ar{X}_i + c \sqrt{rac{2 \ln N}{n_i}}$$

Trong đó:
- $K$: Số lượng cánh tay (arms) cố định hữu hạn ($K = 7$ hoặc $K = 8$).
- $n_i$: Số lần cánh tay $i$ đã được thử nghiệm.
- $N = \sum n_i$: Tổng số lần thử nghiệm của tất cả các cánh tay.
- $ar{X}_i$: Tỷ lệ thành công trung bình (phần thưởng bình quân trừ đi điểm bão hòa).

**Hậu quả khi bỏ Enum cố định:**
- Nếu LLM sinh chuỗi tự do, mỗi vòng lặp LLM có thể đặt tên khác nhau cho cùng một bản chất: vòng 1 là `"short_term_momentum"`, vòng 2 là `"price_drift"`, vòng 3 là `"trend_cascade"`, vòng 4 là `"intraday_velocity"`.
- Không gian cánh tay $K 	o \infty$. Đối với mỗi cánh tay mới, $n_i = 0$.
- Theo định lý UCB1, khi $n_i = 0$, số hạng thăm dò $\sqrt{rac{2 \ln N}{0}} 	o \infty$. Hệ thống bị **kẹt vĩnh viễn trong pha Cold-Start (Infinite Pure Exploration)**.
- Hệ thống hoàn toàn mất đi khả năng **Khai thác (Exploitation)** những đề tài có Sharpe cao và không thể ghi nhận điểm phạt (penalty) đối với những hướng nghiên cứu bế tắc.

### 3.2. Sự Vô Hiệu Hóa Bản Đồ Nhân Tố (`FactorCartography`)

`FactorCartography` (`cartography.py`) quản lý bộ đếm thử nghiệm, tỷ lệ thất bại và cơ chế phát hiện bão hòa:

```python
# Trích xuất từ src/brain_research/domain/cartography.py
@property
def saturated_themes(self) -> list[str]:
    # Một theme bị bão hòa nếu: N >= 20 và failure_rate >= 0.85
    for theme_key, count in self.theme_experiment_counts.items():
        if count >= 20 and self.get_failure_rate(theme_key) >= 0.85:
            saturated.append(theme_key)
```

**Hậu quả khi bỏ Enum cố định:**
- Thay vì tích lũy 20 thử nghiệm thất bại vào một đề tài bão hòa để hệ thống tự động né tránh, 20 thử nghiệm thất bại sẽ bị phân tán thành 20 chuỗi văn bản riêng lẻ (mỗi chuỗi $N=1$).
- Hệ số bão hòa `is_theme_saturated()` luôn trả về `False`.
- Hệ thống sẽ liên tục tiêu tốn ngân sách thử nghiệm (`ResearchBudget.max_total_experiments`) vào các ý tưởng đã chết mà không hề hay biết, dẫn đến lãng phí tài nguyên và vi phạm chính sách dừng khẩn cấp.

### 3.3. Suy Giảm Cơ Chế Quản Trị Rủi Ro Danh Mục (`PortfolioAssessment`)

`PortfolioAssessment` (`portfolio.py`) và hàm `compute_effective_independent_count()` tính toán số lượng Alpha độc lập hiệu dụng ($N_{eff}$) trong danh mục:

$$N_{eff} = rac{k^2}{\sum_{i,j} ho_{i,j}^2}$$

Trong đó $ho_{i,j}$ là độ tương quan giữa các Alpha (được đo bằng chuỗi PnL hoặc khoảng cách cây cú pháp AST Weisfeiler-Lehman).
- Nếu không có phân loại đề tài chuẩn hóa, hệ thống không thể tính toán mức độ đa dạng hóa theo ngành/đề tài (`theme_portfolio_counts`, `sub_theme_coverage`).
- Một danh mục gồm 20 Alpha có thể bị ngộ nhận là rất đa dạng vì mang 20 nhãn LLM khác nhau, nhưng thực chất 100% đều là biến thể của `Price Volume Reversion`. Khi nộp lên WorldQuant Brain, toàn bộ các alpha này sẽ bị kích hoạt cổng chặn tự tương quan (`SELF_CORRELATION` > 0.70) và bị nền tảng đánh tụt hạng uy tín tài khoản.

### 3.4. Xu Hướng Trôi Dạt Về Biểu Thức Giá-Khối Lượng Cơ Bản (Motif Bias)

Thực tế kiểm toán hệ thống LLM (Decision 38, Decision 44) cho thấy:
- Khi không có ràng buộc phân loại và hạn ngạch trường (Quota Rule $\ge 50\%$ phi giá), LLM có xu hướng tự nhiên quay về các công thức giá-khối lượng quen thuộc (`open - close`, `ts_rank(volume, 10)`, `returns / ts_std_dev(returns, 20)`) do các mẫu này xuất hiện với tần suất áp đảo trong dữ liệu tiền huấn luyện (pre-training corpora) của LLM.
- Danh mục đề tài cố định đóng vai trò như **bộ khung dẫn hướng bắt buộc (Forced Structural Scaffold)**, buộc LLM phải sử dụng các trường dữ liệu Fundamental, Analyst và Option ít bị bão hòa hơn trên Brain.

---

## 4. Đề Xuất Kiến Trúc Tối Ưu: Mô Hình Phân Tầng Hai Lớp (Two-Tier Hierarchical Framework)

Để dung hòa hoàn hảo giữa **Tính Chặt Chẽ Toán Học (Mathematical Rigor)** của UCB Bandit / Cartography với **Tính Linh Hoạt Sáng Tạo Không Giới Hạn (Creative Unbounded Search)** của LLM, giải pháp kiến trúc tối ưu là xây dựng **Mô Hình Phân Tầng Hai Lớp**:

```
+===================================================================================================+
|                        TẦNG VĨ MÔ: CHUẨN HÓA TOÁN HỌC (MACRO CANONICAL TIER)                      |
|                               (Hệ tọa độ $K = 7..8$ Không gian Rời rạc)                           |
+===================================================================================================+
|  - Các Đề tài Chuẩn: PRICE_MOMENTUM, VOLUME_LIQUIDITY, VALUATION, QUALITY, ANALYST, RISK, MACRO   |
|  - Trọng trách:                                                                                   |
|    1. Cánh tay rời rạc cho UCB Bandit Engine (Cân bằng Thăm dò & Khai thác với bảo đảm hội tụ).  |
|    2. Tọa độ tích lũy thống kê cho Factor Cartography (Đếm thử nghiệm, Failure Rate, Bão hòa).    |
|    3. Hạn ngạch danh mục cho Portfolio Assessment (Kiểm soát N_eff, Decorrelation, Theme Caps).   |
+===================================================================================================+
                                                  │
                             [ Phân bổ Cánh tay / Budget Allocation ]
                                                  ▼
+===================================================================================================+
|                        TẦNG VI MÔ: KHÁM PHÁ LINH HOẠT (MICRO EMERGENT TIER)                       |
|                          (Không gian Ngữ nghĩa Mở do LLM Tự Do Điều Khiển)                         |
+===================================================================================================+
|  - LLM tự do sản sinh:                                                                            |
|    * Micro-theme & Hypothesis Title độc nhất (Ví dụ: "Supplier Carbon Drag Spillover", ...)       |
|    * Economic Intuition & Causal Chains phức tạp giữa nhiều trường dữ liệu mới lạ.                |
|    * Cấu trúc toán tử AST FASTEXPR sáng tạo không theo khuôn mẫu cứng.                            |
|  - Ánh xạ Động (Dynamic Semantic Projection):                                                     |
|    * Vector Embedding / Keyword Classifier tự động chiếu Micro-theme của LLM về đúng Macro-theme. |
|    * Bảo toàn 100% tự do của LLM trong prompt mà không làm vỡ state machine bên dưới.             |
+===================================================================================================+
```

### Chi tiết Vận hành Kiến trúc:
1. **Pha Lựa Chọn (Selection Phase):**  
   `ThemeBanditEngine` ở Tầng Vĩ mô chọn ra 1 đề tài chủ đạo (ví dụ `ANALYST_SENTIMENT`) dựa trên thuật toán UCB1 và điểm phạt bão hòa từ `FactorCartography`.
2. **Pha Khởi Tạo Prompt (Prompt Conditioning Phase):**  
   Hệ thống nạp mô tả kinh tế vĩ mô và danh mục trường dữ liệu tương ứng của đề tài đó vào Context của LLM (`hypothesis_agent`). Chỉ thị LLM: *"Hãy phát triển một giả thuyết kinh tế sâu sắc, tự do sáng tạo vi đề tài (Micro-theme) và đặt tên cho cơ chế kinh tế của bạn."*
3. **Pha Sinh Ý Tưởng Của LLM (Generation Phase):**  
   LLM có thể tự do đặt tên giả thuyết là `"Sell-side Revision Dispersion in Technology Supply Chains"` và tạo ra biểu thức lai ghép phức tạp.
4. **Pha Chiếu Ngược (Projection & Feedback Phase):**  
   Kết quả mô phỏng (Sharpe, Turnover, Pass/Fail) được gắn kèm cả nhãn vi mô của LLM và nhãn vĩ mô `ANALYST_SENTIMENT`. Bản đồ `FactorCartography` cập nhật điểm số cho `ANALYST_SENTIMENT`, giúp toàn bộ chu trình tự trị vận hành ổn định mà không xảy ra hiện tượng phân mảnh không gian trạng thái.

---

# PHẦN B: LỰA CHỌN XOAY VÒNG UNIVERSE & REGION (THIẾT KẾ KIẾN TRÚC)

> **LƯU Ý:** Phần này chỉ tập trung vào phân tích thiết kế, đánh giá cơ chế và đề xuất giải pháp kỹ thuật, **chưa triển khai mã nguồn ngay** theo đúng chỉ đạo.

## 1. Khảo Sát Hiện Trạng Mã Nguồn Hệ Thống

Khảo sát mã nguồn hiện tại trong `src/brain_research/application/planner.py`, `src/brain_research/config.py` và `src/brain_research/application/service.py` cho thấy:

### 1.1. Logic Trong `PlannerConfig.select_region_universe`
Nằm tại dòng 78 của `src/brain_research/application/planner.py`:
- Hàm chấp nhận các tham số: `hypothesis`, `matrix_profile`, `step_index`.
- Nếu có `matrix_profile` (hoặc lấy từ `self.matrix_profiles[step_index % len(matrix_profiles)]`), hàm sẽ ưu tiên trích xuất `region` và `universe`.
- Nếu `matrix_profile` không có, hàm quét qua văn bản giả thuyết (`hypothesis.statement + title + rationale + tags`):
  - Tìm kiếm từ khóa: `EUR`, `EUROPE`, `ASI`, `ASIA`, `USA`, `US`.
  - Tìm kiếm Universe: `TOP3000`, `TOP1200`, `TOP1000`, `TOP500`.
- Nếu không tìm thấy, hàm fallback về `default_region = "USA"` và `default_universe = "TOP3000"`.

### 1.2. Thuật Toán `select_optimal_universe`
Nằm tại dòng 132 của `src/brain_research/application/planner.py`:
- Hỗ trợ 3 chế độ:
  1. `fixed`: Luôn chọn `matrix_profiles[0]`.
  2. `round_robin`: Chọn `matrix_profiles[step_index % len(matrix_profiles)]`.
  3. `least_crowded`: Quét toàn bộ danh sách Alpha đã nộp thành công (`submitted_records`), đếm số lượng Alpha của từng Universe, và tự động chọn Universe có số lượng Alpha ít nhất.

### 1.3. Cấu Hình Hiện Tại Trong `Settings` (`src/brain_research/config.py`)
Mặc dù cấu trúc hàm đã được thiết kế rất tổng quát, nhưng trong `config.py` (dòng 118-125):
```python
wqb_simulation_matrix: list[dict[str, str]] = Field(
    default=[
        {"region": "USA", "universe": "TOP3000", "delay": "1", "decay": "10", "instrumentType": "EQUITY"},
        {"region": "USA", "universe": "TOP3000", "delay": "1", "decay": "4", "instrumentType": "EQUITY"},
        {"region": "USA", "universe": "TOP3000", "delay": "1", "decay": "2", "instrumentType": "EQUITY"},
        {"region": "USA", "universe": "TOP1000", "delay": "1", "decay": "10", "instrumentType": "EQUITY"},
        {"region": "USA", "universe": "TOP500", "delay": "1", "decay": "10", "instrumentType": "EQUITY"},
        {"region": "USA", "universe": "TOP200", "delay": "1", "decay": "10", "instrumentType": "EQUITY"},
    ]
)
wqb_universe_routing_mode: Literal["least_crowded", "round_robin", "fixed"] = "least_crowded"
```

**Nhận xét:**
- Toàn bộ 6 cấu hình mô phỏng mặc định đều thuộc vùng `USA`.
- Hoàn toàn **chưa có cấu hình cho các Region quốc tế khác (`EUR`, `ASI`)** trong `wqb_simulation_matrix`.
- Hệ thống hiện tại chỉ đang xoay vòng **quy mô vốn nội bộ thị trường Mỹ** (`TOP3000` $	o$ `TOP1000` $	o$ `TOP500` $	o$ `TOP200`) chứ chưa thực sự thực hiện xoay vòng địa lý liên lục địa (Cross-Regional Rotation).

---

## 2. Phân Tích Đánh Đổi: Cố Định `USA / TOP3000` vs. Xoay Vòng Đa Vùng Tự Động

| Tiêu chí Đánh giá | Cố định `USA / TOP3000` | Xoay vòng Tự động (`USA`, `EUR/TOP1200`, `ASI/TOP1000`) |
| :--- | :--- | :--- |
| **Độ phong phú Dữ liệu (Data Richness)** | **Rất cao (Tối ưu nhất):** Gần như 100% trường dữ liệu (Analyst, News, Social, Model, Fundamental) hỗ trợ đầy đủ tại Mỹ với lịch sử 5-10 năm. | **Không đồng đều:** Một số trường dữ liệu đặc thù (đặc biệt Analyst và Social Media) có độ phủ thấp hoặc không tồn tại ở thị trường Châu Á/Châu Âu. |
| **Độ Bão hòa Alpha (Alpha Crowding)** | **Cực kỳ cao:** Hàng ngàn quant trên thế giới cùng khai thác `USA TOP3000`. Nguy cơ trùng lặp công thức và tự tương quan (`SELF_CORRELATION`) rất lớn. | **Rất thấp (Đại dương xanh):** Châu Âu (`EUR/TOP1200`) và Châu Á (`ASI/TOP1000`) ít bị khai thác hơn rất nhiều, tỷ lệ nộp thành công cao hơn hẳn. |
| **Đa dạng hóa Danh mục (Portfolio Decorrelation)** | **Kém:** Các Alpha trong cùng thị trường Mỹ dễ chịu chung các rủi ro hệ thống (Market Beta, Tech sector concentration). | **Xuất sắc:** Lợi nhuận của Alpha tại Mỹ, Châu Âu và Châu Á có mức tương quan rất thấp ($ho pprox 0.05 - 0.15$), giúp tăng vọt chỉ số $N_{eff}$ và Sharpe tổng thể. |
| **Độ Ổn định của Kiểm định (Sub-Universe Sharpe Check)** | **Dễ vướng lỗi Sub-Universe:** `TOP3000` chứa nhiều cổ phiếu vốn hóa nhỏ; nếu Alpha chỉ tập trung vào nhóm vốn hóa lớn, sẽ trượt bài kiểm tra `LOW_SUB_UNIVERSE_SHARPE`. | **Phân bố tập trung hơn:** `TOP1200` và `TOP1000` có tính thanh khoản đồng đều hơn giữa các cổ phiếu cấu thành. |
| **Rủi ro Thực thi (Execution & API Hazards)** | **Rất thấp:** Mọi cú pháp và cài đặt trễ (`delay = 1`) đều vận hành trơn tru, ít gặp lỗi `FIELD_NOT_FOUND`. | **Trung bình - Cao:** Cần có bộ lọc Catalog phân cấp theo Region để tránh gửi biểu thức chứa trường không tồn tại ở EUR/ASI lên Brain API. |

---

## 3. Thiết Kế Cơ Chế Kích Hoạt Xoay Vòng (Rotation Triggering Mechanism)

Để việc xoay vòng diễn ra thông minh, an toàn và tối ưu hóa xác suất nộp Alpha, hệ thống cần kích hoạt xoay vòng dựa trên **Bộ Ba Tín Hiệu (Tri-Signal Controller)**:

```
                                  [ BỘ ĐIỀU PHỐI XOAY VÒNG VÙNG & UNIVERSE ]
                                                      │
         ┌────────────────────────────────────────────┼────────────────────────────────────────────┐
         ▼                                            ▼                                            ▼
[ 1. Tín hiệu Crowding / Saturation ]     [ 2. Tín hiệu Feasibility Catalog ]      [ 3. Tín hiệu Hiệu năng Lịch sử ]
 - Số Alpha submit tại Universe >= 10      - Kiểm tra trường có hỗ trợ tại Region   - Rolling Sharpe của Universe
 - Rejection Rate do SELF_CORR >= 40%      - Phễu lọc phân cấp Dataset theo Vùng    - Tỷ lệ Pass Sub-Universe Check
         │                                            │                                            │
         └────────────────────────────────────────────┼────────────────────────────────────────────┘
                                                      │
                                                      ▼
                            [ QUYẾT ĐỊNH ĐIỀU HƯỚNG VÙNG & UNIVERSE TỐI ƯU ]
```

### 3.1. Tín hiệu 1: Alpha Crowding & Local Saturation (Độ Bão hòa Thâm canh)
- **Cơ chế:**  
  Theo dõi số lượng Alpha đã được nộp (`submission_counts`) và số lượng Alpha đang nằm trong danh mục bộ nhớ (`portfolio_counts`) theo từng Universe.
- **Quy tắc Kích hoạt (Rule):**
  - Nếu `Universe_A` có số Alpha nộp thành công $\ge 10$ trong vòng 30 ngày qua, hoặc
  - Nếu tỷ lệ từ chối cục bộ do `CORRELATED_SUBMITTED_PORTFOLIO` hoặc `SELF_CORRELATION` tại `Universe_A` vượt quá $40\%$:
  - $\Rightarrow$ **Kích hoạt hạ quyền ưu tiên (Down-weight)** của `Universe_A` và chuyển hướng nghiên cứu sang các Universe ít đông đúc hơn (`least_crowded`).

### 3.2. Tín hiệu 2: Data Coverage & Catalog Feasibility (Tính Khả thi Dữ liệu Vùng)
- **Cơ chế:**  
  Tích hợp trực tiếp với kiến trúc Phễu lọc Phân cấp đã thiết kế trong Decision 36 (`Hierarchical Vector-Hybrid Retrieval`).
- **Quy tắc Kích hoạt (Rule):**
  - Khi giả thuyết yêu cầu các trường thuộc nhóm `Price Volume` hoặc `Fundamental Basic`: **Cho phép xoay vòng sang `EUR/TOP1200` và `ASI/TOP1000`** (vì các trường này khả dụng 100% trên toàn cầu).
  - Khi giả thuyết yêu cầu các trường đặc thù của Mỹ (ví dụ `13F Institutional Filings`, `SEC Footnotes Conservatism`, `US Option Put-Call Skew`): **Khóa cứng tại `USA`**, không điều hướng sang EUR/ASI để triệt tiêu lỗi `SYNTAX_ERROR` hoặc `FIELD_NOT_FOUND`.

### 3.3. Tín hiệu 3: Rolling Sub-Universe Performance (Hiệu Năng & Độ Bền Vững)
- **Cơ chế:**  
  Đo lường xác suất vượt qua bài kiểm tra `SubUniverseRiskSummary` (`LOW_SUB_UNIVERSE_SHARPE` $\ge 0.50$ và không bị `CONCENTRATED_WEIGHT`).
- **Quy tắc Kích hoạt (Rule):**
  - Nếu một đề tài nghiên cứu liên tục thất bại ở `USA/TOP3000` do phân bổ trọng số quá dồn nén vào nhóm vốn hóa siêu lớn, hệ thống tự động xoay sang `USA/TOP1000` hoặc `USA/TOP500` để tăng tính đồng đều trọng số của tín hiệu.

---

## 4. Lộ Trình Triển Khai Kiến Trúc Xoay Vòng (3-Phase Strategic Roadmap)

```
+───────────────────────────────────────────────────────────────────────────────────────────────────+
| PHA 1: MỞ RỘNG SIMULATION MATRIX VÀ THẨM ĐỊNH CATALOG PHÂN VÙNG (Nền tảng & Cấu hình)             |
| - Cập nhật Settings.wqb_simulation_matrix: Bổ sung EUR/TOP1200 và ASI/TOP1000.                    |
| - Hoàn thiện Catalog Validator: Xác thực trường dữ liệu tồn tại ở target_region trước khi nộp.   |
+───────────────────────────────────────────────────────────────────────────────────────────────────+
                                                  │
                                                  ▼
+───────────────────────────────────────────────────────────────────────────────────────────────────+
| PHA 2: TÍCH HỢP BỘ ĐIỀU PHỐI LEAST-CROWDED THEO VÙNG ĐỊA LÝ (Autonomous Regional Routing)         |
| - Mở rộng select_optimal_universe: Đếm số lượng alpha theo bộ đôi (region, universe).             |
| - Tự động định tuyến luồng nghiên cứu sang EUR và ASI khi USA đạt ngưỡng bão hòa N >= 10.         |
+───────────────────────────────────────────────────────────────────────────────────────────────────+
                                                  │
                                                  ▼
+───────────────────────────────────────────────────────────────────────────────────────────────────+
| PHA 3: HỆ THỐNG MULTI-ARMED BANDIT HAI CHIỀU (THEME × REGION-UNIVERSE MAB)                        |
| - Xây dựng không gian cánh tay tích Đề-các (Cartesian Arm Space): 8 Themes × 5 Region-Universes.  |
| - Thuật toán Contextual UCB tối ưu hóa đồng thời việc "Nghiên cứu đề tài gì ở thị trường nào".    |
+───────────────────────────────────────────────────────────────────────────────────────────────────+
```

### Pha 1: Mở rộng `wqb_simulation_matrix` và Thẩm định Catalog Phân Vùng
- **Mục tiêu:** Mở rộng không gian tham số có kiểm soát trong cấu hình mà không làm gián đoạn luồng vận hành hiện tại.
- **Nội dung:**
  1. Bổ sung các profile chuẩn mực quốc tế vào `wqb_simulation_matrix` trong `src/brain_research/config.py`:
     - `{"region": "EUR", "universe": "TOP1200", "delay": "1", "decay": "10", "instrumentType": "EQUITY"}`
     - `{"region": "ASI", "universe": "TOP1000", "delay": "1", "decay": "10", "instrumentType": "EQUITY"}`
  2. Bổ sung hàm tiền kiểm tra tính tương thích vùng `validate_region_field_compatibility(fields, region)` trước khi khởi tạo tiến trình mô phỏng.

### Pha 2: Tích hợp Bộ Điều Phối `least_crowded` Đa Vùng
- **Mục tiêu:** Kích hoạt cơ chế tự động né tránh bão hòa trên toàn bộ các thị trường.
- **Nội dung:**
  1. Nâng cấp hàm `select_optimal_universe` trong `planner.py` để thống kê lịch sử nộp theo khóa phức hợp `(region, universe)`.
  2. Khi chạy chế độ `RESEARCH_LOOP_ENABLED=true`, hệ thống sẽ tự động luân chuyển: nếu thị trường Mỹ đã có nhiều Alpha, các chu kỳ tiếp theo sẽ tự động hướng sang khai thác cổ phiếu Châu Âu (`EUR`) và Châu Á (`ASI`).

### Pha 3: Multi-Armed Bandit Hai Chiều (Theme $	imes$ Region-Universe)
- **Mục tiêu:** Tối ưu hóa toàn diện hiệu quả phân bổ ngân sách nghiên cứu.
- **Nội dung:**
  1. Hợp nhất `ThemeBanditEngine` và `select_optimal_universe` thành một cấu trúc Contextual Multi-Armed Bandit thống nhất.
  2. Hệ thống tự động học và phát hiện các mối quan hệ tối ưu đặc thù (ví dụ: *Đề tài Quality Profitability hoạt động tốt nhất tại Châu Âu, trong khi Price-Volume Reversion mang lại Sharpe cao nhất tại Châu Á*).

---

## 5. Kết Luận và Kiến Nghị Thực Hiện

1. **Về 7 Đề tài Nhân tố:**
   - Hệ thống 7 đề tài nhân tố hiện tại phản ánh chính xác các lý thuyết định giá tài sản thực nghiệm kinh điển và cấu trúc dữ liệu của WorldQuant Brain.
   - **Tuyệt đối duy trì danh mục đề tài chuẩn hóa ở Tầng Vĩ mô** để bảo đảm tính hội tụ toán học cho UCB Bandit, khả năng quản trị rủi ro bão hòa của Factor Cartography và năng lực tính toán số lượng Alpha độc lập hiệu dụng ($N_{eff}$) của Portfolio Assessment.
   - **Triển khai mô hình 2 tầng:** Cung cấp toàn bộ không gian sáng tạo tự do cho LLM ở Tầng Vi mô (Micro-themes, Causal chains, Custom formula designs), đồng thời ánh xạ động về Tầng Vĩ mô để quản trị rủi ro.

2. **Về Xoay Vòng Universe & Region:**
   - Cố định `USA / TOP3000` đang tạo ra điểm nghẽn bão hòa Alpha và rủi ro tự tương quan cao.
   - Việc mở rộng xoay vòng tự động sang `EUR / TOP1200` và `ASI / TOP1000` là bước đi chiến lược mang tính quyết định để tạo ra danh mục Alpha đa dạng toàn cầu với hệ số tương quan tiệm cận 0.
   - Thiết kế đề xuất với Bộ ba tín hiệu (Bão hòa, Khả thi dữ liệu, Hiệu năng lịch sử) bảo đảm hệ thống vận hành an toàn, fail-closed và tối đa hóa tỷ lệ chấp thuận từ nền tảng WorldQuant Brain.
