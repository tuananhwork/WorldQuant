# Đặc tả Kỹ thuật: Động hóa Động cơ Nghiên cứu, Xoay tua Đề tài Cross-Run, Cách ly Trường Dữ liệu và Tự động Đảo ngược Tín hiệu Alpha

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-12  
**Mục tiêu:** Cung cấp đặc tả kỹ thuật chi tiết về giao diện hàm, cấu trúc trạng thái (schema), luồng dữ liệu (dataflow), thuật toán và các ràng buộc kiểm soát cho 4 thành phần cải tiến cốt lõi:
1. Cơ chế xoay tua đề tài đa vòng chạy (`Stateful Cross-Run Theme Rotation`) kết hợp bộ nhớ dài hạn và thuật toán MAB Cartography.
2. Động cơ nạp dữ liệu nghiên cứu arXiv linh hoạt (`Dynamic arXiv Ingestion`), lọc bài trùng lặp bằng tập `seen_titles`, và phòng tuyến bảo vệ tốc độ truy cập mạng (HTTP/2, Rate-Limit Defense).
3. Cơ chế cách ly trường dữ liệu động (`Dynamic Field Quarantine`) trong `GraphState` và quy chuẩn AST bảo vệ chống phân rã phương sai trên dữ liệu thưa thớt.
4. Cổng tự động đảo ngược tín hiệu alpha (`Automated Alpha Inversion Gate`) nhằm tái cấu trúc các alpha âm sâu có độ bao phủ rộng thành alpha dương đạt chuẩn nộp.

**Nguồn tham chiếu:**  
- Kế hoạch triển khai: [`docs/plans/remediation-dynamic-research-and-feedback-loop.md`](../plans/remediation-dynamic-research-and-feedback-loop.md)  
- Quyết định kiến trúc: [`docs/decisions/55-dynamic-research-engine-and-cross-run-deduplication.md`](../decisions/55-dynamic-research-engine-and-cross-run-deduplication.md), [`docs/decisions/56-dynamic-metadata-enrichment-and-diagnostic-feedback-loop.md`](../decisions/56-dynamic-metadata-enrichment-and-diagnostic-feedback-loop.md)  
- Bộ quy tắc thiết kế prompt: `docs/dev_rules/LLM_PROMPT_RULES.md`  
- Quy tắc sinh tài liệu: `docs/dev_rules/AI_DOCUMENT_RULES.md`  
- Mã nguồn ứng dụng:
  - `src/brain_research/application/service.py`
  - `src/brain_research/application/thematic_research.py`
  - `src/brain_research/application/research.py`
  - `src/brain_research/application/generation.py`
  - `src/brain_research/application/ast_validator.py`
  - `src/brain_research/graph/state.py`
  - `src/brain_research/graph/nodes/decision_nodes.py`
  - `src/brain_research/graph/nodes/evaluation_nodes.py`
  - `src/brain_research/graph/nodes/common.py`
  - `src/brain_research/persistence/runtime.py`
  - `src/brain_research/persistence/models.py`

**Assumption (Giả định):**  
- `DomainStateRepository` và `DatabaseRuntime` có thể truy cập an toàn vào SQLite database thông qua engine SQLAlchemy với cơ chế thread-safe.
- FASTEXPR trên nền tảng WorldQuant Brain xử lý toán tử `multiply(-1.0, expr)` đồng nhất về mặt ngữ nghĩa với việc đảo ngược thứ hạng hoặc tín hiệu vị thế.
- arXiv Atom API tuân thủ chuẩn phản hồi XML đối với các truy vấn HTTP/2 tiêu chuẩn.

**Câu hỏi mở (Open Questions):**  
- TBD — Cần đánh giá thực tế xem việc bọc `multiply(-1.0, ...)` có làm thay đổi phân phối turnover vượt quá ngưỡng biên 70% hay không qua các lượt backtest thực tế.

