# Kế Hoạch Triển Khai: Thực Thi Khớp 100% Khái Niệm Giả Thuyết và Tương Tác Nhân Tố Phi Tuyến (ADR-202)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-08  
**Mục tiêu:** Kế hoạch hành động TDD cho ADR-202: (1) Bổ sung ràng buộc Checklist 100% Concept Coverage cho DataCartographer; (2) Chuẩn hóa kết quả trả về của DataCartographerTools có trường similarity_score đồng nhất; (3) Bổ sung chỉ dẫn Factor Interaction (Ratio Scaling / Multiplicative Modulation) cho Modeler.  
**Nguồn tham chiếu:**  
- docs/dev_rules/AI_DOCUMENT_RULES.md  
- docs/dev_rules/LLM_PROMPT_RULES.md  
- docs/decisions/202-enforce-concept-coverage-and-factor-interaction-architectures.md  

---

## Các Bước Triển Khai

1. **Bước 1: Viết Unit Tests TDD (Red Phase)**
   - Viết `tests/unit/test_concept_coverage_and_factor_interaction_adr202.py`.
2. **Bước 2: Nâng cấp DataCartographer Prompts (Green Phase 1)**
   - Thêm quy tắc bắt buộc `MANDATORY COMPLETE CONCEPT COVERAGE` trong `src/brain_research/llm_contracts/cartography/prompts.py` và `src/brain_research/agents/data_cartographer/prompts.py`.
   - Đảm bảo `build_cartography_user_prompt` format danh sách `target_concepts` dạng danh sách đánh số rõ ràng để LLM bám sát.
3. **Bước 3: Chuẩn hóa DataCartographerTools Output (Green Phase 2)**
   - Đảm bảo `DataCartographerTools.find_fields_by_semantic_concept` và `search_fields_by_exact_terms` luôn trả về đầy đủ `similarity_score` và `dataset_id` nhất quán.
4. **Bước 4: Nâng cấp Modeler Prompts với Factor Interaction Directives (Green Phase 3)**
   - Bổ sung chỉ dẫn `FACTOR INTERACTION & RATIO SCALING ARCHITECTURES` trong prompt của Modeler.
5. **Bước 5: Chạy full test suite, linting và type check.**
