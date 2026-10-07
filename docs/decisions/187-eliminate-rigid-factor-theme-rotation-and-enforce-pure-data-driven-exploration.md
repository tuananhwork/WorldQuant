# Quyết định Kiến trúc 187: Xóa Sổ Vòng Lặp Xoay Tròn Theme Cứng và Thực Thi 100% Khám Phá Dựa Trên Dữ Liệu Thực Tế (Eliminate Rigid FactorTheme Rotation & Enforce Pure Data-Driven Exploration)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Xóa bỏ triệt để di sản vòng lặp xoay tròn 7 Theme cứng (`DEFAULT_THEME_CYCLE` gồm 7 giá trị trong `FactorTheme` như `MACRO_CROSS_ASSET`, `PRICE_MOMENTUM_REVERSAL`...) trong `service.py`, `manager.py` và `ThemeSelector`: (1) Chuyển đổi 100% sang cơ chế Khám phá Dựa trên Dữ liệu Thực tế (Pure Data-Driven Exploration) nơi LLM tự do nhìn vào 14 datasets thực tế và bản đồ bão hòa để tự đề xuất chủ đề và danh mục nhân tố; (2) Chấm dứt tình trạng ép buộc LLM nghiên cứu `MACRO_CROSS_ASSET` trong khi sàn WorldQuant Brain không hề có chuỗi dữ liệu vĩ mô toàn cầu độc lập; (3) Cung cấp cho LLM bức tranh chân thực về năng lực của 14 Datasets độc bản và độ mới lạ (`Novelty Score` $1/\sqrt{N}$) để tối ưu hóa tính trực giao danh mục.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/173-decoupled-research-manager-dataset-sampler-and-planner-pass-through.md`
- `docs/decisions/181-data-cartographer-autonomous-tool-harness.md`
- `docs/decisions/185-passed-candidate-promotion-priority-and-robustness-pass-rate-parity.md`
- Forensic trace audits: `1c0272417178be2d8af3555d10d9a7b8` và `106b690e1f9f85caf490dd93a046fc1c`
**Phạm vi tác động:**
- `src/brain_research/application/service.py`
- `src/brain_research/application/manager.py`
- `src/brain_research/application/research_synthesis.py`
- `src/brain_research/domain/manager.py`
- `tests/unit/test_pure_data_driven_exploration_adr187.py`

---

## 1. Bối cảnh & Điểm Gãy Kiến Trúc (Context & Architectural Flaw)

### 1.1. Hiện tượng thực tế
Dù `ADR-173` đã xóa bỏ 21 bài văn mẫu tĩnh (`DYNAMIC_THEME_TEMPLATES`), hệ thống vẫn duy trì một vòng lặp xoay tròn 7 theme cứng trong `service.py` (`_resolve_theme_cross_run`) và `manager.py` (`DEFAULT_THEME_CYCLE`):
```python
DEFAULT_THEME_CYCLE = [
    FactorTheme.ANALYST_SENTIMENT,
    FactorTheme.QUALITY_PROFITABILITY,
    FactorTheme.VOLATILITY_RISK,
    FactorTheme.FUNDAMENTAL_VALUATION,
    FactorTheme.MACRO_CROSS_ASSET,  # <--- Bất hợp lý!
    FactorTheme.VOLUME_LIQUIDITY,
    FactorTheme.PRICE_MOMENTUM_REVERSAL,
]
```
Trước mỗi vòng chạy, bộ điều phối tự động gán cứng một theme từ danh sách trên vào `state["research_topic"]`, ép LLM phải sinh ý tưởng xoay quanh theme đó.

### 1.2. Hậu quả tiêu cực
1. **Ép buộc phi thực tế ở `MACRO_CROSS_ASSET`**:  
   Sàn WorldQuant Brain là sàn cổ phiếu đơn lẻ (single-stock US equities) và không có các chuỗi dữ liệu vĩ mô toàn cầu (như Fed rate, US 10Y Yield, CPI, Oil...). Khi bị ép làm `MACRO_CROSS_ASSET`, LLM tìm kiếm các trường vĩ mô không tồn tại, dẫn đến việc gán bừa dữ liệu và làm hỏng chu kỳ nghiên cứu.
2. **Triệt tiêu quyền tự do định lượng của LLM**:  
   Vi phạm nguyên tắc "Pure LLM Sovereignty" của dự án (`docs/dev_rules/LLM_PROMPT_RULES.md`). LLM bị nhốt trong 7 chiếc hộp cũ rích thay vì được tự do khai phá các miền giao thoa đa tài sản, vi cấu trúc thị trường hay dữ liệu phi cấu trúc (Alternative Datasets).

---

## 2. Quyết định Kiến trúc: 100% Pure Data-Driven Exploration

### 2.1. Giải phóng `service.py` khỏi Vòng Lặp Xoay Tròn Theme Cứng
- Trong `service.py`, khi người dùng không chỉ định `--theme` cụ thể qua CLI:
  - Hệ thống **KHÔNG gán bất kỳ theme cưỡng bức nào**.
  - Truyền `theme = None` vào `PureLLMResearchGenerator.generate_idea()`.
- Khi `theme = None`:
  - Prompt gửi cho LLM không chứa dòng `Target Factor Theme: ...`.
  - Thay vào đó, LLM nhận được danh sách đầy đủ 7 danh mục catalog (`Analyst, Fundamental, Model, News, Option, Price Volume, Social Media`) và tóm tắt năng lực 14 Datasets độc bản từ `DatasetReservoirSampler`.

### 2.2. LLM Tự Sinh và Định Nghĩa `factor_category`
- LLM là người duy nhất quyết định:
  - Tên Anomaly (`anomaly_name`).
  - Danh mục nhân tố cốt lõi (`factor_category`).
  - Cơ chế kinh tế vi mô (`market_mechanism`).
- Hệ thống lưu trữ `factor_category` do LLM tự sinh vào Research Memory để phục vụ tính toán trực giao (`N_eff`) và bản đồ bão hòa, thay vì áp đặt từ trên xuống.

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

- [ ] `service.py` không còn tự động ép vòng lặp `DEFAULT_THEME_CYCLE` khi `theme` không được chỉ định.
- [ ] LLM nhận context mở và tự do sinh `anomaly_name` và `factor_category` theo dữ liệu catalog thực tế.
- [ ] Khi chạy chế độ tự hành, không còn hiện tượng ép buộc `Target Factor Theme: MACRO_CROSS_ASSET`.
- [ ] Toàn bộ unit tests liên quan đạt PASSED 100%.
- [ ] Linter `ruff` đạt 0 lỗi, 0 cảnh báo.