**Người/agent tạo:** Technical Documentation Subagent (`doc-architect`)  
**Change log:** 2026-09-12 — Khởi tạo bản đặc tả kỹ thuật chi tiết cho đợt remediation toàn diện Dynamic Research & Feedback Loop.

---

## 1. PHẠM VI VÀ MỤC TIÊU KỸ THUẬT (TECHNICAL SCOPE & OBJECTIVES)

Tài liệu này xác lập các hợp đồng kỹ thuật bắt buộc để nâng cao tính tự trị và độ tin cậy của chu trình nghiên cứu alpha:
1. **Khử hoàn toàn lỗi định vị đề tài cục bộ:** Loại bỏ sự phụ thuộc vào `iter_num = 0` trong các tiến trình CLI mới, kích hoạt khả năng ghi nhớ trạng thái cross-run để xoay tua đủ 7 nhóm nhân tố chính thống.
2. **Khử ô nhiễm nghiên cứu học thuật:** Ngăn chặn việc nạp lại bài báo đã đọc trong vòng 24 giờ do cache SQLite tĩnh; bảo vệ hạ tầng mạng bằng giao thức HTTP/2 và giãn cách truy vấn >= 3.0s để triệt tiêu lỗi HTTP 406.
3. **Phòng vệ trường dữ liệu thưa:** Chủ động cô lập các trường sinh lỗi `CONCENTRATED_WEIGHT` hoặc chia cho 0 ra khỏi không gian tìm kiếm của LLM trong suốt phiên nghiên cứu; chặn đứng việc bọc `ts_zscore` lên trường đạo hàm tại tầng AST.
4. **Khai thác triệt để alpha nghịch đảo:** Tự động chuyển đổi các alpha dự báo nghịch có ý nghĩa thống kê cao (Sharpe <= -0.75, coverage rộng) thành alpha thuận chiều (Sharpe >= +1.00) thông qua cổng ưu tiên cao nhất.

---

## 2. ĐẶC TẢ CHI TIẾT 4 TRỤ CỘT KỸ THUẬT (TECHNICAL PILLARS)

### 2.1 Trụ cột 1: Stateful Cross-Run Theme Rotation & Long-Term Memory Steering

#### 2.1.1 Vấn đề Kỹ thuật (Problem Statement)
Trong cấu trúc hiện tại của `AutonomousRunService.run_once` (`src/brain_research/application/service.py:361-378`):
```python
selected_theme: FactorTheme | str | None = theme
iter_num = 0
if iteration_id:
    # Parsing iteration_id logic...
if selected_theme is None:
    theme_selector = ThemeSelector(strategy="round_robin")
    selected_theme = theme_selector.select_next_theme(
        cartography=cartography,
        iteration_index=iter_num,
    )
```
Mỗi khi người dùng hoặc hệ thống chạy lệnh `main.py run` mà không truyền `--theme`, một process mới được tạo ra với `iteration_id = "iteration-1"`. Do đó, `iter_num` luôn bằng `0`, và `select_next_theme` luôn trả về theme đầu tiên trong danh sách chu kỳ:
`FactorTheme.ANALYST_SENTIMENT`.
Điều này khiến hệ thống liên tục dẫm chân tại chỗ ở một nhóm nhân tố duy nhất, hoàn toàn lãng phí 6 nhóm nhân tố còn lại.

#### 2.1.2 Giải pháp & Đặc tả Giao diện (Specification)
1. **Truy vấn Lịch sử Chạy từ Database:**
   Bổ sung phương thức truy vấn số lượng run thành công/hoàn tất trong `DomainStateRepository` và `DatabaseRuntime`:
   ```python
   def count_completed_runs(self) -> int:
       """Return the total count of terminal/completed runs recorded in the database."""
       with Session(self.engine) as session:
           stmt = select(func.count()).select_from(RunRecord)
           return session.scalar(stmt) or 0

   def get_theme_exploration_counts(self) -> dict[str, int]:
       """Return exploration frequency count per FactorTheme from past findings and allocations."""
       # Aggregate theme usage from ResearchFindingRecord or RunRecord state_json
   ```

