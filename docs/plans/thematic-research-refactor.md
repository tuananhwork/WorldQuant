# Kế hoạch triển khai — Refactor Thematic Quantitative Research Ingestion

**Trạng thái:** COMPLETED
**Ngôn ngữ:** Tiếng Việt
**Ngày cập nhật:** 2026-09-07
**Mục tiêu:** Thay thế cơ chế fetch HTML thô từ trang chủ (homepage junk data) bằng Thematic Research Providers (arXiv Quantitative Finance API, FRED Macro Series, SEC EDGAR) nhằm cung cấp bài báo khoa học, abstract, công thức toán và bối cảnh vĩ mô thực tế bám sát hypothesis/theme cho AlphaGenerator.
**Nguồn tham chiếu:**
- `src/brain_research/application/thematic_research.py`
- `src/brain_research/application/research.py`
- `src/brain_research/agents/research_agent.py`
- `src/brain_research/application/service.py`
- `tests/unit/test_thematic_research.py`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`

## Kết quả triển khai thực tế

1. **Thematic Research Module (`src/brain_research/application/thematic_research.py`):**
   - `build_thematic_sources`: Ánh xạ từ `FactorTheme` / `hypothesis` sang query arXiv API (`cat:q-fin.*`), chuỗi FRED macro (`T10Y2Y`, `VIXCLS`), và SEC EDGAR company concepts (`Revenues`).
   - `parse_arxiv_atom`: Trích xuất danh sách bài báo gồm title, published date (chống look-ahead), abstract và categories.
   - `parse_fred_csv`: Trích xuất quan sát gần nhất và xác định trạng thái thị trường (`Market Regime Insight`).
   - `parse_sec_facts`: Trích xuất số liệu báo cáo tài chính doanh nghiệp chuẩn US-GAAP 10-K/10-Q (nhỏ gọn <= 5KB).
   - `extract_thematic_evidence`: Tự động nhận diện định dạng dữ liệu trả về và trích xuất bằng chứng định lượng cùng công thức toán.

2. **Cải tiến `research.py` & `service.py`:**
   - `_research_excerpt` tích hợp trực tiếp `extract_thematic_evidence`.
   - `ResearchPacketBuilder` tự động cập nhật `publication_date` chính xác từ bài báo học thuật hoặc chuỗi thời gian vĩ mô để đảm bảo provenance và chống look-ahead.
   - User-Agent được bổ sung liên hệ hợp lệ `(research@worldquantbrain.com)` để tuân thủ chính sách của SEC EDGAR và arXiv API.
   - `AutonomousRunService._resolve_sources` tự động sinh nguồn thematic phù hợp với theme của từng vòng lặp (round-robin / hypothesis), thay thế 100% URL trang chủ cũ.

3. **Kiểm thử & Xác minh (Verification Evidence):**
   - `tests/unit/test_thematic_research.py`: 9/9 tests passed.
   - Toàn bộ 83 test liên quan đến research & service loop: passed (exit code 0).
   - Ruff linting: 100% all checks passed.
   - Mypy strict type checking: 81 files checked, 0 issues.
   - Compileall: 0 errors.
   - Chạy live research packet: Tạo thành công các packet chứa bài báo arXiv 2026, FRED yield curve 2026 và số liệu tài chính SEC thật, truyền trọn vẹn vào prompt `AlphaGenerator`.
