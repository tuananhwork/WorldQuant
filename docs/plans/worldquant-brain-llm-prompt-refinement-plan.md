# Phương án refine prompt LLM theo tài liệu chính thức và LLM rules

**Trạng thái:** ACTIVE — đã implement; chờ đo trên run thật
**Ngày cập nhật:** 2026-11-02
**Mục tiêu:** Đối chiếu prompt của các LLM node đang chạy với tài liệu chính thức trong `data/` và với `docs/dev_rules/LLM_PROMPT_RULES.md`, `docs/dev_rules/LLM_SCHEMA_RULES.md`; lên phương án refine system prompt và user prompt theo thứ tự ưu tiên có số liệu.
**Nguồn tham chiếu:**
- `data/tutorials/markdown/interpret-results/alpha-submission.md`, `how-pass-sub-universe-test.md`, `parameters-simulation-results.md`
- `data/tutorials/markdown/understanding-data/vector-datafields.md`, `group-data-fields.md`
- `data/operators/operators.json`, `data/operators/operators_snapshot.json`
- `data/faqs/faqs.json` (Operators, Neutralization, OS and IS Sharpe)
- `docs/dev_rules/LLM_PROMPT_RULES.md`, `docs/dev_rules/LLM_SCHEMA_RULES.md`
- DB `data/brain-research.db` (evaluations từ 2026-10-29) và log `.local/run60.log` … `run66.log`
**Assumption:** Prompt generation được dựng lại offline bằng client giả với catalog thật (`resolve_active_catalog()`), nên cấu trúc giống prompt live; danh sách field có thể khác vì không chạy cartographer.
**Câu hỏi mở:** Không có.
**Người/agent tạo:** Claude Code
**Change log:**
- 2026-11-02 — Khởi tạo từ audit prompt và tài liệu chính thức.
- 2026-11-02 — Implement P1–P4 (mục 4); R5 giữ nguyên có lý do.

---

## 1. Phạm vi và cách làm

Có 9 LLM task đang chạy thật (đếm từ log run60–66):

| Task (response model) | Số lần gọi | Thời gian TB | Nơi dựng prompt |
|---|---|---|---|
| `SynthesisReflection` (ghi nhận finding) | 481 | 11.7 s | `llm_contracts/synthesis/prompts.py` |
| `SynthesisReflectionDecision` (strategist) | 398 | 18.7 s | `llm_contracts/strategist/prompts.py` |
| `AlphaRefinementResponse` | 354 | 3.5 s | `llm_contracts/refinement/prompts.py` + `agents/alpha/modeler_*` |
| `GeneratedAlphaBatch` | 278 | 48.0 s | `llm_contracts/generation/prompts.py` + `application/generation/generator_prompt_sections.py`, `context_compiler*.py` |
| `DataCartographyContract` | 241 | 30.7 s | `llm_contracts/cartography/prompts.py` |
| `SyntaxRepairResponse` | 177 | 1.1 s | `llm_contracts/refinement/prompts.py` |
| `LLMResearchIdea` | 137 | 25.3 s | `llm_contracts/synthesis/prompts.py` |
| `ResearchHypothesisBatch` | 123 | 25.1 s | **`graph/nodes/hypothesis_nodes_continuation.py`** (ghi đè contract) |
| `IntentGroundingOutput` | 99 | 15.7 s | `llm_contracts/intent_grounding/prompts.py` |

Phân bố lý do trượt trên 3,461 evaluation từ 2026-10-29: Fitness 98%, Sharpe 96%, `LOW_SUB_UNIVERSE_SHARPE` **46%**, `CONCENTRATED_WEIGHT` **32%**, `HIGH_TURNOVER` 9%. Hai check đầu đi theo nhau; hai check sau là phần prompt có thể tác động trực tiếp mà hiện mô tả sai hoặc thiếu.

Quét tự động chuỗi prompt trong mã nguồn (`ast`, bỏ docstring): không có ký tự tiếng Việt, không có biểu thức alpha mẫu. Có 1 ngưỡng viết cứng (P3-c).

