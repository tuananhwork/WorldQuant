# Thiết kế Kỹ thuật: Nâng cấp Research Ingestion Engine, Resilient Crawler & Point-in-Time SEC Parser

- **Trạng thái:** PROPOSED
- **Ngày cập nhật:** 2026-09-10
- **Mục tiêu:** Khắc phục toàn diện các lỗi kiến trúc, xung đột logic, suy thoái chất lượng bằng chứng và nguy cơ lookahead bias trong pipeline Research Ingestion phát hiện từ kiểm toán Langfuse trace `03a9d854f2f467798f8ba9f592e7e703`.
- **Tài liệu tham chiếu:**
  - `docs/dev_rules/AI_DOCUMENT_RULES.md`
  - `docs/dev_rules/LLM_PROMPT_RULES.md`
  - `docs/dev_rules/CLAUDE.md`
  - `src/brain_research/agents/research_agent.py`
  - `src/brain_research/application/research.py`
  - `src/brain_research/application/thematic_research.py`
  - Trace kiểm toán: `.local/trace_03a9d854f2f467798f8ba9f592e7e703.json`
- **Giả định (Assumptions):**
  - Môi trường chạy cho phép đọc/ghi cache cục bộ tại thư mục `.local/cache/research/` hoặc bảng SQLite cache.
  - API bên ngoài (`export.arxiv.org`, `fred.stlouisfed.org`, `data.sec.gov`) có thể gặp độ trễ cao, rate-limit bất thường hoặc tạm thời không khả dụng trong các đợt chạy tự động.
  - Các LLM sinh giả thuyết (`HypothesisFormulation`) đạt hiệu năng cao nhất khi nhận bằng chứng phân phối chéo (`cross-sectional`) thay vì dữ liệu tuyệt đối của một cổ phiếu riêng lẻ.
- **Câu hỏi mở (Open Questions):**
  - Có nên mở rộng thêm các nguồn metadata học thuật dự phòng (như Semantic Scholar API hoặc OpenAlex) khi arXiv hoàn toàn mất kết nối quá 3 lần liên tiếp?
- **Tác giả / Subagent:** Subagent 2 (Research Engine Audit & Ingestion Architecture Specialist)
- **Lịch sử thay đổi (Changelog):**
  - 2026-09-10: Khởi tạo tài liệu đặc tả kỹ thuật nâng cấp Research Ingestion, Crawler Resilience và Point-in-Time Parser sau kiểm toán trace `03a9d854f2f467798f8ba9f592e7e703`.

---

## 1. Bằng chứng Kiểm toán Thực tế (Verified Facts từ Trace `03a9d854f2f467798f8ba9f592e7e703`)

Dựa trên việc đọc và phân tích 93 observations trong file trace `.local/trace_03a9d854f2f467798f8ba9f592e7e703.json`, các sự thật kỹ thuật sau đã được xác minh độc lập:

1. **Lỗi Timeout arXiv và Rớt nguồn Học thuật:**
   - Tại Iteration 2, span `research:fetch_source` (ID: `2ed6603f61832a95`) gửi truy vấn tới `https://export.arxiv.org/api/query?search_query=cat:q-fin.PM+AND+(profitability+OR+%22capital+expenditure%22+OR+roic)&start=3&max_results=3&sortBy=submittedDate&sortOrder=descending` bị nghẽn mạng trong **21.247 giây** và trả về `null` (lỗi fetch timeout).
2. **Nâng hạng Chất lượng Bằng chứng Giả mạo (`evidence_quality` Elevation Bug):**
   - Khi nguồn arXiv bị rớt, `ResearchAgent.build_packet` bỏ qua nguồn này và chỉ còn lại 2 nguồn: FRED T10Y2Y (`official-macro`) và SEC Microsoft Revenues (`official-filing`).
   - Hàm đánh giá chất lượng áp dụng `all(a.tier.startswith(("worldquant-", "official-")) for a in artifacts)`, biến `evidence_quality` thành `AUTHORITATIVE` (ID: `0c9801d436178fe2`), trong khi nguồn học thuật quan trọng nhất đã bị mất hoàn toàn.
