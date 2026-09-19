# Kế hoạch Triển khai: Động hóa Động cơ Nghiên cứu, Xoay tua Đề tài Cross-Run, Cách ly Trường Dữ liệu và Tự động Đảo ngược Tín hiệu Alpha

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-12  
**Mục tiêu:** Cung cấp lộ trình thực thi theo chuẩn Red-Green-Refactor (TDD) để giải quyết dứt điểm 4 điểm nghẽn kiến trúc và vận hành đã được điều tra thực nghiệm:
1. Thoát khỏi hiện tượng "cold-start lock" cố định Theme 0 (ANALYST_SENTIMENT) tại `iter_num=0`, kích hoạt cơ chế xoay tua đề tài cross-run dựa trên dữ liệu lịch sử trong SQLite và thuật toán UCB1/MAB cartography-aware.
2. Nâng cấp động cơ thu thập học thuật arXiv với dynamic offset (chống kẹt cache 24h), lọc triệt để bài báo trùng tiêu đề (`seen_titles`) trong `extract_thematic_evidence`, và bật HTTP/2 kèm cơ chế delay/backoff loại bỏ 100% mã lỗi HTTP 406.
3. Thiết lập cơ chế cách ly trường dữ liệu động (`quarantined_fields`) trong `GraphState` khi gặp lỗi `CONCENTRATED_WEIGHT` hoặc sụp đổ phương sai trong `ts_zscore`, đồng thời chặn `ts_zscore` trực tiếp trên các trường derivative/thưa thớt tại ASTValidator.
4. Xây dựng cổng tự động đảo ngược tín hiệu alpha (`Automated Alpha Inversion Gate`) nhằm thu hồi các ứng viên có độ phủ rộng (longCount > 500, shortCount > 500) nhưng có Sharpe âm sâu (Sharpe <= -0.75), chuyển hóa thành alpha dương với Sharpe >= +1.00 đưa vào hàng đợi ưu tiên cao nhất.

**Nguồn tham chiếu:**  
- Đặc tả kỹ thuật: [`docs/specs/remediation-dynamic-research-and-feedback-loop.md`](../specs/remediation-dynamic-research-and-feedback-loop.md)  
- Kế hoạch tiền nhiệm: [`docs/plans/55-dynamic-research-engine-and-cross-run-deduplication.md`](55-dynamic-research-engine-and-cross-run-deduplication.md)  
- Quyết định kiến trúc liên quan: [`docs/decisions/55-dynamic-research-engine-and-cross-run-deduplication.md`](../decisions/55-dynamic-research-engine-and-cross-run-deduplication.md), [`docs/decisions/56-dynamic-metadata-enrichment-and-diagnostic-feedback-loop.md`](../decisions/56-dynamic-metadata-enrichment-and-diagnostic-feedback-loop.md)  
- Bộ quy tắc thiết kế prompt: `docs/dev_rules/LLM_PROMPT_RULES.md`  
- Quy tắc sinh tài liệu: `docs/dev_rules/AI_DOCUMENT_RULES.md`  
- Mã nguồn lõi: `src/brain_research/application/service.py`, `src/brain_research/application/thematic_research.py`, `src/brain_research/application/research.py`, `src/brain_research/application/generation.py`, `src/brain_research/application/ast_validator.py`, `src/brain_research/graph/state.py`, `src/brain_research/graph/nodes/decision_nodes.py`, `src/brain_research/graph/nodes/evaluation_nodes.py`, `src/brain_research/persistence/runtime.py`  

**Assumption (Giả định):**  
- Môi trường thực thi dựa trên Python 3.14 quản lý thông qua công cụ `uv`.
- Cơ sở dữ liệu SQLite tại `.local/brain-research.db` lưu trữ đầy đủ các bảng `runs`, `iterations`, `research_packets`, `candidates`, `evaluations`.
- WorldQuant Brain FASTEXPR hỗ trợ hoàn hảo toán tử số học đảo ngược dấu `multiply(-1.0, expr)` và `subtract(0, expr)`.
- Mạng ngoài cho phép kết nối an toàn tới `export.arxiv.org` và `fred.stlouisfed.org` theo đúng allowlist của hệ thống.

