# Kế hoạch Thực hiện: Cải tổ Kiến trúc Giả thuyết, Phân tầng Truy xuất Trường Dữ liệu và Khử Triệt để Thiên kiến Cú pháp Alpha

**Trạng thái:** IN_PROGRESS  
**Ngày lập:** 2026-09-08  
**Mục tiêu:** Thực hiện refactor toàn diện 4 điểm nghẽn kiến trúc đã được xác minh qua kiểm toán để triệt tiêu hiện tượng lặp cú pháp/giả thuyết: (1) Khử hoàn toàn raw expression injection trong context_compiler và generation prompt; (2) Cải tiến _select_prompt_fields với Stratified Quota và Stem Deduplication; (3) Khai tử tàn dư ghép chuỗi f-string trong alpha_agent.py và sửa lỗi anti-bloat flow; (4) Dynamic hóa Hypothesis Opportunity Engine và đồng bộ state packet.  
**Nguồn tham chiếu:**
- `docs/reports/worldquant-brain-hypothesis-and-llm-debiasing-deep-audit.md`
- `docs/decisions/39-orthogonal-alpha-generation-and-retrieval-debiasing.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `CLAUDE.md`
**Scope:**
- `src/brain_research/application/context_compiler.py`
- `src/brain_research/application/generation.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/application/manager.py`
- `src/brain_research/graph/autonomous.py`
**Acceptance Criteria:**
1. `compress_correlation_feedback` và `parent_telemetry` không chứa chuỗi FASTEXPR thô nào trong prompt.
2. `_select_prompt_fields` và `retrieve_semantic_fields` phân bổ hạn ngạch tối thiểu 40% trường mục tiêu (Alternative Data) và không chứa quá 1 trường cho mỗi gốc chỉ số (Stem Deduplication).
3. `alpha_agent.py:mutate_expression` không còn bất kỳ f-string ghép cứng `f"divide(..., add(..., 0.001))"` nào; luồng anti-bloat trả kết quả chuẩn từ ASTGeneticEngine.
4. `ResearchOpportunityEngine` không sinh lặp lại chuỗi tĩnh `THEME_TEMPLATES`; `_hypothesis_agent` lưu và đồng bộ đầy đủ `target_categories` và `target_field_keywords` vào packet và state.
5. Toàn bộ test suite unit hiện hành pass: `uv run pytest tests/unit -m "not slow" -q`.
6. 3 subagent cũ re-audit độc lập và xác nhận kết quả cải thiện.
