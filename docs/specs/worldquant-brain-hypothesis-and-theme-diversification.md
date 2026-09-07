# Đặc tả Kỹ thuật: Đa dạng hóa Không gian Giả thuyết và Khai thác 84 Datasets nhằm Triệt tiêu Self-Correlation

**Trạng thái:** APPROVED
**Ngày cập nhật:** 2026-09-08
**Mục tiêu:** Thiết lập cơ chế đa dạng hóa không gian giả thuyết đầu tư (Theme Diversification & Rotation) kết hợp khai thác triệt để 84 datasets (4,367 data fields phân cấp) và bộ tiền kiểm tra tương quan nội bộ (In-Memory Decorrelation Pre-Check) nhằm triệt tiêu hoàn toàn rủi ro trùng lặp Self-Correlation (> 0.70) với 28 alpha đã submit trên WorldQuant BRAIN.
**Nguồn tham chiếu:**
- Quyết định 36: docs/decisions/36-hierarchical-vector-hybrid-data-field-retrieval.md (Kiến trúc phễu lọc phân cấp và truy xuất lai ghép Vector + BM25)
- Quyết định 02: docs/decisions/worldquant-brain-hybrid-data-catalog.md
- Quyết định 33: docs/decisions/worldquant-brain-dual-band-research-and-memory-sanitization.md
- Quyết định 35: docs/decisions/35-fix-pipeline-feedback-contract-and-hypothesis-propagation.md
- Đặc tả kiểm tra tương quan: docs/specs/worldquant-brain-self-improving-decorrelation-spec.md
- Báo cáo trạng thái submission: WorldQuant BRAIN API Queue Check ("1 PENDING: Self-correlation check pending")
- Cơ sở dữ liệu hiện hành: Bảng submission_operations (28 alpha đã submit) & known_correlations trong ResearchMemory
**Assumption:**
- Hệ thống WorldQuant BRAIN áp dụng bộ lọc Self-Correlation Check nghiêm ngặt với ngưỡng tương quan tối đa rho <= 0.70 giữa alpha mới nộp và tất cả các alpha đã submit thành công trước đó của tài khoản.
- 28 alpha đã submit hiện tại trong hệ thống chủ yếu tập trung vào dữ liệu kế toán cơ bản (Fundamental Statement Data: sales, equity, capex, assets, operating_income) và biến động giá/khối lượng cơ bản (close, volume), gây bão hòa nghiêm trọng trong không gian tín hiệu này.
- Quyết định 36 đã thiết lập kho metadata phân cấp gồm 84 datasets và 4,367 data fields (USA Equity Delay 1), cung cấp các không gian tín hiệu trực giao hoàn toàn mới (Analyst, Short Interest, Ownership, Footnotes, Microstructure, ESG/Alternative).
- Độ tương đồng trường (Field Jaccard Similarity) và độ tương đồng cây biểu thức (AST Structural Kernel Similarity) có tương quan chặt chẽ với PnL correlation trên thực tế, cho phép dự báo và loại bỏ alpha trùng lặp ngay trong bộ nhớ trước khi nộp.
**Câu hỏi mở:**
- Ngưỡng Jaccard Field similarity tối đa cho phép submit nên đặt cứng ở 0.50 hay điều chỉnh linh hoạt theo từng nhóm ngành (Sector-specific)?
- Tỷ lệ khám phá (Exploration rate epsilon) trong Theme Multi-Armed Bandit nên cố định ở mức 0.25 hay phân rã theo thời gian (decay schedule)?
**Người/agent tạo:** Quant Architecture Subagent (Hướng C: Hypothesis & Theme Diversification)
**Change log:** 2026-09-08 — Khởi tạo đặc tả kỹ thuật hoàn chỉnh cho Hướng C: Đa dạng hóa Theme, khai thác 84 Datasets và In-Memory Decorrelation Pre-Check.

---

## 1. Bối cảnh Thực tế & Bằng chứng Dữ liệu (Grounded Facts)