**Câu hỏi mở (Open Questions):**  
- TBD — Cần giám sát thực nghiệm tỷ lệ sống sót (survival rate) của các candidate sau khi đảo ngược dấu trên tập kiểm thử out-of-sample (OS) của WorldQuant Brain.
- TBD — Tần suất cập nhật danh mục bài báo mới của arXiv category `q-fin.PM` để tinh chỉnh khoảng dynamic offset tối ưu (bước nhảy pagination).

**Người/agent tạo:** Technical Documentation Subagent (`doc-architect`)  
**Change log:** 2026-09-12 — Khởi tạo bản kế hoạch triển khai chi tiết cho đợt remediation toàn diện Dynamic Research & Feedback Loop.

---

## I. BỐI CẢNH VÀ BẰNG CHỨNG THỰC TẾ (FACTS & EMPIRICAL EVIDENCE)

Qua khảo sát và phân tích vết thực thi (audit traces) từ các đợt chạy live gần đây (`run-live-alpha-17`, `run-live-alpha-18`, `night-20260911-16`):

1. **FACT 1 — Hiện tượng khóa cứng Theme 0 (Cold-Start Anchor):**  
   Tại `src/brain_research/application/service.py:361-378`, mỗi khi lệnh `main.py run` hoặc `main.py worker` khởi động độc lập, biến `iter_num` luôn được gán giá trị khởi tạo là `0` (hoặc `raw_idx - 1 = 0`). Với thuật toán Round-Robin mặc định `idx = iter_num % len(themes)`, giá trị này luôn trả về index 0 (`FactorTheme.ANALYST_SENTIMENT`). Hậu quả là mọi đợt chạy CLI đơn lẻ đều bị "mắc kẹt" tại đề tài Sentiment phân tích, bỏ phí hoàn toàn 6 đề tài trọng điểm khác (`QUALITY_PROFITABILITY`, `VOLATILITY_RISK`, `FUNDAMENTAL_VALUATION`, `MACRO_CROSS_ASSET`, `VOLUME_LIQUIDITY`, `PRICE_MOMENTUM_REVERSAL`).

2. **FACT 2 — Ô nhiễm Cache SQLite 24h và Lỗi HTTP 406 từ arXiv:**  
   - `thematic_research.py:167` mặc định `start=0` khi không truyền tham số offset. `SourceCollector` tại `research.py:59` thiết lập TTL cho arXiv là 86,400 giây (24 giờ). Do đó, các đợt chạy kế tiếp trong ngày đều đọc trúng bản ghi cũ trong `research_cache.sqlite` và trả về đúng 3 bài báo giống hệt nhau.
   - `extract_thematic_evidence` trong `thematic_research.py:584` trích xuất thẳng `papers[:3]` mà không kiểm tra đối chiếu tập `seen_titles`, khiến Research Packet liên tục chứa tiêu đề trùng lặp.
   - `httpx.Client` trong `SourceCollector` (dòng 196) không bật `http2=True`, đồng thời thời gian chờ retry quá ngắn (`backoff_factor=0.05`), dẫn tới việc arXiv trả về lỗi HTTP 406 Not Acceptable hoặc HTTP 429 Rate Limit khi có nhiều lượt gọi liên tiếp.

3. **FACT 3 — Sụp đổ Phương sai Trường Phái sinh và Lỗi Trọng số Tập trung:**  
   Trường dữ liệu phái sinh như `analyst_revision_rank_derivative` là chuỗi giá trị dạng hàm bậc thang hoặc thưa thớt (sparse/step-function). Khi đưa vào toán tử `ts_zscore(x, d)`, độ lệch chuẩn trong cửa sổ $d$ bằng 0 (`std = 0`), dẫn tới phép chia cho 0, phát sinh giá trị cực trị hoặc sụp đổ phương sai. Kết quả là kiểm tra kiểm soát rủi ro của WorldQuant Brain từ chối với lý do `CONCENTRATED_WEIGHT` hoặc `WEIGHT_CONCENTRATION`. Sau khi thất bại, trường dữ liệu này không bị cách ly mà tiếp tục được đưa vào prompt ở các iteration sau, lặp lại lỗi tuần hoàn.

