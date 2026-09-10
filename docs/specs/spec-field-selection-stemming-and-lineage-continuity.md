# Đặc tả Kỹ thuật: Sửa đổi Datafield Selection, Khử Trùng Lặp Stemming và Rào Chắn Khả Thi Danh Mục (Data Feasibility Gate)

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-10  
**Mục tiêu:** Đặc tả chi tiết các giải pháp kỹ thuật nhằm loại bỏ triệt để hiện tượng tràn ngập trường trùng lặp họ biến (40% prompt budget), ngăn chặn việc sinh giả thuyết với các proxy/category ảo không có trong catalog WorldQuant Brain, bảo toàn tính liên tục nguồn gốc giả thuyết (Hypothesis Lineage Continuity), và làm sạch feedback prompt theo chuẩn `docs/dev_rules/LLM_PROMPT_RULES.md`.  
**Tài liệu tham chiếu:**
- Trace Langfuse: `03a9d854f2f467798f8ba9f592e7e703` (`.local/trace_03a9d854f2f467798f8ba9f592e7e703.json`)
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/decisions/52-prompt-truncation-debiasing-and-catalog-hypothesis-alignment.md`
- `docs/decisions/53-research-engine-catalog-awareness-and-feasibility-gate.md`
- `src/brain_research/application/context_compiler.py`
- `src/brain_research/application/generation.py`
- `src/brain_research/graph/autonomous.py`

**Giả định (Assumptions):**
- Nền tảng WorldQuant Brain trên Universe cổ phiếu riêng lẻ (`USA TOP500`, `TOP1000`, `TOP3000`) vận hành trên ma trận dữ liệu chéo (cross-sectional matrices) của doanh nghiệp (Fundamental, Analyst Estimates, Price-Volume, Sentiment, Model), không hỗ trợ chuỗi thời gian vĩ mô đơn lẻ (`T10Y2Y`, Macro GDP, Inflation) hoặc dữ liệu phái sinh ngoài phạm vi quyền truy cập.
- Khi ngân sách prompt (15–25 trường dữ liệu) được tối ưu hóa độ đa dạng và loại bỏ các biến thể trùng lặp cửa sổ thời gian (lookback windows), LLM sẽ có đủ ngữ cảnh cần thiết để tạo ra các biểu thức alpha có độ trực giao và giá trị kinh tế cao.

**Câu hỏi mở (Open Questions):**
- Khi Feasibility Gate phát hiện giả thuyết có độ phủ trường < 30%, nên ưu tiên cơ chế Fallback tái tạo giả thuyết cục bộ qua prompt refinement hay chuyển hướng sang cơ chế tra cứu danh mục vector tương đồng (Vector Semantic Mapping)?

**Tác giả / Subagent:** Subagent 5 (Audit & Remediation)  
**Lịch sử thay đổi (Changelog):**
- 2026-09-10 — Khởi tạo đặc tả kỹ thuật chi tiết sau kết quả audit chuyên sâu trên trace Langfuse `03a9d854f2f467798f8ba9f592e7e703`.

---

## 1. Dữ liệu Thực tế Đã Chứng Minh (FACTS)

Từ việc phân tích trực tiếp file trace `.local/trace_03a9d854f2f467798f8ba9f592e7e703.json` (Trace ID: `03a9d854f2f467798f8ba9f592e7e703`):

1. **FACT-1 (Lỗi Stemming làm ô nhiễm 40% slots prompt):**
   - Tại quan sát `llm:GeneratedAlphaBatch` (`id=bef889d5c02e4a48` và `id=ea578dc48da63f6e`), danh sách 20 trường đưa vào prompt bị chiếm dụng bởi **8 biến thể của cùng 2 họ biến rủi ro**:
     * `systematic_risk_last_30_days`, `systematic_risk_last_60_days`, `systematic_risk_last_90_days`, `systematic_risk_last_360_days`
     * `unsystematic_risk_last_30_days`, `unsystematic_risk_last_60_days`, `unsystematic_risk_last_90_days`, `unsystematic_risk_last_360_days`
   - Hàm `_metric_stem()` tại `src/brain_research/application/context_compiler.py:311-336` không gỡ bỏ được hậu tố `_days` sau con số, dẫn tới `_metric_stem("unsystematic_risk_last_30_days") == "unsystematic_risk_last_30_days"`, biến mỗi cửa sổ lookback thành một stem độc lập.
   - Hậu quả: Toàn bộ các trường Price/Volume quan trọng (`adv20`, `volume`) bị đẩy văng khỏi prompt do cạn kiệt slot.

2. **FACT-2 (Bắt nhầm token gây sai lệch ngữ nghĩa trầm trọng — Token Confusion):**
   - Tại quan sát `llm:HypothesisFormulation` (`id=8dcc462895e5fee3`), giả thuyết yêu cầu proxy `target_price_headroom`.
   - Thuật toán BM25 ghép từ khóa chọn trường `anl4_fs_detail_estimates_advanced_af_nd_ptpr_mean`.
   - Theo định nghĩa catalog: `ptpr` là viết tắt của **Pre-Tax Profit** (*"Consensus mean of analysts’ annual reported pretax income forecasts"*), hoàn toàn không phải Price Target.
   - Hậu quả tại `llm:GeneratedAlphaBatch` (`id=989e12db6f8ea250`): LLM bị đánh lừa bởi tên viết tắt và sinh biểu thức trừ Lợi Nhuận Trước Thuế cho Doanh Thu: `subtract(ts_zscore(ptpr_mean, 60), ts_zscore(sales_low, 60))`.

3. **FACT-3 (Giả thuyết đòi hỏi dữ liệu vĩ mô và lending fee không tồn tại):**
   - Giả thuyết tại Iteration 3 yêu cầu chuỗi FRED `T10Y2Y`. Catalog WorldQuant Brain USA TOP500 có 4,367 trường nhưng **0 trường chuỗi vĩ mô**.
   - Giả thuyết tại Iteration 2 yêu cầu `borrow_fee`, `lending_utilization`. Catalog không có trường ma trận chi phí vay mượn cổ phiếu này, buộc LLM phải gượng ép dùng `pcr_vol_10` (Put-Call Ratio của Options).

4. **FACT-4 (Đứt gãy Lineage khi Alpha Candidate tự sửa giả thuyết):**
   - Tại `llm:GeneratedAlphaBatch` (`id=989e12db6f8ea250`), LLM phát hiện danh mục thiếu trường vĩ mô và tự động viết lại trường `hypothesis` trong JSON output để loại bỏ `T10Y2Y` và tập trung vào sales revisions.
   - Tuy nhiên, workflow LangGraph không đồng bộ lại `state.hypothesis`, khiến `evaluate`, `analyze` và `research_decision` tiếp tục đánh giá và lưu trữ giả thuyết vĩ mô cũ.

5. **FACT-5 (Tàn dư Operator Priming trong Prompt Feedback):**
   - Prompt `llm:GeneratedAlphaBatch` vẫn in ra các chuỗi regex và tên toán tử cụ thể: `*(*(*(...)))`, `ts_decay_linear(*(-(...)))`, `Diagnostic Culprits: if_else(...)`, vi phạm quy chuẩn `LLM_PROMPT_RULES.md`.

---

## 2. Phạm vi Thay đổi (Scope)

### Trong phạm vi (In-Scope):
1. **Module `context_compiler.py`**:
   - Tái cấu trúc hàm `_metric_stem` với regex mở rộng nhận diện `_last_[0-9]+_days`, `_[0-9]+d`, `_[0-9]+m`, `_delay[0-9]+`.
   - Bổ sung cơ chế giới hạn biến thể cùng họ (Max 1 variant per metric family in final prompt selection).
   - Chuẩn hóa hàm `compress_correlation_feedback` để loại bỏ hoàn toàn regex rác và operator priming.
2. **Module `autonomous.py` / `hypothesis_agent`**:
   - Tiêm danh mục Categories thực tế khả dụng (`available_categories`) vào prompt tạo giả thuyết.
   - Thiết lập **Catalog Feasibility Gate** kiểm tra độ phù hợp của Target Proxies trước khi chuyển sang `planner_agent`.
   - Đồng bộ hóa `state.hypothesis` từ output của `GeneratedAlphaBatch` khi có sự điều chỉnh proxy hợp lệ.
3. **Bộ kiểm thử tự động (Unit Tests)**:
   - Bổ sung test cases bao phủ toàn bộ các dạng suffix của trường dữ liệu tài chính.
   - Bổ sung test cases cho Catalog Feasibility Gate và Lineage Continuity.

### Ngoài phạm vi (Out-of-Scope):
- Thay đổi cấu trúc cơ sở dữ liệu SQLite/PostgreSQL lưu trữ Alpha Experiments.
- Tự động đồng bộ catalog với server WorldQuant Brain ngoài các hàm CLI hiện có.

---

## 3. Đặc tả Kỹ thuật Chi tiết (Technical Specifications)

### 3.1. Đặc tả Thuật toán `_metric_stem` và Time-Window Deduplication

**Vị trí file:** `src/brain_research/application/context_compiler.py`

#### Regex chuẩn hóa mới:
```python
def _metric_stem(name: str) -> str:
    """Extract base metric stem family by stripping periodic, quarterly, annual,
    numbered, lookback window (_last_X_days), and delay suffixes.
    """
    stem = name.lower().strip()
    stem = re.sub(r"[-.\s]+", "_", stem)

    # 1. Strip common vendor / source prefixes
    prefix_pattern = re.compile(r"^(?:fnd|est|sent|mkt|anl[0-9]*|fn|nws[0-9]*)_")
    stem = prefix_pattern.sub("", stem)

    # 2. Comprehensive suffix removal patterns
    # Pattern A: Lookback window suffixes (e.g. _last_30_days, _last_360d, _30d, _60_days)
    window_pattern = re.compile(r"_(?:last_)?[0-9]+(?:_days|days|d|m|y|q|w)$")
    
    # Pattern B: Delay suffixes (e.g. _delay1, _delay_2)
    delay_pattern = re.compile(r"_delay_?[0-9]+$")

    # Pattern C: Standard financial and statistical suffixes
    stat_suffix_pattern = re.compile(
        r"_(?:[0-9]+[a-z]?|[a-z]?[0-9]+|[a-z]|ttm|mrq|mry|ltm|ytd|fy|ann|annual|quarterly|monthly|daily|intraday|"
        r"mean|avg|median|sum|std|sd|dev|var|skew|kurt|zscore|score|rank|pct|pct_rank|percentile|"
        r"ratio|rate|spread|diff|delta|chg|change|ind|sec|subind|peer|peers|mkt|market|"
        r"revision|revisions|estimate|estimates|actual|consensus|dispersion|"
        r"close|open|high|low|volume|ret|return|returns|vol|corr|beta|low|high|mean|pre|post)$"
    )

    num_suffix = re.compile(r"(?<=[a-zA-Z_])[0-9]+$")

    while True:
        s_prev = stem
        stem = window_pattern.sub("", stem)
        stem = delay_pattern.sub("", stem)
        stem = stat_suffix_pattern.sub("", stem)
        stem = num_suffix.sub("", stem).rstrip("_")
        if stem == s_prev or not stem:
            break

    return stem or name.lower()
