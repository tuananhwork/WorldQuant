# Kế hoạch Khắc phục: Chuẩn Hóa Bộ Nhớ Bài Học Theo Chủ Đề, Loại Bỏ Cắt Cụt Prompt và Tối Ưu Hóa Tính Kinh Tế Của Ngữ Cảnh (Đề mục 1, 2, 5)

## Metadata

- **Trạng thái:** PROPOSED
- **Ngày cập nhật:** 2026-09-24
- **Mục tiêu:** Xây dựng kế hoạch khắc phục toàn diện cho Đề mục 5 (Historical Findings & Prompt Economy): loại bỏ triệt để cơ chế cắt cụt thô bạo (`_clean_boundary_truncate`, `[:250]`) làm mất lời giải thích cơ chế kinh tế; chuẩn hóa prompt và schema `finding_synthesis_reflection` để LLM sinh kết luận súc tích (<1000 tokens / 1-2 đoạn văn tập trung vào cơ chế kinh tế và sự kiện định lượng) rồi nạp nguyên văn vào lượt chạy tiếp theo; thiết lập cơ chế lọc bài học theo chủ đề nghiên cứu (Topic-Scaffolded Findings) và khử trùng lặp theo `hypothesis_id` nhằm chống ô nhiễm ngữ cảnh chéo đề tài (như nhồi bài học Options Skew vào FCF Valuation) và tránh lặp lại buồng vang (echo chamber); phân tách minh bạch thành "PROVEN PROMISING DIRECTIONS (Positive Seeds)" (cho candidate Sharpe >= 1.20) và "FALSIFIED MECHANISMS (Negative Falsifications to Avoid)". Đồng thời ghi nhận hiện trạng và định hướng chiến lược cho Đề mục 1 (giữ nguyên 7 factor themes làm neo toán học, ghi nhận trạng thái PENDING cho xoay vòng Universe/Region) và Đề mục 2 (giữ nguyên cơ chế Hybrid retrieval RRF + Dense Vector + Stratified Quotas, ghi chú lộ trình LLM reranking).
- **Nguồn tham chiếu:**
  - `docs/dev_rules/AI_DOCUMENT_RULES.md`
  - `docs/dev_rules/LLM_PROMPT_RULES.md`
  - `docs/dev_rules/CLAUDE.md`
  - `docs/decisions/52-prompt-truncation-debiasing-and-catalog-hypothesis-alignment.md` (DECISION-52)
  - `docs/decisions/55-dynamic-research-engine-and-cross-run-deduplication.md` (DECISION-55)
  - `docs/decisions/56-dynamic-metadata-enrichment-and-diagnostic-feedback-loop.md` (DECISION-56)
  - `src/brain_research/application/analysis.py`
  - `src/brain_research/graph/nodes/hypothesis_nodes.py`
  - `src/brain_research/graph/nodes/hypothesis_contract.py`
  - `src/brain_research/graph/nodes/common.py`
  - `src/brain_research/domain/memory.py`
  - `src/brain_research/domain/cartography.py`
  - `src/brain_research/domain/models.py`
  - `src/brain_research/persistence/runtime.py`
  - `src/brain_research/application/context_compiler.py`
  - `tests/unit/test_dynamic_reflection.py`
  - `tests/unit/test_temperature_and_reflection_guardrail.py`
  - `tests/unit/test_closed_reflection_feedback_loop.py`
- **Assumption:**
  - LLM Foundation (Gemini 2.5/Flash, Claude 3.5 Sonnet, GPT-4o) hiểu sâu và suy luận cơ chế kinh tế tốt nhất khi nhận được giải thích nguyên nhân thị trường trọn vẹn, không bị đứt câu hay khuyết chủ vị ngữ do cắt cụt ký tự.
  - Ngân sách ngữ cảnh (Prompt Economy) được kiểm soát tối ưu thông qua việc giới hạn độ dài sinh ở đầu ra của node phản ánh (`SynthesisReflection.conclusion` <= 4,096 ký tự / <1000 tokens) thay vì cắt thô ở đầu vào của node lập giả thuyết.
  - Việc lọc bài học theo chủ đề (`theme`) không làm mất các bài học mang tính nền tảng hệ thống (như toán tử độc hại, mẫu số bất ổn), các tri thức đó vốn đã được lưu giữ độc lập tại `known_correlations` và `contextual_patterns`.
  - Tài khoản WorldQuant Brain hiện tại chỉ hỗ trợ thị trường USA (TOP3000 / MINV) ở cấp độ hiện tại, chưa nâng hạng Consultant để submit các thị trường ngoài USA.
- **Câu hỏi mở:** Có nên cho phép kế thừa một tỷ lệ nhỏ (ví dụ 1 bài học) mang tính crossover giữa các theme có tương quan kinh tế cao (như Fundamental Valuation và Quality Profitability) khi kho bài học của theme hiện tại còn trống hay không?
- **Người/agent tạo:** Subagent Lập Kế Hoạch (Planner) - Topic-Scaffolded Findings & Prompt Economy
- **Change log:**
  - 2026-09-24: Khởi tạo kế hoạch khắc phục chi tiết theo yêu cầu người dùng cho Đề mục 1, 2 và 5.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong chu trình nghiên cứu alpha tự trị (`autonomous alpha research loop`), năng lực tự hoàn thiện và học hỏi qua từng thế hệ phụ thuộc quyết định vào việc chuyển hóa kết quả thực nghiệm thành bài học kinh nghiệm (`ResearchFinding`) và tái sử dụng bài học đó để định hướng cho việc lập giả thuyết tiếp theo (`Hypothesis Formulation & Pivot`). 