4. **FACT 4 — Lãng phí Tín hiệu Âm Sâu có Lực Dự báo Nghịch (Negative Drift Waste):**  
   Nhiều ứng viên mô hình hóa hiện tượng đảo chiều ngắn hạn hoặc phản ứng thái quá của thị trường (market overreaction) có số lượng vị thế khớp lệnh cực kỳ rộng (`longCount > 500`, `shortCount > 500`), turnover nằm trong ngưỡng giao dịch lý tưởng (0.15 - 0.65), nhưng ghi nhận chỉ số Sharpe âm sâu (ví dụ: Sharpe = -0.95 đến -1.45). Hiện tại, hệ thống loại bỏ các ứng viên này như một thất bại thông thường, bỏ lỡ cơ hội biến một tín hiệu nghịch đảo mạnh thành alpha dương vượt trội (Sharpe >= +1.00) chỉ bằng một phép biến đổi toán học đối xứng `multiply(-1.0, expr)`.

---

## II. PHẠM VI CAN THIỆP VÀ KIẾN TRÚC GIẢI PHÁP (ARCHITECTURE & SCOPE)

### 1. Phạm vi Can thiệp (Scope Boundary)
- **Stateful Cross-Run Theme Rotation:** Sửa đổi `AutonomousRunService.run_once` và `DatabaseRuntime` để truy vấn số lượng run/iteration đã hoàn tất, tính toán theme offset hoặc sử dụng `ThemeSelector(strategy="mab")` kết hợp `FactorCartography`.
- **Dynamic Research & arXiv Defense:** Bổ sung dynamic offset cho `build_thematic_sources` dựa trên hash của `run_id` và số lượt chạy lịch sử; truyền `seen_titles` vào `extract_thematic_evidence` để lọc bài trùng; kích hoạt `http2=True`, delay tối thiểu 3.0s và exponential backoff trong `SourceCollector`.
- **Dynamic Field Quarantine:** Bổ sung `quarantined_fields: list[str]` vào `GraphState`; trích xuất trường vi phạm khi evaluation/simulation thất bại do `CONCENTRATED_WEIGHT`; chuyển danh sách cách ly vào `_select_prompt_fields`; bổ sung quy tắc kiểm tra AST chặn `ts_zscore` trên trường derivative.
- **Automated Alpha Inversion Gate:** Triển khai hàm kiểm tra điều kiện đảo ngược tín hiệu `_alpha_inversion_is_warranted` và hàm sinh biểu thức đối xứng `_invert_candidate_variant` tại `decision_nodes.py`, đưa candidate mới vào đầu hàng đợi `candidate_queue`.

### 2. Kiến trúc Giải pháp Tổng thể (Solution Architecture)

```
[Start CLI Run]
       │
       ▼
[Database Query: Historical Runs / Cartography] ───► Tính Theme Offset (UCB1 / Round-Robin)
       │                                             (Loại bỏ lock-in Theme 0)
       ▼
[Dynamic arXiv Query Generator] ───────────────────► Offset = (hash(run_id) + runs*3) % 60
       │                                             (Bỏ qua cache tĩnh 24h)
       ▼
[SourceCollector: HTTP/2 + Delay >= 3.0s] ─────────► Loại trừ 100% lỗi HTTP 406 / Rate Limit
       │
       ▼
[extract_thematic_evidence] ───────────────────────► Lọc bỏ seen_titles & seen_ids
       │
       ▼
[Prompt Field Selection: _select_prompt_fields] ───► Loại trừ quarantined_fields
       │
       ▼
[ASTValidator Gate] ───────────────────────────────► Chặn ts_zscore trực tiếp trên derivative fields
       │
       ▼
[Simulation & Evaluation Engine]
       │
       ├──► [Lỗi CONCENTRATED_WEIGHT / Div-by-Zero] ─► Đưa trường vào quarantined_fields trong GraphState
       │
       └──► [Thành công mô phỏng nhưng Sharpe <= -0.75 & long/short > 500]
                  │
                  ▼
       [Automated Alpha Inversion Gate]
                  │
                  ▼
       [Tạo multiply(-1.0, expr) -> Đẩy vào đầu candidate_queue (Ưu tiên cao nhất)]
```

---

## III. TIÊU CHÍ NGHIỆM THU (ACCEPTANCE CRITERIA: AC-1 ĐẾN AC-8)

