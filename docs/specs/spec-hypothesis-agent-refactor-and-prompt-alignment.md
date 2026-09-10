# Đặc tả Kỹ thuật: Cải tiến Hypothesis Agent và Chuẩn hóa Khử Thiên kiến Prompt (Prompt Alignment)

**Trạng thái:** DRAFT  
**Ngày cập nhật:** 2026-09-10  
**Mục tiêu:** Thiết lập đặc tả kỹ thuật chi tiết nhằm tái cấu trúc phân hệ `hypothesis_agent` và chuẩn hóa luồng sinh giả thuyết định lượng (Hypothesis Formulation). Loại bỏ triệt để các ví dụ trường tĩnh (prompt bias), chuẩn hóa danh mục Dataset Categories theo 7 danh mục chính thức của WorldQuant Brain, đồng bộ hóa chuỗi dữ liệu (Bandit $\rightarrow$ Ingestion $\rightarrow$ Hypothesis), và củng cố ràng buộc Pydantic Schema kèm tiêm ngưỡng động từ Policy (loại bỏ hoàn toàn magic numbers).  
**Tài liệu tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/worldquant-brain-prompt-debiasing-and-english-standardization.md`
- Langfuse Trace Audit: `03a9d854f2f467798f8ba9f592e7e703` (`.local/trace_03a9d854f2f467798f8ba9f592e7e703.json`)  
**Giả định (Assumptions):**
- Foundation LLM (Gemini 3.7 Flash, Claude 3.5 Sonnet, GPT-4o) tuân thủ JSON Schema chính xác nhất khi các trường nghiệp vụ quan trọng được thiết lập bắt buộc (`min_length >= 1`) thay vì sử dụng `default_factory=list`.
- Tất cả các alpha trên sàn WorldQuant Brain US Equity TOP500 chỉ có thể biểu diễn thông qua các trường dữ liệu hợp lệ thuộc 7 Dataset Categories chính thức (`Analyst`, `Fundamental`, `Model`, `News`, `Option`, `Price Volume`, `Social Media`).  
**Câu hỏi mở (Open Questions):**
- Có nên cho phép nạp dữ liệu vĩ mô FRED vào tầng Research Ingestion hay không khi các chỉ số này không thể truy xuất trực tiếp trong FASTEXPR của cổ phiếu? (Tạm thời: Chỉ cho phép nạp như dữ liệu tham khảo điều kiện thị trường/regime, cấm đưa mã FRED vào `target_proxies` nếu không có trường tương đương trong Catalog).  
**Tác giả / Phụ trách:** Subagent 1 (Hypothesis Audit & Spec)  
**Lịch sử thay đổi (Changelog):**
- 2026-09-10: Khởi tạo tài liệu đặc tả kỹ thuật sau đợt audit chuyên sâu Trace Langfuse ID `03a9d854f2f467798f8ba9f592e7e703`.

---

## 1. Cơ sở Thực chứng và Phân định Ngữ cảnh (Facts, Assumptions, Proposals, Decisions)

### 1.1. Sự thật đã được kiểm chứng từ Trace thực tế (Verified Facts)
Từ trace `03a9d854f2f467798f8ba9f592e7e703` (`.local/trace_03a9d854f2f467798f8ba9f592e7e703.json`):
1. **Fact 1 - Hardcoded Field Bias:** Trong cả 3 lượt gọi LLM (`d9b2dd65c9d200d4`, `2fb8b7a629a43726`, `8dcc462895e5fee3`), System Prompt đều chứa chuỗi:
   `(e.g. ['eps_forecast', 'analyst_dispersion', 'target_price'])` (được định nghĩa tại `src/brain_research/graph/autonomous.py`, dòng 677 và 936).
2. **Fact 2 - Invalid Categories Mismatch:** Trong Cycle 2 (`2fb8b7a629a43726`), System Prompt cấm các category ngoài 7 danh mục chuẩn, nhưng User Prompt lại mớm: `Suggested Target Categories: model, sentiment, short_interest` (bắt nguồn từ `THEME_GUIDANCE_CATALOG` trong `theme_diversification.py`).
3. **Fact 3 - Incompatible Macro Ingestion:** Trong Cycle 3 (`8dcc462895e5fee3`), User Prompt nạp anomaly `FRED series T10Y2Y` và gợi ý `Candidate Target Proxies: macro_yield_curve, macro_regime`, dẫn đến LLM sinh proxy `macro_yield_curve_regime` không thể tra cứu trên Brain Catalog.
4. **Fact 4 - Schema Optionality & Magic Numbers:** Trong Cycle 3, LLM trả về `falsification_criteria: null` và `falsification_thresholds: null` do schema Pydantic đặt `default_factory=list`. Hệ thống đã kích hoạt fallback hardcode cố định `sharpe < 1.25, turnover > 0.70` tại dòng 452–465 `autonomous.py`.
5. **Fact 5 - Disjoint Context:** Theme Bandit và Research Ingestion chạy độc lập: Cycle 1 có paper arXiv về News Sentiment nhưng Bandit lại chèn theme `ANALYST_CONSENSUS`.

### 1.2. Giả định (Assumptions)
- Việc định hướng trước chủ đề (Theme-led Ingestion) sẽ giúp các bài báo tải về từ arXiv/SSRN khớp 100% với mục tiêu khám phá của Theme Bandit.
- Các ngưỡng định lượng kiểm định giả thuyết (Sharpe, Turnover, Max Drawdown) phải đồng nhất với `EvaluationPolicy` đang cấu hình cho hệ thống.

### 1.3. Đề xuất cải tiến (Proposals)
- Chuẩn hóa toàn diện System Prompt và User Prompt của `hypothesis_agent` theo tiêu chuẩn 100% Generic & Debiased.
- Hợp nhất `THEME_GUIDANCE_CATALOG` để chỉ sử dụng các giá trị của enum `DatasetCategory`.
- Tái cấu trúc luồng LangGraph: Bandit chọn Theme trước $\rightarrow$ Research Agent tìm kiếm tài liệu theo Theme $\rightarrow$ Hypothesis Agent xây dựng giả thuyết nhất quán.
- Cập nhật Pydantic Model `HypothesisFormulation` và cơ chế fallback động từ Policy.

### 1.4. Quyết định (Decisions)
- **Quyết định 1:** Không đập bỏ mô hình Hypothesis-driven; tiến hành refactor và đồng bộ hóa ngữ cảnh giữa các agent.
- **Quyết định 2:** Tuyệt đối loại bỏ toàn bộ ví dụ trường tĩnh và magic numbers trong toàn bộ code của `hypothesis_agent`.

---

## 2. Phạm vi Thay đổi (Scope of Work)

### 2.1. In-Scope (Nằm trong phạm vi)
1. **System Prompt & User Prompt Assembly (`src/brain_research/graph/autonomous.py`):**
   - Loại bỏ chuỗi `(e.g. ['eps_forecast', 'analyst_dispersion', 'target_price'])`.
   - Chuẩn hóa thông điệp hướng dẫn sinh proxy và keywords một cách generic.
2. **Theme Guidance Catalog (`src/brain_research/application/theme_diversification.py`):**
   - Chuyển đổi toàn bộ `target_categories` trong `THEME_GUIDANCE_CATALOG` sang danh sách hợp lệ: `Analyst`, `Fundamental`, `Model`, `News`, `Option`, `Price Volume`, `Social Media`.
3. **Pydantic Schema & Validation (`src/brain_research/domain/models.py`):**
   - Nâng cấp `HypothesisFormulation`: Thêm ràng buộc `min_length=2` cho `falsification_criteria` và `falsification_thresholds`.
4. **Dynamic Fallback Logic (`src/brain_research/graph/autonomous.py`):**
   - Refactor hàm `_build_hypothesis_from_formulation` để nhận `policy: EvaluationPolicy`.
   - Thay thế `1.25` bằng `policy.min_sharpe` và `0.70` bằng `policy.max_turnover`.
5. **Đồng bộ Luồng Orchestration (LangGraph):**
   - Bảo đảm `ThemeBanditEngine` xác định theme trước khi gọi `research_agent` trong mỗi chu kỳ mới.

### 2.2. Out-of-Scope (Ngoài phạm vi)
- Thay đổi cú pháp ngữ pháp AST FASTEXPR của `expression_agent`.
- Sửa đổi cơ chế mô phỏng CDP trình duyệt (`brain_browser_agent`).
- Thay đổi cơ chế đánh giá tại `evaluation_agent`.

---

## 3. Thiết kế Kỹ thuật Chi tiết (Detailed Technical Specifications)

### 3.1. Chuẩn hóa Pydantic Model (`src/brain_research/domain/models.py`)

```python
class HypothesisFormulation(StrictModel):
    """Bounded structured hypothesis formulation with immutable lineage identity."""

    title: str = Field(min_length=1, max_length=256, description="Clear, concise title of the alpha hypothesis")
    statement: str = Field(min_length=1, max_length=8_192, description="Single-sentence testable cross-sectional thesis")
    rationale: str = Field(min_length=1, max_length=8_192, description="Detailed economic intuition and market anomaly mechanism")
    lineage_id: str | None = Field(default=None, min_length=1, max_length=128)
    context_snapshot_hash: str | None = Field(default=None, min_length=64, max_length=64)
    target_proxies: list[str] = Field(min_length=1, max_length=32, description="Generic economic proxy concepts (e.g. earnings momentum, borrowing friction)")
    expected_direction: str = Field(default="positive", max_length=32)
    holding_horizon_days: int = Field(default=20, ge=1, le=10_000)
    falsification_criteria: list[str] = Field(min_length=2, max_length=32, description="At least 2 quantitative falsification rules")
    falsification_thresholds: list[FalsificationMetricThreshold] = Field(min_length=2, max_length=32, description="Explicit metric-operator-threshold triples")
    target_categories: list[str] = Field(min_length=1, max_length=16, description="Dataset categories chosen strictly from available platform catalog categories")
    target_field_keywords: list[str] = Field(min_length=2, max_length=32, description="Key concepts for semantic catalog matching")