Qua khảo sát mã nguồn và phân tích thực tế, hệ thống hiện bộc lộ 4 điểm nghẽn nghiêm trọng thuộc Đề mục 5:

### 1.1. Cắt ngắn thô bạo làm què cụt luận điểm kinh tế lượng
Tại `src/brain_research/graph/nodes/hypothesis_nodes.py` (dòng 1090-1115), bài học lịch sử được trích xuất và xử lý bằng hàm `_clean_boundary_truncate`:
```python
if t:
    t_clean = _clean_boundary_truncate(str(t).strip(), 250)
    if t_clean:
        finding_texts.append(t_clean)
```
Hạn mức **250 ký tự** là quá ngắn đối với một lập luận tài chính định lượng hoàn chỉnh. Kết quả là toàn bộ phần giải thích sâu về cơ chế kinh tế (ví dụ: lý do tại sao tín hiệu dòng tiền tự do FCF yield bị suy yếu do độ trễ báo cáo tài chính hoặc bị triệt tiêu bởi chi phí giao dịch) bị cắt ngang giữa chừng. LLM ở các vòng sau chỉ nhận được một mẩu câu vô nghĩa, không thể hiểu được nguyên nhân gốc rễ dẫn đến thất bại hay thành công.

### 1.2. Ô nhiễm chéo ngữ cảnh và hiện tượng buồng vang (Cross-Topic Context Pollution & Echo Chamber)
Hiện tại, `raw_findings` được nạp thẳng từ `memory_payload.get("findings", [])` mà **không hề có bộ lọc chủ đề (`theme`)**. Một chu trình đang nghiên cứu định giá cơ bản (`FUNDAMENTAL_VALUATION`) lại nhận vào prompt các bài học về lệch biến động quyền chọn (`Option Implied Volatility Skew`) hoặc vi cấu trúc lệnh giao dịch (`Order Book Microstructure`). Điều này gây nhiễu loạn phân bổ chú ý của LLM, làm sai lệch hướng thăm dò và dẫn đến việc lặp lại các ý tưởng không phù hợp với không gian dữ liệu sẵn có.

### 1.3. Thiếu phân biệt cấu trúc giữa Hạt giống Tích cực và Cơ chế Bị bác bỏ
Toàn bộ findings được gộp thành một danh sách phẳng duy nhất gắn nhãn chung chung `Actual Research Findings:`. Prompt không phân biệt rõ ràng:
- Đâu là **cơ chế đã được thực nghiệm chứng minh triển vọng** (`PROVEN PROMISING DIRECTIONS` với Sharpe >= 1.20) để LLM kế thừa, khuếch đại và biến dị mở rộng;
- Đâu là **cơ chế đã bị thực nghiệm bác bỏ** (`FALSIFIED MECHANISMS`) để LLM kiên quyết né tránh và không đi lại vết xe đổ.

### 1.4. Lãng phí token và thiếu kiểm soát ở đầu ra phản ánh (Synthesis Reflection)
Prompt của `FindingSynthesizer` trong `src/brain_research/application/analysis.py` chưa đưa ra ràng buộc súc tích chặt chẽ về mặt kinh tế lượng cho trường `conclusion`. LLM dễ rơi vào xu hướng liệt kê dài dòng các dòng dữ liệu mô phỏng thô hoặc mô tả cấu trúc cây AST, làm phình to payload lưu trữ và buộc các node sau phải dùng đến cơ chế cắt ngắn thô để bảo vệ context window.

---

## 2. Ghi Chú Chiến Lược Về Đề Mục 1 và Đề Mục 2 (Strategic Notes on Topics 1 & 2)

Nhằm đảm bảo tính nhất quán kiến trúc trên toàn hệ sinh thái WorldQuant Brain, tài liệu này ghi nhận nguyên trạng và định hướng chiến lược cho Đề mục 1 và Đề mục 2:

### 2.1. Đề mục 1: Neo Toán Học Factor Themes & Trạng Thái Xoay Vòng Universe/Region
- **7 Factor Themes cốt lõi giữ nguyên làm neo toán học:** Hệ thống tiếp tục duy trì 7 phân loại nhân tố lượng hóa chuẩn mực tại `FactorTheme` (`src/brain_research/domain/cartography.py` và `src/brain_research/domain/memory.py`):
  1. `PRICE_MOMENTUM_REVERSAL`: Xung lực giá và đảo chiều thống kê.
  2. `VOLUME_LIQUIDITY`: Khối lượng giao dịch, thanh khoản và biến động khối lượng.
  3. `FUNDAMENTAL_VALUATION`: Định giá tài chính, dòng tiền tự do và bội số kế toán.
  4. `QUALITY_PROFITABILITY`: Chất lượng lợi nhuận, cấu trúc bảng cân đối và khả năng sinh lời.
  5. `ANALYST_SENTIMENT`: Dự báo phân tích, sửa đổi khuyến nghị và bất ngờ thu nhập.
  6. `VOLATILITY_RISK`: Biến động lợi suất, rủi ro đuôi và định giá quyền chọn.
  7. `MACRO_CROSS_ASSET`: Dữ liệu vĩ mô và liên thị trường (áp dụng theo bối cảnh hợp lệ).
  Bảy chủ đề này đóng vai trò neo toán học vững chắc cho bản đồ nhân tố (`FactorCartography`), thuật toán điều phối đa nhánh (`ThemeBanditEngine`) và ma trận tương quan danh mục (`known_correlations`).
