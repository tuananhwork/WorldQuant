# Đặc tả Kỹ thuật: Chuẩn Hóa Phân Cụm Trường Đa Chiều (Scalable Concept Clustering) và Rào Chắn Khả Thi Giả Thuyết (Feasibility Gate)

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-10  
**Mục tiêu:** Thiết lập giải pháp kỹ thuật tổng quát, có khả năng mở rộng (không hardcode) để chuẩn hóa tên trường qua toàn bộ các nhà cung cấp dữ liệu (Vendor Prefix Stripping), khử trùng lặp biến thể theo họ khái niệm tài chính (Canonical Concept Deduplication), phân bổ ngân sách trường đa chiều (Multi-Dimensional Prompt Diversity), và lọc bỏ triệt để các chủ đề giả thuyết không có dữ liệu thực tế (13F Institutional Ownership, Pure Macro Curve) ngay từ khâu Hypothesis Formulation.  
**Tài liệu tham chiếu:**
- Trace Langfuse: `63517010c5fdda303229b9b117f5af7e` và `03a9d854f2f467798f8ba9f592e7e703`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/decisions/52-prompt-truncation-debiasing-and-catalog-hypothesis-alignment.md`
- `docs/decisions/53-research-engine-catalog-awareness-and-feasibility-gate.md`
- `src/brain_research/application/context_compiler.py`
- `src/brain_research/graph/autonomous.py`

**Giả định (Assumptions):**
- Danh mục trường của WorldQuant Brain (hơn 4,000 trường) được cung cấp bởi nhiều đơn vị dữ liệu với các cấu trúc đặt tên có quy luật phân tầng: `[vendor_prefix]_[dataset_tier]_[frequency]_[dimension]_[metric_name]_[statistical_suffix]` (ví dụ: `anl4_fs_detail_estimates_basic_af_v4_nd_eps_high`, `fn_comp_options_out_intrinsic_value_a`, `nws18_qep_sentiment_score`, `pv13_revere_index_cap`).
- Thay vì hardcode từng trường cụ thể, việc sử dụng hệ thống biểu thức chính quy phân tầng kết hợp Token Decomposition sẽ tự động nhận diện và trích xuất đúng gốc khái niệm kinh tế (`Canonical Concept Stem`) trên mọi nhóm category (`Analyst`, `Fundamental`, `News`, `Option`, `Price Volume`, `Model`).

**Câu hỏi mở (Open Questions):**
- Trong các trường hợp một concept có cả dữ liệu thường niên (`annual / af`) và quý (`quarterly / qf`), có nên cho phép tối đa 1 biến thể mỗi tần suất nếu ngân sách prompt còn dư?

**Tác giả / Subagent:** Subagent 5 (Datafield Selection & Relevance)  
**Lịch sử thay đổi (Changelog):**
- 2026-09-10 — Khởi tạo đặc tả kỹ thuật sau khi phân tích kết quả audit trace `63517010c5fdda303229b9b117f5af7e`.

---

## 1. Dữ liệu Thực tế Đã Chứng Minh (FACTS)

Từ việc phân tích trực tiếp file trace `.local/trace_63517010c5fdda303229b9b117f5af7e.json` (Trace ID: `63517010c5fdda303229b9b117f5af7e`):

1. **FACT-1 (Khử trùng lặp Stemming thành công ở Lookback Horizons):**
   - Hàm `_metric_stem` nâng cấp đã giảm thiểu thành công số lượng trường rủi ro từ 8 trường (ở trace cũ `03a9d854...`) xuống còn đúng **2 trường** (`systematic_risk_last_30_days`, `unsystematic_risk_last_30_days`) trên tất cả 10 Generation Batches, giải phóng không gian cho các trường biến động giá.
2. **FACT-2 (Trùng lặp Vendor Prefix trên cùng một Concept - Vendor Redundancy):**
   - Tại Batches 1–6 (id: `03b75655...`, `c448315b...`), xuất hiện đồng thời **5 biến thể của cùng một khái niệm EPS High**:
     1. `anl4_afv4_eps_high`
     2. `anl4_fs_detail_estimates_basic_af_v4_nd_eps_high`
     3. `anl4_fs_detail_estimates_basic_qf_delay1_v4_nd_eps_high`
     4. `anl4_fs_detail_estimates_basic_qf_v4_nd_eps_high`
     5. `anl4_qfv4_eps_high`
   - Lý do: Các tiền tố vendor phức tạp (`anl4_afv4_`, `anl4_fs_detail_estimates_basic_`, `anl4_qfv4_`) chưa được bóc tách toàn diện, khiến `_metric_stem` sinh ra các stem khác nhau.
3. **FACT-3 (Lệch Ngữ nghĩa khi Giả thuyết đòi hỏi Dữ liệu không tồn tại):**
   - Tại Hypothesis #2 (id: `a17ebf7b...`), giả thuyết về **13F Institutional Ownership & Insider Buying** không có trường dữ liệu tương ứng trong catalog TOP500. BM25 ghép từ khóa token `"shares"`, kéo về các trường kế toán chi trả thù lao (`fn_comp_options_out_intrinsic_value_a`, `treasury_stock_share_count`).
   - Tại Hypothesis #3 (id: `2b4ec139...`), giả thuyết về **Securities Lending Borrow Fee** bị thiếu dữ liệu, dẫn đến việc phải đưa các trường Option vào thay thế.

---

## 2. Phạm vi Thay đổi (Scope)

### Trong phạm vi (In-Scope):
1. **Module `context_compiler.py`**:
   - Tái cấu trúc hàm `_metric_stem` thành cơ chế **Scalable Vendor & Dimension Normalizer**, nhận diện và loại bỏ:
     * Tiền tố nhà cung cấp: `anl[0-9]*`, `fn[0-9]*`, `nws[0-9]*`, `pv[0-9]*`, `opt[0-9]*`, `fnd[0-9]*`, `est[0-9]*`, `sent[0-9]*`, `mkt[0-9]*`, `mdl[0-9]*`.
     * Tầng chi tiết & tần suất: `fs_detail_estimates_`, `basic_`, `advanced_`, `af`, `qf`, `v[0-9]+`, `nd`, `ft`, `comp_`, `entity_`, `oth_`.
   - Thiết lập cơ chế **Max 1 Variant per Canonical Concept Stem**: Đảm bảo trong danh sách 15–25 trường gửi vào prompt, mỗi khái niệm kinh tế (ví dụ: `eps_high`, `sales_growth`, `operating_income`, `implied_volatility`, `unsystematic_risk`) chỉ có tối đa 1 đại diện tốt nhất (dựa trên điểm BM25 và độ phủ coverage).
2. **Module `autonomous.py` / `_hypothesis_agent`**:
   - Bổ sung **Data Feasibility Whitelist & Blacklist** vào System Prompt và User Prompt của `_hypothesis_agent`:
     * Khẳng định các thế mạnh dữ liệu được hỗ trợ: *Analyst Consensus & Revisions, Point-in-time Corporate Fundamentals, Intraday Price-Volume & Liquidity, News Sentiment & Event Shocks, Options Implied Volatility & Skew*.
     * Cấm đề xuất các chủ đề không có dữ liệu: *13F Institutional Fund Ownership / Concentration, Corporate Insider Buying/Selling, Pure Sovereign Yield Curve Series (T10Y2Y as single-stock matrix), Securities Lending Borrow Fees / Loan Utilization*.
3. **Kiểm thử tự động (Unit Tests)**:
   - Bộ test TDD bao phủ toàn bộ các họ tiền tố vendor, kiểm tra tính đa dạng của danh mục trường và rào chắn khả thi của giả thuyết.

---

## 3. Đặc tả Kỹ thuật Chi tiết (Technical Specifications)

### 3.1. Thuật toán Scalable Vendor Prefix Stripping & Concept Stemming

**Vị trí:** `src/brain_research/application/context_compiler.py`

```python
def _metric_stem(name: str) -> str:
    """Extract canonical economic concept stem across all catalog vendor naming conventions.
    
    Stages:
    1. Lowercase and normalize separators.
    2. Scalable multi-tier Vendor & Dataset prefix stripping (Analyst, Fundamental, News, Option, Price Volume, Model).
    3. Structural tier stripping (detail level, frequency qualifiers, format flags).
    4. Comprehensive suffix removal (lookback windows, delay, statistics, periods).
    """
    stem = name.lower().strip()
    stem = re.sub(r"[-.\s]+", "_", stem)

    # Stage 1: Scalable Vendor Prefix Stripping
    # Matches patterns like: anl4_fs_detail_estimates_basic_af_v4_nd_, fn_comp_, nws18_qep_, pv13_r2_
    vendor_pattern = re.compile(
        r"^(?:(?:anl|fn|nws|pv|opt|fnd|est|sent|mkt|mdl)[0-9]*_)+"
        r"(?:(?:fs_detail_estimates|detail_estimates|estimates|fs_detail|detail|comp|entity|oth|basic|advanced|r[0-9]+|qep)_)*"
        r"(?:(?:af|qf|[0-9]qf|v[0-9]+|nd|ft|delay[0-9]*|delay_[0-9]+)_)*",
        flags=re.IGNORECASE,
    )
    stem = vendor_pattern.sub("", stem)

    # Stage 2: Secondary Tier Prefix Stripping (e.g. comp_options_out_, entity_common_stock_)
    tier_pattern = re.compile(
        r"^(?:fs_detail_estimates|estimates_basic|estimates_advanced|comp_|entity_|oth_)",
        flags=re.IGNORECASE,
    )
    stem = tier_pattern.sub("", stem)

    # Stage 3: Comprehensive Suffix Stripping
    window_pattern = re.compile(r"_(?:last_)?[0-9]+(?:_days|days|d|m|y|q|w)?$", flags=re.IGNORECASE)
    delay_format_pattern = re.compile(r"_(?:delay_?[0-9]+|v[0-9]+|nd|ft|qf|af|[0-9]qf|q[0-9]|fy[0-9]*|[0-9]+q)$", flags=re.IGNORECASE)
    stat_suffix_pattern = re.compile(
        r"_(?:[0-9]+[a-z]?|[a-z]?[0-9]+|[a-z]|ttm|mrq|mry|ltm|ytd|fy|ann|annual|quarterly|monthly|daily|intraday|"
        r"mean|avg|median|sum|std|stddev|sd|dev|var|skew|kurt|zscore|score|rank|pct|pct_rank|percentile|"
        r"ratio|rate|spread|diff|delta|chg|change|ind|sec|subind|peer|peers|mkt|market|"
        r"revision|revisions|estimate|estimates|actual|consensus|dispersion|"
        r"close|open|high|low|volume|ret|return|returns|vol|corr|beta|pre|post|excursion|excess)$",
        flags=re.IGNORECASE,
    )
    num_suffix = re.compile(r"(?<=[a-zA-Z_])[0-9]+$")

    while True:
        s_prev = stem
        stem = window_pattern.sub("", stem)
        stem = delay_format_pattern.sub("", stem)
        stem = stat_suffix_pattern.sub("", stem)
        stem = num_suffix.sub("", stem).rstrip("_")
        if stem == s_prev or not stem:
            break

    return stem or name.lower()