Tài liệu chính thức trong `data/` (tutorials, FAQ, video, interactive tutorial, research papers, suggest) **không được mã nào đọc**; kiến thức nền tảng chỉ đến LLM qua các khối viết tay trong `llm_contracts/constraints.py`. Một phần tài liệu chứa alpha mẫu (`examples/`, đáp án interactive tutorial, `suggest_examples.json`), nên **không được** đưa nguyên văn vào prompt (LLM_PROMPT_RULES nguyên tắc 2). Phương án dưới đây chỉ chưng cất *cơ chế* (cách check tính, cách nền tảng xử lý dữ liệu), không chưng cất công thức.

## 2. Phát hiện

### 2.1 Lệch so với tài liệu chính thức

**F1 — Sub-universe test bị mô tả sai cơ chế (46% ca trượt).**
- Tài liệu chính thức: `subuniverse_sharpe >= 0.75 * sqrt(subuniverse_size / alpha_universe_size) * alpha_sharpe`. Sub-universe là universe thanh khoản liền kề (TOP3000 → TOP1000). PnL được tính bằng cách gán NaN cho mã ngoài sub-universe, market-neutralize rồi scale lại.
- Hệ quả mà prompt không nói: ngưỡng **tăng theo Sharpe của chính alpha**. Một refine tăng Sharpe tổng nhờ mã kém thanh khoản sẽ làm check khó qua hơn.
- Prompt hiện tại:
  - `SEMANTIC_PRINCIPLES` mục 5 gộp sub-universe vào câu về `CONCENTRATED_WEIGHT`.
  - Mục 10 chỉ nói "inverted size". Tài liệu nói mọi hệ số theo quy mô (cả hai chiều) đều dịch phân bổ sang phía thanh khoản cao hoặc thấp.
- Cue chẩn đoán (`application/dynamic_diagnostic.py::_diagnose_sub_universe`) chỉ có "below the minimum viability threshold".

**F2 — Weight test bị hiểu thành "trọng số tối đa" (32% ca trượt).**
- Tài liệu: check fail khi trọng số một mã > 10% **hoặc** khi quá ít mã được gán trọng số trong số ngày đáng kể. Ngưỡng số mã tối thiểu phụ thuộc universe.
- Số liệu nội bộ: 64/75 ca `CONCENTRATED_WEIGHT` có ngày rơi vào đúng 2022-01-25, tức một ngày thiếu coverage.
- Prompt chỉ nói "keep cross-sectional weights dispersed". Khi platform không trả `max_weight`, cue chỉ còn "check failed", nên LLM không biết vấn đề là coverage theo ngày.

**F3 — Chữ ký toán tử trong prompt sai so với `operators.json`.**
- Prompt dùng trường `signature` dựng cục bộ (`domain/catalog_operators.py` và snapshot), không dùng `definition` chính thức.

| Toán tử | Prompt | Chính thức |
|---|---|---|
| `hump` | `hump(x, threshold=0.01)` | `hump(x, hump = 0.01)` |
| `bucket` | `bucket(x, buckets=5)` | `bucket(rank(x), range="0, 1, 0.1", …)` hoặc `buckets="2,5,6,7,10"` |
| `quantile` | `quantile(x, buckets)` | `quantile(x, driver = gaussian, sigma = 1.0)` |
| `group_mean` | `group_mean(x, gross, group)` | `group_mean(x, weight, group)` |

- Đồng thời system prompt cấm tham số dạng `=` ("All operator arguments positional"), trong khi chính danh sách chữ ký trong user prompt có `=`. Hai chỉ dẫn mâu thuẫn nhau.

**F4 — Không có mô tả ngữ nghĩa của toán tử.** `operators_snapshot.json` có `description` chính thức (ví dụ `hump`: "Limits amount and magnitude of changes in input (thus reducing turnover)"), nhưng generation chỉ nhận chữ ký. Syntax repair chỉ nhận tên toán tử, dù system prompt bảo "arities … are those of the operator catalog".

**F5 — Thiếu luật self-correlation và cảnh báo overfit.**
- Tài liệu: self-correlation < 0.7, **hoặc** Sharpe cao hơn ít nhất 10% so với mọi alpha tương quan.
- FAQ ("OS and IS Sharpe"): tinh chỉnh tham số nhỏ (decay 5 → 6) là overfit; thử ý tưởng mới tương quan thấp tốt hơn cải thiện mãi một ý tưởng.
- Strategist không có cả hai thông tin này.