- **Chiến lược xoay vòng Universe/Region ghi nhận trạng thái PENDING:**
  - *Hiện trạng:* Tài khoản WorldQuant Brain hiện hành là tài khoản nghiên cứu tiêu chuẩn (chưa đạt cấp độ Consultant). Nền tảng áp đặt chính sách khắt khe: chỉ cho phép nộp biểu thức alpha chính thức trên thị trường Mỹ (`region: USA`, các universe cổ phiếu thanh khoản `TOP3000`, `MINV`).
  - *Quyết định:* Giữ cấu hình mục tiêu mặc định là `USA / TOP3000`. Toàn bộ logic xoay vòng vùng địa lý (như Châu Âu `EUR`, Châu Á `ASI`, Toàn cầu `GLB`) được duy trì ở trạng thái **PENDING** và sẽ tự động kích hoạt khi tài khoản người dùng được nâng cấp lên hạng Consultant có quyền submit đa vùng.

### 2.2. Đề mục 2: Cơ Chế Truy Xuất Trường Dữ Liệu Hybrid & Lộ Trình LLM Reranking
- **Cơ chế Hybrid Datafield Retrieval giữ nguyên:**
  Hệ thống truy xuất trường dữ liệu tại `src/brain_research/application/context_compiler.py` đang vận hành hiệu quả thông qua cơ chế lai ghép 3 thành phần:
  1. *Lexical BM25 Scoring:* Khớp từ khóa trực tiếp giữa giả thuyết nghiên cứu và tên/mô tả trường catalog.
  2. *Dense Vector Semantic Projection:* Mở rộng khái niệm và đo độ phủ tương đồng ngữ nghĩa tất định không phụ thuộc mạng ngoại vi.
  3. *Reciprocal Rank Fusion (RRF):* Hợp nhất thứ hạng từ BM25 và Dense Projection theo công thức $RRF\_Score(d) = \sum \frac{1}{60 + r_i(d)}$.
  4. *Stratified Category Quotas:* Phân bổ hạn ngạch tối đa hóa độ đa dạng theo danh mục (Model, Fundamental, Price-Volume, Analyst...).
  Cơ chế này đạt độ trễ cực thấp (<50ms), tính tất định tuyệt đối và hoàn toàn không phát sinh chi phí token.
- **Ghi chú lộ trình tương lai (Future Roadmap - LLM Reranking):**
  Bộ đo lường tỷ lệ liên quan trường (`Field Intent Mapping Coverage`) sẽ tiếp tục theo dõi chất lượng trường nạp vào prompt. Nếu phát hiện suy giảm độ chính xác ngữ nghĩa (Semantic Drift) hoặc có hiện tượng các trường ngoài chủ đề lọt vào prompt sinh biểu thức, hệ thống sẽ kích hoạt giai đoạn 2: Bổ sung module **LLM Cross-Encoder Reranking** để thẩm định và tái sắp xếp top 40 trường dữ liệu ứng viên trước khi đưa vào ngữ cảnh sinh biểu thức.

---

## 3. Thiết Kế Kỹ Thuật Chi Tiết Khắc Phục Đề Mục 5 (Detailed Technical Architecture)

Để giải quyết triệt để 4 điểm nghẽn ở Đề mục 5, kế hoạch tái cấu trúc tập trung vào 4 file thành phần:

```
┌────────────────────────────────────────────────────────────────────────┐
│ 1. src/brain_research/application/analysis.py                          │
│ - Chuẩn hóa System Prompt `finding_synthesis_reflection`               │
│ - Schema SynthesisReflection: conclusion súc tích (<1000 tokens)       │
│ - Tự động gán theme vào ResearchFinding khi khởi tạo                   │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ 2. src/brain_research/domain/memory.py & persistence/runtime.py        │
│ - Thêm get_topic_scaffolded_findings(theme=...) trong ResearchMemory   │
│ - Sửa load_research_memory(theme=...) trong DomainStateRepository:     │
│   loại bỏ lọc lỏng lẻo is_(None) khi theme được truyền rõ ràng         │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ 3. src/brain_research/graph/nodes/hypothesis_nodes.py                  │
│ - BỎ HOÀN TOÀN _clean_boundary_truncate(..., 250) trên findings text   │
│ - Lọc findings theo current theme (Topic-Scaffolded)                   │
│ - Khử trùng lặp findings theo hypothesis_id                            │
│ - Phân tách rõ ràng: PROVEN PROMISING DIRECTIONS vs                    │
│   FALSIFIED MECHANISMS TO AVOID                                        │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ 4. tests/unit/test_topic_scaffolded_findings_and_prompt_economy.py     │
│ - Bộ kiểm thử TDD toàn diện cho Prompt, Filtering, Dedup, Partitioning │
└────────────────────────────────────────────────────────────────────────┘
```

