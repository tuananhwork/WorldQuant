# Quyết định Kiến trúc 200: Triệt Tiêu Hoàn Toàn Di Sản Theme Cứng và Thực Thi Phân Phối Nhân Tố Đa Miền Thuần Dữ Liệu (Eliminate Rigid Theme Legacy and Enforce True Multi-Domain Data Exploration)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-08  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Xóa bỏ triệt để di sản theme cứng và các bẫy fallback `PRICE_MOMENTUM_REVERSAL` còn sót lại trong codebase: (1) Thay thế fallback mặc định `PRICE_MOMENTUM_REVERSAL` và `market-neutral price signal` bằng cơ chế lấy mẫu ngẫu nhiên có trọng số hoặc xoay vòng khử bão hòa qua toàn bộ 14 categories và datasets; (2) Thiết lập Cơ chế Phạt Bão Hòa Đề Tài (Theme Saturation Penalty): tự động giảm 80% điểm số cơ hội của đề tài/nhóm trường dữ liệu đã bị lặp lại trong 2 iteration gần nhất; (3) Ép buộc hạn ngạch phân tầng dữ liệu (Factor Quota Enforcement): cấm biểu thức chỉ dùng thuần túy giá/khối lượng (Price/Volume), bắt buộc kết hợp ít nhất 1 trường phi-giá (Non-Price: Fundamental, Analyst, News/Sentiment, Options Flow) để kích hoạt kho 4,367 datafields và triệt tiêu nguy cơ tự trùng lặp tương quan Self-Correlation > 0.70 với các alpha đã nộp.  

**Nguồn tham chiếu:**  
- docs/dev_rules/AI_DOCUMENT_RULES.md  
- docs/dev_rules/CLAUDE.md  
- docs/decisions/187-eliminate-rigid-factor-theme-rotation-and-enforce-pure-data-driven-exploration.md  
- docs/decisions/199-pearson-self-correlation-and-gated-check-for-is-passed-alphas.md  
- Bằng chứng thực nghiệm: Trace `506751cf52e4f83b4e7e3c78ad526886` (Alpha `vR22NKXw` đạt Sharpe 1.96 nhưng trùng tương quan 0.923 với Alpha cũ `Vk6JedeY` do cùng kẹt motif Price-Volume Reversal).  

**Phạm vi tác động:**  
- `src/brain_research/application/manager.py`  
- `src/brain_research/graph/nodes/research_nodes.py`  
- `src/brain_research/graph/state.py`  
- `src/brain_research/application/planner.py`  
- `src/brain_research/agents/research_agent.py`  
- `src/brain_research/agents/alpha/modeler.py`  
- `tests/unit/test_eliminate_theme_legacy_adr200.py`  

---

## 1. Bối cảnh & Điểm Gãy Hệ Thống (Context & Problem Statement)

Dù `ADR-187` đã đặt mục tiêu "Pure Data-Driven Exploration", kiểm toán thực nghiệm 4 trace gần nhất (`3b80d734`, `506751cf`, `957277db`, `3cf0b960`) phát hiện hệ thống vẫn bị giam cầm 100% trong đề tài `PRICE_MOMENTUM_REVERSAL` vì 3 điểm nghẽn mã nguồn:
1. **Fallback cứng ở tầng khởi tạo state (`state.py`, `research_nodes.py`):**
   - `research_topic` mặc định là `"market-neutral price signal"`. Khi node `research_manager` kiểm tra `preferred_theme`, nó trả về `None`.
   - Khi không có preferred theme, `manager.py:760` và `manager.py:995` nhảy vào fallback cứng:
     `top_theme = top_opp.theme.value if top_opp else "PRICE_MOMENTUM_REVERSAL"`
     `return FactorTheme.PRICE_MOMENTUM_REVERSAL`.
2. **Thiên kiến thuật toán ưu tiên Price/Volume:**
   - Các trường Price/Volume có coverage 100% và không có NaN nên điểm khả thi (`feasibility_score`) của nhóm này luôn áp đảo hoàn toàn các nhóm Fundamental hay Analyst. Kết quả là `ranked_opps[0]` luôn luôn là Price/Volume.