2. **Thuật toán Xác định Theme Đa Vòng (Cross-Run Offset Calculation):**
   Trong `service.py:run_once`, khi `selected_theme is None`:
   ```python
   completed_runs = self.repository.count_completed_runs()
   effective_theme_index = (completed_runs + iter_num) % len(ThemeSelector.DEFAULT_THEME_CYCLE)
   selected_theme = theme_selector.select_next_theme(
       cartography=cartography,
       iteration_index=effective_theme_index,
   )
   ```

3. **Tích hợp UCB1 Cartography-Aware:**
   Nếu `cartography` khả dụng và `strategy="mab"` được cấu hình, `ThemeSelector.select_next_theme` sẽ tính điểm UCB1 cho từng theme dựa trên số lần khai phá $N_i$ và điểm Sharpe trung bình $\mu_i$:
   $$\text{Score}_i = \mu_i + c \sqrt{\frac{\ln(\sum N_k)}{N_i + 1}}$$
   Theme có điểm cao nhất sẽ được chọn, đảm bảo cân bằng tối ưu giữa việc khai thác (exploitation) các theme có Sharpe cao và khám phá (exploration) các theme chưa được thử nghiệm.

Danh sách 7 theme luân chuyển chuẩn hóa:
1. `FactorTheme.ANALYST_SENTIMENT`
2. `FactorTheme.QUALITY_PROFITABILITY`
3. `FactorTheme.VOLATILITY_RISK`
4. `FactorTheme.FUNDAMENTAL_VALUATION`
5. `FactorTheme.MACRO_CROSS_ASSET`
6. `FactorTheme.VOLUME_LIQUIDITY`
7. `FactorTheme.PRICE_MOMENTUM_REVERSAL`

---

### 2.2 Trụ cột 2: Dynamic arXiv Ingestion, Anti-Cache Seen-Titles Filtering & Rate-Limit Defense

#### 2.2.1 Vấn đề Kỹ thuật (Problem Statement)
1. `build_thematic_sources` mặc định `start=0` nếu không có chỉ số offset. `SourceCollector` kích hoạt SQLite cache với TTL 24 giờ (`research.py:59`). Bất kỳ truy vấn nào cùng URL `...&start=0...` trong 24 giờ đều trả về cùng một payload XML, làm cho LLM nhận đi nhận lại đúng 3 bài báo cũ.
2. `extract_thematic_evidence` chỉ cắt lát `papers[:3]` thô, không đối chiếu với danh sách bài đã đọc (`seen_titles`), làm mất tính đa dạng nghiên cứu.
3. arXiv API yêu cầu khắt khe về định danh máy trạm và tần suất truy cập. Lớp mạng dùng `httpx.Client` với HTTP/1.1 và không kiểm soát thời gian giãn cách gây ra lỗi `HTTP 406 Not Acceptable` hoặc `HTTP 429 Too Many Requests`.

#### 2.2.2 Giải pháp & Đặc tả Giao diện (Specification)

1. **Công thức Tính Dynamic Offset:**
   Trong `src/brain_research/application/thematic_research.py`, hàm `build_thematic_sources` nhận thêm ngữ cảnh phiên chạy để sinh offset:
   ```python
   def compute_dynamic_arxiv_offset(
       run_id: str | None = None,
       historical_runs_count: int = 0,
       iteration_index: int | None = None,
   ) -> int:
       # Compute dynamic arXiv start index preventing 24h cache lock-in
       seed_int = 0
       if run_id:
           seed_int = int(hashlib.md5(run_id.encode("utf-8")).hexdigest()[:4], 16)
       iter_offset = int(iteration_index or 0) * 3
       base_offset = (historical_runs_count * 3) % 45
       return (seed_int % 15 + base_offset + iter_offset) % 60
   ```
   Giá trị `effective_start` luôn nằm trong dải $[0, 60]$, phân tán đồng đều và thay đổi theo từng run, triệt tiêu khả năng trúng URL cache tĩnh của ngày hôm trước.