---

### 3.1. Chuẩn Hóa Schema & Prompt Phản Ánh tại `src/brain_research/application/analysis.py`

#### A. Tinh chỉnh `SynthesisReflection` Model
Ràng buộc độ dài trường `conclusion` để đảm bảo LLM sinh phản ánh cô đọng, tránh lan man:
```python
class SynthesisReflection(BaseModel):
    """Structured output from LLM dynamic finding reflection."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    conclusion: str = Field(
        min_length=1, 
        max_length=4_096,
        description="Concise synthesis under 1000 tokens (1-2 tightly written paragraphs) focusing exclusively on the underlying economic mechanism and key empirical facts."
    )
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    evidence_summary: str = Field(default="", max_length=8_192)
    tags: list[str] = Field(default_factory=list, max_length=6)
    next_actions: list[str] = Field(default_factory=list, alias="recommended_next_actions")
```

#### B. Nâng cấp System Prompt `finding_synthesis_reflection`
Cập nhật `_build_reflection_prompt` với chỉ thị kinh tế lượng nghiêm ngặt:
```python
system_prompt = (
    "You are an expert quantitative researcher analyzing alpha experiment results at WorldQuant Brain.\n"
    "Synthesize empirical findings by reflecting deeply on why the hypothesis succeeded or failed.\n"
    "CRITICAL CONCISENESS & PROMPT ECONOMY MANDATE:\n"
    "1. The 'conclusion' field MUST be concise, under 1000 tokens (strictly 1 to 2 paragraphs).\n"
    "2. Focus exclusively on the underlying economic mechanism, why the market anomaly held or dissipated, "
    "and key quantitative empirical facts (observed Sharpe, turnover friction, decay speed).\n"
    "3. Do NOT enumerate raw experiment rows, CSV dumps, or formula AST tokens.\n"
    "4. Highlight whether the failure was caused by structural over-turnover, signal decay, or poor cross-sectional dispersion.\n"
    "5. This conclusion will be fed verbatim and without truncation into future hypothesis planning prompts.\n"
    "Respond with structured JSON adhering to the schema:\n"
    "{\n"
    '  "conclusion": "Concise 1-2 paragraph evidence-grounded economic conclusion (<1000 tokens)",\n'
    '  "confidence": 0.85,\n'
    '  "evidence_summary": "Summary of supporting and contradicting evidence",\n'
    '  "tags": ["theme_tag", "mechanism_tag"],\n'
    '  "next_actions": ["Specific actionable empirical modification"]\n'
    "}"
)
```

#### C. Tự động liên kết `theme` vào `ResearchFinding` khi tổng hợp
Trong hàm `FindingSynthesizer.synthesize()`, đảm bảo trường `theme` của finding được trích xuất Authoritative từ giả thuyết hoặc allocation hiện tại thay vì bị bỏ trống (`None`):
```python
# Xác định theme chính xác từ hypothesis hoặc tags
finding_theme: str | None = None
if getattr(hypothesis, "theme", None):
    finding_theme = str(hypothesis.theme)
elif hypothesis.tags:
    finding_theme = str(hypothesis.tags[0])

# Khởi tạo ResearchFinding có theme đầy đủ
return ResearchFinding(
    finding_id=f"finding-{finding_id_hash}",
    hypothesis_id=hypothesis.hypothesis_id,
    hypothesis_statement=hypothesis.statement,
    conclusion=conclusion,
    confidence=round(max(0.0, min(1.0, confidence)), 2),
    evidence_summary=evidence_summary,
    supporting_experiments=supporting,
    contradicting_experiments=contradicting,
    failure_patterns=all_failures,
    recommended_next_actions=next_actions,
    tags=tags,
    theme=finding_theme,  # Authoritative binding
    parent_experiment_id=best_exp.experiment_id if best_exp else None,
    root_cause_code=root_cause_code,
    evidence_experiment_ids=evidence_experiment_ids,
    branch_directives=directive.branches,
    stop_rule=("close_failure_basin_after_two_non_improving_rounds" if directive.stop else None),
    history_count=len(hyp_exps),
    created_at=utc_now(),
)
```

---

### 3.2. Nâng Cấp Tầng Domain & Persistence (`memory.py` và `runtime.py`)