```

#### Kết quả chuẩn hóa tự động:
- `anl4_afv4_eps_high` $ightarrow$ `eps`
- `anl4_fs_detail_estimates_basic_af_v4_nd_eps_high` $ightarrow$ `eps`
- `anl4_fs_detail_estimates_basic_qf_delay1_v4_nd_eps_high` $ightarrow$ `eps`
- `anl4_qfv4_eps_high` $ightarrow$ `eps`
- `fn_comp_options_out_intrinsic_value_a` $ightarrow$ `options_out_intrinsic_value`
- `nws18_qep_sentiment_score` $ightarrow$ `sentiment`

---

### 3.2. Đặc tả Cơ chế Đa Dạng Hóa Khái Niệm (Concept Family Diversity)

Trong hàm `retrieve_semantic_fields`:
1. Sử dụng `seen_stems` để bảo đảm **chỉ chấp nhận tối đa 1 trường cho mỗi gốc `_metric_stem`**.
2. Khi trường đầu tiên của một họ khái niệm (ví dụ: `eps`) được chọn, các trường tiếp theo thuộc cùng họ `eps` (như `anl4_qfv4_eps_high`, `anl4_afv4_eps_high`) sẽ bị từ chối, nhường slot cho các khái niệm khác (`sales`, `operating_income`, `adv20`, `volume`, `sentiment`, `volatility`).
3. Đảm bảo tỷ lệ phân bổ trường trong prompt tối thiểu:
   - Group fields: 1–2 trường (`industry`, `subindustry`).
   - Price / Volume / Anchor fields: $ge 2$ trường (`close`, `returns`, `volume`, `vwap`).
   - Distinct Analytical / Fundamental Concepts: $ge 6$ khái niệm độc lập.

---

### 3.3. Đặc tả Rào Chắn Khả Thi Giả Thuyết (Hypothesis Feasibility Gate)

Trong `src/brain_research/graph/autonomous.py`:
- Cập nhật System Prompt của `_hypothesis_agent` với danh sách tường minh:
  ```text
  SUPPORTED ALPHA CAPABILITIES:
  - Analyst Consensus Forecasts & Revisions (EPS, Revenue, Pretax, Cash Flow, Capex)
  - Point-in-Time Fundamental Accounting Metrics & Financial Ratios
  - Intraday & Interday Price-Volume Dynamics, Volatility, Liquidity & Range Amplitudes
  - News Sentiment Scores, Event Signals & Linguistic Quantifications
  - Options Implied Volatility Surface, Volatility Skew, Put-Call Ratios & Break-evens

  EXPLICITLY UNSUPPORTED DOMAINS (DO NOT HYPOTHESIZE ON THESE):
  - 13F Institutional Fund Holdings & Ownership Concentration
  - Corporate Insider Buying / Selling Transactions
  - Pure Sovereign Yield Curve Series (T10Y2Y, Fed Funds Rate as single-stock matrices)
  - Securities Lending Borrow Fees & Loan Utilization Matrices
  ```
- Nếu LLM sinh ra `target_categories` hoặc `target_proxies` chứa các nhãn bị cấm (như `institutional_ownership`, `insider_trading`, `macro_yield_curve`, `borrow_fee`), hệ thống tự động lọc bỏ các proxies này và thay thế bằng các biến đại diện khả dụng trong catalog.

---

## 4. Hợp đồng Kỹ thuật & Tiêu chí Nghiệm thu (Acceptance Criteria)

- [ ] **AC-1 (Universal Vendor Prefix Stripping):** Tất cả 5 biến thể của EPS High (`anl4_afv4_eps_high`, `anl4_fs_detail_estimates_basic_af_v4_nd_eps_high`, `anl4_fs_detail_estimates_basic_qf_delay1_v4_nd_eps_high`, `anl4_fs_detail_estimates_basic_qf_v4_nd_eps_high`, `anl4_qfv4_eps_high`) được chuẩn hóa về chung 1 stem `eps`.
- [ ] **AC-2 (Concept Family Diversity Gate):** Trong danh sách 20 trường gửi vào prompt, chỉ có duy nhất **1 biến thể đại diện cho `eps`**, không bao giờ bị chiếm dụng 4–5 slot bởi các biến thể cùng concept.
- [ ] **AC-3 (Multi-Vendor Generalization):** Hoạt động chính xác trên các tiền tố vendor khác: `fn_comp_options_out_intrinsic_value_a`, `nws18_qep_sentiment_score`, `pv13_revere_index_cap`.
- [ ] **AC-4 (Unsupported Domain Guard):** System Prompt của `hypothesis_agent` chứa chỉ thị cấm rõ ràng đối với 13F ownership, insider trading, borrow fees và pure macro curve.
- [ ] **AC-5 (Test Suite & Lint):** Toàn bộ test suite liên quan chạy pass 100%, `ruff check` và `mypy` đạt chuẩn.
