# Đặc tả Kỹ thuật: Hệ thống Thu thập Nghiên cứu Tinh gọn & Giả thuyết Kinh tế (Lean Research & Economic Hypothesis Pipeline Spec)

- **Trạng thái**: Draft / Sẵn sàng Triển khai
- **Ngày cập nhật**: 2026-09-07
- **Mục tiêu**: Tái cấu trúc toàn diện tầng Research Agent và Thematic Research sang kiến trúc tinh gọn (Lean Research). Loại bỏ hoàn toàn việc cào PDF, bóc tách nhị phân và regex trích xuất công thức toán FASTEXPR bất khả thi; chuyển dịch trọng tâm sang việc thu thập và chuẩn hóa 4 thành phần giả thuyết kinh tế định lượng (Anomaly Name, Economic Mechanism, Expected Direction, Horizon) từ arXiv Atom API và FRED Macro Series; gỡ bỏ nút thắt timeout hardcode 3.0s; chuẩn hóa danh sách `RESEARCH_ALLOWED_HOSTS` trong cấu hình và file `.env`.
- **Tác giả / Agent**: Agent 1 (Audit & Probe Lead)
- **Tài liệu tham chiếu**:
  - `docs/decisions/worldquant-brain-lean-research-and-hypothesis-pipeline.md`
  - `docs/plans/worldquant-brain-lean-research-and-hypothesis-pipeline.md`
  - `docs/specs/worldquant-brain-alpha-data-model.md`
  - `docs/specs/worldquant-brain-prompt-context-compiler-refactor.md`
  - `src/brain_research/config.py`
  - `src/brain_research/domain/models.py`
  - `src/brain_research/application/research.py`
  - `src/brain_research/application/thematic_research.py`
  - `src/brain_research/agents/research_agent.py`

---

## 1. Bối cảnh & Vấn đề Kỹ thuật Hiện tại (Current State Issues)

Qua kết quả audit và probe thực tế tại tầng Research Task:
1. **Ảo tưởng trích xuất công thức toán từ Paper (`formula_patterns` rỗng hoặc rác nhị phân):**
   - Code hiện tại tại `src/brain_research/application/thematic_research.py:280-286` và `src/brain_research/application/research.py:355-379` dùng regex để tìm các hàm FastExpr của BRAIN (`ts_`, `group_`, `rank`) trên tiêu đề và abstract bài báo học thuật.
   - Các bài báo học thuật viết bằng văn xuôi tiếng Anh và ký hiệu toán học LaTeX, không bao giờ chứa mã lệnh FASTEXPR rời rạc của WorldQuant. Do đó, 100% các lần chạy `extract_thematic_evidence` đều trả về tập hợp công thức rỗng (`formula_patterns = []`).
   - Nguy hiểm hơn, khi nhận đường link PDF nhị phân (`.pdf`), code giải mã nhị phân thành UTF-8 thô (`errors="replace"`), dẫn đến regex trích xuất ra hàng chục chuỗi byte rác như `i(D\x7f\\RvP$-0)`, làm ô nhiễm prompt LLM.
2. **Nghẽn mạng do Timeout ngặt nghèo hardcode 3.0s:**
   - Tại `src/brain_research/application/research.py:63`, timeout bị ép trần `min(3.0, self.settings.source_timeout_seconds)`.
   - Kết quả probe thực tế cho thấy arXiv API thường phản hồi từ 2.5s đến 4.0s. Việc ép trần 3.0s khiến các truy vấn arXiv thường xuyên vấp lỗi `Read operation timed out` và rơi vào `SYNTHETIC_FALLBACK` giả tạo.
3. **Xung đột Allowlist giữa Cấu hình mặc định và file `.env`:**
   - `config.py` khai báo 35 hosts mặc định (có cả `quantpedia.com`, `quantconnect.com`, `alpha-architect.com`).
   - File `.env` ghi đè cứng chỉ còn 18 hosts, khiến các domain quant bên ngoài bị chặn ngay lập tức với lỗi `SourcePolicyError: source host is not allowlisted`.
4. **Các nguồn học thuật bên ngoài arXiv là placeholder:**
   - SSRN bị Cloudflare/WAF chặn 403 Forbidden 100%. NBER, World Bank, OECD chỉ tải HTML trang chủ không có parser. SEC EDGAR chỉ hardcode 2 công ty Apple và Microsoft với duy nhất 1 số liệu doanh thu, hoàn toàn không có giá trị cho mô hình cross-sectional.