```

### 3.2. Cập nhật `THEME_GUIDANCE_CATALOG` (`src/brain_research/application/theme_diversification.py`)

Toàn bộ `target_categories` phải được map chuẩn hóa 100% sang danh mục WorldQuant Brain:
- `ANALYST_CONSENSUS`: `["Analyst"]`
- `SHORT_INTEREST`: `["Model", "Option", "Price Volume"]`
- `INSTITUTIONAL_FLOW`: `["Model", "Fundamental"]`
- `FOOTNOTES_CONSERVATISM`: `["Fundamental"]`
- `MARKET_MICROSTRUCTURE`: `["Price Volume"]`
- `ESG_ALTERNATIVE`: `["Model", "News", "Social Media"]`
- `FUNDAMENTAL_QUALITY`: `["Fundamental"]`
- `PRICE_VOLUME_REVERSION`: `["Price Volume"]`

### 3.3. Chuẩn hóa Prompt Template (`src/brain_research/graph/autonomous.py`)

**System Prompt Chuẩn:**
```text
You are an elite quantitative finance researcher at WorldQuant Brain formulating rigorous, economically grounded, falsifiable market hypotheses.
Your goal is to formulate a testable alpha hypothesis based on academic findings, economic mechanisms, and market anomalies.
When evaluating sentiment, borrow dynamics, or analyst revisions, explicitly assess the dual economic forces: Informed Directional Pressure (fundamental decay where high metric predicts underperformance) versus Behavioral Overreaction / Constraints (where extreme levels induce mean-reversion). Formulate the hypothesis with a clear directional thesis and cross-sectional holding horizon.
AVAILABLE PLATFORM DATASET CATEGORIES: {valid_catalog_categories}
Produce a unique, precise hypothesis title, a sharp single-sentence statement detailing the cross-sectional anomaly and alpha mechanism, an economic rationale, candidate proxy concepts, expected direction, holding horizon (in days), at least 2 quantitative falsification criteria/thresholds (matching active evaluation policy parameters), top 2-3 relevant dataset categories chosen strictly from the available platform dataset categories list above, and 5-8 concrete financial keywords describing the target data fields.
CRITICAL CONSTRAINT: You must formulate an investment hypothesis that is distinct and orthogonal to all prior hypotheses in memory, exploring novel economic mechanisms or complementary market dynamics. You MUST select target_categories ONLY from the available platform dataset categories list above. Do NOT invent unsupported categories. All hypotheses must target cross-sectional equity alphas for the active universe ({target_univ}).
```

### 3.4. Dynamic Policy Fallback Logic

```python
def _build_hypothesis_from_formulation(
    formulation: HypothesisFormulation,
    *,
    goal_id: str,
    packet: ResearchPacket,
    tags: list[str],
    policy: EvaluationPolicy | None = None,
    valid_categories: list[str] | None = None,
) -> tuple[ResearchHypothesis, ResearchPacket]:
    ...
    if len(parsed_criteria) < 2:
        min_sharpe = policy.min_sharpe if policy else 1.25
        max_turnover = policy.max_turnover if policy else 0.70
        parsed_criteria = [
            FalsificationCriterion(
                metric="sharpe",
                operator="<",
                threshold=float(min_sharpe),
                window="in-sample",
            ),
            FalsificationCriterion(
                metric="turnover",
                operator=">",
                threshold=float(max_turnover),
                window="in-sample",
            ),
        ]
