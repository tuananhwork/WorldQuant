# Quyết định Kiến trúc 215: Xóa Bỏ Dứt Điểm Khung Khái Niệm Theme & Thống Nhất Cơ Chế Khám Phá Thuần Dữ Liệu (Complete Eradication of Thematic Framework & Unification of Dataset-Driven Exploration)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-13  
**Tác giả / Agent:** Lead Quantitative Systems Architect & AI Agent  
**Mục tiêu:** Xóa bỏ dứt điểm 100% tàn dư của khung khái niệm "Theme" trong codebase: (1) Tách rời hàm kiểm tra tương quan trường `check_in_memory_decorrelation` sang `src/brain_research/domain/decorrelation.py`; (2) Khai tử hoàn toàn file `theme_diversification.py` và 2 Enums `FactorTheme`, `InvestmentThemeEnum`; (3) Chuyển đổi toàn diện cơ chế Pivot của LangGraph và Opportunity Discovery sang 100% Dataset-Driven / Category-Driven Exploration; (4) Xóa sạch các từ điển học thuật tĩnh trong `thematic_research.py` và dead code trong `manager.py`, `service.py`.  

**Nguồn tham chiếu:**  
- `docs/plans/2026-10-13-complete-theme-purge-and-dataset-sovereignty-plan.md`  
- `docs/decisions/213-complete-purge-of-factortheme-and-full-catalog-liberation.md`  
- `docs/decisions/201-complete-purge-of-factor-theme-and-hardcoded-thematic-residue.md`  
- `docs/decisions/187-eliminate-rigid-factor-theme-rotation-and-enforce-pure-data-driven-exploration.md`  
- `docs/dev_rules/LLM_PROMPT_RULES.md`  
- `docs/dev_rules/CODEBASE_DESIGN_RULES.md`  

**Phạm vi tác động:**  
- `src/brain_research/domain/decorrelation.py` (Mới)  
- `src/brain_research/application/theme_diversification.py` (Xóa bỏ)  
- `src/brain_research/domain/models.py`  
- `src/brain_research/domain/cartography.py`  
- `src/brain_research/domain/manager.py`  
- `src/brain_research/domain/memory.py`  
- `src/brain_research/graph/nodes/decision_promotion.py`  
- `src/brain_research/graph/nodes/hypothesis_nodes.py`  
- `src/brain_research/graph/nodes/hypothesis_contract.py`  
- `src/brain_research/application/manager.py`  
- `src/brain_research/application/thematic_research.py`  
- `src/brain_research/application/service.py`  
- `tests/`  

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Kiểm toán hệ thống đối chiếu giữa các ADRs trước đây và codebase phát hiện:
1. **Sự tồn tại của Shadow Theme Mesh**: Mặc dù ADR-187, ADR-200, ADR-201 và ADR-213 tuyên bố "Purge / Eliminate" theme cứng, nhưng thực tế mã nguồn vẫn duy trì `FactorTheme`, `InvestmentThemeEnum`, `ThemeBanditEngine` và `theme_diversification.py`.
2. **Trách nhiệm kép của `theme_diversification.py`**: File này vừa giữ bandit xoay theme, vừa chứa hàm an toàn cốt lõi `check_in_memory_decorrelation` (được `decision_promotion.py:1030` gọi để chống Self-Correlation > 0.70). Do chưa bóc tách hàm này ra, file không thể bị xóa bỏ.
3. **LangGraph Hypothesis Pivot vẫn bám víu Theme**: Khi hypothesis bị reject/pivot, node `hypothesis_nodes.py` vẫn gọi `ThemeBanditEngine.select_next_theme()` và tiêm chỉ thị `Exploration Focus: {theme}` vào prompt LLM.
4. **Bẫy ánh xạ tĩnh còn sót lại**: `thematic_research.py` vẫn chứa `THEME_ARXIV_QUERIES` và `THEME_FRED_SERIES`. `manager.py` vẫn duy trì `cat_to_theme` và `ThemeSelector`.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### A. Tách rời Safety Gate Decorrelation
- Chuyển `check_in_memory_decorrelation()` sang `src/brain_research/domain/decorrelation.py`.
- Tái sử dụng `DecorrelationPreCheckResult` trong `domain/models.py`.
- Cập nhật import tại `src/brain_research/graph/nodes/decision_promotion.py:26`.
- Xóa bỏ hoàn toàn file `src/brain_research/application/theme_diversification.py`.

### B. Giải Phóng Hoàn Toàn Khỏi 2 Enums Cứng
- Xóa bỏ `InvestmentThemeEnum` khỏi `domain/models.py`.
- Xóa bỏ `FactorTheme` khỏi `domain/cartography.py`, `domain/manager.py`, `domain/portfolio.py`, `domain/memory.py`.
- Thay thế toàn bộ bằng chuỗi định danh tự do `category: str` hoặc `dataset_id: str`.
- Cập nhật `FactorCartography` theo dõi bão hòa theo `category` trực tiếp từ catalog 4,367 trường.