**F6 — Ngưỡng theo delay.** Tài liệu: Delay-0 cần Sharpe > 2 và Fitness > 1.3; Delay-1 cần 1.25 và 1.0. Policy hiện là một bộ số cố định. Hiện chỉ chạy D1 nên chưa sai, nhưng sẽ sai nếu bật D0.

### 2.2 Lệch so với LLM rules

**R1 — Prompt hypothesis live nằm trong graph node, ghi đè contract** (LLM_SCHEMA_RULES nguyên tắc 2).
- `hypothesis_nodes_continuation.py` dựng hai system prompt riêng (initial và pivot), mỗi bản khoảng 2–3 nghìn ký tự, và truyền qua `custom_system_prompt`.
- `HYPOTHESIS_SYSTEM_PROMPT` trong `llm_contracts/hypothesis/prompts.py` không được dùng ở đường live.
- Hai bản lệch nhau: một bản đòi "2 to 3 hypotheses", user prompt contract đòi "1 to 3". Danh sách key output bị gõ lại bằng tay thay vì lấy từ schema.

**R2 — Priming và từ vựng tĩnh trong prompt hypothesis** (LLM_PROMPT_RULES nguyên tắc 2–4, ADR-220).
- "When evaluating sentiment, borrow dynamics, or analyst revisions … Informed Directional Pressure versus Behavioral Overreaction": mồi chủ đề.
- "RATIO PROXY DIRECTIVE … (roic, roe, gross_margin, net_margin, asset_turnover)": từ vựng intent tĩnh.
- "EXPLICITLY UNSUPPORTED DOMAINS: 13F …, Insider …, T10Y2Y …, Securities Lending": danh sách cấm viết cứng, đáng lẽ phải suy ra từ catalog.
- "Multi-Horizon Signal Dynamics … complementary liquidity or factor-conditioning to enhance timing": gợi ý cấu trúc.

**R3 — Generation còn câu dẫn hướng cấu trúc.** "Academic Math Preservation Directive … without falling back into generic un-normalized price/volume smoothing" và "DECORRELATION: Avoid prohibited structural skeletons" (không định nghĩa skeleton nào bị cấm).

**R4 — Ngưỡng viết cứng trong cue:** `dynamic_diagnostic.py:493` ghi cứng "in [0.70, 0.99]"; phải suy ra từ `min_fitness` của policy.

**R5 — Chi phí.** `SynthesisReflection` chạy sau mỗi experiment (481 lần gọi, nhiều nhất), lâu hơn cả generation. Đây là vấn đề luồng chứ không phải nội dung prompt, nhưng nên gộp theo hypothesis hoặc theo harvest cycle.

## 3. Phương án refine

Mỗi bước có test black-box: cấu trúc prompt và schema, không so độ dài chuỗi. Chạy `mypy` và `ruff`. Sau P1 và P2 đo A/B trên run thật.

### P1 — Cơ chế check chính thức (ưu tiên cao nhất; nhắm vào 46% + 32% ca trượt)
1. **Hằng số nền tảng vào domain.** Thêm vào `domain/expression_limits.py` (hoặc `domain/platform_checks.py`): hệ số và luật scale của sub-universe, cặp universe → sub-universe, ngưỡng max weight. Prompt chỉ render từ các hằng này (nguyên tắc 4: không viết số trong chuỗi prompt).
2. **Khối `PLATFORM_CHECKS`** trong `llm_contracts/constraints.py`, render từ policy và các hằng trên. Khối mô tả cơ chế, không kê thuốc:
   - **Sub-universe:** ngưỡng scale theo căn bậc hai tỷ lệ kích thước và theo chính Sharpe của alpha; sub-universe là universe thanh khoản liền kề; hệ số theo quy mô ở cả hai chiều đều dịch phân bổ.
   - **Weight test:** gồm cả max weight lẫn số mã được gán trọng số theo ngày; một ngày thiếu coverage cũng đủ làm fail.
   - **Self-correlation:** ngưỡng, kèm luật "Sharpe cao hơn ít nhất 10%".
   - Khối này thay mục 5 và mục 10 của `SEMANTIC_PRINCIPLES` và dùng chung cho generation, refinement và strategist.