5. **Cắt cụt thông tin bài báo tại Context Compiler:**
   - `src/brain_research/application/context_compiler.py:135-140` cắt cứng empirical claim ở mức 300-350 ký tự, khiến tiêu đề bài báo bị cắt cụt giữa chừng và abstract bài báo bị xóa sạch trước khi đưa vào LLM.

---

## 2. Phạm vi & Nguyên tắc Cốt lõi (Core Principles & Scope)

### 2.1. Nguyên tắc "Lean Research": Bàn giao Cơ chế Kinh tế, không bàn giao Công thức
- **Ý tưởng & Cơ chế (WHY) thuộc về Paper:** Paper học thuật và chuỗi dữ liệu vĩ mô cung cấp hiện tượng bất thường thị trường (market anomaly), động lực hành vi, và cơ chế định giá sai.
- **Công thức (HOW) thuộc về LLM + Brain Catalog:** LLM đóng vai trò kiến trúc sư định lượng (Quantitative Architect), sử dụng cơ chế kinh tế làm đề bài để tự do kết hợp 4,367 trường dữ liệu và các toán tử hợp lệ của WorldQuant BRAIN thành biểu thức FASTEXPR.

### 2.2. Phạm vi Thay đổi (In-Scope)
1. **Loại bỏ hoàn toàn Scraping PDF & Regex FASTEXPR:**
   - Xóa bỏ logic giải mã UTF-8 file nhị phân PDF.
   - Xóa bỏ regex bóc tách hàm BRAIN (`ts_`, `group_`) trên văn bản tóm tắt bài báo.
   - Bãi bỏ trường `formula_patterns` hoặc đặt mặc định deprecated.
2. **Chuẩn hóa Bộ Thu thập API Học thuật Tinh gọn (Lean API Ingestion):**
   - Chỉ thu thập siêu dữ liệu có cấu trúc từ API:
     - **arXiv Atom API:** Đọc title, abstract, published date qua giao thức HTTPS trực tiếp (loại bỏ redirect HTTP 301).
     - **FRED CSV API:** Lấy chỉ số vĩ mô và phân loại chế độ thị trường (market regime).
   - Loại bỏ các nguồn placeholder gây lỗi (SSRN 403, NBER homepage HTML, SEC single-stock).
3. **Cấu trúc lại Dữ liệu Giả thuyết Bàn giao (`ResearchHypothesisContract`):**
   - Trích xuất 4 thành phần kinh tế chuẩn mực:
     1. `anomaly_name`: Tên định danh dị thường giá.
     2. `economic_mechanism`: Cơ chế kinh tế/hành vi chi tiết (2-3 câu súc tích).
     3. `expected_direction`: Chiều tác động giả thuyết (`LONG`, `SHORT`, `MEAN_REVERTING`, `MOMENTUM`).
     4. `horizon`: Khung thời gian hiệu lực (`INTRADAY`, `SHORT_TERM`, `MEDIUM_TERM`, `LONG_TERM`).
4. **Sửa đổi Cơ chế Mạng & Timeout:**
   - Gỡ bỏ `min(3.0, ...)`, sử dụng trực tiếp `self.settings.source_timeout_seconds` (mặc định 15.0s - 30.0s).
   - Đồng bộ hóa danh sách `RESEARCH_ALLOWED_HOSTS` giữa `config.py` và `.env`.
5. **Nâng cấp Context Compiler:**
   - Định dạng khối `STRUCTURED RESEARCH INSIGHT` nguyên vẹn 4 thành phần kinh tế, không cắt cụt tiêu đề hay xóa abstract.

---

## 3. Đặc tả Chi tiết các Hợp đồng Dữ liệu & Module (Detailed Specs)

### 3.1. Hợp đồng Giả thuyết Nghiên cứu (`src/brain_research/domain/models.py`)

Bổ sung mô hình dữ liệu cấu trúc hóa cho giả thuyết nghiên cứu bàn giao giữa Research Agent và Alpha Agent:

