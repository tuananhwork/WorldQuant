# Đặc tả Kỹ thuật — Nâng Cấp Toàn Diện Tầng Hypothesis, Phá Vỡ Điểm Nghẽn Theme Bandit và Tối Ưu Hóa Đa Nguồn Nghiên Cứu

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-08  
**Mục tiêu:** Đặc tả kiến trúc và hợp đồng kỹ thuật nhằm giải quyết dứt điểm lỗi nghẽn theme (Theme Stagnation Bug), hỗ trợ cơ chế quản lý Pool/Queue giả thuyết, bổ sung LLM-driven Pivot Reflection khi giả thuyết bị bác bỏ, và nâng cấp khả năng chịu lỗi đa nguồn (arXiv, FRED, SEC, Catalog).  

**Nguồn tham chiếu:**
- Quyết định kiến trúc `docs/decisions/40-hypothesis-system-overhaul-and-multi-source-diversity.md`
- `src/brain_research/graph/autonomous.py` (node `_hypothesis_agent`, logic pivot và theme bandit)
- `src/brain_research/application/theme_diversification.py` (`ThemeBanditEngine`, `THEME_GUIDANCE_CATALOG`)
- `src/brain_research/application/thematic_research.py` (bộ thu thập và bóc tách arXiv, FRED, SEC)
- `src/brain_research/application/research.py` (`ResearchPacketBuilder`, `SourceCollector`)
- `src/brain_research/domain/memory.py` (`ResearchMemory`)
- `src/brain_research/domain/models.py` (`ResearchHypothesis`, `HypothesisFormulation`)

**Assumptions:**
1. LLM Client (`OpenAICompatibleClient`) hỗ trợ `complete_json` với Pydantic schema validation.
2. Không phá vỡ cấu trúc hợp đồng `GraphState` và tính tương thích ngược của các checkpoint hiện có.
3. Khi không có kết nối internet hoặc API ngoài bị rate-limit (ví dụ arXiv 429), hệ thống phải tự động fallback êm dịu mà không dừng luồng.

**Người/agent tạo:** AI Quant Architecture Lead  
**Change log:** 2026-09-08 — Khởi tạo đặc tả kỹ thuật sau probe thực nghiệm.

---

## 1. Phân Tích Nguyên Nhân & Vấn Đề Kỹ Thuật

### 1.1. Lỗi Nghẽn Theme Stagnation trong ThemeBanditEngine
- Trong `_hypothesis_agent`:
  ```python
  bandit = ThemeBanditEngine()
  recent_theme_tags = [h.tags[0] for h in current.hypotheses if h.tags]
  active_theme = bandit.select_next_theme(recent_theme_tags)
  ```
- Khi giả thuyết được tạo, tag được gán là:
  ```python
  hyp = ResearchHypothesis(..., tags=["llm_formulated_hypothesis", "initial_hypothesis"])
  ```
- `h.tags[0]` là `"llm_formulated_hypothesis"`. Hàm `normalize_theme` không thể chuẩn hóa tag này, nên mảng `forbidden` luôn rỗng.
- Mỗi lần node thực thi lại khởi tạo `bandit = ThemeBanditEngine()` với `trials = {t: 0}`. Theo quy tắc UCB1:
  ```python
  unexplored = [t for t in eligible if self.trials[t] == 0]
  if unexplored:
      return unexplored[0] # Luôn là self.themes[0] == InvestmentThemeEnum.ANALYST_CONSENSUS
  ```
- **Hệ quả:** Mọi chu kỳ đều chọn `ANALYST_CONSENSUS`. 100% giả thuyết bị bó hẹp trong earnings revision drift.

### 1.2. Thiếu LLM Reasoning trong Pha Pivot
- Khi giả thuyết bị bác bỏ (`is_pivot = True`), hệ thống hiện tại sử dụng `ResearchPlanner.formulate_hypothesis_from_opportunity()` với template chuỗi cứng:
  ```python
  statement = f"{opportunity.title}: {opportunity.economic_rationale}"
  ```
- Hệ thống không gửi thông tin chẩn đoán tại sao giả thuyết trước thất bại (Sharpe thấp, Turnover vượt trần 0.70, hay vi phạm correlation) về cho LLM để suy luận giả thuyết khắc phục.

### 1.3. Nguồn Nghiên Cứu arXiv Bị Rate-Limit (429) & Thiếu Fallback Đa Tầng
- arXiv API (`export.arxiv.org`) thường xuyên trả về chuỗi `Rate exceeded` khi không có proxy phân tán. Khi gặp lỗi này, nếu không chuyển vùng ngay sang chuỗi vĩ mô FRED hoặc báo cáo SEC XBRL, hệ thống bị mất bằng chứng thực nghiệm và rơi vào synthetic fallback rỗng.

---

## 2. Đặc Tả Thiết Kế Chi Tiết

### 2.1. Chuẩn Hóa Theme Tagging & Bền Vững Hóa ThemeBanditEngine
1. **Lưu trữ Trạng Thái Bandit:**
   - Bổ sung `to_dict()` và `from_dict(data: dict[str, Any])` trong `ThemeBanditEngine`.
   - Lưu trữ `theme_bandit_state` trong `ResearchMemory` (hoặc `GraphState`) bao gồm `trials`, `successes`, và `total_reward`.
   - Khi node `_hypothesis_agent` bắt đầu, khôi phục bandit từ `state.research_memory` nếu có.
2. **Gắn Tag Chuẩn:**
   - Giả thuyết mới bắt buộc phải chứa tên theme trong tags:
     ```python
     tags=[active_theme.value, "llm_formulated_hypothesis", "initial_hypothesis"]
     ```
