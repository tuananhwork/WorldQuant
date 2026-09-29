# Quyết định Kiến trúc 132: Chuẩn Hóa Độ Phủ Hiệu Dụng cho Các Trường BCTC Cốt Lõi (`fundamental6`) và Loại Bỏ Dữ Liệu Phụ Lục (`fundamental2` Footnotes)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-29  
**Tác giả / Agent:** Principal Quantitative Architect & Research Engineer  
**Mục tiêu:** Khắc phục hiện tượng "Đảo ngược Dataset" (Dataset Inversion) giữa `fundamental6` và `fundamental2` phát hiện qua kiểm toán Trace `621fd41374a2d03b3efce44dd69462db`. Khôi phục đầy đủ các chỉ tiêu Báo cáo Tài chính (BCTC) cốt lõi của `fundamental6` (`debt`, `debt_st`, `debt_lt`, `interest_expense`, `ebitda`, `operating_income`, `sales`, `assets`, `equity`, `cashflow_op`...) bằng cách hiệu chỉnh độ phủ hiệu dụng (`eff_cov = 0.90`), đồng thời chặn đứng việc rò rỉ các trường thuyết minh phụ lục nhiễu từ `fundamental2` (`Footnotes`, `fn_*`, `deferred_tax_assets_*`).  
**Nguồn tham chiếu:**
- `docs/plans/2026-09-29-fundamental6-canonical-calibration-and-footnote-exclusion.md`
- `docs/decisions/131-hard-minimum-coverage-gating-and-anti-nan-datafield-filtering.md`
- Kiểm toán thực nghiệm Trace: `621fd41374a2d03b3efce44dd69462db`
- Cơ sở dữ liệu danh mục: `data/catalog_snapshot.json`
**Phạm vi tác động:**
- `src/brain_research/application/context_compiler.py`
- `tests/unit/test_fundamental6_canonical_calibration.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Khi kiểm nghiệm Trace `621fd41374a2d03b3efce44dd69462db` sau khi triển khai ngưỡng lọc cứng `min_coverage = 0.65` (ADR-131):
1. **Đặc thù dữ liệu của API WorldQuant Brain trên `fundamental6`:**
   - Trong `data/catalog_snapshot.json`, toàn bộ **886 trường thuộc `dataset_id = "fundamental6"`** (`subcategory = "Fundamental Data"`, chứa các chỉ tiêu BCTC chính yếu như `sales`, `ebitda`, `operating_income`, `debt`, `debt_st`, `debt_lt`, `interest_expense`, `assets`, `equity`) đều bị gán **một hằng số tĩnh `coverage = 0.50`** (`min = 0.5, max = 0.5, unique_covs = 1`).
   - Dù trên thực tế, các chỉ tiêu chuẩn này phủ tới $>95\%$ cổ phiếu trong Universe US TOP3000.
2. **Sự lấn át ngược của `fundamental2` (Footnotes):**
   - Bộ dữ liệu `fundamental2` (`subcategory = "Footnotes"`, gồm các khoản mục chú thích thuyết minh như thuế hoãn lại `deferred_tax_assets_*`, `fn_repayments_of_lt_debt_q`) lại có con số metadata `coverage` từ `0.66` đến `0.85`.
   - Khi áp dụng ngưỡng cứng `coverage >= 0.65`, toàn bộ 886 trường của `fundamental6` bị xóa sổ, khiến nhóm `FUNDAMENTAL` trong Prompt bị lấp đầy bởi 8 trường chú thích thuế hoãn lại của `fundamental2`.
   - Khi chạy mô phỏng thực tế trên sàn, các trường `fn_*` của `fundamental2` chỉ có dữ liệu ở ~1,200 cổ phiếu (`longCount = 618`), gây lỗi `CONCENTRATED_WEIGHT` và Sharpe âm.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Mở rộng Tập Chỉ tiêu BCTC Cốt lõi (`CANONICAL_FUNDAMENTAL_FIELDS`) và Hiệu chỉnh Độ phủ (`eff_cov = 0.90`)
- Cập nhật `CORE_CANONICAL_FUNDAMENTAL_FIELDS` và `CANONICAL_FUNDAMENTAL_FIELDS` trong `context_compiler.py` bao gồm các khoản mục BCTC chính của `fundamental6`:
  - *Bảng cân đối kế toán & Nợ:* `assets`, `assets_curr`, `liabilities`, `liabilities_curr`, `equity`, `debt`, `debt_st`, `debt_lt`, `working_capital`, `invested_capital`, `enterprise_value`, `retained_earnings`, `cash`, `cash_st`, `receivable`, `inventory`, `ppent`, `goodwill`, `bookvalue_ps`, `current_ratio`.
  - *Kết quả kinh doanh & Dòng tiền:* `sales`, `revenue`, `cogs`, `gross_profit`, `gross_margin`, `operating_income`, `operating_expense`, `ebit`, `ebitda`, `interest_expense`, `pretax_income`, `income`, `net_income`, `net_margin`, `eps`, `cashflow`, `cashflow_op`, `capex`, `depre_amort`, `roe`, `roic`, `return_assets`, `return_equity`, `asset_turnover`.
- **Không đưa** `rd_expense` và `sga_expense` vào tập Canonical này (vì R&D thực tế chỉ có ở ~40% công ty và gây lỗi NaN khi cộng trực tiếp).
- Trong Stage 1, `lexical_score_field()` và `try_add()`:
  - Nếu trường nằm trong `CANONICAL_FUNDAMENTAL_FIELDS` và có `coverage >= 0.50`, hệ thống hiệu chỉnh **`eff_cov = 0.90`** để vượt qua cổng `0.65`.

### 2.2. Chặn Đứng Các Trường Chú Thích Phụ Lục (`fundamental2` / `Footnotes`)
- Tại Stage 1 và `try_add()` trong `retrieve_semantic_fields()`:
  - Loại bỏ tất cả các trường có `dataset_id == "fundamental2"`, `subcategory == "Footnotes"`, hoặc tên bắt đầu bằng `fn_` / chứa `deferred_tax` (trừ khi trường đó nằm trong `required_intent_fields` bắt buộc).

### 2.3. Bổ sung Từ đồng nghĩa Ngữ nghĩa (`CONCEPT_SYNONYMS`) cho Nợ & Lãi vay
- Thêm ánh xạ từ đồng nghĩa cho `short_term_debt` (`debt_st`, `current debt`, `floating debt`), `long_term_debt` (`debt_lt`), và `interest_coverage` (`ebitda`, `ebit`, `operating_income`, `interest_expense`) để khớp chính xác từ khóa giả thuyết với tên trường chuẩn trong `fundamental6`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Khôi phục sức mạnh Fundamental:** Đảm bảo các giả thuyết về đòn bẩy nợ, dòng tiền, định giá luôn nhận được các trường chuẩn (`debt_st`, `debt`, `ebitda`, `interest_expense`, `cashflow_op`) có độ phủ thực tế $>95\%$.
- **Bảo toàn lá chắn chống NaN:** Các trường thực sự thưa thớt (`rd_expense`, `research_development_expense_actual_value` 38%, và toàn bộ Footnotes `fn_*`) vẫn bị chặn 100%.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria)

1. **Unit Test TDD (`tests/unit/test_fundamental6_canonical_calibration.py`):**
   - Tái hiện chính xác kịch bản của Trace `621fd41374a2d03b3efce44dd69462db` trên `data/catalog_snapshot.json` (hoặc catalog tương đương).
   - Xác nhận các trường `debt_st`, `debt`, `interest_expense`, `ebitda` (có `coverage = 0.5` trong snapshot) được chọn thành công với `min_coverage = 0.65`.
   - Xác nhận các trường Footnotes (`deferred_tax_assets_*`, `fn_*`) và trường R&D thưa thớt (`rd_expense`, `research_development_expense_actual_value`) bị loại bỏ hoàn toàn.
2. **Linter & Syntax Check:** `uv run ruff check src tests main.py` và `uv run python -m compileall -q src tests main.py` pass 100%.