2. **Lọc Trùng Tiêu đề Bắt buộc trong `extract_thematic_evidence`:**
   Cập nhật chữ ký hàm và logic thực thi trong `thematic_research.py`:
   ```python
   def extract_thematic_evidence(
       text: str,
       uri: str = "",
       seen_titles: Iterable[str] | None = None,
       seen_ids: Iterable[str] | None = None,
   ) -> tuple[str, set[str], datetime | None]:
       # Extract fresh thematic evidence by actively skipping seen papers
       papers = parse_arxiv_atom(text)
       seen_titles_norm = {t.strip().lower() for t in (seen_titles or []) if isinstance(t, str)}
       seen_ids_norm = {i.strip().lower() for i in (seen_ids or []) if isinstance(i, str)}
       
       fresh_papers = []
       for p in papers:
           title_norm = p.get("title", "").strip().lower()
           id_norm = p.get("id", "").strip().lower()
           if title_norm in seen_titles_norm or id_norm in seen_ids_norm:
               continue
           # Kiểm tra so khớp tiền tố 20 ký tự
           if any(len(st) >= 20 and (title_norm.startswith(st) or st in title_norm) for st in seen_titles_norm):
               continue
           fresh_papers.append(p)
       
       # Sử dụng fresh_papers[:3] để định dạng tài liệu cho packet
   ```

3. **Phòng vệ Tầng Mạng trong `SourceCollector`:**
   Trong `src/brain_research/application/research.py`:
   - Kích hoạt HTTP/2: `httpx.Client(http2=True, timeout=..., headers=...)`.
   - Giãn cách truy vấn (Inter-request Throttle):
     Bổ sung thuộc tính `_last_arxiv_fetch_timestamp: float = 0.0` trong `SourceCollector`.
     Trước khi gửi yêu cầu tới host `export.arxiv.org`, kiểm tra:
     ```python
     elapsed = time.time() - self._last_arxiv_fetch_timestamp
     if elapsed < 3.0:
         time.sleep(3.0 - elapsed)
     self._last_arxiv_fetch_timestamp = time.time()
     ```
   - Exponential Backoff có Jitter:
     Khi bắt gặp ngoại lệ mạng hoặc mã phản hồi 406/429:
     $$\text{delay} = \text{base\_delay} \times 2^{\text{attempt}} + \text{random.uniform}(0.5, 1.5)$$
     với `max_retries = 3` và `base_delay = 1.0` giây.

---

### 2.3 Trụ cột 3: Dynamic Field Quarantine & Data Sparsity Defense

#### 2.3.1 Vấn đề Kỹ thuật (Problem Statement)
1. Các trường phái sinh (ví dụ: `analyst_revision_rank_derivative`) biểu diễn biến động đạo hàm hoặc thứ hạng của ước tính phân tích tài chính. Các giá trị này hiếm khi thay đổi hàng ngày, tạo ra các chuỗi giá trị hằng số kéo dài.
2. Khi toán tử `ts_zscore(x, d)` tính toán độ lệch chuẩn chuỗi thời gian:
   $$\text{ts\_std\_dev}(x, d) = \sqrt{\frac{1}{d} \sum_{k=0}^{d-1} (x_{t-k} - \bar{x})^2}$$
   Nếu $x$ không đổi trong toàn bộ cửa sổ $d$, $\text{ts\_std\_dev} = 0$, gây ra chia cho 0 hoặc giá trị kỳ dị (NaN/Inf).
3. Hậu quả trực tiếp trên hệ thống mô phỏng là lỗi `CONCENTRATED_WEIGHT` hoặc `WEIGHT_CONCENTRATION`. Nếu trường này không bị đánh dấu cách ly, LLM sẽ tiếp tục chọn lại trường này trong các iteration kế tiếp.

#### 2.3.2 Giải pháp & Đặc tả Giao diện (Specification)