```

#### Kết quả chuẩn hóa kỳ vọng:
- `unsystematic_risk_last_30_days` $ightarrow$ `unsystematic_risk`
- `unsystematic_risk_last_360_days` $ightarrow$ `unsystematic_risk`
- `systematic_risk_last_60_days` $ightarrow$ `systematic_risk`
- `anl4_fs_detail_estimates_basic_qf_delay1_v4_nd_sales_low` $ightarrow$ `sales`

---

### 3.2. Đặc tả Catalog Feasibility Gate

**Vị trí file:** `src/brain_research/graph/autonomous.py` (tại node `_hypothesis_agent`)

#### Quy tắc kiểm tra tính khả thi:
1. **Category Whitelist Gate**:
   - Trích xuất `available_categories = set(catalog.categories)`.
   - Loại bỏ bất kỳ `target_categories` nào không thuộc `available_categories` (chặn các nhãn ảo như `MACROECONOMIC`, `COMMODITY`).
2. **Proxy / Keyword Feasibility Score**:
   - Tập hợp token của proxies và keywords: `requested_tokens = set(tokenize(target_proxies + target_keywords))`.
   - Tập hợp token của toàn bộ catalog metadata: `catalog_tokens = set(tokenize(all_field_names + all_descriptions))`.
   - `feasibility_score = len(requested_tokens & catalog_tokens) / max(1, len(requested_tokens))`.
3. **Xử lý vi phạm (Rejection / Refinement Action)**:
   - Nếu `feasibility_score < 0.35` hoặc toàn bộ proxies đều là chuỗi vĩ mô:
     * Kích hoạt chế độ **Hypothesis Refinement**: Yêu cầu LLM điều chỉnh lại giả thuyết bám sát các trường dữ liệu nội tại của doanh nghiệp và cổ phiếu hiện diện trong catalog.
     * Ghi nhận log cảnh báo cấu trúc lên telemetry.

---

### 3.3. Đặc tả Bảo Toàn Hypothesis Lineage (Lineage Continuity)

**Vị trí file:** `src/brain_research/graph/autonomous.py` (tại node `_expression_agent` và `_generate_alpha_candidates`)

#### Hợp đồng truyền dữ liệu:
1. Khi `GeneratedAlphaBatch` trả về:
   ```json
   {
     "hypothesis": "In expansionary yield curve regimes, firms experiencing persistent upward sales estimate revisions combined with positive analyst revision momentum generate sustained cross-sectional alpha...",
     "expressions": [...]
   }
   ```
2. Node `_expression_agent` thực hiện:
   - Kiểm tra xem `output.hypothesis` có khác biệt có ý nghĩa với `state.hypothesis_statement` hay không.
   - Nếu có điều chỉnh, lưu `candidate.hypothesis = output.hypothesis`.
   - Cập nhật `state.current_hypothesis_statement = output.hypothesis` và chuyển tiếp sang cho `_evaluate_node`, `_analyze_node` và `_research_decision_node`.

---

### 3.4. Đặc tả Làm Sạch Feedback Prompt (Debiasing & De-priming)

**Vị trí file:** `src/brain_research/application/context_compiler.py` (`compress_correlation_feedback`)

#### Quy tắc làm sạch:
1. **Cấm in biểu thức regex thô**: Loại bỏ hoàn toàn các chuỗi dạng `'*(*(*(...)))'`, `'ts_decay_linear(*(-(...)))'`.
2. **Cấm chỉ định đích danh toán tử trong lời khuyên**:
   - Thay vì: *"Decorrelate factor interactions distinct from saturated patterns: ts_decay_linear..."*
   - Thay bằng: *"Observed high correlation with historical submissions across short-term linear decay topologies. Diversify factor interactions via orthogonal time-series operators, cross-sectional ranking, or non-linear normalizations."*
3. **Cấm in công thức lỗi trong Remediation Directives**: Chỉ in tên trường và các chỉ số thống kê (Sharpe, Turnover, Fitness, Coverage gap), không trích xuất nguyên văn biểu thức cũ vào phần cấm đoán chi tiết nếu nó mớm lại các toán tử cũ.

---

## 4. Hợp đồng Kỹ thuật & Tiêu chí Nghiệm thu (Acceptance Criteria)

### Hợp đồng Kỹ thuật (Technical Contract):
- **Input của `select_prompt_fields`**:
  * `catalog`: Đối tượng `BrainCatalog` đầy đủ metadata.
  * `packet`: `ResearchPacket` chứa giả thuyết và các từ khóa hợp lệ.
  * `max_fields`: `int` (mặc định 20–25).
- **Output của `select_prompt_fields`**:
  * `list[str]`: Danh sách tên trường không chứa quá 1 biến thể lookback trên cùng 1 metric stem; đảm bảo có ít nhất 1 Group field, 1 Price field, và tỷ lệ phân bổ Category cân đối.

### Tiêu chí Nghiệm thu (Acceptance Criteria):
- [ ] **AC-1 (Stemming Horizon Deduplication):** `_metric_stem("unsystematic_risk_last_30_days") == _metric_stem("unsystematic_risk_last_360_days") == "unsystematic_risk"`.
- [ ] **AC-2 (Prompt Risk Slot Limit):** Trong bất kỳ lần chạy nào, tổng số trường thuộc họ rủi ro (`systematic_risk`, `unsystematic_risk`) xuất hiện trong prompt không vượt quá **2 trường** (thay vì 8 trường như trong trace `03a9d854f2f467798f8ba9f592e7e703`).
- [ ] **AC-3 (Price-Volume Budget Preservation):** Luôn có ít nhất 2 trường Price/Volume (`vwap`, `returns`, `volume`, `adv20`) hiện diện khi giả thuyết đề cập đến thanh khoản hoặc động lượng giá.
- [ ] **AC-4 (Catalog Feasibility Gate):** Giả thuyết chứa chuỗi vĩ mô không tồn tại (`T10Y2Y`, `GDP`) hoặc `MACROECONOMIC` category bị chặn tại `hypothesis_agent` và buộc phải điều chỉnh trước khi vào `planner_agent`.
- [ ] **AC-5 (Lineage Preservation):** Giả thuyết tinh chỉnh từ `GeneratedAlphaBatch` được cập nhật vào `AlphaCandidate` và được hiển thị đồng bộ trong trace của `evaluate` và `analyze`.
- [ ] **AC-6 (Prompt Cleanliness):** Không còn bất kỳ chuỗi regex thô (`*(*(*(...)))`) hoặc tên toán tử hardcoded nào trong phần Correlation Feedback.
- [ ] **AC-7 (Test Suite & Linting):** Toàn bộ test suite liên quan chạy pass 100%, `ruff check` và `mypy` đạt tiêu chuẩn nghiêm ngặt.

---

## 5. Rủi ro và Kế hoạch Rollback (Risks & Rollback Plan)

### Rủi ro Kỹ thuật:
1. **Rủi ro Cắt nhầm Stem (Over-aggressive Stemming):** Nếu regex xóa suffix quá rộng, hai trường bản chất khác nhau có thể bị gộp chung stem (ví dụ: `sales_growth` và `sales_volume` nếu chỉ giữ lại `sales`).
   * *Biện pháp giảm thiểu:* Chỉ strip các hậu tố mang tính chu kỳ, thống kê và lookback; giữ nguyên các định danh kinh tế (growth, yield, margin, momentum).
2. **Rủi ro Chặn Giả thuyết Quá Nghiêm Ngặt (Feasibility False Positives):** Feasibility Gate có thể từ chối một giả thuyết tốt nếu ngưỡng khớp token đặt quá cao.
   * *Biện pháp giảm thiểu:* Thiết lập ngưỡng mềm (0.35) và hỗ trợ cơ chế đồng nghĩa (Synonym Mapping: e.g. `sentiment` khớp `nws18_qep`, `mean_equity_sentiment_score`).

### Kế hoạch Rollback:
- Nếu logic mới gây lỗi hồi quy trên test suite hoặc làm sụt giảm tỷ lệ sinh biểu thức hợp lệ, rollback các commit liên quan bằng Git, hoàn trả hàm `_metric_stem` về phiên bản dự phòng an toàn có bổ sung whitelist.