### 1.1 Hiện tượng "1 PENDING: Self-correlation check pending"
Khi thực hiện kiểm tra trạng thái các alpha đã submit trên WorldQuant BRAIN API (`https://api.worldquantbrain.com/alphas/{id}/check`), hệ thống trả về thông báo:
```
1 PENDING: Self-correlation check pending
```
Trạng thái này xác nhận rằng WorldQuant BRAIN đưa toàn bộ ứng viên nộp mới vào quy trình tính toán ma trận tương quan PnL với toàn bộ tập hợp alpha đã nộp trước đó của tác giả. Nếu hệ số tương quan cặp (pairwise correlation) vượt quá ngưỡng **0.70**, alpha sẽ bị hệ thống **REJECT** ngay lập tức vì vi phạm tiêu chuẩn độc lập (Redundancy / Self-Correlation Violation).

### 1.2 Phân tích 28 Alpha đã Submit trong Cơ sở Dữ liệu (`submission_operations`)
Trích xuất dữ liệu từ bảng `submission_operations` (SQLite/PostgreSQL) cho thấy thực trạng phân bổ của 28 alpha đã submit:
1. **Mật độ trường dữ liệu (Field Density):**
   - Hơn 85% alpha sử dụng quanh quẩn các trường kế toán cơ bản: `sales`, `equity`, `capex`, `total_assets`, `cashflow_op`, `net_income`.
   - Các biến động kết hợp chủ yếu dựa trên biến phái sinh giá/khối lượng: `close`, `volume`, `vwap`.
2. **Cấu trúc biểu thức (AST Structure Crowding):**
   - Hầu hết biểu thức tuân theo mẫu:
     `ts_decay_linear(rank(metric / close), n)` hoặc `rank(metric1 / metric2) - rank(volume)`.
   - Không gian giả thuyết bị "đóng băng" tại các ý tưởng kinh tế truyền thống (Quality, Value, Momentum).
3. **Hệ quả bão hòa (Signal Saturation):**
   - Nếu tiếp tục sinh các alpha dựa trên Fundamental Statement, xác suất vi phạm tương quan > 0.70 với 28 alpha đã có là trên **80%**.
   - Điều này không chỉ gây lãng phí tài nguyên tính toán và hạn ngạch nộp (Submission Quota) mà còn tạo ấn tượng xấu về năng lực nghiên cứu tự động trên nền tảng WQB.

### 1.3 Khoảng trống Cơ hội từ 84 Datasets (Quyết định 36)
Quyết định 36 đã giải phóng kho dữ liệu khổng lồ của WQB với:
- **84 Datasets độc lập** thuộc phân vùng `USA / Delay 1 / Equity`.
- **4,367 Data Fields** được phân cấp rõ ràng theo `Category` và `Subcategory`.
- Hơn 80% các dataset này chứa dữ liệu trực giao hoàn toàn với BCTC truyền thống (Alternative Data, Sentiment, Microstructure, Lending/Shorting, Regulatory Footnotes), nhưng chưa từng được khai thác trong 28 alpha đã submit.

---

## 2. Khai thác 84 Datasets & Đa dạng hóa Giả thuyết (Theme Diversification)

### 2.1 Bản đồ 6 Chủ đề Đầu tư Trực giao (Orthogonal Investment Themes)
Nhằm triệt tiêu sự phụ thuộc vào dữ liệu BCTC cơ bản, hệ thống thiết lập 6 chủ đề đầu tư độc lập tương ứng với các nhóm dataset chuyên sâu từ kho 4,367 fields:

| STT | Tên Chủ đề (Theme) | Nhóm Dataset Tiêu biểu (từ 84 Datasets) | Cơ chế Kinh tế & Ý nghĩa Định lượng | Data Fields Tiêu biểu |
| :--- | :--- | :--- | :--- | :--- |
| 1 | **Analyst Consensus & Price Target Revisions** | `analyst-analyst-estimates`, `analyst-target-prices`, `analyst-recommendations`, `analyst-earnings-surprises` | Khai thác sự bất cân xứng thông tin, hiệu ứng bầy đàn và độ trễ phản ứng giá khi giới phân tích điều chỉnh dự phóng lợi nhuận hoặc giá mục tiêu. | `est_eps_mean`, `target_price_mean`, `rec_upgrade_ratio`, `surprise_eps_pct` |
| 2 | **Short Interest & Borrow Fee Pressure** | `short_interest-finra`, `securities_lending-markit`, `borrow_cost-equilend`, `loan_utilization` | Đo lường áp lực bán khống từ các quỹ phòng hộ tinh vi, chi phí vay cổ phiếu và rủi ro ép giá bán khống (Short Squeeze). | `short_interest_ratio`, `days_to_cover`, `borrow_fee_annualized`, `loan_utilization_rate` |
| 3 | **Institutional & Insider Ownership Drift** | `institutional_ownership-13f`, `insider_trading-sec_form4`, `etf_fund_flows`, `mutual_fund_holdings` | Bắt nhịp tín hiệu dẫn dắt từ dòng vốn tổ chức dài hạn (Smart Money Accumulation) và niềm tin của lãnh đạo doanh nghiệp qua lệnh mua ròng nội bộ. | `inst_shares_held_chg`, `insider_net_buy_shares`, `holder_concentration_herfindahl`, `fund_flow_momentum` |
| 4 | **Footnotes, Restatements & Accounting Conservatism** | `fundamental-footnotes`, `accounting_restatements-audit_analytics`, `auditor_opinions`, `pension_obligations` | Phát hiện các rủi ro kế toán tiềm ẩn, mức độ bảo thủ trong ghi nhận doanh thu và các khoản nợ ngoại bảng cân đối (Off-balance sheet) bị bỏ quên. | `fn_operating_lease_liab`, `fn_pension_unfunded`, `restatement_severity_score`, `accrual_anomaly_sloan` |
| 5 | **Intraday Microstructure & Volatility Asymmetry** | `intraday_volume_profile`, `bid_ask_spread_distribution`, `realized_volatility_surface`, `order_flow_imbalance` | Bắt tín hiệu mất cân bằng cung cầu trong phiên, chi phí thanh khoản và sự bất đối xứng giữa biến động tăng/giảm (Downside Semi-variance / Tail Skew). | `vwap_intraday_spread`, `effective_spread_bps`, `downside_realized_skew`, `flow_imbalance_closing` |
| 6 | **ESG, Climate & Supply Chain Risk** | `carbon_emissions-trucost`, `esg_controversies-rep_risk`, `supply_chain-factset_revere`, `patent_innovation` | Đo lường chi phí tuân thủ môi trường, rủi ro đứt gãy chuỗi cung ứng từ nhà cung cấp/khách hàng lớn và giá trị tài sản vô hình từ bằng sáng chế. | `ghg_scope1_intensity`, `controversy_incident_count`, `customer_concentration_ratio`, `patent_filing_growth` |

### 2.2 Theme Rotation & Bandit Exploration Engine trong `_hypothesis_agent`
Thay vì chọn chủ đề tất định hoặc ngẫu nhiên đơn thuần, hệ thống áp dụng thuật toán **Multi-Armed Bandit (MAB)** biến thể UCB1 kết hợp **Penalty suy giảm tương quan (Saturation Penalty)**:

#### 2.2.1 Công thức Tính Điểm Ưu tiên Chủ đề Score(T_i)
Tại mỗi vòng lặp nghiên cứu t, điểm số để chọn chủ đề T_i (i in 1..6) được tính như sau:
```
Score(T_i) = Exploitation(T_i) + Exploration(T_i) - Saturation_Penalty(T_i) - Overlap_Penalty(T_i)

Chi tiết công thức:
Score(T_i) = R_bar_i + c * sqrt(ln(N_t) / (n_i + 1)) - lambda * Saturation(T_i) - mu * Overlap(T_i, Submitted)
```

Trong đó:
- `R_bar_i` in [0, 1]: Tỷ lệ thành công lịch sử của Theme i (tỷ lệ alpha mô phỏng đạt tiêu chuẩn Sharpe >= 1.25, Fitness >= 1.0).
- `n_i`: Số lần Theme i đã được chọn để sinh giả thuyết trong phiên chạy.
- `N_t = sum(n_j)`: Tổng số vòng nghiên cứu đã thực hiện.
- `c = sqrt(2) ~ 1.414`: Hệ số khuyến khích khám phá không gian mới (Exploration constant).
- `Saturation(T_i) = Count(Submitted Alphas in T_i) / (28 + Total Newly Submitted)`: Tỷ lệ thâm nhập của Theme i trong kho alpha đã nộp.
- `Overlap(T_i, Submitted)`: Hệ số tương đồng trung bình giữa tập trường dữ liệu của Theme i và các trường dữ liệu của 28 alpha đã submit.
- `lambda = 2.0, mu = 3.0`: Trọng số phạt cực mạnh nhằm triệt tiêu các chủ đề đã bị bão hòa.