1. **Bổ sung `quarantined_fields` vào `GraphState`:**
   Cập nhật `src/brain_research/graph/state.py`:
   ```python
   class GraphState(TypedDict, total=False):
       # Các trường hiện có...
       quarantined_fields: list[str]
   ```
   Và tương ứng trong `GraphStateModel`:
   ```python
   class GraphStateModel(BaseModel):
       # Các trường hiện có...
       quarantined_fields: list[str] = Field(default_factory=list)
   ```

2. **Cơ chế Kích hoạt Cách ly Tự động (Auto-Quarantine Trigger):**
   Trong `src/brain_research/graph/nodes/evaluation_nodes.py`:
   Khi quá trình đánh giá phát hiện thất bại do vi phạm trọng số tập trung:
   ```python
   has_concentration_failure = any(
       term in str(reason).upper()
       for reason in evaluation.rejection_reasons
       for term in ("CONCENTRATED_WEIGHT", "WEIGHT_CONCENTRATION")
   )
   if has_concentration_failure and candidate:
       extracted_fields = _extract_fields_from_expression(candidate.expression)
       # Xác định các trường có rủi ro cao (derivative, diff, change, sparse)
       suspect_fields = [
           f for f in extracted_fields
           if any(pat in f.lower() for pat in ("_derivative", "_diff", "_change", "revision_rank"))
       ]
       if suspect_fields:
           updated_quarantine = list(set(current.quarantined_fields + suspect_fields))
           state["quarantined_fields"] = updated_quarantine
   ```

3. **Loại trừ Khỏi Prompt Sinh Alpha (`_select_prompt_fields`):**
   Trong `src/brain_research/application/generation.py`:
   Khi gọi hàm chọn trường cho prompt LLM:
   ```python
   effective_excluded = list(set(
       (sim_excluded_fields or []) + (quarantined_fields or [])
   ))
   prompt_fields = _select_prompt_fields(
       catalog=self.compiler.catalog,
       packet=packet,
       excluded_field_names=effective_excluded,
   )
   ```

4. **Rào chắn AST (ASTValidator Guardrail):**
   Trong `src/brain_research/application/ast_validator.py`, bổ sung hàm kiểm tra `check_derivative_zscore_safety`:
   ```python
   def check_derivative_zscore_safety(expression: str) -> tuple[bool, str | None]:
       # Block direct ts_zscore over sparse derivative fields prone to zero variance
       pattern = r"ts_zscore\s*\(\s*([a-zA-Z0-9_]+)\s*,\s*(\d+)\s*\)"
       for match in re.finditer(pattern, expression, re.IGNORECASE):
           field_name = match.group(1).lower()
           if any(suffix in field_name for suffix in ("_derivative", "_diff", "_change")):
               return False, (
                   f"SPARSE_DERIVATIVE_ZSCORE: Field '{field_name}' has discrete step-variance; "
                   f"use ts_rank({field_name}, window) or regularized division instead of ts_zscore."
               )
       return True, None
   ```

---

### 2.4 Trụ cột 4: Automated Alpha Inversion Gate

#### 2.4.1 Cơ sở Định lượng và Toán học (Mathematical Rationale)
Một biểu thức alpha $A_t$ tạo ra trọng số danh mục $W_t$. Tỷ suất sinh lời của alpha qua thời gian $t$ là:
$$R_t = \sum_{i} W_{i, t} \cdot r_{i, t+1}$$
Chỉ số Sharpe tương ứng là:
$$\text{Sharpe}(A) = \frac{\mathbb{E}[R_t]}{\sigma(R_t)}$$
Khi một alpha có lực dự báo ngược chiều mạnh mẽ ($\mathbb{E}[R_t] \ll 0$), chỉ số Sharpe âm sâu (ví dụ: $\text{Sharpe} \le -0.75$).  
Nếu số lượng cổ phiếu giao dịch đủ rộng ($N_{\text{long}} \ge 500$, $N_{\text{short}} \ge 500$) và vòng quay turnover hợp lý ($0.05 \le \tau \le 0.85$), phân phối của alpha là một phân phối trơn có ý nghĩa thống kê cao chứ không phải nhiễu rời rạc.

