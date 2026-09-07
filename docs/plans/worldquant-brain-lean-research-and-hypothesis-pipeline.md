# Kế hoạch Triển khai: Hệ thống Thu thập Nghiên cứu Tinh gọn & Giả thuyết Kinh tế (Lean Research & Economic Hypothesis Pipeline Plan)

- **Trạng thái**: Draft / Sẵn sàng Triển khai
- **Ngày cập nhật**: 2026-09-07
- **Mục tiêu**: Kế hoạch chi tiết từng bước (step-by-step) cho Agent thực thi việc tái cấu trúc tầng Research Task và Thematic Research sang kiến trúc tinh gọn: loại bỏ PDF scraping và regex công thức rác, chỉ trích xuất 4 thành phần kinh tế (Anomaly, Mechanism, Direction, Horizon), gỡ bỏ trần timeout 3.0s, chuẩn hóa RESEARCH_ALLOWED_HOSTS, và nâng cấp Context Compiler.
- **Tác giả / Agent**: Agent 1 (Audit & Probe Lead)
- **Đặc tả liên quan**:
  - docs/specs/worldquant-brain-lean-research-and-hypothesis-pipeline.md
  - docs/decisions/worldquant-brain-lean-research-and-hypothesis-pipeline.md

---

## Instructions for Execution Agent

Vui lòng tuân thủ nghiêm ngặt quy trình Test-Driven Development (TDD) và thực hiện tuần tự theo từng Pha (Phase) dưới đây. Sau khi hoàn thành mỗi pha, hãy chạy lệnh kiểm thử được chỉ định trước khi chuyển sang pha tiếp theo.

---

## Phase 1: Nâng cấp Cấu hình Mạng & Chuẩn hóa Môi trường

### 1.1. Cập nhật src/brain_research/config.py
1. Đổi mặc định source_timeout_seconds từ 30.0 sang 15.0 (hoặc giữ 30.0) nhưng đảm bảo là số thực dương an toàn.
2. Tinh giản danh sách research_allowed_hosts mặc định về các host thực tế có API:
   - platform.worldquantbrain.com
   - worldquantbrain.com
   - export.arxiv.org
   - arxiv.org
   - fred.stlouisfed.org
   - api.stlouisfed.org

### 1.2. Đồng bộ hóa file .env và .env.example
1. Cập nhật biến RESEARCH_ALLOWED_HOSTS trong .env và .env.example khớp với các host hợp lệ ở trên.
2. Thêm SOURCE_TIMEOUT_SECONDS=15.0 vào file .env.

### 1.3. Lệnh Kiểm thử Phase 1
```bash
uv run python -c "from brain_research.config import Settings; s = Settings(); print(s.research_allowed_hosts, s.source_timeout_seconds)"
uv run pytest tests/unit/test_config.py -q
```

---

## Phase 2: Refactor Bộ Thu thập Mạng & Chặn PDF (src/brain_research/application/research.py)

### 2.1. Gỡ bỏ trần Timeout hardcode 3.0s
Tại hàm SourceCollector.fetch() (dòng 62-65):
- Thay timeout=min(3.0, self.settings.source_timeout_seconds) bằng timeout=float(self.settings.source_timeout_seconds).

### 2.2. Chặn tải file nhị phân PDF và Octet-stream
1. Kiểm tra header content-type của response:
   - Nếu application/pdf hoặc application/octet-stream (hoặc URL kết thúc bằng .pdf), ném ngoại lệ SourcePolicyError("Binary content types (PDF/octet-stream) are unsupported. Research pipeline processes structured API metadata only.").
2. Loại bỏ việc cố decode UTF-8 trên nội dung nhị phân.

### 2.3. Vô hiệu hóa Regex bóc tách FASTEXPR rác
1. Cập nhật _extract_formula_patterns(text: str) -> set[str]:
   - Hàm này không còn chạy regex tùy tiện trên văn bản tóm tắt hoặc mã HTML; trả về set() an toàn để tránh đưa chuỗi rác vào ResearchPacket.
2. Đảm bảo ResearchPacket.formula_patterns luôn là danh sách rỗng sạch sẽ ([]).

### 2.4. Lệnh Kiểm thử Phase 2
```bash
uv run pytest tests/unit/test_research.py -q
uv run pytest tests/unit/test_research_agent.py -q
```

---

## Phase 3: Tái cấu trúc Thematic Research & Trích xuất Giả thuyết Kinh tế (src/brain_research/application/thematic_research.py & src/brain_research/domain/models.py)

### 3.1. Bổ sung Contract ResearchHypothesisPayload vào src/brain_research/domain/models.py
1. Định nghĩa model ResearchHypothesisPayload(StrictModel) với các trường:
   - anomaly_name: str
   - economic_mechanism: str
   - expected_direction: ExpectedDirection
   - horizon: Horizon
   - target_proxies: list[str]
   - source_citation: str
2. Thêm trường hypothesis_payload: ResearchHypothesisPayload | None = None vào ResearchPacket.

### 3.2. Refactor thematic_research.py
1. Chuyển URL arXiv sang HTTPS trực tiếp:
   - Đổi http://export.arxiv.org/api/query?... thành https://export.arxiv.org/api/query?... để triệt tiêu nhịp redirect HTTP 301.
2. Loại bỏ THEME_SEC_CONCEPTS và parse_sec_facts:
   - Xóa bỏ logic cào Apple/Microsoft 1 số liệu doanh thu vô bổ.
   - Hàm build_thematic_sources chỉ trả về: 1 URL arXiv Atom HTTPS và 1 URL FRED CSV.