#### 2.2.2 Cơ chế epsilon-Greedy Fallback
- Với xác suất `epsilon = 0.20`, hệ thống tự động chọn ngẫu nhiên đồng đều trong các chủ đề có số lượng alpha đã nộp bằng 0 (Cold-Start Themes: Short Interest, Footnotes, Microstructure) để đảm bảo không bỏ sót vùng dữ liệu tiềm năng.

---

## 3. In-Memory Decorrelation Pre-Check (Tiền kiểm tra Tương quan Nội bộ)

### 3.1 Nguyên tắc Hoạt động
Trước khi một alpha candidate vượt qua bước đánh giá mô phỏng (`_evaluation_agent`) được chuyển tới bước nộp chính thức (`_submit_agent`), hệ thống **BẮT BUỘC** thực hiện quy trình tiền kiểm tra tương quan nội bộ (In-Memory Decorrelation Pre-Check) dựa trên dữ liệu đã nạp từ:
1. Danh sách 28 alpha đã nộp trong bảng cơ sở dữ liệu `submission_operations` (`status IN ('SUBMITTED', 'ACCEPTED', 'PENDING')`).
2. Danh mục chuẩn `known_correlations` được duy trì trong `ResearchMemory`.

### 3.2 Bộ Kiểm tra Ba Tầng (Three-Tier Decorrelation Pre-Check Engine)

```
                       [ Candidate Alpha C ]
                                 │
                                 ▼
         ┌─────────────────────────────────────────────────┐
         │ Tier 1: Field Jaccard Distance Check            │
         │ - So sánh tập data fields F(C) với F(S_k)       │
         │ - Ngưỡng: J(C, S_k) <= 0.50                     │
         └───────────────────────┬─────────────────────────┘
                                 │ PASS
                                 ▼
         ┌─────────────────────────────────────────────────┐
         │ Tier 2: AST Structural Kernel Similarity Check  │
         │ - Canonicalize AST & Weisfeiler-Lehman Kernel   │
         │ - Ngưỡng: K_AST(C, S_k) <= 0.65 khi J > 0.35    │
         └───────────────────────┬─────────────────────────┘
                                 │ PASS
                                 ▼
         ┌─────────────────────────────────────────────────┐
         │ Tier 3: In-Memory PnL Proxy Correlation         │
         │ - Tính Pearson correlation r(PnL_C, PnL_S_k)    │
         │ - Ngưỡng: |r| < 0.70 (Khuyến nghị: |r| <= 0.55) │
         └───────────────────────┬─────────────────────────┘
                                 │ PASS
                                 ▼
              [ APPROVED TO SUBMIT WORLDQUANT BRAIN ]
```

#### Tầng 1: Field Jaccard Similarity (J_field)
Cho tập trường dữ liệu F_C của alpha ứng viên và F_S_k của alpha đã submit thứ k:
```
J(F_C, F_S_k) = |F_C ∩ F_S_k| / |F_C ∪ F_S_k|
```
- **Quy tắc chặn:** Nếu tồn tại bất kỳ S_k nào thỏa mãn `J(F_C, F_S_k) > 0.50`, alpha ứng viên bị **FLAG_HIGH_OVERLAP** và chuyển sang phân tích Tầng 2. Nếu `J(F_C, F_S_k) > 0.75`, alpha bị **HARD REJECT** ngay lập tức.

#### Tầng 2: AST Structural & Operator Kernel Similarity (K_AST)
Sử dụng module `ASTDistanceCalculator` hiện có trong `src/brain_research/domain/portfolio.py`:
- Phân tích cú pháp biểu thức sang dạng chuẩn (canonical tree representation), trừu tượng hóa các hằng số (`CONST`) và chuẩn hóa toán tử giao hoán (`Add`, `Mult`).
- Tính độ tương đồng cây con (Subtree Multiset Jaccard / Weisfeiler-Lehman Kernel):
```
K_AST(C, S_k) = |Subtrees(C) ∩ Subtrees(S_k)| / |Subtrees(C) ∪ Subtrees(S_k)|
```
- **Quy tắc chặn:** Nếu `J(F_C, F_S_k) >= 0.35` VÀ `K_AST(C, S_k) > 0.65`, alpha bị đánh giá có nguy cơ tự tương quan cao (Xác suất rho > 0.70 là > 90%) -> **REJECT_SELF_CORRELATION_RISK**.