3. **Trích Xuất Theme Tags Toàn Diện:**
   - Thay vì chỉ đọc `h.tags[0]`, quét toàn bộ các phần tử trong `h.tags` để tìm phần tử khớp với `InvestmentThemeEnum`:
     ```python
     recent_theme_tags = []
     for h in current.hypotheses:
         for tag in (h.tags or []):
             try:
                 norm = bandit.normalize_theme(tag)
                 recent_theme_tags.append(norm)
                 break
             except ValueError:
                 continue
     ```

### 2.2. Hàng Đợi Giả Thuyết & Pool Giả Thuyết (Hypothesis Queue)
1. Thêm trường `hypothesis_queue: list[dict[str, Any]] = Field(default_factory=list)` vào `ResearchMemory` (và hỗ trợ trích xuất trong state).
2. Khi khởi tạo hoặc khi rảnh rỗi, hệ thống có thể duy trì các giả thuyết dự bị từ các theme trực giao khác nhau trong `hypothesis_queue`.
3. Khi cần đổi hướng nghiên cứu (`is_pivot = True`), nếu trong hàng đợi có giả thuyết chờ (`status == PROPOSED`), hệ thống có thể lấy ngay ra thực thi.

### 2.3. LLM-Driven Pivot & Falsification Reflection Loop
1. Khi `is_pivot = True` và có LLM Client:
   - Thu thập thông tin giả thuyết thất bại gần nhất (`current.current_hypothesis`), bao gồm:
     * Tên giả thuyết và cơ chế cũ.
     * Tiêu chí bác bỏ vi phạm (ví dụ: Sharpe thực tế kém, Turnover thực tế quá cao, hoặc Alpha bị bác bỏ bởi policy).
   - Chọn theme tiếp theo từ Bandit (bảo đảm khác biệt với 2 theme gần nhất).
   - Gọi `client.complete_json()` với prompt phản biện định lượng:
     ```text
     PREVIOUS HYPOTHESIS FALSIFIED:
     Title: {prev_hyp.title}
     Statement: {prev_hyp.statement}
     Failure Mode: Simulated performance failed quantitative thresholds.
     NEW THEME TO EXPLORE: {active_theme.value.upper()}
     MANDATE: Formulate a novel, orthogonal hypothesis exploring an alternative economic mechanism
     that resolves the prior failure modes (e.g. higher signal selectivity, lower turnover, alternative datasets).
     ```
   - Khởi tạo `ResearchHypothesis` với tag `[active_theme.value, "llm_pivoted_hypothesis"]`.
2. Nếu LLM Client không khả dụng, giữ nguyên fallback an toàn sang `ResearchOpportunityEngine` và template `planner.py`.

### 2.4. Resilient Multi-Source Ingestion & Fallback Hierarchy
1. Trong `fetch_thematic_papers` và `ResearchAgent`:
   - Khi fetch arXiv gặp lỗi `Rate exceeded` hoặc timeout, tự động chuyển hướng trích xuất dữ liệu từ các nguồn còn lại trong gói: FRED vĩ mô (`parse_fred_csv`) và SEC EDGAR XBRL (`parse_sec_facts`).
   - Đảm bảo `ResearchPacket.claims` luôn chứa bằng chứng thực nghiệm hợp lệ từ ít nhất 1 nguồn chính thức.

---

## 3. Kế Hoạch Triển Khai & Phân Công Nhiệm Vụ (Task Delegation)

### Subagent 1: Implementation Subagent
- **Phạm vi:**
  1. Cập nhật `src/brain_research/application/theme_diversification.py` (`to_dict`, `from_dict`, an toàn hóa `normalize_theme`).
  2. Cập nhật `src/brain_research/domain/memory.py` (hỗ trợ `theme_bandit_state` và `hypothesis_queue`).
  3. Cập nhật `src/brain_research/graph/autonomous.py` (`_hypothesis_agent`):
     - Khôi phục và cập nhật `ThemeBanditEngine` qua `state.research_memory`.
     - Quét toàn bộ tags để lấy `recent_theme_tags`.
     - Gắn `active_theme.value` vào tags của mọi hypothesis mới sinh.
     - Tích hợp **LLM Pivot Reflection** khi `is_pivot = True`.
  4. Cập nhật `src/brain_research/application/thematic_research.py` (tăng cường khả năng kháng lỗi khi arXiv 429).
  5. Viết unit tests toàn diện trong `tests/unit/test_hypothesis_overhaul.py`.

### Subagent 2: Independent Audit Subagent
- **Phạm vi:**
  1. Kiểm tra diff so với đặc tả kiến trúc Decision 40.
  2. Kiểm tra không phá vỡ quy tắc prompt (100% English, no hardcode formulas).
  3. Chạy toàn bộ test suite (`pytest`), linter (`ruff`), và type checker (`mypy`).

---

## 4. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

- [ ] Thuật toán Bandit luân chuyển chuẩn xác qua tối thiểu 3 theme khác nhau sau 3 vòng lặp liên tiếp.
- [ ] Không còn trường hợp 100% hypothesis bị kẹt ở `analyst_consensus`.
- [ ] Pha Pivot kích hoạt LLM Reflection sinh hypothesis mới có phản biện lỗi cũ khi có LLM client.
- [ ] Bằng chứng chạy thật với LLM thật xác nhận tính đa dạng vượt trội.
- [ ] 100% unit tests pass, ruff clean, mypy clean.