3. **Hardcode CIK Doanh nghiệp Đơn lẻ Gây Nhiễu Giả thuyết Chéo:**
   - File `thematic_research.py` (dòng 50-53) hardcode cố định CIK của Microsoft (`0000789019`) và Apple (`0000320193`).
   - Prompt gửi sang LLM (ID: `8dcc462895e5fee3`) nhận dòng dữ liệu: `- [SEC EDGAR Fundamental Filings] Entity: MICROSOFT CORPORATION | Metric: Revenues | Recent Value: 19,953,000,000 USD`. Điều này khiến LLM sinh giả thuyết gượng ép cho vũ trụ `TOP500` dựa trên doanh thu của riêng Microsoft.
4. **Bất đồng bộ Ngữ cảnh Đầu vào - Đầu ra (Semantic Pipeline Disconnect):**
   - Theme được chọn ở Iteration 2 là `FactorTheme.QUALITY_PROFITABILITY`, nhưng User Prompt tiêm vào `llm:HypothesisFormulation` lại chứa `Recommended Exploration Theme: ANALYST_CONSENSUS` và từ khóa `est_eps, target_price`.
5. **Rủi ro Lookahead Date của SEC Filings:**
   - Hàm `parse_sec_facts` không trích xuất ngày nộp báo cáo (`filed` date) từ JSON mà chỉ lấy năm tài chính (`fy`). Do đó `pub_date` bị `None` và `as_of` bị gán thành `retrieved_at` (thời điểm bot crawl), vi phạm nguyên tắc ngăn chặn lookahead.

---

## 2. Phân định Facts, Assumptions, Proposals, Decisions

- **Verified Facts:**
  - Hệ thống hiện tại không có cache cục bộ cho arXiv, dễ bị lỗi timeout 20s+ do rate-limit.
  - Logic tính `evidence_quality` hiện tại có bug phân loại sai khi một nguồn trong bộ đa nguồn bị rơi rụng.
  - Dữ liệu SEC đang lấy mẫu đơn lẻ (1 mã cổ phiếu) cho toàn bộ chủ đề fundamental.
- **Assumptions:**
  - Các bài báo học thuật trên arXiv cho các chuyên ngành `q-fin.PM`, `q-fin.TR`, `q-fin.RM` không thay đổi nội dung trong vòng 24–48h, hoàn toàn an toàn khi lưu cache.
  - Dữ liệu SEC EDGAR Company Concept JSON chứa mảng `filed` dạng `YYYY-MM-DD` có thể phân tích chính xác làm Point-in-Time timestamp.
- **Proposals:**
  - Xây dựng module `ResilientSourceCollector` tích hợp SQLite/File Cache với cơ chế Backoff Retry (3 lần: 1s, 2s, 4s).
  - Định nghĩa lại `EvidenceQuality` State Machine: Nếu có nguồn chỉ định bị fail, tối đa chỉ được gán `PARTIAL_CITED` hoặc `DEGRADED`.
  - Thay thế `THEME_SEC_CONCEPTS` bằng cơ chế tổng hợp phân tích tỷ số tài chính (Cross-sectional Financial Accounting Metamodels) hoặc lược bỏ SEC single-stock facts khi nghiên cứu vũ trụ `TOP500`.
- **Decisions:**
  - Giữ nguyên kiến trúc phân tầng LangGraph Supervisor và Domain Models hiện có.
  - Nâng cấp triệt để tầng Ingestion/Parsing trong `src/brain_research/application/research.py` và `src/brain_research/application/thematic_research.py`.

---

## 3. Phạm vi (Scope)

### Trong phạm vi (In-Scope):
1. **Sửa đổi Thuật toán Đánh giá `evidence_quality`**:
   - Ghi nhận đầy đủ danh sách nguồn được yêu cầu (`requested_sources`) vs nguồn fetch thành công (`fetched_artifacts`).
   - Hạ cấp chất lượng chứng cứ nếu thiếu nguồn học thuật chủ chốt hoặc tỷ lệ fetch thành công < 100%.
2. **Xây dựng Resilient Fetching & Cache Layer**:
   - Cache các phản hồi HTTP GET từ arXiv, FRED và SEC vào `.local/cache/research/` (dạng hash key SHA-256 kèm metadata TTL).
   - Thiết lập cơ chế retry với Exponential Backoff khi gặp mã lỗi HTTP 429, 500, 502, 503, 504 hoặc Timeout.
