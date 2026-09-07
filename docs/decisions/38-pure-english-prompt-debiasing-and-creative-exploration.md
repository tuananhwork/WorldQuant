# Quyết định Kiến trúc: Chuẩn hóa 100% Tiếng Anh Kỹ thuật, Triệt tiêu Hoàn toàn Sample Alpha và Khôi phục Tính Generic Sáng tạo trong Luồng Prompt LLM

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-08  
**Mục tiêu:** Khắc phục triệt để các phát hiện vi phạm sau đợt kiểm toán hệ thống prompt: chuyển toàn bộ 8 mô tả theme sang tiếng Anh chuẩn, loại bỏ các sample alpha expressions trong chẩn đoán lỗi, loại bỏ hoàn toàn việc inject và ưu tiên điểm cho formula_patterns bài báo, trung lập hóa các chỉ thị khắc phục (remediation directives) và tiêm động các ngưỡng chính sách (evaluation policy thresholds) thay cho hằng số chết.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `CLAUDE.md`
- `docs/decisions/README.md`
- `docs/decisions/37-unbiased-alpha-quality-and-diversification-architecture.md`
**Assumption:**
- Context thuần nhất tiếng Anh chuyên ngành tài chính định lượng giúp các Foundation LLM (Gemini, Claude, GPT-4o) tối ưu hóa khả năng suy luận logic, tuân thủ schema JSON và sinh biểu thức FASTEXPR trực giao.
- Việc xóa bỏ sample alpha và formula pattern scraping mở rộng tối đa không gian tìm kiếm, giúp LLM tự do khám phá các alpha mới chưa từng xuất hiện trong quá khứ.
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Codex  
**Change log:** 2026-09-08 — Ban hành quyết định khắc phục toàn diện các vi phạm prompt sau audit.

---

## 1. Bối cảnh & Vấn đề Thực tế

Đợt audit toàn diện ngày 2026-09-08 đã phát hiện 5 nhóm vi phạm đối với quy tắc phát triển mới `docs/dev_rules/LLM_PROMPT_RULES.md`:
1. **Tiếng Việt trong Theme Guidance Catalog (`theme_diversification.py`, dòng 18–142):**
   8 chủ đề đầu tư chứa các đoạn mô tả tiếng Việt được tiêm trực tiếp vào user prompt sinh giả thuyết tại `autonomous.py` (dòng 560), gây ra hiện tượng code-switching làm suy giảm chất lượng sinh giả thuyết của LLM.
2. **Hardcoded Sample Alphas trong Dynamic Diagnostic (`dynamic_diagnostic.py`, dòng 143 & 218):**
   Gợi ý toán tử chứa các biểu thức hoàn chỉnh như `"add(abs(x), 0.001)"`, `"rank(volume)"`, `"rank(cap)"` mâu thuẫn trực tiếp với nguyên tắc Zero Sample Alpha.
3. **Formula Patterns Priming & Priority Bypass (`generation.py`, dòng 1638–1641, 1691–1694, 1714–1718):**
   Đưa chuỗi `formula_patterns` thô từ bài báo vào user prompt, tự động gộp vào danh sách biểu thức và cộng +100 điểm thưởng làm triệt tiêu tính sáng tạo của mô hình.
4. **Chỉ đạo Toán tử Cưỡng bức (Prescriptive Directives):**
   Các thông điệp khắc phục vi phạm turnover và weight trong `generation.py` (dòng 1144, 1164, 1527) và `autonomous.py` (dòng 1809–1813) ra lệnh cứng cho LLM phải dùng các toán tử cụ thể (`ts_decay_linear`, `group_rank`, `group_neutralize`, `trade_when`).
5. **Magic Numbers và Static Catalog Fields:**
   Các ngưỡng `0.70`, `0.01`, `1.25`, `1.0`, `0.37`, `0.10` bị hardcode trong `dynamic_diagnostic.py`, `autonomous.py` và `analysis.py`; tuple `CORE_PROMPT_FIELDS` tĩnh vẫn còn tồn tại trong `generation.py`.

---

## 2. Quyết định Kiến trúc Chốt

1. **Chuẩn hóa Tiếng Anh 100% cho Theme Guidance:**
   - Dịch toàn bộ các trường `description` của 8 theme trong `THEME_GUIDANCE_CATALOG` (`theme_diversification.py`) sang tiếng Anh chuẩn kỹ thuật định lượng (Standard Quantitative Finance English).
2. **Khử Sample Alpha trong Chẩn đoán Lỗi:**
   - Sửa `suggested_operators` trong `dynamic_diagnostic.py`: thay `"add(abs(x), 0.001)"` thành `["add", "abs"]`; thay `"rank(volume)"`, `"rank(cap)"` thành `["rank", "multiply"]` và cập nhật rationale/trade-offs thành các nguyên lý trung lập.
3. **Triệt tiêu Formula Pattern Priming:**
   - Xóa bỏ việc chèn `Formula patterns extracted from cited sources: ...` vào user prompt trong `generation.py`.
   - Xóa bỏ việc đưa `*packet.formula_patterns` vào `raw_expressions` và xóa bỏ logic cộng +100 điểm ưu tiên cho biểu thức trùng bài báo. Chỉ sử dụng các thành phần kinh tế định tính (Anomaly, Mechanism, Direction, Horizon).
4. **Trung lập hóa Chỉ thị Khắc phục (Generic Remediation):**
   - Viết lại `_format_compact_experiment_feedback` trong `generation.py` và `build_evaluation_reflection_feedback` trong `autonomous.py` để chỉ thông báo hiện tượng định lượng (ví dụ: turnover vượt ngưỡng chính sách) và gợi ý các hướng cấu trúc tổng quát (regime conditioning, structural persistence, multi-scale smoothing, balance exposure) mà không ép dùng toán tử cụ thể.
   - Sửa chỉ thị đột biến Band 2 tại `generation.py` (dòng 1527) thành hướng dẫn tối ưu tham số và cấu trúc trung lập.
5. **Tiêm động Policy & Dọn dẹp Hằng số Chết:**
   - Cập nhật `build_simulation_diagnostics` trong `dynamic_diagnostic.py` để nhận đối tượng `EvaluationPolicy | None` và đọc động các ngưỡng `max_turnover`, `min_turnover`, `min_sharpe`, `min_fitness`.
   - Xóa bỏ các hằng số cứng `Sharpe < 1.25, Turnover > 0.70` trong prompt sinh giả thuyết tại `autonomous.py`.
   - Dọn dẹp `CORE_PROMPT_FIELDS` trong `generation.py` và chuyển hoàn toàn sang Dynamic Semantic Retrieval.
   - Sửa `analysis.py` để so sánh linh hoạt không phụ thuộc hằng số chết.

---

## 3. Kế hoạch Kiểm chứng

- Chạy toàn bộ test suite: `pytest tests/unit -m "not slow" -q`
- Kiểm tra linting và typing: `ruff check .` và `mypy src/brain_research main.py`
- Kiểm toán lại không còn ký tự tiếng Việt trong bất kỳ prompt context nào.