3. **Cue chẩn đoán** (`dynamic_diagnostic.py`):
   - Sub-universe: in giá trị sub-universe Sharpe, limit, Sharpe tổng, và nói rõ limit tăng theo Sharpe tổng.
   - Weight: khi check có ngày fail, in ngày đó và số mã có trọng số nếu platform trả; nếu không, nói rõ check gồm cả hai điều kiện.
4. **Đo:** tỷ lệ `LOW_SUB_UNIVERSE_SHARPE` và `CONCENTRATED_WEIGHT` trên evaluation refine, tỷ lệ pass mỗi giờ, so với run60–66.

### P2 — Catalog toán tử đúng chuẩn chính thức
1. Lấy chữ ký từ `definition` chính thức thay cho `signature` cục bộ; xóa 4 chữ ký sai ở `domain/catalog_operators.py`.
2. Giải quyết mâu thuẫn tham số `=`. Chọn một trong hai, quyết định sau khi kiểm `domain/ast/parser.py`:
   - (a) Prompt chỉ hiện các tham số bắt buộc ở dạng vị trí; tham số tùy chọn ghi rõ là "positional only".
   - (b) Cho parser chấp nhận keyword cho các tham số tùy chọn có trong `definition`.

   Nghiêng về (a) vì validator đang dựa trên dạng vị trí và live đã chạy được (`ts_backfill(x, 5)`).
3. Thêm mô tả một dòng (`description` chính thức) cho mỗi toán tử trong generation và refinement. Khoảng +3k ký tự, đổi lại LLM biết đúng ngữ nghĩa của `hump`, `trade_when`, `ts_backfill`, `group_backfill`, `kth_element`. Trường `example` (biểu thức mẫu) **không** được đưa vào.
4. Syntax repair: truyền chữ ký và mô tả của các toán tử xuất hiện trong biểu thức lỗi (`SyntaxRepairInput.operator_signatures`).

### P3 — Tuân thủ LLM rules
1. **R1:** chuyển hai system prompt hypothesis vào `llm_contracts/hypothesis/prompts.py` (builder có `is_pivot`); node chỉ truyền `HypothesisInput`. Danh sách key output lấy từ schema của `HypothesisFormulation`. Thống nhất số giả thuyết mỗi lô.
2. **R2:**
   - Bỏ đoạn mồi chủ đề, từ vựng ratio và danh sách miền cấm viết cứng.
   - Miền không hỗ trợ được suy ra từ catalog: đã có `Available dataset categories` và `CATALOG-BACKED CONCEPTUAL INTENTS`, nên câu cấm là thừa.
3. **R3:** bỏ "Academic Math Preservation Directive" và câu "prohibited structural skeletons"; nếu có forbidden motif thật thì đã đi qua `forbidden_motifs`.
4. **R4:** cue near-miss Fitness tính dải từ `min_fitness` của policy.
5. Thêm test bất biến: chuỗi prompt hypothesis live không chứa tên field hoặc intent viết cứng; mọi số trong khối policy và check đến từ policy hoặc hằng domain.

### P4 — Strategist và nguồn tri thức
1. Strategist nhận khối `PLATFORM_CHECKS` (P1). Thêm nguyên tắc chính thức: tinh chỉnh tham số nhỏ là overfit; khi một ý tưởng đã gần trần, thử ý tưởng mới tương quan thấp có giá trị hơn; một số tín hiệu đơn giản là không robust ở sub-universe.
2. Research idea và hypothesis: đưa **tiêu đề** bài nghiên cứu gắn theo dataset (`data/research_papers/dataset_research_papers.json`) làm gợi ý cơ chế cho category đang chọn. Chỉ tiêu đề và dataset, không công thức. Phù hợp nguyên tắc 2 (chỉ cơ chế kinh tế).
3. **R5:** gộp `SynthesisReflection` theo hypothesis khi hypothesis kết thúc (pivot hoặc pass) thay vì sau mỗi experiment; giữ fail-closed.

