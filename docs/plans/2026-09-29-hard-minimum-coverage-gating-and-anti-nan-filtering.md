# Kế hoạch Triển khai: Thiết Lập Cổng Cứng Độ Phủ Dữ Liệu Tối Thiểu (Hard Minimum Coverage Gating) và Chặn Rơi Rụng Cổ Phiếu Do NaN (Anti-NaN Filtering)

**Trạng thái:** APPROVED  
**Ngày tạo:** 2026-09-29  
**Tác giả / Role:** Principal Quantitative Architect & Data Engineer  
**Mục tiêu:** Khắc phục triệt để hiện tượng rò rỉ các trường dữ liệu thưa thớt (độ phủ thấp 38%-50% như R&D, SG&A) vào Prompt và biểu thức Alpha. Nâng cấp cổng lọc cứng `min_coverage` trong quy trình sinh biểu thức lên $0.65$ cho Universe `TOP3000` và áp dụng điểm phạt dứt điểm (`-100.0`) trong `context_compiler.py` đối với các trường có độ phủ $< 0.65$.

---

## 1. Bối cảnh & Nguyên nhân Cốt lõi (Root Cause)

Từ kết quả kiểm toán trace `5c1dad2c7adef1d3e5db8e40159552f7` (chạy trên commit ADR-130):
1. **Lực hút từ khóa mạnh hơn mức phạt mềm:**
   - Trong ADR-130, mức phạt độ phủ thấp chỉ đặt là `score -= 4.0`.
   - Tuy nhiên, khi một trường khớp đúng từ khóa (`research_development_expense`), nó nhận được $+18$ đến $+22$ điểm cộng. Điểm cộng này hoàn toàn đè bẹp mức phạt `-4.0`, khiến trường có độ phủ chỉ $37.97\%$ (`research_development_expense_actual_value`) vẫn lọt vào Top 20.
2. **Cổng cứng mặc định trong `generation.py` quá thấp:**
   - Dòng 2732: `sim_min_cov = kwargs.get("min_coverage", 0.30)`. Ngưỡng $30\%$ cho phép các trường thiếu dữ liệu trầm trọng vượt qua vòng lọc siêu dữ liệu ban đầu.
   - Khi đưa vào biểu thức cộng dòng tiền trên Universe TOP3000, $60\%$ cổ phiếu bị biến thành NaN, dẫn đến sụp đổ chỉ số (`LOW_SUB_UNIVERSE_SHARPE` và `CONCENTRATED_WEIGHT`).

---

## 2. Kế hoạch Triển khai (Execution Plan)

### Pha 1: Docs-First & TDD
- Soạn thảo ADR 131 và cập nhật `docs/decisions/README.md`.
- Viết test mới trong `tests/unit/test_hard_coverage_gating.py` kiểm chứng:
  - Một trường có `coverage = 0.38` (kể cả khi trùng khớp từ khóa 100%) bắt buộc phải bị loại bỏ khỏi `selected_prompt_fields` khi `min_coverage = 0.65`.
  - Mặc định của `generation.py` cho `TOP3000` tự động nâng lên $0.65$.

### Pha 2: Triển khai Mã Nguồn
- **`src/brain_research/application/generation.py`:**
  Nâng `min_coverage` mặc định từ `0.30` lên `0.65` cho các Universe chuẩn (`TOP3000`, `TOP2000`, `TOP1000`, `TOP500`).
- **`src/brain_research/application/context_compiler.py`:**
  Trong `lexical_score_field()`, biến mức phạt mềm `-4.0` thành điểm loại trừ dứt điểm (`score -= 100.0`) cho bất kỳ trường nào có `coverage < 0.65` (trừ khi trường đó nằm trong danh sách bắt buộc `req_intent_set`).

### Pha 3: Kiểm chứng & Commit
- Chạy toàn bộ test suites, Ruff linter, compileall syntax check.
- Commit theo quy chuẩn Conventional Commits.