#### A. Bổ sung `get_topic_scaffolded_findings` tại `src/brain_research/domain/memory.py`
Tạo phương thức chuyên dụng trong `ResearchMemory` để trích xuất bài học theo chủ đề, thực hiện phân tách thành Hạt giống Tích cực và Cơ chế Bị bác bỏ, đồng thời khử trùng lặp theo `hypothesis_id`:
```python
def get_topic_scaffolded_findings(
    self,
    theme: str | FactorTheme | None,
    *,
    min_promising_sharpe: float = 1.20,
    deduplicate_by_hypothesis: bool = True,
) -> tuple[list[ResearchFinding], list[ResearchFinding]]:
    """Retrieve topic-scaffolded findings partitioned into positive seeds and falsified mechanisms.

    Returns:
        tuple[list[ResearchFinding], list[ResearchFinding]]: 
            (positive_seeds, falsified_mechanisms)
    """
    theme_str = normalize_theme_str(theme) if theme else ""
    
    # Lọc bài học thuộc theme được chỉ định
    matching_findings: list[ResearchFinding] = []
    for f in self.findings:
        f_theme = normalize_theme_str(getattr(f, "theme", None))
        f_tags = [normalize_theme_str(t) for t in (f.tags or [])]
        if not theme_str or f_theme == theme_str or theme_str in f_tags:
            matching_findings.append(f)

    # Khử trùng lặp theo hypothesis_id (ưu tiên finding mới nhất)
    if deduplicate_by_hypothesis:
        dedup_map: dict[str, ResearchFinding] = {}
        for f in matching_findings:
            h_id = f.hypothesis_id
            if h_id not in dedup_map or (f.created_at and dedup_map[h_id].created_at and f.created_at > dedup_map[h_id].created_at):
                dedup_map[h_id] = f
        matching_findings = list(dedup_map.values())

    # Lập bản đồ điểm Sharpe cao nhất theo hypothesis_id từ danh sách experiments
    hyp_max_sharpe: dict[str, float] = {}
    for exp in self.experiments:
        h_id = exp.hypothesis_id
        sharpe = (exp.metrics or {}).get("sharpe", float("-inf"))
        if sharpe > hyp_max_sharpe.get(h_id, float("-inf")):
            hyp_max_sharpe[h_id] = sharpe

    positive_seeds: list[ResearchFinding] = []
    falsified_mechanisms: list[ResearchFinding] = []

    for f in matching_findings:
        best_sharpe = hyp_max_sharpe.get(f.hypothesis_id, float("-inf"))
        # Phân loại Hạt giống tích cực nếu Sharpe >= ngưỡng min_promising_sharpe
        # hoặc finding có supporting experiments và không có failure pattern nghiêm trọng
        is_positive = (
            best_sharpe >= min_promising_sharpe
            or (len(f.supporting_experiments) > 0 and len(f.contradicting_experiments) == 0 and f.confidence >= 0.70)
        )
        if is_positive:
            positive_seeds.append(f)
        else:
            falsified_mechanisms.append(f)

    return positive_seeds, falsified_mechanisms
```

#### B. Thắt chặt lọc `theme` tại `src/brain_research/persistence/runtime.py`
Trong `DomainStateRepository.load_research_memory`:
Khi tham số `theme` được truyền vào cụ thể, loại bỏ điều kiện lỏng lẻo `| (ResearchFindingRecord.theme.is_(None))` để ngăn việc rò rỉ các bài học không rõ chủ đề hoặc bài học thuộc theme khác vào bộ nhớ truy xuất:
```python
findings_stmt = select(ResearchFindingRecord)
if theme_str:
    findings_stmt = findings_stmt.where(
        (ResearchFindingRecord.theme == theme_str)
        | (func.lower(ResearchFindingRecord.theme) == theme_str.lower())
    )
findings_stmt = findings_stmt.order_by(
    ResearchFindingRecord.created_at.desc()
).limit(effective_limit)
```

---

### 3.3. Tái Cấu Trúc Ngữ Cảnh Bài Học tại `src/brain_research/graph/nodes/hypothesis_nodes.py`

#### A. Loại bỏ cắt ngắn thô `_clean_boundary_truncate`
Xóa bỏ hoàn toàn việc gọi `_clean_boundary_truncate(str(t).strip(), 250)` trên văn bản kết luận của finding. Toàn bộ `conclusion` được bảo toàn nguyên vẹn ngữ nghĩa khi đưa vào prompt của LLM.