- **AC-1 (Stateful Cross-Run Theme Rotation):** Khi khởi chạy `AutonomousRunService.run_once` mà không truyền tham số `theme`, hệ thống truy vấn cơ sở dữ liệu để lấy tổng số lượt chạy đã hoàn tất, đảm bảo các run độc lập tự động chuyển sang theme kế tiếp, không bị neo cố định ở `FactorTheme.ANALYST_SENTIMENT` tại `iter_num=0`.
- **AC-2 (Cartography UCB1 Integration):** Khi kích hoạt chế độ `strategy="mab"`, `ThemeSelector` kết hợp với `FactorCartography` ưu tiên chọn theme có mức độ khai phá thấp nhất hoặc điểm tiềm năng cao nhất từ dữ liệu lịch sử.
- **AC-3 (Dynamic arXiv Pagination Offset):** Tham số `start` trong URL truy vấn arXiv API được tính toán động dựa trên công thức băm `(hash(run_id) + completed_runs * 3) % 60`, hoàn toàn không trùng lặp `start=0` giữa các run khác nhau, tránh hiện tượng trúng cache SQLite 24 giờ.
- **AC-4 (Anti-Cache Seen-Titles Filtering):** Hàm `extract_thematic_evidence` tiếp nhận tập hợp `seen_titles` và `seen_ids`, loại bỏ 100% các bài báo đã từng xuất hiện trong các Research Packet trước đó, đảm bảo tài liệu cung cấp cho LLM luôn là nghiên cứu mới.
- **AC-5 (SourceCollector HTTP/2 & Rate-Limit Defense):** `SourceCollector` khởi tạo `httpx.Client` với tham số `http2=True`, áp dụng khoảng cách tối thiểu giữa các truy vấn arXiv là >= 3.0 giây, và sử dụng exponential backoff có jitter khi gặp sự cố mạng, loại bỏ hoàn toàn lỗi HTTP 406 Not Acceptable.
- **AC-6 (Dynamic Field Quarantine in GraphState):** `GraphState` hỗ trợ trường `quarantined_fields: list[str]`. Bất kỳ trường dữ liệu nào gây ra lỗi mô phỏng `CONCENTRATED_WEIGHT`, `WEIGHT_CONCENTRATION` hoặc chia cho 0 trong `ts_zscore` sẽ tự động được ghi nhận vào danh sách cách ly của trạng thái.
- **AC-7 (Field Isolation in Prompt & AST Guardrail):** Hàm `_select_prompt_fields` loại bỏ toàn bộ các trường nằm trong `quarantined_fields` ở các iteration tiếp theo của run; `ASTValidator` từ chối các biểu thức áp dụng `ts_zscore` trực tiếp lên các trường phái sinh/thưa thớt mà không có hằng số bảo vệ mẫu số.
- **AC-8 (Automated Alpha Inversion Gate):** Khi một candidate hoàn thành mô phỏng với `longCount > 500`, `shortCount > 500`, turnover nằm trong khoảng [0.05, 0.85] và Sharpe âm sâu (Sharpe <= -0.75), hệ thống tự động sinh biến thể nghịch đảo `multiply(-1.0, expr)`, gán lineage `"inverted_variant"`, và chèn vào vị trí đầu tiên của `candidate_queue` với cờ `next_candidate_queued = True`.

---

## IV. CÁC PHA TRIỂN KHAI THEO CHU TRÌNH TDD (RED - GREEN - REFACTOR)

### Pha 1: Viết Bộ Unit Test Phòng Vệ (TDD Phase Red)

Tạo mới tệp kiểm thử `tests/unit/test_remediation_phase2_feedback_loop.py` bao quát 8 tiêu chí nghiệm thu:

1. **Test 1.1 (`test_stateful_cross_run_theme_rotation`):** Giả lập DB có 1, 2, 3 run đã hoàn tất; gọi `AutonomousRunService._resolve_theme_cross_run` và xác nhận theme quay vòng tuần tự qua `QUALITY_PROFITABILITY`, `VOLATILITY_RISK`, v.v., thay vì luôn dừng ở `ANALYST_SENTIMENT`.
2. **Test 1.2 (`test_dynamic_arxiv_offset_calculation`):** Kiểm tra hàm sinh URL arXiv với các `run_id` khác nhau sinh ra các `start` index phân tán (`start > 0`), không bao giờ cố định `start=0`.
3. **Test 1.3 (`test_extract_thematic_evidence_filters_seen_titles`):** Truyền XML Atom chứa 3 bài báo (trong đó 2 bài có tiêu đề nằm trong `seen_titles`), kiểm tra kết quả chỉ trích xuất bài báo mới thứ 3.
4. **Test 1.4 (`test_source_collector_http2_and_rate_limit`):** Kiểm tra `SourceCollector` khởi tạo client có `http2=True` và thực thi delay >= 3.0 giây giữa 2 request arXiv liên tiếp.
5. **Test 1.5 (`test_graph_state_quarantined_fields_persistence`):** Kiểm tra `GraphStateModel` và dictionary state serialization lưu trữ và cập nhật danh sách `quarantined_fields` nguyên vẹn qua checkpoint.
6. **Test 1.6 (`test_field_selection_excludes_quarantined_fields`):** Gọi `_select_prompt_fields` với danh sách `quarantined_fields=["analyst_revision_rank_derivative"]` và kiểm tra trường này không bao giờ xuất hiện trong kết quả đầu ra.
7. **Test 1.7 (`test_ast_validator_blocks_direct_ts_zscore_on_derivative`):** Kiểm tra biểu thức `ts_zscore(analyst_revision_rank_derivative, 20)` bị `ASTValidator` từ chối với lỗi rõ ràng, trong khi `ts_rank(analyst_revision_rank_derivative, 20)` hoặc bảo vệ mẫu số vẫn hợp lệ.
8. **Test 1.8 (`test_automated_alpha_inversion_gate`):** Cung cấp state với candidate đạt `longCount=600`, `shortCount=600`, `turnover=0.25`, `sharpe=-0.85`; kiểm tra node quyết định trả về candidate mới dạng `multiply(-1.0, expr)` tại đầu `candidate_queue`.

**Lệnh kiểm tra Phase Red:**  
`uv run pytest tests/unit/test_remediation_phase2_feedback_loop.py -q`  
(Kỳ vọng: Test chạy và thất bại chính xác do tính năng chưa được cài đặt).

---

### Pha 2: Cài Đặt Mã Ứng Dụng (TDD Phase Green)

#### Bước 2.1: Triển khai Stateful Theme Rotation trong DatabaseRuntime & Service
- Thêm phương thức `count_completed_runs()` và `get_completed_run_themes()` vào `DomainStateRepository` và `DatabaseRuntime` trong `src/brain_research/persistence/runtime.py`.
- Sửa hàm `AutonomousRunService.run_once` trong `src/brain_research/application/service.py`: Khi `theme is None`, tính toán `run_offset` từ số run hoàn tất trong DB thay vì chỉ dựa vào `iter_num = 0`.
- Tích hợp `ThemeSelector(strategy="round_robin")` hoặc `ThemeSelector(strategy="mab")` với số `run_offset` tính từ DB.

#### Bước 2.2: Nâng cấp Dynamic arXiv Ingestion & Http2 Collector
- Sửa `build_thematic_sources` trong `src/brain_research/application/thematic_research.py`: Bổ sung tham số `run_id: str | None = None` và `historical_runs_count: int = 0`. Tính toán `start_index = (hashlib.md5(run_id.encode()).hexdigest()[:4] % 30 + historical_runs_count * 3) % 60`.
- Sửa `extract_thematic_evidence` trong `thematic_research.py`: Bổ sung tham số `seen_titles: Iterable[str] | None = None` và `seen_ids: Iterable[str] | None = None`. Thực hiện lọc bỏ các bài báo đã có trong tập `seen_titles` trước khi định dạng văn bản bằng chứng.
- Sửa `SourceCollector` trong `src/brain_research/application/research.py`:
  - Thêm `http2=True` trong `httpx.Client`.
  - Thiết lập biến khóa tốc độ (rate-limiting timestamp) đảm bảo khoảng cách giữa các lần fetch arXiv tối thiểu 3.0 giây.
  - Tăng `backoff_factor` lên 1.0 giây với lũy thừa bậc 2 và jitter ngẫu nhiên khi gặp lỗi mạng.

