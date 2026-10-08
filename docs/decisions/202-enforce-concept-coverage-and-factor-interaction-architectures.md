# Quyết định Kiến trúc 202: Thực Thi Khớp 100% Khái Niệm Giả Thuyết Cho DataCartographer và Tương Tác Nhân Tố Phi Tuyến Cho Modeler (Enforce 100% Concept Coverage Checklist and Non-Linear Factor Interaction)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-08  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Nâng cao chất lượng alpha và độ khớp giữa Giả thuyết - Datafields - Biểu thức: (1) Ép buộc `DataCartographerAgent` phải duyệt qua checklist 100% các khái niệm trong `target_concepts`, cấm tình trạng dừng sớm bỏ rơi các trụ cột quan trọng (như Option Volatility Skew hay Fundamental Ratios); (2) Bổ sung chỉ dẫn cấu trúc tương tác nhân tố (Factor Interaction Directives) cho LLM Modeler (`AlphaGenerator`), ưu tiên các cấu trúc định lượng chuẩn mực (như tỷ số tín hiệu trên rủi ro/độ phân kỳ `divide(ts_delta(metric), add(dispersion, epsilon))`, nhân điều kiện `multiply(reversal, anomaly_rank)`) thay vì chỉ dùng phép cộng dồn tuyến tính ngây thơ `add(rank_a, rank_b)`.  

**Nguồn tham chiếu:**  
- docs/dev_rules/AI_DOCUMENT_RULES.md  
- docs/dev_rules/LLM_PROMPT_RULES.md  
- docs/decisions/181-data-cartographer-autonomous-tool-harness.md  
- docs/decisions/201-complete-purge-of-factor-theme-and-hardcoded-thematic-residue.md  
- Bằng chứng kiểm toán thực nghiệm: Trace `c54f80a20945c20b7873c79847bdcff6` (Candidate 1 dùng `add(rank, rank, rank)` đạt Sharpe -0.07, trong khi Candidate 3 dùng tương tác tỷ số `divide(ts_delta, dispersion)` đạt Sharpe +0.79, PnL +1.47M USD).  

**Phạm vi tác động:**  
- `src/brain_research/llm_contracts/cartography/prompts.py`  
- `src/brain_research/agents/data_cartographer/prompts.py`  
- `src/brain_research/agents/data_cartographer/tools.py`  
- `src/brain_research/application/generation/generator.py`  
- `tests/unit/test_concept_coverage_and_factor_interaction_adr202.py`  

---

## 1. Bối cảnh & Điểm Cần Cải Thiện (Context & Problem Statement)

Kiểm toán trace `c54f80a20945c20b7873c79847bdcff6` cho thấy:
1. **Lỗi bỏ rơi trụ cột khái niệm (Dropped Concept):**
   - Giả thuyết lượng hóa đưa ra 4 khái niệm: (1) Reversal, (2) Analyst EPS Revisions, (3) Forecast Dispersion, (4) Option Implied Volatility Skew.
   - Tuy nhiên `DataCartographerAgent` sau 2 lượt gọi tool đã vội vàng finalize, chỉ chọn trường Analyst và Price/Volume, bỏ rơi hoàn toàn trụ cột Option Skew.
2. **Lỗi mô hình hóa ngây thơ (Naive Linear Addition):**
   - Khi Modeler ghép các trường được chọn bằng phép cộng rời rạc `add(rank(A), rank(B), rank(C))`, Sharpe bị âm (-0.07).
   - Ngược lại, khi Modeler ghép theo cấu trúc tương tác tỷ số kinh tế:
     $$\text{group\_rank}\left(\frac{\text{ts\_delta}(\text{eps\_mean}, 40)}{\text{eps\_std} + 0.01}\right) - \text{ts\_rank}(\text{returns}, 10)$$
     Sharpe lập tức đạt **+0.79**, PnL đạt **+1,475,381 USD** và Drawdown chỉ **6.65%**!

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### A. Ràng Buộc Bắt Buộc Khớp Đủ Khái Niệm (Mandatory Concept Checklist)
1. **Trong Prompt của DataCartographer (`llm_contracts/cartography/prompts.py` & `agents/data_cartographer/prompts.py`):**
   - Bổ sung quy tắc bắt buộc:
     `MANDATORY COMPLETE CONCEPT COVERAGE: You MUST query tools and map at least one authoritative catalog datafield for EVERY individual concept listed in target_concepts. Never omit an economic pillar (e.g. if the hypothesis requires option skew, analyst dispersion, and fundamental cash flow, you MUST include fields for all three).`
2. **Cơ chế Fallback Key Chắc Chắn:**
   - Đảm bảo trong `DataCartographerTools.find_fields_by_semantic_concept`, mọi kết quả trả về luôn có trường `similarity_score` hoặc `match_relevance` đồng nhất.

### B. Chỉ Dẫn Tương Tác Nhân Tố Nâng Cao Cho Modeler (Advanced Factor Interaction)
1. **Bổ sung chỉ dẫn kiến trúc biểu thức trong `AlphaGenerator` (`generator.py`):**
   - **Tương tác chuẩn hóa (Ratio / Dispersion Scaling):** Khuyến khích sử dụng tỷ số giữa biến động tín hiệu và thước đo rủi ro/độ bất định (ví dụ: `divide(ts_delta(estimate, 20), add(dispersion, 0.01))`, `divide(surprise, add(realized_volatility, 0.001))`).
   - **Trực giao hóa & Điều kiện hóa (Cross-Sectional Interaction):** Khuyến khích nhân điều kiện `multiply(reversal_rank, surprise_rank)` hoặc phân rẽ regime để tạo alpha phi tuyến tính thay vì chỉ cộng tuyến tính.

---

## 3. Tiêu chí Nghiệm thu (Acceptance Criteria)

1. **Unit Test TDD (`tests/unit/test_concept_coverage_and_factor_interaction_adr202.py`):**
   - Kiểm chứng prompt của DataCartographer chứa chỉ dẫn checklist bắt buộc 100% concepts.
   - Kiểm chứng prompt của AlphaGenerator chứa chỉ dẫn Factor Interaction.
   - Kiểm chứng `DataCartographerTools` trả về kết quả đồng nhất có `similarity_score`.
2. **Linter & Type Check:**
   - `uv run ruff check src tests main.py` đạt 0 lỗi.
   - `uv run python -m compileall -q src tests main.py` đạt exit code 0.