3. **Vòng lặp kín dẫn đến trùng tương quan tự thân (> 0.70):**
   - Hậu quả nghiêm trọng: Candidate `vR22NKXw` đạt Sharpe 1.96, Fitness 1.15 nhưng bị sàn đánh FAIL vì tương quan **0.923** với alpha cũ `Vk6JedeY` (nộp từ tháng 9) do cả hai cùng lặp lại công thức `(price_diff) * (volume / adv20)`.
   - Kho 4,367 datafields trong `data/catalog_snapshot.json` (chứa hàng nghìn biến số tài chính, dự báo chuyên gia, phân tích ngành) hoàn toàn bị bỏ quên.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### A. Triệt Tiêu Hoàn Toàn Hardcoded Fallback Theme
1. **Loại bỏ chuỗi `PRICE_MOMENTUM_REVERSAL` và `market-neutral price signal` làm giá trị mặc định:**
   - Trong `state.py`: `research_topic` đổi thành `"autonomous-data-driven-exploration"`.
   - Trong `manager.py`: Khi danh sách cơ hội rỗng hoặc cần khởi tạo, thay vì trả về `PRICE_MOMENTUM_REVERSAL`, hệ thống chọn ngẫu nhiên có trọng số hoặc xoay vòng qua các miền nhân tố đa dạng (`ANALYST_SENTIMENT`, `QUALITY_PROFITABILITY`, `VOLATILITY_RISK`, `FUNDAMENTAL_VALUATION`, `VOLUME_LIQUIDITY`).
2. **Xóa bỏ các điểm fallback cứng trong `research_agent.py`, `planner.py`, `thematic_research.py`:**
   - Tất cả chuyển sang cơ chế phân giải động theo danh mục thực tế của Catalog.

### B. Cơ Chế Phạt Bão Hòa Đề Tài (Theme Saturation Penalty)
1. **Theo dõi lịch sử phân bổ đề tài:**
   - `ResearchManager` theo dõi danh sách các đề tài đã thực thi trong quá khứ (`historical_themes`).
2. **Phạt điểm UCB1 / Bandit:**
   - Nếu một theme đã được nghiên cứu $ge 1$ lần trong 3 iterations gần nhất:
     $$\text{score}_{\text{effective}} = \text{score}_{\text{raw}} \times 0.20$$
     (Phạt 80% điểm số), buộc thuật toán phân bổ phải chọn các miền dữ liệu chưa được khai phá (Fundamental, Analyst, Sentiment).

### C. Hạn Ngạch Bắt Buộc Trường Phi-Giá (Non-Price Factor Quota)
1. **Quy tắc bắt buộc tại `DataCartographerAgent` & `ExpressionAgent`:**
   - Cấm sinh biểu thức alpha chỉ sử dụng thuần túy các trường giá và khối lượng cơ bản (`close`, `open`, `high`, `low`, `volume`, `adv20`, `returns`).
   - Bắt buộc mỗi biểu thức alpha phải tích hợp ít nhất **1 trường thuộc nhóm dữ liệu phi-giá (Non-Price / Alternative / Fundamental)** (ví dụ: `accrued_liabilities_total`, `cashflow_efficiency_rank_derivative`, `pcr_oi_10`, `analyst_revision_rank_derivative`, `historical_volatility_10`).
   - Đảm bảo đánh thức kho 4,367 datafields và triệt tiêu nguy cơ tự trùng lặp tương quan với danh mục alpha cũ.

---

## 3. Tiêu chí Nghiệm thu & Kiểm chứng (Acceptance Criteria & Verification)

1. **Unit Test TDD (`tests/unit/test_eliminate_theme_legacy_adr200.py`):**
   - Kiểm chứng không còn bất kỳ fallback nào gán cứng `PRICE_MOMENTUM_REVERSAL` khi danh sách cơ hội rỗng.
   - Kiểm chứng Theme Saturation Penalty: khi một theme đã được phân bổ, điểm số của nó bị phạt nặng và thuật toán chọn sang theme khác.
   - Kiểm chứng Non-Price Factor Quota: biểu thức chỉ có Price-Volume bị yêu cầu bổ sung trường phi-giá.
2. **Kiểm tra linter và biên dịch:**
   - `uv run ruff check src tests main.py` đạt 0 lỗi.
   - `uv run python -m compileall -q src tests main.py` đạt exit code 0.