#### Bước 2.3: Triển khai Dynamic Field Quarantine & AST Sparsity Guardrail
- Sửa `GraphState` và `GraphStateModel` trong `src/brain_research/graph/state.py`: Thêm `quarantined_fields: list[str]`.
- Cập nhật `evaluation_nodes.py`: Khi phát hiện `CONCENTRATED_WEIGHT`, `WEIGHT_CONCENTRATION` hoặc chia cho 0, trích xuất danh sách trường trong candidate hiện tại và bổ sung vào `state["quarantined_fields"]`.
- Sửa `src/brain_research/application/generation.py`: Khi gọi `_select_prompt_fields`, gộp `quarantined_fields` vào `excluded_field_names`.
- Cập nhật `src/brain_research/application/ast_validator.py`: Thêm hàm kiểm tra `check_sparse_derivative_zscore(expression, catalog)` chặn việc bọc `ts_zscore` trực tiếp trên các trường có hậu tố `_derivative`, `_diff`, `_change` hoặc trường thưa thớt đã định danh.

#### Bước 2.4: Triển khai Automated Alpha Inversion Gate
- Cập nhật `src/brain_research/graph/nodes/common.py`:
  - Thêm hàm `_alpha_inversion_is_warranted(current: GraphStateModel) -> bool`.
  - Thêm hàm `_invert_candidate_variant(current: GraphStateModel, candidate: AlphaCandidate, compiler: ExpressionCompiler) -> AlphaCandidate | None`.
- Cập nhật `src/brain_research/graph/nodes/decision_nodes.py`:
  - Trong nhánh xử lý candidate không vượt qua evaluation (`eval_passed is False`), kiểm tra `if _alpha_inversion_is_warranted(current):`.
  - Nếu thỏa mãn, tạo biến thể nghịch đảo `multiply(-1.0, expr)`, gán lineage, cập nhật event `ALPHA_INVERSION_TRIGGERED`, và đưa vào đầu danh sách `candidate_queue`.

**Lệnh kiểm tra Phase Green:**  
`uv run pytest tests/unit/test_remediation_phase2_feedback_loop.py -q`  
(Kỳ vọng: 100% các test mới đều PASS).

---

### Pha 3: Tinh Chỉnh và Tối Ưu Hóa (TDD Phase Refactor)

1. Kiểm tra tính bất biến (immutability) của `GraphStateModel`: Đảm bảo việc thêm `quarantined_fields` và cập nhật `candidate_queue` luôn tạo bản sao mới via `model_copy(update=...)`, không làm thay đổi state in-place.
2. Kiểm tra tương thích ngược (backward compatibility): Đảm bảo các checkpoint cũ không có `quarantined_fields` vẫn load bình thường mà không gây ra lỗi KeyError (mặc định trả về danh sách rỗng `[]`).
3. Chạy toàn bộ bộ kiểm thử đơn vị của dự án:  
   `uv run pytest tests/unit -m "not slow" -q`
4. Kiểm tra chất lượng mã nguồn:  
   `uv run ruff check src tests main.py`  
   `uv run mypy src/brain_research main.py`  
   `uv run python -m compileall -q src tests main.py`

---

## V. KẾ HOẠCH KIỂM CHỨNG VÀ ĐO LƯỜNG HIỆU QUẢ (VERIFICATION & METRICS)

| Hạng mục kiểm chứng | Phương pháp đo lường | Mục tiêu kỳ vọng |
| :--- | :--- | :--- |
| **Theme Diversification** | Chạy 5 run CLI liên tiếp `uv run python main.py run` và kiểm tra trường `theme` trong bảng `research_packets`. | Xuất hiện ít nhất 3 theme khác nhau thay vì 100% `ANALYST_SENTIMENT`. |
| **arXiv Cache Bypass** | Kiểm tra nhật ký URL của arXiv trong `research_cache.sqlite` giữa các run khác nhau. | Tham số `start=` phân bổ động trong dải [3, 57], không lặp lại `start=0`. |
| **Seen-Titles Deduplication** | Đếm số lượng tiêu đề bài báo trùng lặp trong bảng `research_packets`. | Tỷ lệ trùng lặp tiêu đề bài báo = 0.0%. |
| **Lỗi Mạng arXiv (HTTP 406/429)** | Ghi nhận mã trạng thái HTTP từ các lượt gọi arXiv thực tế. | 0 lỗi HTTP 406 hoặc HTTP 429 sau 20 lượt gọi. |
| **Field Quarantine Defense** | Kiểm tra các trường bị lỗi `CONCENTRATED_WEIGHT` ở vòng lặp $N$. | 0% trường bị cách ly xuất hiện trong prompt ở vòng lặp $N+1$. |
| **AST Derivative Protection** | Kiểm thử AST với 50 biểu thức có `ts_zscore(*_derivative, ...)`. | 100% bị chặn hoặc cảnh báo tại `ASTValidator`. |
| **Alpha Inversion Rate** | Kiểm tra các candidate có Sharpe <= -0.75 và độ phủ > 500 cổ phiếu. | 100% sinh biến thể đảo dấu `multiply(-1.0, expr)` trong hàng đợi kế tiếp. |

