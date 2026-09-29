# Kế hoạch Triển khai: Chuẩn Hóa Độ Phủ Hiệu Dụng cho Các Trường BCTC Cốt Lõi (`fundamental6`) và Loại Bỏ Dữ Liệu Phụ Lục (`fundamental2` Footnotes)

**Trạng thái:** APPROVED  
**Ngày tạo:** 2026-09-29  
**Tác giả / Role:** Principal Quantitative Architect & Data Engineer  
**Mục tiêu:** Khắc phục hiện tượng "Đảo ngược Dataset" phát hiện qua Trace `621fd41374a2d03b3efce44dd69462db`:
1. Khôi phục các trường BCTC cốt lõi thuộc `fundamental6` (`debt`, `debt_st`, `debt_lt`, `interest_expense`, `ebitda`, `operating_income`, `sales`, `assets`, `equity`, `cashflow_op`, `enterprise_value`...) vốn bị API WorldQuant gán hằng số placeholder `coverage = 0.50` bằng cách gán độ phủ hiệu dụng `eff_cov = 0.90`.
2. Vẫn giữ nguyên việc chặn các trường thực sự thưa thớt như `rd_expense`, `sga_expense` và các biến thể `analyst4` < 65%.
3. Loại bỏ hoàn toàn các trường chú thích phụ lục `fundamental2` (`subcategory == "Footnotes"`, tiền tố `fn_`, `deferred_tax_*`) để ngăn chặn lỗi `CONCENTRATED_WEIGHT` do thiếu dữ liệu thực tế (`longCount ~ 600`).

---

## 1. Phạm vi & Giả định

- **File tác động:**
  - `src/brain_research/application/context_compiler.py`
  - `tests/unit/test_fundamental6_canonical_calibration.py`
  - `docs/decisions/132-fundamental6-canonical-coverage-calibration-and-footnote-exclusion.md`
  - `docs/decisions/README.md`

---

## 2. Các Bước Triển Khai (TDD Red-Green-Refactor)

### Bước 1: Docs-First & TDD (Pha Red)
- Tạo ADR-132 và cập nhật `docs/decisions/README.md`.
- Viết unit test `tests/unit/test_fundamental6_canonical_calibration.py` mô phỏng chính xác bài toán của Trace `621fd41374a2d03b3efce44dd69462db`:
  - Giả thuyết về `short_term_debt`, `floating_debt`, `ebitda_interest_coverage`.
  - Catalog có các trường `fundamental6` (`debt`, `debt_st`, `interest_expense`, `ebitda`) với `coverage = 0.50` và các trường `fundamental2` (`deferred_tax_assets_net_value`, `fn_def_tax_assets_net_a`) với `coverage = 0.82`.
  - Yêu cầu hệ thống phải chọn `debt_st`, `debt`, `interest_expense`, `ebitda` và loại bỏ `deferred_tax_assets_net_value`, `fn_def_tax_assets_net_a`.

### Bước 2: Hiện thực hóa trong `context_compiler.py` (Pha Green)
- Mở rộng `CORE_CANONICAL_FUNDAMENTAL_FIELDS` và `CANONICAL_FUNDAMENTAL_FIELDS` bao gồm các chỉ tiêu BCTC chính của `fundamental6` (không bao gồm `rd_expense`, `sga_expense`).
- Bổ sung từ đồng nghĩa `short_term_debt`, `long_term_debt`, `interest_coverage` vào `CONCEPT_SYNONYMS`.
- Áp dụng hàm tính độ phủ hiệu dụng `eff_cov = 0.90` cho các trường trong `CANONICAL_FUNDAMENTAL_FIELDS` có `coverage >= 0.50`.
- Loại bỏ các trường thuộc `dataset_id == "fundamental2"` hoặc `subcategory == "Footnotes"` hoặc có tiền tố `fn_` / `deferred_tax` ngay tại Stage 1 và `try_add`.

### Bước 3: Kiểm chứng & Commit
- Chạy pytest, ruff, compileall và commit sạch worktree.