Bằng cách áp dụng phép toán đảo dấu đối xứng:
$$A^*_t = -1.0 \times A_t \implies W^*_{i, t} = -W_{i, t}$$
Khi đó tỷ suất sinh lời mới là:
$$R^*_t = \sum_{i} (-W_{i, t}) \cdot r_{i, t+1} = -R_t$$
Do $\sigma(R^*_t) = \sigma(-R_t) = \sigma(R_t)$, ta có:
$$\text{Sharpe}(A^*) = \frac{\mathbb{E}[-R_t]}{\sigma(R_t)} = -\text{Sharpe}(A) \ge +0.75$$
Điều này biến một tín hiệu thất bại thành một alpha chất lượng cao, có thể đạt Sharpe từ +1.00 đến +1.50 mà không tiêu tốn thêm tài nguyên suy luận prompt của LLM.

#### 2.4.2 Tiêu chí Kích hoạt Cổng (Inversion Predicate Contract)
Hàm `_alpha_inversion_is_warranted(current: GraphStateModel) -> bool` trong `src/brain_research/graph/nodes/common.py` trả về `True` khi và chỉ khi thỏa mãn toàn bộ 6 điều kiện sau:
1. `current.evaluation is not None` và `current.evaluation.passed is False`.
2. `current.simulation is not None` và `current.simulation.status == ExternalOperationStatus.SUCCEEDED`.
3. Số lượng vị thế giao dịch rộng:
   `metrics.get("long_count", 0) >= 500` VÀ `metrics.get("short_count", 0) >= 500`.
4. Vòng quay turnover trong biên độ thanh khoản an toàn:
   `0.05 <= float(metrics.get("turnover", 0.0)) <= 0.85`.
5. Sharpe âm sâu có ý nghĩa thống kê:
   `float(metrics.get("sharpe", 0.0)) <= -0.75`.
6. Tính đơn hướng và chống lặp (No Inversion Ping-Pong):
   Chuỗi `candidate.lineage` chưa từng chứa thẻ `"inverted_variant"`.

#### 2.4.3 Biến đổi Cú pháp và Chèn Hàng đợi (Syntax Transformation & Queue Injection)
Khi `_alpha_inversion_is_warranted` trả về `True`:
1. **Biến đổi Cú pháp FASTEXPR:**
   Tạo biểu thức nghịch đảo an toàn qua toán tử nhân âm:
   `inverted_expr = f"multiply(-1.0, {candidate.expression})"`
2. **Kiểm duyệt AST:**
   Biểu thức được chuyển qua `ExpressionCompiler(current.catalog).validate(inverted_expr)`.
3. **Định danh Ứng viên Mới:**
   `new_candidate_id = safe_candidate_id(candidate.candidate_id, action="invert")`
   `new_lineage = [*candidate.lineage, "inverted_variant"]`
4. **Cập nhật Trạng thái và Ưu tiên Hàng đợi:**
   - Tạo sự kiện kiểm toán (Audit Event): `ALPHA_INVERSION_TRIGGERED` với payload:
     `{"original_sharpe": metrics["sharpe"], "turnover": metrics["turnover"], "long_count": metrics["long_count"], "short_count": metrics["short_count"]}`.
   - Chèn ứng viên mới vào vị trí đầu tiên của `candidate_queue`:
     ```python
     output["candidate_queue"] = [inverted_candidate.model_dump(mode="json")] + [
         c.model_dump(mode="json") if hasattr(c, "model_dump") else c
         for c in current.candidate_queue
     ]
     output["next_candidate_queued"] = True
     output["research_decision"] = ExperimentDecision.MUTATE_CANDIDATE.value
     output["research_decision_reason"] = "DEEP_NEGATIVE_SHARPE_INVERSION"
     ```