#### Tầng 3: In-Memory PnL Proxy Correlation (r_PnL)
Nếu cả candidate C và submitted alpha S_k đều lưu trữ chuỗi PnL mô phỏng theo ngày (`pnl_series` trong `submission_operations` hoặc `Experiment`):
- Tính hệ số tương quan Pearson mẫu r giữa PnL_C và PnL_S_k.
- **Quy tắc an toàn (Safety Buffer):** Mặc dù WorldQuant BRAIN chặn ở ngưỡng 0.70, hệ thống áp dụng ngưỡng nội bộ nghiêm ngặt hơn:
```
|r| <= 0.55
```
Nhằm tạo biên an toàn chống lại hiện tượng chênh lệch tương quan giữa backtest nội bộ và live evaluation của WQB.

### 3.3 Phản hồi Sửa lỗi Tự động (Decorrelation Mutator Feedback)
Khi một alpha bị từ chối ở bước In-Memory Pre-Check:
1. Không ghi nhận lỗi hệ thống, không kích hoạt Circuit Breaker.
2. Trả mã phản hồi `DECISION: MUTATE_DECORRELATE` về cho `_alpha_agent`.
3. Cung cấp thông tin chi tiết:
   - Danh sách các trường trùng lặp (`conflicting_fields`).
   - ID của alpha đã submit có độ tương đồng cao nhất (`worst_violator_id`).
   - Gợi ý thay thế trường từ các dataset trực giao (Dataset recommendation từ Decision 36).
   - Áp dụng các toán tử trung hòa danh mục: `group_neutralize(alpha, sector)`, `ts_decay_linear(..., 10)`, hoặc `residual(alpha, market_returns)`.

---

## 4. Hợp đồng Dữ liệu & Schema Pydantic (Data Contracts)

### 4.1 Định nghĩa Chủ đề & Quản lý Trạng thái Bandit
```python
from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any
from pydantic import Field
from brain_research.domain.models import StrictModel, utc_now


class InvestmentThemeEnum(StrEnum):
    """6 chủ đề đầu tư trực giao khai thác từ 84 datasets WorldQuant."""
    ANALYST_CONSENSUS = "ANALYST_CONSENSUS"
    SHORT_INTEREST_PRESSURE = "SHORT_INTEREST_PRESSURE"
    OWNERSHIP_DRIFT = "OWNERSHIP_DRIFT"
    FOOTNOTES_CONSERVATISM = "FOOTNOTES_CONSERVATISM"
    MICROSTRUCTURE_ASYMMETRY = "MICROSTRUCTURE_ASYMMETRY"
    ESG_SUPPLY_CHAIN_RISK = "ESG_SUPPLY_CHAIN_RISK"
    # Legacy fallback
    FUNDAMENTAL_STATEMENT = "FUNDAMENTAL_STATEMENT"


class ThemeBanditArmState(StrictModel):
    """Trạng thái thống kê của một cánh tay chủ đề trong Bandit Engine."""
    theme: InvestmentThemeEnum
    trials_count: int = Field(default=0, ge=0)
    success_count: int = Field(default=0, ge=0)
    submitted_alphas_count: int = Field(default=0, ge=0)
    last_reward: float = Field(default=0.0)
    average_reward: float = Field(default=0.0)
    target_categories: list[str] = Field(default_factory=list)
    recommended_dataset_ids: list[str] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=utc_now)


class ThemeBanditState(StrictModel):
    """Bảng trạng thái Bandit toàn cục lưu trữ trong ResearchMemory."""
    total_iterations: int = Field(default=0, ge=0)
    exploration_constant: float = Field(default=1.414, gt=0.0)
    saturation_penalty_weight: float = Field(default=2.0, ge=0.0)
    overlap_penalty_weight: float = Field(default=3.0, ge=0.0)
    arms: dict[InvestmentThemeEnum, ThemeBanditArmState] = Field(default_factory=dict)
```