```python
class ResearchHypothesisPayload(StrictModel):
    """Cấu trúc giả thuyết kinh tế chuẩn hóa bàn giao cho Alpha Generation."""
    
    anomaly_name: str = Field(
        min_length=3,
        max_length=256,
        description="Tên định danh hiện tượng dị thường thị trường hoặc chủ đề nghiên cứu."
    )
    economic_mechanism: str = Field(
        min_length=10,
        max_length=2048,
        description="Giải thích bản chất kinh tế, lý do cấu trúc vi mô hoặc hành vi nhà đầu tư gây ra dị thường."
    )
    expected_direction: ExpectedDirection = Field(
        default=ExpectedDirection.POSITIVE,
        description="Chiều tác động kỳ vọng của tín hiệu alpha đối với lợi suất tương lai."
    )
    horizon: Horizon = Field(
        description="Khung thời gian nắm giữ và phân rã tín hiệu phù hợp với cơ chế kinh tế."
    )
    target_proxies: list[str] = Field(
        default_factory=list,
        max_length=16,
        description="Các khái niệm tài chính cần đo lường (ví dụ: liquidity_shock, earnings_surprise, order_imbalance)."
    )
    source_citation: str = Field(
        max_length=512,
        description="Nguồn trích dẫn học thuật (arXiv ID, Paper Title, Year)."
    )
```

Trong `ResearchPacket`:
- Giữ nguyên tính tương thích ngược, nhưng ưu tiên đưa `hypothesis_payload: ResearchHypothesisPayload | None = None` vào contract.
- Thuộc tính `formula_patterns: list[str]` được giữ lại nhưng mặc định là rỗng (`[]`) và không còn ép LLM học theo pattern này.

---

### 3.2. Cải tiến Bộ Thu thập Mạng (`src/brain_research/application/research.py`)

#### A. Sửa đổi Timeout
Xóa bỏ `min(3.0, self.settings.source_timeout_seconds)`:
```python
# TRƯỚC (LỖI)
timeout=min(3.0, self.settings.source_timeout_seconds),

# SAU (CHUẨN)
timeout=float(self.settings.source_timeout_seconds),
```

#### B. Chặn Content-Type Nhị phân / PDF
Nếu phản hồi từ máy chủ có `Content-Type` là `application/pdf` hoặc `application/octet-stream`, hệ thống lập tức từ chối hoặc trả về cảnh báo, không bao giờ chạy `content.decode("utf-8")`:
```python
content_type = response.headers.get("content-type", "").lower()
if "pdf" in content_type or "octet-stream" in content_type:
    raise SourcePolicyError(f"Binary content types (PDF/octet-stream) are unsupported: {source.uri}")
```

#### C. Loại bỏ Regex Bóc tách FASTEXPR Rác
- Deprecate hoặc đơn giản hóa `_extract_formula_patterns(text: str) -> set[str]` để không quét lung tung trên văn bản tự do, trả về `set()` nếu không có cấu trúc toán học tường minh.

---

### 3.3. Tái cấu trúc Thematic Research (`src/brain_research/application/thematic_research.py`)

#### A. Chuẩn hóa Endpoint arXiv sang HTTPS
```python
# TRƯỚC (HTTP 301)
arxiv_url = f"http://export.arxiv.org/api/query?search_query={...}"

# SAU (HTTPS TRỰC TIẾP)
arxiv_url = f"https://export.arxiv.org/api/query?search_query={...}"
```

#### B. Trích xuất Semantic Mechanism từ Abstract
Khi phân tích Atom XML của arXiv:
1. Đọc toàn bộ `summary` sạch sẽ (loại bỏ xuống dòng, khoảng trắng thừa).
2. Trích xuất cơ chế kinh tế (`economic_mechanism`) bằng cách chọn các câu trọng tâm trong abstract chứa từ khóa (`we find that`, `results indicate`, `predicts`, `anomaly`, `premium`, `evidence`).
3. Xác định `expected_direction`:
   - Nếu chứa từ khóa `reversal`, `mean-reverting`, `contrarian`, `overreaction` -> `ExpectedDirection.NEGATIVE`.
   - Mặc định là `ExpectedDirection.POSITIVE` (momentum, drift, profitability, quality).
4. Xác định `horizon`:
   - Nếu từ khóa `intraday`, `high-frequency`, `microstructure`, `order flow` -> Horizon(value="1", unit="DAYS") hoặc ngắn.
   - Nếu từ khóa `quarterly`, `earnings`, `fundamental`, `macro` -> Horizon(value="20", unit="DAYS") đến 60 ngày.

