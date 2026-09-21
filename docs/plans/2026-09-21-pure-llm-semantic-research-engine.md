# Kế hoạch Thực thi: Động Cơ Nghiên Cứu Định Lượng Thuần LLM và Vòng Lặp Khử Trùng Lặp Ngữ Nghĩa

**Trạng thái:** PROPOSED  
**Ngày tạo:** 2026-09-21  
**Tác giả / Lead Agent:** Prime Quant Architect  
**Mục tiêu:** Kế hoạch từng bước để triển khai động cơ nghiên cứu thuần LLM (Pure-LLM Research Engine) kèm vòng lặp khử trùng lặp vector ngữ nghĩa, thay thế hoàn toàn cơ chế cào bài báo ngoài (web scraping).  
**Tài liệu tham chiếu:**
- `docs/decisions/63-pure-llm-semantic-dedup-research-engine.md`
- `docs/specs/pure-llm-semantic-research-engine.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

---

## 1. Phân Rã Công Việc & Giai Đoạn Triển Khai (Phased Breakdown)

### Giai đoạn 1: Core Models & Pure-LLM Research Generator
- **Mục tiêu:** Xây dựng schema `LLMResearchIdea` và module `PureLLMResearchGenerator` trong `src/brain_research/application/research_synthesis.py` (hoặc mở rộng `research.py`).
- **Nội dung:**
  - Định nghĩa Pydantic model `LLMResearchIdea` với đầy đủ các trường `anomaly_name`, `economic_rationale`, `market_mechanism`, `target_categories`, `target_field_keywords`, `target_data_descriptions`, `falsification_criteria`.
  - Viết hàm prompt builder chuẩn hóa 100% tiếng Anh kỹ thuật theo quy chuẩn `LLM_PROMPT_RULES.md`.
  - Tích hợp với `OpenAICompatibleClient` / `LLMClient` để gọi mô hình và parse kết quả dạng JSON.

### Giai đoạn 2: Semantic Deduplication Engine & Orthogonal Loop
- **Mục tiêu:** Xây dựng module kiểm tra trùng lặp ngữ nghĩa `SemanticResearchDeduplicator`.
- **Nội dung:**
  - Sử dụng vector embeddings (`compute_dense_embedding` hoặc `get_embedding_model()`) để tính Cosine Similarity giữa ý tưởng mới và danh sách các nghiên cứu đã lưu trong `ResearchMemory` / Database.
  - Xây dựng thuật toán kiểm tra ngưỡng $S_{max} > 0.78$.
  - Cài đặt vòng lặp phản hồi trực giao (`orthogonal_negative_prompting_loop`), đưa danh sách các cơ chế bị trùng vào negative constraints để yêu cầu LLM đổi hướng nghiên cứu (tối đa 4 lần).

### Giai đoạn 3: Catalog Feasibility Mapping & Packet Assembly
- **Mục tiêu:** Ánh xạ ý tưởng nghiên cứu vào catalog thực tế và đóng gói thành `ResearchPacket`.
- **Nội dung:**
  - Nhúng `target_data_descriptions` để truy vấn vector store catalog (`search_vector_datafields`), lấy ra các trường thực tế có trong WQB Catalog (4,367 fields).
  - Xây dựng hàm `assemble_research_packet_from_llm_idea()` tạo `ResearchPacket` với `evidence_quality = SYNTHETIC_LLM_DEDUPLICATED`.
  - Lưu ý tưởng mới vào `ResearchMemory` và Database để phục vụ khử trùng lặp cho các chu kỳ sau.

### Giai đoạn 4: Tích hợp vào LangGraph Workflow & ResearchAgent
- **Mục tiêu:** Đấu nối động cơ mới vào node `_research_agent` trong `src/brain_research/graph/nodes/research_nodes.py` và `src/brain_research/agents/research_agent.py`.
- **Nội dung:**
  - Thêm cờ cấu hình `research_engine_mode: Literal["pure_llm", "hybrid", "paper_fetch"] = "pure_llm"` trong `config.py` và `.env`.
  - Trong `_research_agent`, khi mode là `pure_llm`, kích hoạt luồng `PureLLMResearchGenerator` thay vì gọi `thematic_research.build_thematic_sources()` cào web.
  - Đảm bảo luồng chạy trơn tru qua `hypothesis_agent` -> `expression_agent` -> `browser_simulate`.

---

## 2. Phân Công Sub-Agents Dự Kiến (Delegation Plan for Implementation Turn)

1. **Sub-Agent 1 (Models & Generator):**
   - Tạo `LLMResearchIdea` và `PureLLMResearchGenerator`.
   - Viết unit test cho việc sinh JSON từ mock LLM client.

2. **Sub-Agent 2 (Deduplication Engine & Feedback Loop):**
   - Tạo `SemanticResearchDeduplicator`.
   - Viết unit test kiểm tra cosine similarity, phát hiện collision khi $S > 0.78$ và chấp thuận khi $S \le 0.78$.

3. **Sub-Agent 3 (Catalog Integration & LangGraph Wiring):**
   - Tích hợp vector catalog matching và nối vào `_research_agent`.
   - Viết integration test toàn diện cho luồng LangGraph.

---

## 3. Kế Hoạch Kiểm Chứng Toàn Diện (Verification Checklist)

- [ ] `tests/unit/test_pure_llm_research_generator.py` pass 100%.
- [ ] `tests/unit/test_semantic_research_deduplicator.py` pass 100%.
- [ ] `tests/unit/test_research_agent_pure_llm_flow.py` pass 100%.
- [ ] Chạy full test suite `uv run pytest tests/unit -m "not slow" -q` pass không có regression.
- [ ] Linter & Typecheck pass 100% (`uv run ruff check src tests main.py` và `uv run python -m compileall -q src tests main.py`).