#### B. Xây dựng Ngữ cảnh Bài học Phân tầng theo Chủ đề (Topic-Scaffolded Findings Context)
Thay thế đoạn mã cũ bằng logic xử lý phân tầng và định dạng chuẩn hóa:
```python
# Xác định active research theme hiện tại
active_theme_str = ""
if allocated_theme is not None:
    active_theme_str = allocated_theme.value if hasattr(allocated_theme, "value") else str(allocated_theme)
elif current.research_topic:
    active_theme_str = str(current.research_topic)

# Trích xuất memory domain object
mem_domain: ResearchMemory | None = None
if isinstance(current.research_memory, ResearchMemory):
    mem_domain = current.research_memory
elif isinstance(memory_payload, dict) and memory_payload:
    mem_domain = _research_memory_from_payload(memory_payload)

# Lọc bài học theo chủ đề và phân loại positive seeds / falsified mechanisms
positive_seeds: list[ResearchFinding] = []
falsified_mechanisms: list[ResearchFinding] = []

if mem_domain is not None:
    positive_seeds, falsified_mechanisms = mem_domain.get_topic_scaffolded_findings(
        theme=active_theme_str,
        min_promising_sharpe=1.20,
        deduplicate_by_hypothesis=True,
    )
else:
    # Fallback cho trường hợp raw dict
    raw_findings = (
        memory_payload.get("findings", [])
        or getattr(current_packet, "findings", [])
        or current.findings
    )
    # Lọc và khử trùng lặp theo hypothesis_id
    dedup_dict: dict[str, Any] = {}
    for f in raw_findings:
        h_id = f.get("hypothesis_id") if isinstance(f, dict) else getattr(f, "hypothesis_id", "")
        f_theme = f.get("theme") if isinstance(f, dict) else getattr(f, "theme", None)
        if not active_theme_str or not f_theme or str(f_theme).lower() == active_theme_str.lower():
            if h_id and h_id not in dedup_dict:
                dedup_dict[h_id] = f
    
    # Phân loại dựa trên failure_patterns hoặc metrics
    for f in dedup_dict.values():
        failures = f.get("failure_patterns", []) if isinstance(f, dict) else getattr(f, "failure_patterns", [])
        if not failures:
            positive_seeds.append(f)
        else:
            falsified_mechanisms.append(f)

# Định dạng khối văn bản nạp vào prompt: 100% tiếng Anh, phân tách rõ ràng
findings_sections: list[str] = []

if positive_seeds:
    rendered_pos: list[str] = []
    for f in positive_seeds[:3]:  # Top 3 hạt giống tích cực nhất
        c_text = f.conclusion if hasattr(f, "conclusion") else f.get("conclusion", "")
        h_id = f.hypothesis_id if hasattr(f, "hypothesis_id") else f.get("hypothesis_id", "")
        rendered_pos.append(f"  * [PROVEN SEED - {h_id}]: {c_text.strip()}")
    findings_sections.append(
        "PROVEN PROMISING DIRECTIONS (Positive Seeds to Exploit & Mutate):\n"
        + "\n".join(rendered_pos)
    )

if falsified_mechanisms:
    rendered_neg: list[str] = []
    for f in falsified_mechanisms[:5]:  # Top 5 cơ chế thất bại cần né tránh
        c_text = f.conclusion if hasattr(f, "conclusion") else f.get("conclusion", "")
        h_id = f.hypothesis_id if hasattr(f, "hypothesis_id") else f.get("hypothesis_id", "")
        reasons = f.failure_patterns if hasattr(f, "failure_patterns") else f.get("failure_patterns", [])
        fail_str = f" [Failures: {', '.join(reasons)}]" if reasons else ""
        rendered_neg.append(f"  * [FALSIFIED - {h_id}{fail_str}]: {c_text.strip()}")
    findings_sections.append(
        "FALSIFIED MECHANISMS (Negative Falsifications to Strictly Avoid):\n"
        + "\n".join(rendered_neg)
    )

findings_detail = ("\n\n".join(findings_sections) + "\n") if findings_sections else "No prior findings recorded for this research theme yet.\n"

historical_memory_context = (
    f"TOPIC-SCAFFOLDED RESEARCH MEMORY (Active Theme: '{active_theme_str or 'GENERAL'}'):\n"
    f"- Theme-specific positive seeds: {len(positive_seeds)}, falsified mechanisms: {len(falsified_mechanisms)}\n"
    f"{findings_detail}\n"
    "MANDATE: Exploit proven economic principles from positive seeds while avoiding repeating any falsified mechanisms.\n"
)
```

Khối `historical_memory_context` này được đưa thẳng vào `user_prompt` của cả hai nhánh:
1. Nhánh xoay trục (`is_pivot = True`)
2. Nhánh tạo giả thuyết ban đầu (`is_pivot = False`)

---

## 4. Các File Cần Chỉnh Sửa & Hợp Đồng Kỹ Thuật (Affected Files & Technical Contracts)

| STT | File Đường Dẫn | Thành phần / Hàm cần sửa đổi | Nội dung sửa đổi chính |
|---|---|---|---|
| 1 | `src/brain_research/application/analysis.py` | `SynthesisReflection` | Ràng buộc `conclusion` max_length=4,096 (<1000 tokens), mô tả chuẩn kinh tế lượng. |
| 2 | `src/brain_research/application/analysis.py` | `_build_reflection_prompt` | Viết lại System Prompt nhấn mạnh conciseness, cấm dump dữ liệu thô, yêu cầu tóm lược cơ chế thị trường. |
| 3 | `src/brain_research/application/analysis.py` | `FindingSynthesizer.synthesize` | Gán Authoritative `theme` cho `ResearchFinding` từ `hypothesis.theme` hoặc `hypothesis.tags`. |
| 4 | `src/brain_research/domain/memory.py` | `ResearchMemory` | Thêm `get_topic_scaffolded_findings(theme, min_promising_sharpe, deduplicate_by_hypothesis)`. |
| 5 | `src/brain_research/persistence/runtime.py` | `DomainStateRepository.load_research_memory` | Thắt chặt điều kiện lọc `theme` (loại bỏ `theme.is_(None)` khi có theme chỉ định). |
| 6 | `src/brain_research/graph/nodes/common.py` | `_ensure_research_memory_loaded` | Truyền tham số `theme` khi gọi `repo.load_research_memory()` nếu state có sẵn theme. |
| 7 | `src/brain_research/graph/nodes/hypothesis_nodes.py` | `_hypothesis_agent` | Bỏ `_clean_boundary_truncate` trên findings; nạp toàn bộ conclusion; lọc theo theme; dedup theo hypothesis_id; phân chia PROVEN SEEDS vs FALSIFIED MECHANISMS. |
| 8 | `tests/unit/test_topic_scaffolded_findings_and_prompt_economy.py` | New Test Suite | Tạo test suite kiểm thử toàn bộ hành vi mới theo chu trình TDD. |

---