### Thứ tự và đo lường

| Bước | Rủi ro | Cần run thật để kết luận |
|---|---|---|
| P1 | Thấp (thêm thông tin cơ chế, không đổi luồng) | Có: đo tỷ lệ trượt sub-universe/weight |
| P2 | Thấp–trung bình (đổi catalog chữ ký) | Có: đo tỷ lệ lỗi preflight/syntax repair |
| P3 | Trung bình (đổi prompt hypothesis live) | Có: đo tỷ lệ chấp nhận hypothesis, độ đa dạng category |
| P4 | Trung bình (đổi luồng reflection) | Có: đo số lần gọi LLM mỗi giờ |

Mỗi bước là một commit riêng có test. Nếu một bước làm giảm tỷ lệ alpha đạt mỗi giờ so với run60–66 thì gỡ ra và ghi lại như hai thí nghiệm âm trước đó.

## 4. Trạng thái thực hiện (2026-11-02)

| Finding | Kết quả | Commit |
|---|---|---|
| F1, F2, F5 (self-correlation) | `domain/platform_checks.py` + khối `PLATFORM SUBMISSION CHECKS` trong system prompt generation, refinement, strategist; nguyên tắc 5 và 10 tách lại; cue sub-universe nêu Sharpe tổng, cue weight nêu ngày và trọng số tối đa | `d80d779` |
| F6 | Prompt hiện mức tối thiểu theo delay của simulation; `main.py doctor` báo `platform_minima_warnings` khi preset Delay-0 chạy dưới ngưỡng Delay-1 | `d80d779`, `ff00d2c` |
| F3, F4 | `domain/operator_prompt_view.py`: chữ ký từ `definition` chính thức ở dạng vị trí (tham số tùy chọn kiểu số trong ngoặc vuông; tham số chuỗi/boolean kết thúc chữ ký); mô tả một dòng chính thức trong generation; refinement nhận `operator_signatures`; syntax repair nhận chữ ký của toán tử trong biểu thức lỗi; sửa bảng cục bộ và snapshot | `c76457a` |
| R1, R2 | Prompt hypothesis live chuyển vào `llm_contracts/hypothesis/prompts.py`; bỏ mồi chủ đề, từ vựng ratio, danh sách miền cấm; danh sách key lấy từ schema; số giả thuyết mỗi lô thống nhất 2–3 | `36544ad` |
| R3 | Bỏ "Academic Math Preservation Directive"; DECORRELATION định nghĩa rõ thứ cần tránh | `36544ad` |
| R4 | Dải near-miss Fitness lấy từ settings | `d80d779` |
| F5 (overfit), P4-1 | Strategist có nguyên tắc 10 (overfit) và 11 (robustness sub-universe) | `73ab1bb` |
| P4-2 | Prompt ý tưởng nghiên cứu chuyển vào contract synthesis; phạm vi lấy từ catalog (trước đây loại News/Social Media); thêm tiêu đề bài nghiên cứu theo category | `73ab1bb` |
| R5 | **Không đổi.** `reflection_directives` do `SynthesisReflection` sinh ra được strategist, refinement và generation đọc ở mỗi vòng (`graph/decision/*`, `agents/alpha/*`, `graph/nodes/expression_stage_*`); gộp theo hypothesis sẽ cắt vòng phản hồi đó. Tổng thời gian (481 × 11.7 s ≈ 94 phút trên run60–66) bằng khoảng 40% thời gian generation và chạy song song theo lane, nên không phải điểm nghẽn thông lượng | — |

Phát hiện thêm khi implement: prompt ý tưởng nghiên cứu live cũng được dựng ngoài contract (`application/research_synthesis.py`), cùng loại với R1, và đã được xử lý trong P4-2.

Đo lường còn lại (cần run thật, so với run60–66): tỷ lệ `LOW_SUB_UNIVERSE_SHARPE` và `CONCENTRATED_WEIGHT` trên evaluation, tỷ lệ lỗi preflight/syntax repair, tỷ lệ chấp nhận hypothesis và độ phủ category, tỷ lệ alpha đạt mỗi giờ.