### C. Chuyển Đổi LangGraph Pivot Sang Dataset Novelty Sampling
- Trong `hypothesis_nodes.py`:
  - Loại bỏ hoàn toàn `ThemeBanditEngine`.
  - Khi `is_pivot`, chuyển sang lấy mẫu category hoặc dataset chưa khai phá từ `DatasetReservoirSampler`.
  - Xóa bỏ câu lệnh ép buộc `Exploration Focus: {active_theme}` và `Exploration Context Guidance` khỏi prompt LLM.

### D. Xóa Bỏ Từ Điển Học Thuật Tĩnh
- Xóa `THEME_ARXIV_QUERIES`, `THEME_FRED_SERIES`, `THEME_DIVERSE_SOURCES` trong `thematic_research.py`.
- `build_thematic_sources()` chỉ nhận `topic: str | None` và `dynamic_keywords: list[str] | None` để sinh query động 100%.
- Xóa `ThemeSelector` và `cat_to_theme` trong `application/manager.py`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tích cực:** Triệt tiêu hoàn toàn sự mâu thuẫn giữa tài liệu và code; LLM được giải phóng 100% khỏi các chiếc hộp đề tài định sẵn; hệ thống vận hành thuần túy dựa trên 14 Datasets và catalog 4,367 trường; mã nguồn tinh gọn và rõ ràng.
- **Rủi ro & Kiểm soát:** Khoảng 32 test files trong `tests/` cần được cập nhật để không còn import các enum và module cũ. Thiết lập test forensic `test_zero_theme_residue_adr215.py` để ngăn chặn bất kỳ sự tái sinh nào của các cấu trúc này.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Zero Residue:** Lệnh quét regex `grep -rn "FactorTheme\|InvestmentThemeEnum\|ThemeBanditEngine\|theme_diversification\|THEME_GUIDANCE_CATALOG\|THEME_ARXIV_QUERIES" src/` trả về đúng 0 kết quả.
2. **Safety Gate:** Test `tests/unit/test_in_memory_decorrelation.py` chạy độc lập đạt 100% PASS.
3. **Code Quality:** `uv run ruff check src tests main.py` và `uv run python -m compileall -q src tests main.py` đạt 0 lỗi.
4. **Test Suite:** Test suite `test_zero_theme_residue_adr215.py` và các test hồi quy cốt lõi đạt 100% PASS.

---

## 5. Báo Cáo Kiểm Toán Sự Cố Runtime (Post-Implementation Trace Audit)

### Hiện tượng 2 Trace Gần Nhất Bị Crash:
- **Trace 1:** `348a752a5f03e63a8ab04b754426ce7b` (Run `run-0a5d78b0-4ca1-4d35-8e47-cc1f4f32b0a0`)
- **Trace 2:** `2cfaae88546b0c2c3ec4912fb4730995` (Run `run-7e011ba4-21f0-4799-a837-0b9d99c9af0c`)

### Nguyên Nhân Gốc Rễ (Root Cause):
Cả 2 trace đều vượt qua các node `load_policy`, `load_catalog`, `research_agent`, `research_manager` thành công. Tuy nhiên, ngay khi chuyển sang `hypothesis_agent`:
- Hàm `_align_hypothesis_to_allocation` tại `hypothesis_contract.py:697` và `713` truy cập thẳng vào `theme.value` mà không kiểm tra thuộc tính (`hasattr(theme, "value")`).
- Vì trong luồng Pure LLM mới, `theme` được truyền vào là `None` (hoặc chuỗi `str`), câu lệnh `theme.value` làm bùng nổ ngoại lệ:
  `AttributeError: 'NoneType' object has no attribute 'value'`.
- Tương tự, tại `planner.py:373` và `422`, hàm `formulate_hypothesis_from_opportunity` truy cập `opportunity.theme.value` trên chuỗi `str`.

### Biện Pháp Khắc Phục (Remediation):
1. **`hypothesis_contract.py:697, 713`**: Trích xuất an toàn `theme_val = theme.value if hasattr(theme, "value") else str(theme or "")`. Chỉ kiểm tra stale theme và gán tag khi `theme_val` tồn tại.
2. **`planner.py:373, 422`**: Trích xuất an toàn `opp_tag = opportunity.theme.value if hasattr(opportunity.theme, "value") else str(...)`.
3. **Bổ sung Test Chặn:** Thêm `test_align_hypothesis_to_allocation_handles_none_and_str_theme` vào `tests/unit/test_zero_theme_residue_adr215.py` bảo đảm 100% không bao giờ tái phát lỗi.

