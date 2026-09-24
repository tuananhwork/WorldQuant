# Quyết định Kiến trúc 92: Thực Thi Nguyên Tắc Fail-Closed Cho Tầng Nghiên Cứu Thuần LLM và Cắt Đứt Triệt Để Fallback Cào Bài Báo Ngoài

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-23  
**Tác giả / Agent:** Subagent 4 - Research Layer Auditor & Quant Architect  
**Mục tiêu:** Cắt đứt triệt để nhánh fallback âm thầm gọi cào bài báo arXiv (`build_thematic_sources`, `build_packet`) trong `ResearchAgent.resolve_packet()` khi cấu hình `research_engine_mode == 'pure_llm'`; thực thi nguyên tắc Fail-Closed: khi bộ sinh ý tưởng LLM hoặc kết nối LLM gặp sự cố, hệ thống phải dừng an toàn (`RESEARCH_BLOCKED`) thay vì âm thầm kích hoạt crawler bên thứ ba.  
**Nguồn tham chiếu:**
- `docs/decisions/63-pure-llm-semantic-dedup-research-engine.md`
- `docs/decisions/76-eliminate-offline-formula-fallbacks-and-enforce-fail-closed-pure-llm.md`
- `docs/decisions/90-preserve-pure-llm-research-packet-in-manager-and-hypothesis-formulation.md`
- `docs/decisions/91-eliminate-rule-based-hypothesis-fallbacks-and-enforce-fail-closed-pure-llm.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `src/brain_research/agents/research_agent.py`
- `src/brain_research/graph/nodes/research_nodes.py`
**Phạm vi tác động:**
- `src/brain_research/agents/research_agent.py`
- `docs/decisions/README.md`
- `tests/unit/test_research_agent_pure_llm_flow.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

1. **Kết quả Audit từ Trace `43895e4c` và Codebase:**
   - Qua đợt audit độc lập dữ liệu trace Langfuse và codebase `src/brain_research/`, hệ thống đã cấu hình mặc định `research_engine_mode = "pure_llm"`.
   - Các quyết định kiến trúc trước đây (Quyết định 63, 76, 90, 91) đã chuyển dịch toàn bộ động cơ nghiên cứu sang Pure LLM và loại bỏ các fallback công thức tĩnh và template cơ hội rule-based tại tầng hypothesis.
2. **Kẽ hở còn tồn tại trong `ResearchAgent.resolve_packet()`:**
   - Tại `src/brain_research/agents/research_agent.py` (dòng 393–440), logic giải quyết packet có dạng:
     ```python
     mode = getattr(self.settings, "research_engine_mode", "pure_llm")
     if (should_refresh or existing is None) and self.research_generator is not None and mode == "pure_llm":
         try:
             pure_packet = self.synthesize_pure_llm_packet(...)
             if pure_packet is not None:
                 return pure_packet
         except Exception as exc:
             logger.warning("Pure LLM research synthesis failed, falling back: %s", exc)

     if should_refresh:
         # FALLBACK ÂM THẦM VỀ CÀO BÀI BÁO NGOÀI (arXiv)!
         novel_uris = build_thematic_sources(...)
         fresh_packet = self.build_packet(novel_uris, ...)
     ```
   - **Hậu quả**: Khi chế độ là `pure_llm`, nếu việc gọi LLM gặp sự cố (mạng chập chờn, quota/rate-limit 429, schema validation error) hoặc `research_generator` chưa được gán, code không dừng an toàn mà trôi xuống nhánh cào bài báo ngoài (`build_thematic_sources`).
   - Việc này vi phạm nghiêm trọng tôn chỉ **Fail-Closed Pure LLM**: tạo ra các kết nối HTTP ngoài trái phép tới `export.arxiv.org`, gây nghẽn mạng, dính `HTTP 406/429`, và phá vỡ tính nhất quán của vòng đời nghiên cứu định lượng tự động.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Thực thi Fail-Closed tuyệt đối khi `research_engine_mode == "pure_llm"`**:
   - Khi `mode == "pure_llm"`:
     + Bắt buộc tạo packet thông qua `synthesize_pure_llm_packet()`.
     + Nếu `self.research_generator is None` hoặc việc gọi LLM thất bại:
       * Hệ thống **tuyệt đối không được phép** gọi `build_thematic_sources` hay `build_packet` với nguồn ngoài.
       * Nếu có `existing` hợp lệ và không có `rejection_reasons` hoặc không `force_refresh`, cho phép tái sử dụng `existing`.
       * Ngược lại, trả về `None` để node `_research_agent` trong LangGraph chuyển trạng thái an toàn `RunStatus.BLOCKED` với lý do `NO_PACKET` (Fail-Closed chuẩn xác).
2. **Cách ly cơ chế Paper Fetching**:
   - Chỉ khi cấu hình rõ ràng `research_engine_mode in ("paper_fetch", "hybrid")` thì nhánh gọi `build_thematic_sources` và `self.build_packet` mới được phép thực thi.
3. **Cập nhật Test Suite**:
   - Bổ sung unit test xác thực: Khi `research_engine_mode == "pure_llm"` và `synthesize_pure_llm_packet` ném ngoại lệ hoặc trả về `None`, hệ thống không bao giờ gọi tới `build_thematic_sources` hay cào arXiv bên ngoài.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực**:
  - Bảo đảm 100% tuân thủ mô hình Pure LLM trong toàn bộ vòng đời nghiên cứu (từ `research_agent`, `hypothesis_agent` đến `expression_agent`).
  - Triệt tiêu hoàn toàn nguy cơ rò rỉ network calls ra bên ngoài khi mạng chập chờn.
  - Ngăn ngừa tình trạng hybrid không kiểm soát khi một phần hệ thống dùng LLM và một phần âm thầm cào arXiv.
- **Rủi ro & Biện pháp giảm thiểu**:
  - *Rủi ro*: Khi LLM provider bị downtime, hệ thống sẽ dừng với `BLOCKED`.
  - *Giảm thiểu*: Đây là hành vi mong muốn (Fail-Closed) theo tiêu chuẩn an toàn định lượng của dự án. Không che giấu lỗi bằng dữ liệu rác cào từ bên ngoài.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Tiêu chí nghiệm thu**:
   - Trong `src/brain_research/agents/research_agent.py`, khi `mode == "pure_llm"`, không có bất kỳ luồng thực thi nào chạm tới `build_thematic_sources` hoặc `SourceCollector`.
   - Khi LLM synthesis ném exception trong chế độ `pure_llm`, `resolve_packet` không cào arXiv và trả về `None` (hoặc `existing` nếu không refresh).
   - Test unit kiểm chứng fail-closed vượt qua 100% (`uv run pytest tests/unit/test_research_agent_pure_llm_flow.py -q`).
2. **Kế hoạch kiểm chứng**:
   - Viết test unit kiểm tra trường hợp `pure_llm` fail: verify mock `build_thematic_sources` không được gọi.
   - Chạy `uv run ruff check` và xác nhận sạch sẽ.
