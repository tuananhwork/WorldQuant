# Đặc tả Kỹ thuật — Tách biệt Pool Lai ghép Crossover và Xoay tua Đa dạng hóa Theme & Data Field

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-06  
**Mục tiêu:** Đặc tả chi tiết các thay đổi mã nguồn nhằm (1) loại trừ hiện tượng lây nhiễm bias từ các alpha đã nộp (submitted alphas) vào cơ chế lai ghép AST Crossover, (2) xóa bỏ hardcode hypothesis Price/Volume trong `service.py`, (3) thiết lập cơ chế xoay tua Theme (Round-Robin / Multi-Armed Bandit), và (4) thực thi hạn ngạch tối thiểu 50% Data Fields ngoài nhóm Price/Volume.  
**Nguồn tham chiếu:**
- `src/brain_research/domain/memory.py` (`hydrate_from_submitted_alphas`, `ResearchMemory`)
- `src/brain_research/graph/autonomous.py` (`_research_decision`, AST Crossover branch)
- `src/brain_research/application/service.py` (`_build_research_packet`, loop initialization)
- `src/brain_research/application/manager.py` (`ResearchOpportunityEngine`, `FactorTheme`)
- `docs/decisions/worldquant-brain-crossover-debiasing-and-theme-round-robin.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`

**Assumption:**
1. Các alpha đã nộp vào WorldQuant Brain (OS stage) là các tín hiệu bão hòa (`saturated`), tuyệt đối không được dùng làm vật liệu lai ghép di truyền trong `promising_alphas`.
2. Hệ thống đã có sẵn 7 `FactorTheme` định lượng chuẩn mực trong `src/brain_research/domain/cartography.py`.

**Người/agent tạo:** Architect Agent & Claude Code  
**Change log:** 2026-09-06 — Khởi tạo đặc tả kỹ thuật chi tiết sau audit.

---

## 1. Phân tích Nguyên nhân Kỹ thuật (Root Cause Analysis)

### 1.1. Lây nhiễm Bias qua AST Crossover (Exploitation Phase)
- **Vị trí:** `src/brain_research/graph/autonomous.py` dòng 1817–1834 và `src/brain_research/domain/memory.py` dòng 1212–1215.
- **Cơ chế lỗi:**
  1. Khi khởi động ứng dụng, `service.py` gọi `memory.hydrate_from_submitted_alphas(store.list_submitted())`.
  2. Tại `memory.py`, hàm này thực hiện:
     ```python
     # Add to promising_alphas as verified historical winners
     if expr not in self.promising_alphas:
         self.promising_alphas.append(expr)
     ```
     Toàn bộ ~31 alpha đã nộp (OS stage) bị đưa thẳng vào danh sách `promising_alphas`.
  3. Khi một candidate mới đạt trạng thái near-pass (`Sharpe >= 1.0`) và cần lai ghép để thoát cực tiểu địa phương, nếu chưa có experiment khác trong vòng lặp hiện tại, hệ thống bốc một biểu thức ngẫu nhiên từ `promising_alphas` làm `parent_b` để lai ghép AST (`ASTGeneticEngine.crossover`).
  4. Hậu quả: Con lai (offspring) nhận các cây con AST từ các alpha cũ đã nộp. Vì các alpha cũ đã bão hòa trong portfolio, con lai này bị tăng vọt `self_correlation >= 0.70` và bị đánh trượt ngay tại chốt kiểm duyệt tương quan.

### 1.2. Khóa cứng Không gian Khám phá (Exploration Phase)
- **Vị trí:** `src/brain_research/application/service.py` dòng 477.
- **Cơ chế lỗi:**
  Hàm `_build_research_packet` hardcode:
  ```python
  def _build_research_packet(self, uris: list[str]) -> ResearchPacket:
      return self.research_agent.build_packet(
          uris,
          hypothesis="Find a bounded cross-sectional price/volume signal without look-ahead.",
      )
  ```
  Điều này khiến vòng lặp đầu tiên của workflow luôn bị ép chặt vào chủ đề "price/volume", vô hiệu hóa khả năng khám phá đa dạng các chủ đề khác ngay từ vạch xuất phát.

---

## 2. Đặc tả Kiến trúc Chi tiết (Detailed Specifications)

### 2.1. Nâng cấp ResearchMemory (`src/brain_research/domain/memory.py`)
1. **Làm sạch `hydrate_from_submitted_alphas`:**
   - Xóa bỏ hoàn toàn câu lệnh `self.promising_alphas.append(expr)`.
   - Giữ nguyên việc ghi nhận vào `self.known_correlations` (với `max_correlation = 1.0`) và `self.findings` (phục vụ few-shot prompt phân tích mẫu thất bại/thành công).
   - Thêm thuộc tính tùy chọn `submitted_alpha_exprs: list[str] = Field(default_factory=list)` nếu cần lưu danh sách alpha đã nộp cho mục đích báo cáo riêng biệt.
2. **Quy ước về `promising_alphas`:**
   - `promising_alphas` **chỉ** được nạp từ các alpha phát hiện được **trong chính phiên nghiên cứu hiện tại (in-session)** thông qua `record_successful_alpha` hoặc khi candidate đạt chuẩn near-pass trong runtime loop.