## 5. Phân Kỳ Triển Khai (Phased Implementation Plan)

```
┌────────────────────────────────────────────────────────────────────────┐
│ Pha 1: Refactor Synthesis Reflection Prompt & Schema (analysis.py)     │
│ - Cập nhật SynthesisReflection pydantic schema                         │
│ - Chuẩn hóa System Prompt _build_reflection_prompt                     │
│ - Gán theme cho ResearchFinding trong synthesize()                     │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Pha 2: Nâng cấp Domain & Persistence Filter (memory.py, runtime.py)    │
│ - Thêm get_topic_scaffolded_findings trong ResearchMemory              │
│ - Thắt chặt truy vấn SQL lọc theme trong runtime.py                    │
│ - Tích hợp truyền theme tại _ensure_research_memory_loaded             │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Pha 3: Tái cấu trúc Prompt Injection trong hypothesis_nodes.py         │
│ - Loại bỏ hoàn toàn _clean_boundary_truncate trên findings             │
│ - Nạp nguyên văn conclusion súc tích vào prompt                        │
│ - Phân tách PROVEN PROMISING DIRECTIONS vs FALSIFIED MECHANISMS        │
│ - Khử trùng lặp theo hypothesis_id                                     │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Pha 4: Kiểm thử TDD, Đánh giá Hồi quy & Audit Evidence                 │
│ - Chạy test suite mới tests/unit/test_topic_scaffolded_findings_...     │
│ - Chạy kiểm tra hồi quy toàn diện test_dynamic_reflection, test_hypo... │
│ - Xác thực ruff lint, mypy strict type check                           │
└────────────────────────────────────────────────────────────────────────┘
```

---

## 6. Kế Hoạch Kiểm Thử TDD Chi Tiết (TDD Test Suite)

Tạo mới file kiểm thử: `tests/unit/test_topic_scaffolded_findings_and_prompt_economy.py` với các ca kiểm thử độc lập:

### 6.1. Nhóm 1: Schema & Synthesis Reflection Guardrails
- `test_synthesis_reflection_schema_bounds()`:
  - Xác nhận `SynthesisReflection` chấp nhận conclusion đầy đủ ý nghĩa đến 4,096 ký tự.
  - Xác nhận Pydantic ném lỗi nếu `conclusion` rỗng.
- `test_build_reflection_prompt_conciseness_mandate()`:
  - Kiểm tra `_build_reflection_prompt` chứa chỉ thị rõ ràng về conciseness: `<1000 tokens`, `1 to 2 paragraphs`, `economic mechanism`.
- `test_finding_synthesizer_populates_theme()`:
  - Khởi tạo `FindingSynthesizer` và tổng hợp finding từ hypothesis có `tags=["fundamental_valuation"]`.
  - Kiểm tra finding sinh ra có trường `theme == "fundamental_valuation"`.

### 6.2. Nhóm 2: Domain Memory Topic Scaffolded Partitioning & Deduplication
- `test_research_memory_topic_scaffolded_filtering()`:
  - Thêm 3 findings thuộc theme `FUNDAMENTAL_VALUATION` và 2 findings thuộc theme `VOLATILITY_RISK` vào `ResearchMemory`.
  - Gọi `get_topic_scaffolded_findings(theme="FUNDAMENTAL_VALUATION")`.
  - Xác nhận chỉ trả về đúng các findings thuộc `FUNDAMENTAL_VALUATION`, không bị rò rỉ findings thuộc `VOLATILITY_RISK`.
- `test_research_memory_hypothesis_deduplication()`:
  - Thêm 2 findings có cùng `hypothesis_id="hyp-001"` (một cũ, một mới cập nhật) vào `ResearchMemory`.
  - Gọi `get_topic_scaffolded_findings()`.
  - Xác nhận danh sách trả về chỉ chứa duy nhất 1 finding mới nhất cho `hyp-001`.
- `test_research_memory_positive_and_negative_partitioning()`:
  - Tạo một finding gắn với experiment có Sharpe = 1.45 (>= 1.20) và một finding gắn với experiment có Sharpe = 0.40 và failure pattern `HIGH_TURNOVER`.
  - Gọi `get_topic_scaffolded_findings()`.
  - Xác nhận finding thứ nhất nằm trong `positive_seeds`, finding thứ hai nằm trong `falsified_mechanisms`.

### 6.3. Nhóm 3: Hypothesis Prompt Assembly & Truncation Elimination
- `test_hypothesis_prompt_contains_full_conclusion_without_truncation()`:
  - Tạo một finding có `conclusion` dài 600 ký tự giải thích chi tiết cơ chế kinh tế.
  - Chạy `_hypothesis_agent` với mock LLM client ghi nhận prompt.
  - Xác nhận trong `mock_client.last_user` chứa trọn vẹn 600 ký tự của conclusion, hoàn toàn không có dấu vết cắt cụt `"..."` hay mất đuôi câu của `_clean_boundary_truncate(..., 250)`.
- `test_hypothesis_prompt_sections_separation()`:
  - Xác nhận trong `mock_client.last_user` xuất hiện hai tiêu đề rõ ràng:
    `PROVEN PROMISING DIRECTIONS (Positive Seeds to Exploit & Mutate)` và 
    `FALSIFIED MECHANISMS (Negative Falsifications to Strictly Avoid)`.