3. **Loại bỏ Single-Company CIK Hardcoding & Tinh chỉnh Prompt**:
   - Xóa bỏ danh mục tĩnh `THEME_SEC_CONCEPTS` chứa Apple/Microsoft CIK.
   - Định hướng bằng chứng Fundamental dưới dạng các nguyên lý kế toán chéo (`Cross-sectional Accounting Mechanics`: Accruals Anomaly, Asset Turnover Decoupling, Operating Leverage Persistence).
4. **Trích xuất Point-in-Time Timestamp cho Dữ liệu Báo cáo Tài chính**:
   - Đọc trường `filed` hoặc `acceptanceDateTime` từ SEC Concept JSON để gán chính xác `publication_date`.
   - Bắt buộc kiểm tra `pub_date <= retrieved_at`, cấm dùng `retrieved_at` làm `publication_date` cho dữ liệu lịch sử.
5. **Đồng bộ hóa Ngữ cảnh Pipeline (Theme Coherence)**:
   - Đảm bảo `FactorTheme` điều phối nhất quán: Theme -> arXiv Query -> Vĩ mô/Ngành -> Gợi ý Theme trong Prompt -> Bộ lọc Catalog Keywords.

### Ngoài phạm vi (Out-of-Scope):
- Thay đổi cấu trúc AST Parser hoặc bộ sinh mã FASTEXPR.
- Thay đổi logic mô phỏng headless browser hoặc adapter kết nối sàn WorldQuant.

---

## 4. Thiết kế Kỹ thuật Chi tiết (Detailed Technical Specifications)

### 4.1. Resilient Source Fetching & Cache Engine

```
+-------------------------------------------------------------------------+
|                         ResilientSourceCollector                        |
|                                                                         |
|  [Incoming SourceSpec]                                                  |
|          |                                                              |
|          v                                                              |
|  +-------------------+        Hit (Age < TTL)    +-------------------+  |
|  | Check Local Cache | ------------------------> | Return Cached Art |  |
|  +-------------------+                           +-------------------+  |
|          | Miss / Expired                                               |
|          v                                                              |
|  +-------------------+        HTTP 200 OK        +-------------------+  |
|  | httpx with Retry  | ------------------------> | Save to Cache     |  |
|  | Backoff (1s,2s,4s)|                           | & Return Artifact |  |
|  +-------------------+                           +-------------------+  |
|          | Timeout / Error 3x                                           |
|          v                                                              |
|  +-------------------------------------------------------------------+  |
|  | Log Warning & Mark Fetch Status = FAILED                          |  |
|  +-------------------------------------------------------------------+  |
+-------------------------------------------------------------------------+
```

- **Cấu hình Cache:**
  - Vị trí: `.local/cache/research_sources.sqlite` hoặc file JSON theo cấu trúc băm sha256.
  - Schema Cache:
    ```sql
    CREATE TABLE IF NOT EXISTS source_cache (
        uri_hash TEXT PRIMARY KEY,
        uri TEXT NOT NULL,
        content_type TEXT NOT NULL,
        byte_size INTEGER NOT NULL,
        content_bytes BLOB NOT NULL,
        fetched_at TIMESTAMP NOT NULL,
        ttl_seconds INTEGER NOT NULL DEFAULT 86400
    );
    ```
  - TTL mặc định:
    - arXiv Atom API: 86,400 giây (24 giờ).
    - FRED Macro CSV: 43,200 giây (12 giờ).
    - SEC EDGAR XBRL: 604,800 giây (7 ngày).

- **Cấu hình Retry:**
  - Số lần thử lại tối đa (`max_retries`): 3 lần.
  - Hệ số chờ (`backoff_factor`): 1.0 giây (khoảng dừng: 1s -> 2s -> 4s).
  - Timeout từng request: 12.0 giây.

### 4.2. Logic Phân loại Chất lượng Chứng cứ (`EvidenceQuality` State Machine)

Xây dựng logic phân hạng chặt chẽ trong `ResearchPacketBuilder.build`:

```python
def _evaluate_evidence_quality(
    total_requested: int,
    artifacts: list[SourceArtifact],
    has_academic_source: bool,
    academic_success: bool,
) -> tuple[EvidenceQuality, str | None]:
    """Calculate deterministic evidence quality based on retrieval completeness."""
    if not artifacts:
        return EvidenceQuality.SYNTHETIC_FALLBACK, "No sources retrieved; fallback scaffold used"
    
    if any(a.evidence_quality == EvidenceQuality.SYNTHETIC_FALLBACK for a in artifacts):
        return EvidenceQuality.SYNTHETIC_FALLBACK, "Synthetic fallback artifact present"
        
    # If academic sources were targeted but failed completely
    if has_academic_source and not academic_success:
        return EvidenceQuality.DEGRADED, "Primary academic research source failed to fetch; research packet is degraded"
        
    # If some requested sources were lost
    if len(artifacts) < total_requested:
        return EvidenceQuality.PARTIAL_CITED, f"Partial retrieval ({len(artifacts)}/{total_requested} sources succeeded)"
        
    # Full authoritative: 100% official/worldquant sources succeeded
    if all(a.tier.startswith(("worldquant-", "official-")) for a in artifacts):
        return EvidenceQuality.AUTHORITATIVE, None
        
    # Full cited: all targeted academic & official sources succeeded
    return EvidenceQuality.CITED, None
```

### 4.3. Loại bỏ Single-Company SEC CIK và Thay bằng Phân tích Fundamental Tổng quát

- **Xóa bỏ hoàn toàn**: `THEME_SEC_CONCEPTS` và các lượt crawl tới `https://data.sec.gov/api/xbrl/companyconcept/CIK0000.../...`.
- **Thay thế**:
  - Khi theme thuộc nhóm Fundamental (`FactorTheme.FUNDAMENTAL_VALUATION` hoặc `FactorTheme.QUALITY_PROFITABILITY`), hệ thống tập trung truy vấn các bài báo học thuật chuyên sâu về dị biệt định giá và chất lượng lợi nhuận trên arXiv:
    - `FactorTheme.FUNDAMENTAL_VALUATION`: `cat:q-fin.PM AND ("book to market" OR "earnings yield" OR "free cash flow yield" OR "enterprise value")`
    - `FactorTheme.QUALITY_PROFITABILITY`: `cat:q-fin.PM AND ("accruals anomaly" OR "operating leverage" OR "capital expenditure" OR "gross profitability")`
  - Kết hợp với dữ liệu vĩ mô FRED phù hợp với bối cảnh tài chính (ví dụ: `FEDFUNDS` - Lãi suất điều hành, `CPILFESL` - Lạm phát lõi, `BAMLC0A0CM` - US Corporate BBB Spread).

### 4.4. Trích xuất Point-in-Time Timestamp từ SEC Data (nếu có sử dụng)

- Khi phân tích dữ liệu SEC EDGAR, parser bắt buộc phải trích xuất mảng `filed` hoặc `acceptanceDateTime`:
  ```python
  # Trích xuất filed date
  filed_str = u.get("filed") or u.get("acceptanceDateTime", "")[:10]
  if filed_str:
      pub_date = datetime.strptime(filed_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
  else:
      raise LeakagePolicyError("Missing Point-in-Time filing date in SEC filing artifact")
  ```
- Nghiêm cấm gán `pub_date = artifact.retrieved_at` cho dữ liệu báo cáo tài chính.

### 4.5. Đảm bảo Tính Đồng nhất Ngữ cảnh (Theme Pipeline Coherence)

Trong `AutonomousRunService._run_once`:
1. `selected_theme` được chọn qua `ThemeSelector`.
2. Truyền `selected_theme` nhất quán vào:
   - `build_thematic_sources(theme=selected_theme, ...)`
   - `ResearchPacketBuilder.build(..., theme=selected_theme)`
   - `HypothesisAgent.generate_hypothesis(..., theme=selected_theme)`
3. Ràng buộc trường `Recommended Exploration Theme` và danh sách `Suggested Target Categories/Keywords` trong prompt phải bắt nguồn trực tiếp từ `selected_theme`.

---

## 5. Hợp đồng Kỹ thuật & Data Models (Contracts & Schemas)