---

## 3. LƯỢC ĐỒ DỮ LIỆU VÀ HỢP ĐỒNG GIAO TIẾP (DATA SCHEMA & STATE CONTRACTS)

### 3.1 Cập nhật Lược đồ GraphState
```python
class GraphState(TypedDict, total=False):
    # Các trường hiện có...
    run_id: str
    iteration_id: str
    candidate_queue: list[dict[str, Any]]
    
    # Trường mới bổ sung cho remediation
    quarantined_fields: list[str]
```

### 3.2 Lược đồ Nhật ký Kiểm toán (Audit Event Schemas)

1. **Sự kiện Xoay tua Đề tài Cross-Run:**
   ```json
   {
     "event_type": "THEME_SELECTED_CROSS_RUN",
     "run_id": "run-live-alpha-20",
     "selected_theme": "QUALITY_PROFITABILITY",
     "completed_runs_count": 8,
     "strategy": "round_robin",
     "timestamp": "2026-09-12T10:15:30Z"
   }
   ```

2. **Sự kiện Cách ly Trường Dữ liệu:**
   ```json
   {
     "event_type": "FIELD_QUARANTINED",
     "run_id": "run-live-alpha-20",
     "iteration_id": "iteration-2",
     "quarantined_field": "analyst_revision_rank_derivative",
     "reason": "CONCENTRATED_WEIGHT_ZERO_VARIANCE",
     "timestamp": "2026-09-12T10:20:45Z"
   }
   ```

3. **Sự kiện Đảo ngược Tín hiệu Alpha:**
   ```json
   {
     "event_type": "ALPHA_INVERSION_TRIGGERED",
     "run_id": "run-live-alpha-20",
     "original_candidate_id": "cand-001",
     "inverted_candidate_id": "cand-001_invert",
     "original_sharpe": -0.88,
     "turnover": 0.28,
     "long_count": 620,
     "short_count": 590,
     "timestamp": "2026-09-12T10:25:10Z"
   }
   ```

---

## 4. TIÊU CHÍ NGHIỆM THU KỸ THUẬT (ACCEPTANCE CRITERIA: AC-1 ĐẾN AC-8)

| Tiêu chí | Mô tả Tiêu chuẩn Kỹ thuật | Trạng thái Nghiệm thu |
| :--- | :--- | :---: |
| **AC-1** | `AutonomousRunService.run_once` không sử dụng `iter_num=0` cố định để xác định theme; hoàn thành xoay tua đủ 7 nhóm nhân tố qua các run CLI riêng rẽ. | BẮT BUỘC |
| **AC-2** | `ThemeSelector(strategy="mab")` kết hợp `FactorCartography` truy vấn tần suất khai phá quá khứ từ DB để tính điểm UCB1 khi chọn đề tài. | BẮT BUỘC |
| **AC-3** | URL query của arXiv chứa tham số `start` tính theo hash của `run_id` và số run quá khứ; không chứa giá trị tĩnh `start=0` cho mọi run. | BẮT BUỘC |
| **AC-4** | `extract_thematic_evidence` loại bỏ 100% các bài báo có tiêu đề hoặc link ID đã tồn tại trong `seen_titles` / `seen_ids`. | BẮT BUỘC |
| **AC-5** | `SourceCollector` khởi tạo `httpx.Client` với `http2=True`, tuân thủ giãn cách tối thiểu 3.0 giây giữa 2 request arXiv, đạt tỷ lệ lỗi HTTP 406 = 0%. | BẮT BUỘC |
| **AC-6** | `GraphState` và `GraphStateModel` lưu trữ và tuần tự hóa trường `quarantined_fields`; tự động nạp các trường gây lỗi `CONCENTRATED_WEIGHT`. | BẮT BUỘC |
| **AC-7** | `_select_prompt_fields` loại bỏ toàn bộ các trường trong `quarantined_fields`; `ASTValidator` từ chối biểu thức `ts_zscore` trực tiếp trên trường derivative. | BẮT BUỘC |
| **AC-8** | Cổng `_alpha_inversion_is_warranted` tự động phát hiện candidate đạt `longCount > 500`, `shortCount > 500`, turnover [0.05, 0.85] và Sharpe <= -0.75; chèn biến thể `multiply(-1.0, expr)` vào đầu `candidate_queue`. | BẮT BUỘC |