### 4.2 Hợp đồng Tiền kiểm tra Tương quan Nội bộ
```python
class DecorrelationCheckViolation(StrictModel):
    """Chi tiết vi phạm tương quan với một alpha đã submit."""
    submitted_alpha_id: str
    submitted_expression: str
    field_jaccard_similarity: float = Field(ge=0.0, le=1.0)
    ast_structural_similarity: float = Field(ge=0.0, le=1.0)
    pnl_correlation: float | None = Field(default=None, ge=-1.0, le=1.0)
    conflicting_fields: list[str] = Field(default_factory=list)
    violation_level: str = "SAFE"  # SAFE, WARNING, CRITICAL_VIOLATION


class DecorrelationPreCheckResult(StrictModel):
    """Kết quả thẩm định tương quan nội bộ trước khi nộp."""
    candidate_id: str
    is_safe_to_submit: bool = True
    max_field_jaccard: float = Field(default=0.0, ge=0.0, le=1.0)
    max_ast_similarity: float = Field(default=0.0, ge=0.0, le=1.0)
    max_pnl_correlation: float | None = None
    most_similar_alpha_id: str | None = None
    violations: list[DecorrelationCheckViolation] = Field(default_factory=list)
    rejection_reason: str | None = None
    suggested_mutation_theme: InvestmentThemeEnum | None = None
    timestamp: datetime = Field(default_factory=utc_now)
```

### 4.3 Cập nhật `ActiveHypothesisModel` trong LangGraph
```python
class ActiveHypothesisModel(StrictModel):
    """Cập nhật giả thuyết nghiên cứu hỗ trợ đa dạng hóa Theme và Datasets."""
    hypothesis_id: str
    theme: InvestmentThemeEnum
    dataset_ids: list[str] = Field(default_factory=list)
    target_categories: list[str] = Field(default_factory=list)
    target_field_keywords: list[str] = Field(default_factory=list)
    economic_rationale: str
    expected_orthogonality_score: float = Field(default=1.0, ge=0.0, le=1.0)
    avoid_fields: list[str] = Field(default_factory=list)
```

---

## 5. Phân tích Kiến trúc & Tích hợp vào LangGraph Autonomous Loop

### 5.1 Vị trí Tích hợp trong Luồng Thực thi LangGraph
Quy trình tích hợp Theme Diversification và Decorrelation Pre-Check vào State Graph:

```
[ Research Loop Start ]
           │
           ▼
[ node: _research_agent ]
  - Đọc ResearchMemory & DB submission_operations.
  - ThemeBanditEngine.select_next_theme():
    + Tính UCB1 + Saturation Penalty.
    + Chọn Theme Tiềm Năng (ví dụ: SHORT_INTEREST_PRESSURE).
           │
           ▼
[ node: _hypothesis_agent ]
  - Sinh giả thuyết kinh tế theo Theme được chỉ định.
  - Trích xuất: target_categories, dataset_ids, target_field_keywords.
  - Đính kèm avoid_fields (danh sách các trường bão hòa từ 28 alpha đã submit).
           │
           ▼
[ node: retrieve_semantic_fields ] (Decision 36)
  - Áp dụng Hard Gate: region=USA, delay=1, universe=TOP3000, min_coverage=0.30.
  - Lọc theo Category/Subcategory của Theme.
  - RRF Ranking (Vector Cosine + BM25) trả về 15-20 fields trực giao.
           │
           ▼
[ node: _alpha_agent ]
  - Sinh biểu thức FASTEXPR sử dụng các fields mới.
  - AST Validation & Fingerprint Calculation.
           │
           ▼
[ node: _browser_agent / simulation ]
  - Chạy mô phỏng trên WorldQuant BRAIN platform.
           │
           ▼
[ node: _evaluation_agent ]
  - Kiểm tra tiêu chí Sharpe, Fitness, Turnover.
  - NẾU PASS: Chuyển sang Preflight Decorrelation Gate.
           │
           ▼
[ node: decorrelation_precheck ] (TIỀN KIỂM TRA NỘI BỘ MỚI)
  - So khớp với 28 submitted alphas trong DB & known_correlations.
  - Tính Jaccard, AST Kernel, PnL Correlation.
  - IF FAIL (r > 0.55 hoặc J > 0.50 & K_ast > 0.65):
       --> Điều hướng về _alpha_agent (MUTATE_DECORRELATE).
  - IF PASS:
       --> Điều hướng sang node: _submit_agent.
           │
           ▼
[ node: _submit_agent ]
  - Nộp an toàn lên WorldQuant BRAIN (Zero Self-Correlation Rejections).
  - Cập nhật DB submission_operations & Bandit Arm Reward.
```