### Cập nhật Enum `EvidenceQuality` trong `src/brain_research/domain/research.py`:

```python
class EvidenceQuality(str, Enum):
    AUTHORITATIVE = "authoritative"   # 100% official/verified sources succeeded
    CITED = "cited"                   # All academic & macro sources succeeded
    PARTIAL_CITED = "partial_cited"   # Minor non-critical sources dropped
    DEGRADED = "degraded"             # Primary academic source failed
    SYNTHETIC_FALLBACK = "synthetic_fallback" # Synthetic exploration scaffold
```

### Cập nhật Schema `ResearchPacket`:

```python
class ResearchPacket(BaseModel):
    packet_id: str
    source_manifest: list[str]
    requested_sources_count: int
    successful_sources_count: int
    artifact_refs: list[str] = Field(default_factory=list)
    claims: list[ResearchClaim] = Field(default_factory=list)
    hypothesis: str
    evidence_quality: EvidenceQuality
    fallback_reason: str | None = None
    theme: FactorTheme | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
```

---

## 6. Tiêu chí Nghiệm thu (Acceptance Criteria)

1. **Khắc phục Triệt để Bug Phân loại Chất lượng Chứng cứ**:
   - Khi nguồn arXiv bị lỗi (mock timeout/network failure), `ResearchPacket.evidence_quality` được đánh dấu chính xác là `DEGRADED` hoặc `PARTIAL_CITED`, **tuyệt đối không được là `AUTHORITATIVE`**.
2. **Cơ chế Cache & Retry Hoạt động Ổn định**:
   - Gọi cùng một URL trong thời gian còn hiệu lực TTL (< 24h) không phát sinh HTTP request mới ra ngoài internet, trả về dữ liệu tức thì (< 5ms).
   - Khi server trả về HTTP 429 hoặc 503, hàm thực hiện đúng 3 lần retry theo exponential backoff trước khi fail.
3. **100% Loại bỏ Single-Company Hardcoded CIK**:
   - Không còn bất kỳ CIK tĩnh nào của Microsoft/Apple trong code hay trong User Prompt gửi tới LLM.
4. **Không có Lookahead Date Fallback**:
   - Báo cáo tài chính hoặc dữ liệu chuỗi thời gian có ngày `as_of` / `published_at` phản ánh đúng thời điểm công bố lịch sử (`<= retrieved_at`).
5. **Đồng nhất Theme 100% trong Trace**:
   - Kiểm tra trace Langfuse: `selected_theme` của node `research_manager` trùng khớp 100% với chủ đề gợi ý trong `llm:HypothesisFormulation` và danh mục truy xuất trong catalog.
6. **Pass Toàn bộ Kiểm thử Hệ thống**:
   - `uv run pytest tests/unit/test_research.py tests/unit/test_thematic_research.py -q`
   - `uv run ruff check src tests main.py`
   - `uv run mypy src/brain_research main.py`

---

## 7. Rủi ro & Kế hoạch Rollback (Risks & Rollback Plan)

### Rủi ro Kỹ thuật:
- **Rủi ro 1: Cache phình to dung lượng ổ đĩa**:
  - *Biện pháp*: Giới hạn kích thước tối đa của mỗi entry (<= 2MB) và thiết lập cơ chế tự động dọn dẹp (auto-purge entries quá hạn TTL).
- **Rủi ro 2: arXiv thay đổi cấu trúc URL hoặc tham số truy vấn**:
  - *Biện pháp*: Giữ hàm `_clean_query_string` chuẩn hóa URL encoding (`quote_plus(safe=":+()")`) đã được xác minh tương thích.

### Điều kiện Dừng & Kế hoạch Rollback (Rollback / Stop Conditions):
- Nếu tỷ lệ lỗi fetch tăng bất thường (> 50%) sau khi kích hoạt cache/retry, lập tức vô hiệu hóa cờ cache `RESEARCH_CACHE_ENABLED=false` để chuyển về chế độ direct fetch.
- Khôi phục phiên bản trước qua Git commit nếu các unit test liên quan đến `ResearchPacket` hoặc `EvidenceQuality` không tương thích ngược với dữ liệu memory cũ.
