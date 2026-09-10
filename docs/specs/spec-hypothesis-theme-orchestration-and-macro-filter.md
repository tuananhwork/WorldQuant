# Đặc tả Kỹ thuật: Đồng bộ Luồng Nghiên cứu Định hướng Chủ đề (Theme-Driven Orchestration) và Bộ lọc Proxy Vĩ mô (Macro Proxy Filter)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-10  
**Mục tiêu:** Thiết lập cơ chế đồng bộ hóa toàn diện giữa Theme Bandit, Research Ingestion và Hypothesis Formulation. Ngăn chặn triệt để sự xung đột đề tài nghiên cứu giữa bài báo bên ngoài và chủ đề khám phá của Bandit; đồng thời loại bỏ các proxy chuỗi thời gian vĩ mô FRED (như T10Y2Y, VIXCLS) khỏi danh sách `Candidate Target Proxies` của vũ trụ cổ phiếu riêng lẻ (chỉ giữ làm `Market Regime Insight` định tính).  
**Tài liệu tham chiếu:**
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/specs/spec-hypothesis-agent-refactor-and-prompt-alignment.md`
- Langfuse Traces: `03a9d854f2f467798f8ba9f592e7e703`, `63517010c5fdda303229b9b117f5af7e`  
**Giả định (Assumptions):**
- Trên nền tảng WorldQuant Brain, các biểu thức alpha cho vũ trụ cổ phiếu US Equities (TOP500, TOP3000) không thể truy xuất trực tiếp các trường time-series vĩ mô bên ngoài (FRED). Do đó, dữ liệu vĩ mô chỉ có giá trị phân loại trạng thái thị trường (Regime Conditioning) chứ không phải là toán hạng của biểu thức.
- Việc đồng bộ hóa chủ đề giữa Theme Bandit và Ingestion Agent giúp LLM nhận ngữ cảnh tập trung, tăng chất lượng của giả thuyết và tránh sinh các giả thuyết lai tạp, gượng ép.  
**Câu hỏi mở (Open Questions):** Không có.  
**Tác giả / Subagent:** Subagent 1 (Hypothesis Agent)  
**Lịch sử thay đổi (Changelog):**
- 2026-09-10: Khởi tạo đặc tả kỹ thuật sau phát hiện xung đột Ingestion-Bandit và ô nhiễm Macro Proxy trong trace `63517010c5fdda303229b9b117f5af7e`.

---

## 1. Cơ sở Thực chứng và Phân định Ngữ cảnh

### 1.1. Sự thật đã được kiểm chứng từ Trace thực tế (Verified Facts)
1. **Fact 1 - Disjoint Theme Ingestion:** Trong trace `63517010c5fdda303229b9b117f5af7e` (Generation 2 & 5), `research_agent` nạp bài báo về ESG Optimization hoặc CVaR Q-learning, nhưng `ThemeBanditEngine` lại gợi ý `Recommended Exploration Theme: ANALYST_CONSENSUS`, dẫn đến prompt bị lai tạp giữa 2 chủ đề hoàn toàn không liên quan.
2. **Fact 2 - Macro Proxy Contamination:** Trong Generation 1 của trace `63517010c5fdda303229b9b117f5af7e` (và trace `03a9d854f2f467798f8ba9f592e7e703`), chuỗi FRED `T10Y2Y` đã bị đưa vào `Candidate Target Proxies: macro_yield_curve, macro_regime`, khiến LLM sinh ra `target_proxies: ['macro_yield_curve', ...]` không thể tra cứu trên Catalog cổ phiếu.

### 1.2. Giả định (Assumptions)
- Khi `research_agent` hoặc `thematic_research` trích xuất các candidate proxies từ bài báo hoặc dữ liệu ngoài, cần phải lọc bỏ các token có nguồn gốc vĩ mô thuần túy (`macro_*`, `t10y2y`, `vixcls`, `yield_curve`, `fed_funds`).

### 1.3. Đề xuất cải tiến (Proposals)
- **Cải tiến 1 (Theme-Driven Querying & Sync):** Cho phép `research_agent` và `hypothesis_agent` tiếp nhận `active_theme` được chọn từ `ThemeBanditEngine`, bảo đảm tài liệu được trích xuất và chủ đề đề xuất đồng nhất 100%.
- **Cải tiến 2 (Macro Proxy Filtering):** Lọc bỏ tất cả các macro-only keywords khỏi `Candidate Target Proxies` khi xây dựng prompt cho bài toán cổ phiếu riêng lẻ. Chỉ lưu giữ thông tin vĩ mô trong phần `Market Regime Insight`.

### 1.4. Quyết định (Decisions)
- Tiến hành cập nhật trực tiếp tại tầng tổng hợp `ResearchPacket` và prompt builder trong `src/brain_research/graph/autonomous.py` và `src/brain_research/application/thematic_research.py` (hoặc `research.py`).

---

## 2. Phạm vi Kỹ thuật (Scope of Work)

### 2.1. In-Scope
1. **Macro Proxy Filtering:**
   - Cập nhật logic trích xuất hoặc format candidate proxies trong `autonomous.py` (hoặc builder liên quan) để lọc bỏ các định danh vĩ mô không phải trường cổ phiếu (`macro_yield_curve`, `macro_regime`, `t10y2y`, `vixcls`, v.v.).
2. **Theme-Driven Hypothesis Context:**
   - Bảo đảm `hypothesis_agent` và `research_agent` đồng bộ `active_theme`.
   - Khi có theme được chọn, các suggested categories và keywords phải phản ánh chính xác 7 danh mục Brain hợp lệ theo đúng theme đó.
3. **Unit Tests (TDD):**
   - Viết các test case kiểm tra việc lọc macro proxies và tính đồng bộ của theme trong `tests/unit/test_llm_hypothesis_formulation.py` và `tests/unit/test_thematic_research.py`.

### 2.2. Out-of-Scope
- Không thay đổi thuật toán Bandit UCB (`ThemeBanditEngine`).
- Không can thiệp vào các agent phía sau (`expression_agent`, `browser_simulate`).

---

## 3. Tiêu chí Nghiệm thu (Acceptance Criteria)

- [ ] **AC-1 (Macro Proxy Cleanliness):** Chuỗi `Candidate Target Proxies` đưa vào prompt của `hypothesis_agent` tuyệt đối không chứa các từ khóa vĩ mô (`macro_yield_curve`, `macro_regime`, `t10y2y`, `vixcls`). Thông tin vĩ mô chỉ xuất hiện trong `Market Regime Insight`.
- [ ] **AC-2 (Theme Alignment):** Theme được gợi ý trong User Prompt (`Recommended Exploration Theme`) phải tương ứng chặt chẽ với gợi ý danh mục và từ khóa mục tiêu, không bị đè bởi các category không hợp lệ.
- [ ] **AC-3 (100% Test Pass):** Toàn bộ unit test suite liên quan đến hypothesis và theme chạy thành công 100% không có lỗi linter.

---

## 4. Kế hoạch Rollback

- Toàn bộ thay đổi là phi phá hủy (non-breaking) và nằm ở tầng tiền xử lý prompt/filter. Trong trường hợp xảy ra ngoại lệ, fallback filter sẽ trả về danh sách proxy gốc đã qua sanitization cơ bản.