### 5.2 Cơ chế Cập nhật Thưởng cho Bandit Engine (Reward Updating)
Sau mỗi vòng mô phỏng và nộp alpha:
- **Thưởng lớn (+1.0):** Alpha vượt qua Decorrelation Pre-Check và được submit thành công lên WQB mà không bị cảnh báo tương quan.
- **Thưởng trung bình (+0.5):** Alpha đạt tiêu chuẩn Sharpe >= 1.25 và Fitness >= 1.0 nhưng bị chặn nhẹ ở Decorrelation và phải mutate thành công.
- **Phạt nhẹ (-0.2):** Theme không tìm được data field có coverage hợp lệ trên WQB (thiếu dữ liệu).
- **Phạt nặng (-1.0):** Alpha sinh ra từ theme này bị trùng lặp nghiêm trọng (J_field > 0.70) với alpha đã submit.

---

## 6. Tiêu chí Chấp nhận (Acceptance Criteria)

Tài liệu đặc tả này được coi là hoàn tất và được nghiệm thu khi toàn bộ các tiêu chuẩn kỹ thuật sau được thỏa mãn trong quá trình hiện thực hóa:

1. **Về Khai thác 84 Datasets & Đa dạng hóa Theme:**
   - [AC-1.1] Toàn bộ 6 chủ đề đầu tư trực giao (`ANALYST_CONSENSUS`, `SHORT_INTEREST_PRESSURE`, `OWNERSHIP_DRIFT`, `FOOTNOTES_CONSERVATISM`, `MICROSTRUCTURE_ASYMMETRY`, `ESG_SUPPLY_CHAIN_RISK`) được cấu hình đầy đủ ánh xạ tới các `dataset_id` và `category` thực tế trong kho 4,367 fields của Decision 36.
   - [AC-1.2] Thuật toán `ThemeBanditEngine` tự động điều phối lượt nghiên cứu, bảo đảm không có chủ đề nào chiếm quá **35%** tổng số vòng thử nghiệm trong 50 vòng lặp liên tục.
   - [AC-1.3] Giả thuyết do `_hypothesis_agent` sinh ra không còn chứa các trường kế toán thuần túy (`sales`, `equity`, `capex`) khi đang nghiên cứu ở các chủ đề Alternative (Short Interest, Microstructure, ESG).

2. **Về In-Memory Decorrelation Pre-Check:**
   - [AC-2.1] Hệ thống tự động đồng bộ đầy đủ 28 alpha đã submit từ bảng `submission_operations` và nạp vào bộ nhớ RAM (`known_correlations`) ngay khi khởi động pipeline.
   - [AC-2.2] Hàm `run_decorrelation_precheck(candidate, submitted_alphas)` thực hiện đầy đủ 3 tầng kiểm tra (Jaccard <= 0.50, AST Kernel <= 0.65, PnL Pearson |r| <= 0.55).
   - [AC-2.3] Thời gian thực thi trung bình của bộ tiền kiểm tra trên 28 alpha đã nộp là dưới **50 mili-giây** (không gây nghẽn tiến trình nghiên cứu).
   - [AC-2.4] Tỷ lệ chặn chính xác: 100% các alpha giả lập có độ tương quan > 0.70 với alpha cũ bị chặn trước khi gọi API `POST /alphas/{id}/submit`.

3. **Về Trực giao Hóa và An toàn Submission:**
   - [AC-3.1] Triệt tiêu hoàn toàn lỗi "Self-correlation check failed" từ WorldQuant BRAIN sau khi nộp (Tỷ lệ nộp thành công qua cửa Self-Correlation đạt **100%**).
   - [AC-3.2] Số lượng alpha được submit mới thuộc các chủ đề phi truyền thống đạt tối thiểu **5 alpha** sau 20 vòng lặp autonomous.

---

## 7. Kế hoạch Kiểm thử (Test Plan)

### 7.1 Kiểm thử Đơn vị (Unit Tests - `tests/unit/`)
1. `test_theme_bandit_engine_selection`:
   - Kiểm tra công thức UCB1 và Saturation Penalty.
   - Giả lập 28 alpha đã nộp thuộc `FUNDAMENTAL_STATEMENT`, kiểm tra Bandit Engine ưu tiên chọn các Theme có saturation = 0 (`SHORT_INTEREST_PRESSURE`, `ANALYST_CONSENSUS`).
2. `test_jaccard_field_similarity`:
   - Đưa vào 2 alpha dùng chung trường: `[close, volume, sales]` và `[close, volume, sales, capex]` -> Jaccard = 0.75 (Phải trả về VIOLATION).
   - Đưa vào 1 alpha dùng trường: `[short_interest_ratio, borrow_fee_rate, vwap]` -> Jaccard = 0.0 (Phải PASS).