```

---

## 4. Tiêu chí Nghiệm thu (Acceptance Criteria)

- [ ] **AC-1 (Zero Prompt Bias):** Không còn bất kỳ ví dụ tên trường cụ thể nào (`['eps_forecast', 'analyst_dispersion', 'target_price']`) trong mã nguồn prompt `autonomous.py`.
- [ ] **AC-2 (100% Valid Categories in Guidance):** Toàn bộ 8 themes trong `THEME_GUIDANCE_CATALOG` chỉ chứa các category nằm trong 7 Brain categories chuẩn.
- [ ] **AC-3 (Strict Schema Output):** LLM luôn trả về tối thiểu 2 `falsification_criteria` và 2 `falsification_thresholds`. Không còn tình trạng trả về `null` hay rỗng trong trace.
- [ ] **AC-4 (Dynamic Fallback Injection):** Nếu kích hoạt fallback criteria, các ngưỡng định lượng phải phản ánh chính xác `policy.min_sharpe` và `policy.max_turnover` từ cấu hình đang chạy, không còn magic numbers hardcode.
- [ ] **AC-5 (Unit & Integration Tests Pass):** Toàn bộ test suite liên quan đến hypothesis formulation, theme diversification và autonomous graph node vượt qua 100% (`uv run pytest tests/unit/test_theme_diversification.py tests/unit/test_autonomous_nodes.py -q`).

---

## 5. Rủi ro và Kế hoạch Rollback (Risks & Rollback Plan)

### 5.1. Rủi ro Kỹ thuật
- **Rủi ro 1:** Việc siết chặt Pydantic schema (`min_length=2`) có thể khiến các mô hình LLM yếu hơn (như GPT-4o-mini hoặc các model cục bộ) bị lỗi validation nếu không sinh đủ 2 tiêu chí.
  - *Biện pháp giảm thiểu:* Cung cấp hướng dẫn rõ ràng trong System Prompt yêu cầu bắt buộc tối thiểu 2 tiêu chí; xử lý parse linh hoạt trong `complete_json`.
- **Rủi ro 2:** Thay đổi category trong `THEME_GUIDANCE_CATALOG` có thể ảnh hưởng đến các bài test cũ đang kiểm tra category legacy (`sentiment`, `short_interest`).
  - *Biện pháp giảm thiểu:* Cập nhật test fixtures và assert statement đồng thời trong cùng đợt refactor.

### 5.2. Kế hoạch Rollback
- Nếu sau khi refactor xảy ra lỗi schema validation làm nghẽn luồng nghiên cứu tự động:
  1. Revert commit về phiên bản trước.
  2. Khôi phục schema cho phép rỗng kèm fallback động đã được sửa (không dùng magic numbers).
  3. Kiểm tra lại thông qua unit test cô lập trước khi kích hoạt lại vào workflow chính.