---

## 5. MA TRẬN RỦI RO VÀ BIỆN PHÁP GIẢM THIỂU (RISK MATRIX)

| Mã rủi ro | Mô tả Rủi ro | Mức độ | Khả năng | Biện pháp Phòng ngừa & Khắc phục |
| :---: | :--- | :---: | :---: | :--- |
| **R-1** | **Vòng lặp nghịch đảo vô tận (Inversion Loop):** Biến thể nghịch đảo sau khi mô phỏng vẫn có Sharpe âm và lại bị kích hoạt đảo dấu tiếp. | CAO | THẤP | Ràng buộc tiên quyết: Kiểm tra thuộc tính `lineage`. Nếu `"inverted_variant"` đã xuất hiện, cấm tuyệt đối việc kích hoạt đảo ngược lần 2. |
| **R-2** | **Bị cấm IP do vi phạm Rate Limit arXiv:** Gửi quá nhiều request dồn dập khi chạy song song nhiều worker. | CAO | TRUNG BÌNH | Ép buộc delay liên tác vụ tối thiểu 3.0s thông qua timestamp tập trung trong `SourceCollector` và sử dụng bộ nhớ cache SQLite khi cùng URL. |
| **R-3** | **Thiếu trường dữ liệu trong prompt do cách ly quá mức (Over-Quarantine):** Danh sách cách ly quá dài dẫn tới việc LLM không đủ trường để kết hợp. | TRUNG BÌNH | THẤP | Chỉ cách ly các trường có đặc tính đạo hàm/bậc thang rõ ràng; reset danh sách `quarantined_fields` khi bắt đầu một `run_id` mới. |
| **R-4** | **Lỗi cú pháp FASTEXPR khi đảo dấu biểu thức có toán tử ngoài cùng là logic:** `multiply(-1.0, if_else(...))`. | THẤP | THẤP | Biểu thức nghịch đảo bắt buộc phải vượt qua `ASTValidator` và `ExpressionCompiler.validate()` trước khi chấp nhận đẩy vào hàng đợi. |

---

## 6. ĐIỀU KIỆN DỪNG VÀ KẾ HOẠCH KHẮC PHỤC SỰ CỐ (INCIDENT RUNBOOK)

### 6.1 Điểm Dừng Vận Hành (Hard Stop Conditions)
1. **Lỗi Parse Cú pháp Liên tiếp:** Nếu việc đảo dấu tạo ra 2 candidate liên tiếp bị lỗi biên dịch cú pháp FASTEXPR từ chối tại WorldQuant Brain, lập tức vô hiệu hóa tính năng Inversion Gate qua biến cấu hình runtime.
2. **Khóa Mạng từ arXiv:** Nếu nhận phản hồi HTTP 403 Forbidden hoặc HTTP 429 kéo dài quá 3 lượt retry, chuyển động cơ nghiên cứu sang chế độ dự phòng (fallback local sources và FRED data).

### 6.2 Quy trình Khắc phục và Khôi phục Trạng thái (Recovery Runbook)
1. Kích hoạt circuit breaker nếu hệ thống gặp sự cố:  
   `uv run python main.py pause`
2. Làm sạch cache nghiên cứu bị ô nhiễm:  
   `rm -f .local/artifacts/research_cache.sqlite`
3. Kiểm tra tính sẵn sàng của cơ sở dữ liệu và catalog:  
   `uv run python main.py doctor`
4. Tiếp tục phiên chạy sau khi kiểm tra an toàn:  
   `uv run python main.py resume`
