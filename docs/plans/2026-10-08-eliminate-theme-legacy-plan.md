# Kế Hoạch Triển Khai: Triệt Tiêu Di Sản Theme Cứng và Thực Thi Khám Phá Nhân Tố Đa Miền (ADR-200)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-08  
**Mục tiêu:** Kế hoạch thực hiện TDD cho ADR-200 nhằm: (1) Xóa bỏ 100% hardcode fallback `PRICE_MOMENTUM_REVERSAL` và `market-neutral price signal`; (2) Triển khai cơ chế phạt bão hòa đề tài (`Theme Saturation Penalty`); (3) Thực thi hạn ngạch trường phi-giá (`Non-Price Factor Quota`).  
**Nguồn tham chiếu:**  
- docs/dev_rules/AI_DOCUMENT_RULES.md  
- docs/dev_rules/CLAUDE.md  
- docs/decisions/200-eliminate-rigid-theme-legacy-and-enforce-multi-domain-data-exploration.md  

**Phạm vi tác động:**  
- `src/brain_research/application/manager.py`  
- `src/brain_research/graph/nodes/research_nodes.py`  
- `src/brain_research/graph/state.py`  
- `src/brain_research/application/planner.py`  
- `src/brain_research/agents/research_agent.py`  
- `src/brain_research/application/thematic_research.py`  
- `tests/unit/test_eliminate_theme_legacy_adr200.py`  

---

## 1. Phân Tách Nhiệm Vụ (WBS)

1. **Giai đoạn 1: Viết Unit Test TDD (Red Phase):**
   - Viết các test case kiểm chứng loại bỏ fallback cứng, kiểm chứng cơ chế phạt bão hòa theme, và kiểm chứng lựa chọn đa dạng.
2. **Giai đoạn 2: Khử Fallback Cứng & Khởi Tạo Đa Dạng (Green Phase 1):**
   - Thay đổi mặc định trong `state.py` và `research_nodes.py`.
   - Cập nhật `ThemeSelector` và `ResearchOpportunityEngine` trong `manager.py` để phân bổ luân phiên hoặc ngẫu nhiên có trọng số qua toàn bộ danh mục nhân tố.
3. **Giai đoạn 3: Cơ chế Phạt Bão Hòa Theme (`Theme Saturation Penalty`):**
   - Trong `ResearchManager.allocate`, kiểm tra lịch sử theme đã chạy và phạt 80% điểm số nếu theme bị trùng lặp.
4. **Giai đoạn 4: Hạn Ngạch Nhân Tố Phi-Giá (`Non-Price Factor Quota`):**
   - Đảm bảo trong `candidate_fields` và context generation luôn có ít nhất 1 trường phi-giá (Fundamental, Analyst, Sentiment, Option) từ catalog 4,367 trường.
5. **Giai đoạn 5: Chạy full test suite, lint và type check.**