#### C. Tinh giản Nguồn Dữ liệu
- Loại bỏ hoàn toàn `THEME_SEC_CONCEPTS` (hardcode Apple/Microsoft 1 số liệu).
- Tập trung vào 2 nguồn chất lượng cao hoạt động ổn định 100%:
  1. **arXiv Atom API (HTTPS):** Cung cấp bài báo học thuật mới nhất và cơ chế dị thường giá.
  2. **FRED Macro Series:** Cung cấp thông tin chế độ thị trường vĩ mô (`T10Y2Y`, `VIXCLS`, `FEDFUNDS`).

---

### 3.4. Chuẩn hóa Cấu hình và Môi trường (`config.py` & `.env`)

#### A. Cập nhật `src/brain_research/config.py`
- Đặt mặc định `source_timeout_seconds: float = 15.0`.
- Làm gọn `research_allowed_hosts` chỉ chứa các host thực sự phục vụ API:
  ```python
  research_allowed_hosts: list[str] = Field(
      default_factory=lambda: [
          "platform.worldquantbrain.com",
          "worldquantbrain.com",
          "export.arxiv.org",
          "arxiv.org",
          "fred.stlouisfed.org",
          "api.stlouisfed.org",
      ]
  )
  ```

#### B. Cập nhật file `.env`
Đồng bộ `RESEARCH_ALLOWED_HOSTS` trong `.env` để không vô hiệu hóa các domain cấu hình trong code:
```env
RESEARCH_ALLOWED_HOSTS=["platform.worldquantbrain.com","worldquantbrain.com","export.arxiv.org","arxiv.org","fred.stlouisfed.org","api.stlouisfed.org"]
SOURCE_TIMEOUT_SECONDS=15.0
```

---

### 3.5. Nâng cấp Compiler Ngữ cảnh (`src/brain_research/application/context_compiler.py`)

Cập nhật hàm `compress_research_evidence(packet: ResearchPacket) -> str`:
- Thay vì lấy 180 ký tự đầu tiên của tiêu đề bài báo rồi cắt cụt, trích xuất cấu trúc mạch lạc:
```text
STRUCTURED RESEARCH INSIGHT:
- Market Anomaly: <anomaly_name>
- Economic Mechanism: <economic_mechanism>
- Expected Direction: <POSITIVE / NEGATIVE / MEAN_REVERTING>
- Investment Horizon: <horizon>
- Target Proxy Concepts: <comma-separated target proxies>
- Macro Regime Context: <FRED regime insight if available>
```
- Toàn bộ khối ngữ cảnh này có độ dài từ 250 đến 500 ký tự, mang đầy đủ ý nghĩa kinh tế và hướng dẫn tư duy cho LLM, hoàn toàn sạch bóng các dòng chữ điều hướng web hay ký tự nhị phân lỗi.

---

## 4. Tiêu chí Chấp nhận (Acceptance Criteria)

1. **Không còn PDF Scraping & Không lỗi Binary:**
   - Mọi nỗ lực tải URL `.pdf` hoặc `application/pdf` đều được từ chối an toàn với `SourcePolicyError` rõ ràng, không bao giờ sinh ra pattern rác nhị phân.
2. **Zero Timeout arXiv ở điều kiện mạng bình thường:**
   - Với timeout 15.0s, tỷ lệ request thành công đến arXiv Atom API đạt >= 95% (thay vì vấp `ReadTimeout` liên tục như khi bị ép 3.0s).
   - Truy vấn dùng HTTPS trực tiếp, không qua redirect HTTP 301.
3. **100% Giả thuyết có Cơ chế Kinh tế Rõ ràng:**
   - Mọi `ResearchPacket` tạo ra từ Thematic Research đều chứa cơ chế kinh tế hoàn chỉnh (`economic_mechanism` không bị cắt cụt, có đầy đủ chiều tác động và khung thời gian).
4. **Không rác Boilerplate trong Prompt:**
   - Prompt sinh alpha của LLM tuyệt đối không chứa văn bản quảng cáo, cookie notice, menu website hoặc hướng dẫn tìm kiếm của arXiv/FRED.
5. **Đảm bảo tính toàn vẹn của Test Suite:**
   - Bộ kiểm thử unit tests (`pytest tests/unit -m "not slow"`) vượt qua 100%.
   - Type check với `mypy src/brain_research` và linting với `ruff check src tests` đạt 0 lỗi.