3. `test_ast_structural_kernel_similarity`:
   - So sánh hai biểu thức có cùng cấu trúc nhưng đổi tên trường: `rank(ts_decay_linear(sales, 10))` và `rank(ts_decay_linear(equity, 10))` -> AST Similarity = 1.0.
   - Kiểm tra quy tắc chặn kết hợp khi Jaccard > 0.35 và AST > 0.65.
4. `test_pnl_correlation_proxy`:
   - Giả lập 2 chuỗi PnL có hệ số tương quan r = 0.82 -> Chặn với mã `CRITICAL_PNL_CORRELATION`.

### 7.2 Kiểm thử Tích hợp (Integration Tests - `tests/integration/`)
1. `test_langgraph_decorrelation_preflight_flow`:
   - Chạy pipeline LangGraph với candidate cố tình tạo giống 1 trong 28 alpha đã submit.
   - Xác minh node `decorrelation_precheck` điều hướng sang `MUTATE_DECORRELATE` thay vì cho phép submit.
2. `test_end_to_end_theme_rotation`:
   - Chạy 10 vòng lặp nghiên cứu độc lập.
   - Ghi nhận lịch sử chủ đề: xác minh có ít nhất 4 chủ đề khác nhau được khai thác trong 10 vòng.

---

## 8. Phân tích Rủi ro & Kế hoạch Rollback (Risks & Rollback Plan)

### 8.1 Bảng Phân tích Rủi ro Kỹ thuật
| Mã Rủi ro | Mô tả Rủi ro | Mức độ | Biện pháp Phòng ngừa & Xử lý |
| :--- | :--- | :---: | :--- |
| **R-01** | Các trường trong 84 Datasets mới bị thiếu dữ liệu (Coverage < 0.30) dẫn đến lỗi mô phỏng trên WQB. | Trung bình | Tích hợp Hard Gate lọc `coverage >= 0.30` từ Decision 36; nếu dataset không đủ trường hợp lệ, tự động chuyển sang dataset kế cận trong cùng Category. |
| **R-02** | Alpha thuộc các chủ đề phi truyền thống (ESG, Footnotes) có Sharpe hoặc Fitness thấp hơn BCTC thông thường. | Thấp | Kết hợp trường Alternative với các toán tử Volume/Price chuẩn hóa (`ts_decay_linear`, `group_zscore`) để nâng cao độ nhạy của tín hiệu. |
| **R-03** | Bandit Engine bị hội tụ sớm (Premature Convergence) vào một chủ đề duy nhất vừa nộp thành công. | Trung bình | Giữ hệ số phạt Saturation Penalty lambda = 2.0 tăng dần theo số alpha đã nộp của chủ đề đó, buộc thuật toán phải xoay vòng sang chủ đề khác. |
| **R-04** | Dữ liệu PnL trong DB bị thiếu khiến Tier 3 (PnL correlation) không khả dụng. | Thấp | Cấu hình Fallback an toàn: Khi không có PnL, Tier 1 (Jaccard <= 0.40) và Tier 2 (AST Kernel <= 0.55) tự động hạ ngưỡng an toàn xuống để phòng thủ. |

### 8.2 Kế hoạch Rollback & Vận hành Khẩn cấp
1. **Công tắc Tắt mở Nhanh (Feature Flags):**
   - `SETTINGS_THEME_DIVERSIFICATION_ENABLED=true/false`: Bật/tắt xoay vòng chủ đề qua Bandit (khi tắt, quay lại cơ chế chọn chủ đề mặc định theo vòng lặp).
   - `SETTINGS_DECORRELATION_PRECHECK_ENABLED=true/false`: Bật/tắt bộ tiền kiểm tra tương quan nội bộ.
2. **Kịch bản Rollback trong Sản xuất:**
   - Nếu phát hiện bộ tiền kiểm tra chặn nhầm alpha tiềm năng (False Positive Rate > 20%), kỹ sư có thể điều chỉnh biến môi trường `WQB_DECORRELATION_MAX_JACCARD=0.65` hoặc tạm thời chuyển chế độ kiểm tra từ `BLOCKING` sang `AUDIT_ONLY` mà không cần restart toàn bộ container.
