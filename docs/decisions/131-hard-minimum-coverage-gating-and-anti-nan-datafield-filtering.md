# Quyết định Kiến trúc 131: Thiết Lập Cổng Cứng Độ Phủ Dữ Liệu Tối Thiểu (Hard Minimum Coverage Gating) và Chặn Rơi Rụng Cổ Phiếu Do NaN

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-29  
**Tác giả / Agent:** Principal Quantitative Architect & Research Engineer  
**Mục tiêu:** Chặn đứng 100% hiện tượng rò rỉ các trường dữ liệu thưa thớt (độ phủ thấp < 65% như R&D, SG&A) vào Prompt và biểu thức Alpha. Nâng cấp cổng cứng `min_coverage` mặc định trong `generation.py` từ $0.30$ lên $0.65$ cho Universe `TOP3000` và áp dụng điểm loại trừ dứt điểm (`-100.0`) trong `context_compiler.py` đối với các trường có độ phủ $< 0.65$.  
**Nguồn tham chiếu:**
- `docs/plans/2026-09-29-hard-minimum-coverage-gating-and-anti-nan-filtering.md`
- `docs/decisions/130-dynamic-opportunity-slot-based-field-curation-and-horizon-health-checks.md`
- Kết quả kiểm toán trace: `5c1dad2c7adef1d3e5db8e40159552f7`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
**Phạm vi tác động:**
- `src/brain_research/application/generation.py`
- `src/brain_research/application/context_compiler.py`
- `tests/unit/test_hard_coverage_gating.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong phiên chạy thực nghiệm của trace `5c1dad2c7adef1d3e5db8e40159552f7` (vận hành trên commit ADR-130 `bf05f8a`):
- Hệ thống nghiên cứu đề tài `FUNDAMENTAL_VALUATION` liên quan đến vốn vô hình (Intangible Capital).
- Danh sách 20 trường đưa vào prompt bị thống trị bởi các biến thể R&D có độ phủ chỉ **`0.3797` ($37.97\%$)** (`research_development_expense_actual_value`).
- Khi LLM ghép các trường này vào biểu thức cộng dòng tiền (`add(cash_flow, rd_expense)`), các giá trị NaN làm **$60\%$ cổ phiếu trong Universe TOP3000 bị biến thành NaN**.
- Hậu quả: Toàn bộ 3 ứng viên sinh ra đều thất bại nặng nề (`Sharpe 0.09 - 0.34`, `Fitness 0.02 - 0.17`, vi phạm `LOW_SUB_UNIVERSE_SHARPE` và `CONCENTRATED_WEIGHT`).

**Nguyên nhân kỹ thuật đã được cô lập chính xác:**
1. Tham số mặc định `min_coverage` trong `generation.py` đang đặt là `0.30` (30%). Do $37.97\% \ge 30\%$, trường này vượt qua cổng lọc siêu dữ liệu Stage 1.
2. Mức phạt mềm trong ADR-130 (`score -= 4.0`) quá yếu, bị lấn át hoàn toàn bởi điểm thưởng trùng khớp từ khóa ($+18$ đến $+22$ điểm). Trường $38\%$ vẫn đạt điểm số $+14 ightarrow +18$ và đứng đầu danh sách ứng viên.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Nâng Ngưỡng Cổng Cứng (Hard Gate) Lên $0.65$ trong `generation.py`
- Tại `src/brain_research/application/generation.py`:
  - Thay vì mặc định `min_coverage = 0.30`, hệ thống tự động xác định ngưỡng lọc tối thiểu dựa trên Universe:
    ```python
    # ADR-131: Enforce hard minimum coverage (0.65 for TOP3000 / standard universes)
    # to eliminate low-coverage datafields that cause NaN dropping on large cross-sections.
    default_min_cov = (
        0.65
        if str(sim_universe).upper() in ("TOP3000", "TOP2000", "TOP1000", "TOP500", "")
        else 0.50
    )
    sim_min_cov = kwargs.get("min_coverage", default_min_cov)
    ```
  - Bất kỳ trường nào có độ phủ dưới $65\%$ trên Universe TOP3000 sẽ bị loại ngay từ vòng gửi xe ở Stage 1 của `retrieve_semantic_fields`.

### 2.2. Áp Dụng Điểm Loại Trừ Dứt Điểm (`-100.0`) trong `context_compiler.py`
- Tại `src/brain_research/application/context_compiler.py`:
  - Trong hàm chấm điểm `lexical_score_field(name: str)`:
  - Nâng mức phạt cho trường có `coverage < 0.65` từ `-4.0` lên `-100.0`:
    ```python
    # ADR-131: Insurmountable Low Coverage Health Gate
    # Penalize with -100.0 any field with coverage < 0.65 to ensure keyword matching
    # cannot overpower the coverage gate unless the field is in mandatory required_intent_fields.
    if cov_val is not None and float(cov_val) < 0.65 and name_lower not in req_intent_set:
        score -= 100.0
    ```
  - Mức điểm trừ `-100.0` đảm bảo rằng kể cả khi trường trùng khớp tên $100\%$ và nhận điểm thưởng từ khóa cao nhất ($+25$ điểm), tổng điểm của nó vẫn âm sâu ($-75$ điểm) và không bao giờ có thể lọt vào Top-K.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Ngăn chặn rủi ro NaN:** Triệt tiêu hoàn toàn nguy cơ rụng cổ phiếu do các trường R&D hoặc SG&A thưa thớt.
- **Tính an toàn đối với Test Suites:** Nếu catalog mock trong test không thiết lập `coverage` (`cov_val is None`), hệ thống không áp dụng điểm trừ, đảm bảo 100% tương thích ngược với các bài test cô lập.
- **Ngoại lệ bắt buộc:** Nếu một trường được người dùng hoặc hệ thống intent mapping yêu cầu rõ ràng (`name_lower in req_intent_set`), trường đó được miễn trừ để tránh chặn nhầm.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria)

1. **Unit Test TDD (`tests/unit/test_hard_coverage_gating.py`):**
   - Tạo catalog chứa 1 trường độ phủ thấp ($38\%$) trùng khớp từ khóa 100% và 1 trường độ phủ cao ($90\%$) không trùng từ khóa.
   - Kiểm tra `retrieve_semantic_fields()` loại trừ dứt điểm trường $38\%$.
   - Kiểm tra `generation.py` mặc định `min_coverage = 0.65` cho `TOP3000`.
2. **Linter & Syntax:** `uv run ruff check src tests main.py` và `uv run python -m compileall -q src tests main.py` exit code 0.
3. **Toàn bộ Test Suite:** 100% unit tests pass.