3. Cải tiến parse_arxiv_atom và extract_thematic_evidence:
   - Đọc sạch abstract từ <atom:summary>, loại bỏ ký tự ngắt dòng vô nghĩa.
   - Xây dựng logic phân tích cơ chế kinh tế và chiều tác động (expected_direction và horizon) từ các cụm từ học thuật trong abstract.
   - Đóng gói thành ResearchHypothesisPayload.

### 3.3. Lệnh Kiểm thử Phase 3
```bash
uv run pytest tests/unit/test_thematic_research.py -q
```

---

## Phase 4: Nâng cấp Context Compiler & Alpha Agent Prompt (src/brain_research/application/context_compiler.py & generation.py)

### 4.1. Nâng cấp compress_research_evidence trong context_compiler.py
1. Thay đổi logic nén:
   - Thay vì cắt cụt 180 ký tự đầu tiên của tiêu đề bài báo, trích xuất cấu trúc chuẩn mực từ ResearchHypothesisPayload hoặc thông tin đã parsed:
     ```text
     STRUCTURED RESEARCH INSIGHT:
     - Market Anomaly: <anomaly_name>
     - Economic Mechanism: <economic_mechanism>
     - Expected Direction: <expected_direction>
     - Investment Horizon: <horizon>
     - Target Proxy Concepts: <target_proxies>
     - Macro Regime Context: <FRED regime insight>
     ```
2. Loại bỏ điều kiện cắt cụt 300 ký tự gây mất nội dung; cho phép khối insight này có độ dài tối đa 500-600 ký tự mạch lạc.

### 4.2. Cập nhật generation.py
1. Tại dòng 1663-1666:
   - Kiểm tra if packet.formula_patterns: - vì formula_patterns luôn rỗng, khối này sẽ tự động không xuất hiện, không còn nguy cơ inject rác nhị phân.
2. Đảm bảo prompt generator ưu tiên cơ chế kinh tế làm đề bài chính cho việc lựa chọn fields từ Catalog.

### 4.3. Lệnh Kiểm thử Phase 4
```bash
uv run pytest tests/unit/test_context_compiler.py -q
uv run pytest tests/unit/test_generation.py -q
```

---

## Phase 5: Cập nhật Unit Tests & Kiểm chứng Hợp đồng Hoàn tất

### 5.1. Rà soát & Cập nhật Tests
1. Cập nhật các test fixtures trong tests/unit/test_research.py, tests/unit/test_thematic_research.py, tests/unit/test_context_compiler.py để phản ánh đúng việc không còn trích xuất formula_patterns rác và hỗ trợ ResearchHypothesisPayload.
2. Viết unit test mới kiểm tra:
   - Test chặn file PDF (test_source_collector_rejects_pdf).
   - Test timeout sử dụng đúng giá trị cấu hình (test_source_collector_respects_configured_timeout).
   - Test trích xuất đầy đủ 4 thành phần kinh tế từ arXiv Atom XML.

### 5.2. Lệnh Kiểm thử Toàn diện (Full Suite Verification)
```bash
# 1. Chạy toàn bộ fast unit tests
uv run pytest tests/unit -m "not slow" -q

# 2. Kiểm tra type checking nghiêm ngặt
uv run mypy src/brain_research

# 3. Kiểm tra linting và code formatting
uv run ruff check src tests
```

---

## 2. Ma trận Rủi ro & Kế hoạch Giảm thiểu (Risk Matrix)

| Rủi ro (Risk) | Mức độ | Khả năng | Kế hoạch Giảm thiểu (Mitigation Strategy) |
|---|---|---|---|
| **arXiv API bị nghẽn mạng toàn cầu / Cloudflare** | Trung bình | Thấp | Tăng timeout lên 15.0s; nếu thất bại hoàn toàn, hệ thống fallback sang SYNTHETIC_FALLBACK có kiểm soát đã có sẵn trong research_agent.py. |
| **Breaking changes với các test cũ kỳ vọng formula_patterns** | Cao | Cao | Cập nhật các assertions trong unit test để kỳ vọng formula_patterns == [] và chuyển sang assert hypothesis_payload hoặc empirical_text. |
| **LLM sinh công thức lệch với cơ chế kinh tế** | Thấp | Trung bình | Semantic Field Retrieval trong context_compiler.py đã tự động lọc Top 15-25 fields của BRAIN khớp với target_proxies, hỗ trợ LLM chọn đúng trường. |

---

## 3. Tiêu chí Nghiệm thu (Acceptance Criteria)

- [ ] **AC-1:** Loại bỏ hoàn toàn regex bóc tách hàm BRAIN trên văn bản bài báo; không còn bất kỳ ký tự rác nhị phân nào được đưa vào formula_patterns.
- [ ] **AC-2:** Gỡ bỏ hoàn toàn min(3.0, ...) tại research.py, request tôn trọng source_timeout_seconds (15.0s).
- [ ] **AC-3:** Đồng bộ hóa RESEARCH_ALLOWED_HOSTS trong .env và config.py, loại bỏ các host rác/placeholder (SSRN 403, NBER homepage).
- [ ] **AC-4:** URL arXiv sử dụng trực tiếp HTTPS (https://export.arxiv.org), loại bỏ hoàn toàn redirect HTTP 301.
- [ ] **AC-5:** compress_research_evidence truyền tải đầy đủ 4 thành phần giả thuyết kinh tế (anomaly_name, economic_mechanism, direction, horizon) vào prompt của LLM.
- [ ] **AC-6:** Toàn bộ test suite unit tests (pytest tests/unit -m "not slow") pass 100%. mypy và ruff không phát hiện lỗi.