- `test_hypothesis_prompt_theme_isolation()`:
  - Nạp memory chứa finding Options Skew khi đang chạy theme Fundamental Valuation.
  - Xác nhận finding Options Skew không xuất hiện trong prompt gửi tới LLM.

---

## 7. Rủi Ro, Điểm Dừng & Kế Hoạch Thoái Lui (Risks & Rollback Strategy)

### 7.1. Phân tích rủi ro & Biện pháp giảm thiểu
1. **Rủi ro tràn context window nếu LLM sinh conclusion dài vượt mức:**
   - *Biện pháp giảm thiểu:* Schema `SynthesisReflection` chặn cứng `max_length=4_096` ký tự ở mức validation. Nếu LLM vượt ngưỡng, model validation sẽ fallback về heuristic summary ngắn gọn an toàn.
2. **Rủi ro thiếu dữ liệu khi một theme mới chưa có finding nào (Cold Start):**
   - *Biện pháp giảm thiểu:* Khi danh sách bài học theo theme rỗng, prompt hiển thị thông báo `No prior findings recorded for this research theme yet.` và chuyển giao quyền định hướng cho `ThemeBanditEngine` và `ResearchPacket`, không gây crash hệ thống.
3. **Rủi ro tương thích ngược với các checkpoint cũ lưu trong SQLite:**
   - *Biện pháp giảm thiểu:* `ResearchFinding` đã hỗ trợ sẵn trường `theme: str | None = None`. Các record cũ có `theme = None` vẫn được nạp an toàn dưới dạng bài học chung khi không chỉ định theme cụ thể.

### 7.2. Điểm dừng khẩn cấp (Stop Conditions)
Dừng ngay việc thực thi nếu:
- Bất kỳ unit test hiện hành nào trong test suite cốt lõi bị phá vỡ mà không thể giải quyết bằng việc cập nhật mock contract.
- Phát hiện hiện tượng rò rỉ bộ nhớ hoặc bùng nổ token khiến thời gian hoàn thành một vòng lặp tăng quá 200%.

### 7.3. Kế hoạch thoái lui (Rollback Plan)
Nếu phát sinh sự cố không thể khắc phục:
1. Revert các thay đổi trên `src/brain_research/graph/nodes/hypothesis_nodes.py` về commit gốc thông qua git checkout.
2. Khôi phục lại hàm `_clean_boundary_truncate` cho findings text nếu phát hiện prompt bị vượt hạn ngạch token tối đa của model.

---

## 8. Tiêu Chí Nghiệm Thu (Acceptance Criteria - ACs)

- [ ] **AC-1 (No Brutal Truncation):** Không còn bất kỳ lời gọi `_clean_boundary_truncate` hoặc `[:250]` nào tác động lên văn bản bài học (`conclusion`) trong `src/brain_research/graph/nodes/hypothesis_nodes.py`. Toàn bộ nội dung kết luận kinh tế lượng được đưa nguyên vẹn vào prompt.
- [ ] **AC-2 (Concise Synthesis Prompt & Schema):** System Prompt của `finding_synthesis_reflection` tại `analysis.py` chỉ thị rõ yêu cầu súc tích (<1000 tokens, 1-2 đoạn văn, tập trung cơ chế kinh tế và sự kiện định lượng). `SynthesisReflection.conclusion` được ràng buộc `max_length=4_096`.
- [ ] **AC-3 (Topic Scaffolded Isolation):** Prompt của `_hypothesis_agent` chỉ chứa các bài học thuộc đúng chủ đề nghiên cứu (`theme`) đang thực thi; tuyệt đối không để lọt bài học chéo chủ đề (như Options Skew vào FCF Valuation).
- [ ] **AC-4 (Hypothesis Deduplication):** Các bài học lịch sử được khử trùng lặp theo `hypothesis_id`; không có hiện tượng lặp lại nhiều findings từ cùng một giả thuyết trong prompt.
- [ ] **AC-5 (Clear Structured Partitioning):** Prompt phân tách minh bạch giữa `PROVEN PROMISING DIRECTIONS (Positive Seeds)` (cho candidates đạt Sharpe >= 1.20) và `FALSIFIED MECHANISMS (Negative Falsifications to Strictly Avoid)`.
- [ ] **AC-6 (Strategic Notes Documentation):** Kế hoạch ghi nhận đầy đủ hiện trạng Đề mục 1 (giữ nguyên 7 factor themes làm neo toán học, ghi nhận trạng thái PENDING cho xoay vòng Universe/Region) và Đề mục 2 (giữ nguyên Hybrid retrieval RRF + Dense Vector + Stratified Quotas, ghi nhận lộ trình LLM reranking).
- [ ] **AC-7 (TDD Test Suite & Green Tests):** File test mới `tests/unit/test_topic_scaffolded_findings_and_prompt_economy.py` được xây dựng hoàn chỉnh, bao phủ 100% các ca kiểm thử mới và toàn bộ test suite liên quan vượt qua thành công.
- [ ] **AC-8 (Code Quality & Hygiene):** `uv run ruff check src tests` và `uv run mypy src/brain_research` đạt chuẩn không có lỗi vi phạm cú pháp hay kiểu dữ liệu.