### 2.2. Kiểm duyệt Tương quan và Theme trong AST Crossover (`src/brain_research/graph/autonomous.py`)
1. **Lọc `parent_b` từ `promising_alphas`:**
   - Khi tìm `candidates_b` từ `mem_obj.promising_alphas`:
     - Bắt buộc kiểm tra `memory.is_known_correlated(p, threshold=0.70)`: Nếu `is_corr is True`, **loại bỏ** khỏi pool ứng viên `candidates_b`.
     - Nếu candidate hiện tại có gán `theme` (thông qua `current.current_hypothesis.theme` hoặc tag), ưu tiên các biểu thức trong `promising_alphas` thuộc cùng `theme`.
2. **Kiểm tra con lai sau Crossover (Post-crossover Validation):**
   - Sau khi sinh các `crossover_cands`, trước khi đưa vào hàng đợi:
     - Kiểm tra `is_known_correlated` của từng con lai với `known_correlations`. Nếu con lai có tương quan `>= 0.70` với bất kỳ alpha nào đã nộp, lập tức hủy bỏ con lai đó để tiết kiệm quota mô phỏng.

### 2.3. Xóa bỏ Hardcoded Hypothesis trong `service.py` (`src/brain_research/application/service.py`)
1. **Cập nhật `_build_research_packet`:**
   - Bổ sung tham số `theme: FactorTheme | str | None = None` và `hypothesis: str | None = None`.
   - Nếu không truyền hypothesis, hệ thống tự động suy ra hypothesis định hướng dựa trên `theme` được cấp từ `ResearchOpportunityEngine`.
2. **Khởi tạo động trong `run_autonomous_loop`:**
   - Lấy theme tiếp theo thông qua cơ chế Theme Selector (xem mục 2.4).
   - Cung cấp hypothesis theo theme vào seed packet thay vì chuỗi hardcode price/volume.

### 2.4. Cơ chế Xoay tua Theme (Round-Robin / Multi-Armed Bandit)
1. **Thêm module/method `select_next_research_theme`:**
   - Cài đặt trong `src/brain_research/application/manager.py` (thuộc `ResearchOpportunityEngine` hoặc độc lập).
   - Danh sách theme xoay tua gồm 7 nhóm chuẩn của `FactorTheme`:
     - `ANALYST_SENTIMENT`: "Analyst Consensus Revisions & Estimate Drift"
     - `QUALITY_PROFITABILITY`: "High-Quality Capital Efficiency & Profitability Spread"
     - `VOLATILITY_RISK`: "Idiosyncratic Volatility Anomalies & Tail Hedging"
     - `FUNDAMENTAL_VALUATION`: "Cross-Sectional Fundamental Valuation & Yield Disparities"
     - `MACRO_CROSS_ASSET`: "Intermarket Macro Shifts & Sector Rotation"
     - `VOLUME_LIQUIDITY`: "Volume-Weighted Liquidity Imbalance & Order Flow"
     - `PRICE_MOMENTUM_REVERSAL`: "Short-to-Medium Term Price Momentum & Mean Reversion"
   - **Chế độ Round-Robin:** Lần lượt duyệt tuần tự qua danh sách các theme dựa trên số lần lặp (`iteration_index % len(THEMES)`).
   - **Chế độ Multi-Armed Bandit (MAB / UCB1):**
     - Score = `Average_Reward(theme) + c * sqrt(ln(Total_Trials) / Trials(theme))`.
     - Trong đó Reward được tính dựa trên số lượng alpha pass hoặc độ thưa (novelty/low saturation) trong `FactorCartography`.

### 2.5. Hạn ngạch Trường Dữ liệu Phi Giá (>= 50% Non-Price/Volume Quota)
1. **Bộ lọc mẫu trường (Field Sampling Quota Guard):**
   - Trong `src/brain_research/application/manager.py` hoặc khi truyền catalog fields vào Alpha Generator:
   - Phân loại trường:
     - Nhóm Price/Volume: `close, open, high, low, volume, vwap, returns, adv20, turnover`...
     - Nhóm Non-Price/Volume: Các trường thuộc Fundamental (pe, pb, roe, fcf), Quality (gross_margin, roic), Analyst (target_price, eps_est_revisions), Volatility (iv_skew, historical_volatility)...
   - Quy tắc bắt buộc: Trong danh sách candidate fields cấp cho Generator trong mỗi lượt sinh, **ít nhất 50% số trường** phải thuộc nhóm Non-Price/Volume.

---

## 3. Ma trận Kiểm thử và Tiêu chuẩn Nghiệm thu (TDD Criteria)

1. **Test `promising_alphas` Isolation:**
   - `tests/unit/test_submitted_memory_hydration.py`: Sau khi hydrate 28 submitted alphas, `len(memory.known_correlations) == 28`, `len(memory.findings) == 28`, nhưng `len(memory.promising_alphas) == 0`.
2. **Test Crossover Fallback Safety:**
   - `tests/unit/test_analyze_and_crossover_enhancements.py`: Crossover fallback không bao giờ chọn một submitted alpha có tương quan `>= 0.70` trong `known_correlations`.
3. **Test Dynamic Seed Hypothesis:**
   - `tests/unit/test_theme_round_robin_and_field_diversity.py`: Kiểm tra `service._build_research_packet` sinh ra các hypothesis khác nhau theo theme, không còn chuỗi hardcode cũ.
4. **Test Theme Selector (Round-Robin & MAB):**
   - Kiểm tra xoay tua đủ 7 theme qua 7 lần gọi liên tiếp ở chế độ Round-Robin.
5. **Test 50% Non-Price Quota:**
   - Kiểm tra danh sách trường trả về cho generator luôn thỏa mãn `non_price_ratio >= 0.50`.