# Quyết định Kiến trúc 137: Làm Sạch Ngữ Cảnh Input Prompt, Loại Bỏ Nhiễm Bẩn pv13_* và Đồng Bộ Hóa Datafields Xuyên Suốt Các Node LLM

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-29  
**Tác giả / Agent:** Principal Quantitative Architect & Research Engineer  
**Mục tiêu:** Khắc phục triệt để hiện tượng ngữ cảnh rác (context pollution) và mâu thuẫn trường dữ liệu giữa các LLM nodes (`research_agent`, `research_manager`, `hypothesis_agent`, `expression_agent`) được phát hiện qua kiểm toán trace `a8f4b433e65f5bf939204b71615b0eaf`, đồng thời chuẩn hóa toàn bộ prompt theo `docs/dev_rules/LLM_PROMPT_RULES.md`.  
**Nguồn tham chiếu:**
- `docs/plans/2026-09-29-llm-prompt-context-purification-and-datafield-coherence.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/decisions/135-information-retrieval-scaffolding-cleansing-and-structural-taxonomy-separation.md`
- `docs/decisions/136-trace-audit-remediation-runtime-hardening-and-routing-integrity.md`
**Phạm vi tác động:**
- `src/brain_research/domain/alpha.py`
- `src/brain_research/domain/catalog_data.py`
- `src/brain_research/application/context_compiler.py`
- `src/brain_research/application/generation.py`
- `src/brain_research/application/research_synthesis.py`
- `src/brain_research/application/manager.py`
- `src/brain_research/graph/nodes/hypothesis_contract.py`
- `src/brain_research/agents/alpha_agent.py`
- `tests/unit/test_prompt_context_coherence_adr137.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua kiểm toán chi tiết các input prompt trong trace `a8f4b433e65f5bf939204b71615b0eaf` (`run-21b7ec91-49cd-4a70-8198-6d5b8d393a74`), 6 lỗi hệ thống nghiêm trọng đã làm biến dạng ngữ cảnh truyền vào LLM:
1. **Nhiễm bẩn hơn 130 trường `pv13_*` và biến ma trận đếm trong `Allowed Grouping Fields`:** `BrainCatalog.grouping_fields` gom toàn bộ các biến `pv13_*` và cả các biến `matrix` có từ `"sector"` trong tên (`primary_sector_focused_company_count`, `single_sector_pureplay_company_count`), sau đó `generation.py` nối chuỗi trực tiếp vào prompt mà không qua bộ lọc.
2. **Nhiễm chéo Category ở `research_synthesis.py` và lệch Theme ở `research_manager`:** Khi `research_agent` sinh đề tài `QUALITY_PROFITABILITY` với các категории `["FUNDAMENTAL", "ANALYST", "PRICE VOLUME"]`, hàm `assemble_research_packet_from_llm_idea` gọi vector search không lọc theo category, hút 5 biến `forward_price_*` của `OPTION` vào `target_field_keywords`. Tiếp đó, `ResearchManager.allocate` kiểm tra `theme_stalled` trên lịch sử cũ và ghi đè đề tài mới sang `MACRO_CROSS_ASSET`, trộn thêm `beta, correlation`.
3. **Bốc nhầm biến cờ `anl4_cfo_flag` thay vì biến dòng tiền:** Do `_resolve_catalog_fields` và `retrieve_semantic_fields` không chuẩn hóa khoảng trắng sang gạch dưới (`"cash flow from operations"` $
ightarrow$ `"cash_flow_from_operations"`), từ khóa bị trượt sang tìm kiếm mô tả theo thứ tự bảng chữ cái và khớp vào `anl4_cfo_flag` (*forecast type flag*) có coverage 0.8269 cao hơn.
4. **Mâu thuẫn `Allocation Contract` làm chặn đứng `browser_simulate`:** `_allocation_contract_mismatches` chuẩn hóa `"cash flow from operations"` thành `"cash_flow_from_operations"` (khớp tên trường catalog), trong khi `_resolve_catalog_fields` lại ánh xạ sang `anl4_cfo_flag`, dẫn tới lỗi `ALLOCATION_CONTRACT_ALLOCATION_FIELDS_MISSING:cash_flow_from_operations,invested_capital`.
5. **Suy thoái `SEMANTIC INTENT CONTRACT` và lặp khối văn bản:** `_align_hypothesis_to_allocation` ghi đè 7 intents của LLM bằng 1 intent tĩnh (`earnings`), và khối `SEMANTIC INTENT CONTRACT` bị nối lặp 2 lần vào cả System Prompt và User Prompt.
6. **Vi phạm `LLM_PROMPT_RULES.md` (Hardcode mẫu kẹp mẫu số gây `UNITS: WARNING`):** Prompt và `handling_hint` chứa công thức mẫu `max(abs(denom), 1000)` và `max(abs(x), 1e-4)` khiến LLM áp dụng lên các biến có thứ nguyên (`enterprise_value`, `high`) gây cảnh báo `UNITS: WARNING`.

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Chuẩn hóa `grouping_fields`:**
   - Trong `BrainCatalog.grouping_fields`, chỉ chấp nhận các trường có `data_type in {"group", "classification"}` hoặc tên trường trùng khớp chính xác với danh mục phân nhóm chuẩn (`subindustry`, `industry`, `sector`, `market`, `exchange`, `country`, `currency`), loại bỏ điều kiện bắt chuỗi con `"sector"` trên các biến `matrix`.
   - Trong `generation.py`, lọc danh sách `Allowed Grouping Fields` và `Explored fields so far` để loại bỏ hoàn toàn các trường nội bộ `pv13_*`.
2. **Bảo toàn tính nhất quán chủ đề và danh mục (Theme & Category Coherence):**
   - Trong `assemble_research_packet_from_llm_idea`, bắt buộc các trường bổ sung từ vector search phải thuộc `idea.target_categories`, không phải biến cờ (`_flag`, `_ft`), không phải `pv13_*` / `fnd6_new*`, và khử trùng lặp theo metric stem.
   - Trong `ResearchManager.allocate`, khi đang khám phá một `ResearchPacket` mới tinh vừa được tổng hợp (`is_fresh_packet_exploration=True`) và chưa có thí nghiệm thất bại nào trong vòng hiện tại, giữ nguyên chủ đề của packet đó.
3. **Phân giải chính xác từ khóa Snake-Case và Loại bỏ Biến Cờ Định danh:**
   - Bổ sung bước chuẩn hóa `snake_name` trong `_resolve_catalog_fields` và `retrieve_semantic_fields`; thêm `"cash_flow_from_operations"` vào `CANONICAL_FUNDAMENTAL_FIELDS`; loại bỏ các biến cờ định danh (`*_flag`, `*_ft`, `"forecast type"`) khỏi tập ứng viên tín hiệu định lượng.
4. **Bảo toàn Intent của Giả thuyết và Khử trùng lặp Prompt:**
   - Trong `_align_hypothesis_to_allocation`, kết hợp (merge) các `target_intents` hợp lệ từ LLM với seed intents của theme thay vì xóa bỏ chúng.
   - Chỉ hiển thị `SEMANTIC INTENT CONTRACT` một lần trong User Prompt; chỉ liệt kê các `Candidate fields` nằm trong tập trường cho phép của prompt; loại bỏ các mẫu `max(abs(denom), 1000)` / `max(abs(x), 1e-4)`.

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:** Ngữ cảnh truyền qua 3 node LLM hoàn toàn mạch lạc, sạch rác `pv13_*`, đúng chủ đề kinh tế, không còn tự chặn ở `browser_simulate`, và giảm ~1,000 tokens trùng lặp mỗi lượt gọi LLM.
- **Rủi ro & Giảm thiểu:** Các bài kiểm tra đơn vị cũ có thể phụ thuộc vào hành vi ghi đè của `_align_hypothesis_to_allocation` khi giả thuyết cũ (`hyp-stale-*`) chuyển chủ đề; do đó chỉ bảo toàn `hypothesis.target_intents` khi giả thuyết đã được gắn tag của chủ đề hiện hành hoặc vừa được LLM sinh mới cho đúng chủ đề đó.

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

- Viết bộ unit test `tests/unit/test_prompt_context_coherence_adr137.py` kiểm tra toàn bộ 6 khía cạnh trên.
- Chạy `uv run pytest` và `uv run ruff check src tests main.py` đạt kết quả 100% PASS.