---

## VI. MA TRẬN QUẢN TRỊ RỦI RO (RISK MATRIX)

| Rủi ro kỹ thuật | Mức độ | Khả năng | Biện pháp giảm thiểu phòng ngừa |
| :--- | :---: | :---: | :--- |
| **1. Trùng lặp vô hạn do đảo ngược liên tục (Inversion Ping-Pong):** Alpha âm bị đảo thành dương, nếu âm lại bị đảo tiếp. | CAO | THẤP | Kiểm tra nghiêm ngặt `lineage`: Nếu chuỗi lineage đã chứa `"inverted_variant"`, tuyệt đối không kích hoạt gate đảo ngược lần thứ 2. |
| **2. Cạn kiệt bài báo trên arXiv do dynamic offset quá lớn:** Offset vượt quá tổng số bài báo trả về của query (`start > 100`). | TRUNG BÌNH | THẤP | Giới hạn trần cho dynamic offset bằng phép toán modulo an toàn: `offset % 60`. |
| **3. Cách ly nhầm các trường nền tảng quan trọng (Over-Quarantine):** Một trường tốt bị lỗi do toán tử bên ngoài nhưng vẫn bị đưa vào diện cách ly. | TRUNG BÌNH | TRUNG BÌNH | Chỉ cách ly trường khi kiểm tra thất bại do lỗi cấu trúc trọng số (`CONCENTRATED_WEIGHT`) gắn liền với phương sai của trường đó; giới hạn phạm vi cách ly trong nội bộ một run (`run_id`), giải phóng khi khởi động run mới. |
| **4. Lỗi bất tương thích cú pháp FASTEXPR khi đảo dấu:** Biểu thức phức tạp khi bọc `multiply(-1.0, ...)` bị lỗi thứ tự ưu tiên toán tử. | THẤP | THẤP | Luôn chuyển biểu thức qua `compiler.validate()` và chuẩn hóa AST trước khi chấp thuận đưa vào `candidate_queue`. |

---

## VII. ĐIỀU KIỆN ROLLBACK VÀ ĐIỂM DỪNG AN TOÀN (ROLLBACK & STOP CONDITIONS)

### 1. Điểm Dừng Khẩn cấp (Emergency Stop Conditions)
Dừng ngay lập tức quá trình thực thi autonomous loop và tạo báo cáo sự cố nếu:
- Phát hiện bất kỳ lỗi hồi quy nào khiến tỷ lệ vượt qua AST rơi xuống dưới 50%.
- Tỷ lệ lỗi mạng khi kết nối arXiv hoặc FRED vượt quá 30% tổng số request.
- Cơ chế đảo ngược alpha tạo ra biểu thức không hợp lệ gây lỗi cú pháp tại nền tảng WorldQuant Brain.

### 2. Kế hoạch Rollback (Rollback Runbook)
Nếu các thay đổi gây mất ổn định:
1. Hoàn nguyên mã nguồn nhánh thực thi về commit ổn định trước đó:  
   `git checkout <stable-commit-hash> -- src/ tests/`
2. Kiểm tra tính toàn vẹn của cơ sở dữ liệu SQLite:  
   `uv run python main.py doctor`
3. Chạy lại bộ kiểm thử hồi quy để xác nhận hệ thống trở về trạng thái xanh sạch:  
   `uv run pytest tests/unit -m "not slow" -q`
