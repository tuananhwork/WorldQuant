# Kế hoạch Thực thi: Khắc phục Triệt để Các Vi phạm Prompt và Chuẩn hóa Hệ thống LLM

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-08  
**Mục tiêu:** Triển khai các giải pháp khắc phục triệt để 5 nhóm vi phạm prompt đã phát hiện sau đợt audit, bảo đảm 100% tuân thủ `docs/dev_rules/LLM_PROMPT_RULES.md`.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/decisions/38-pure-english-prompt-debiasing-and-creative-exploration.md`
- `docs/decisions/README.md`
**Assumption:**
- Tất cả unit tests hiện hành tiếp tục pass mà không làm gãy contract bên ngoài.
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Codex  
**Change log:** 2026-09-08 — Khởi tạo kế hoạch thực thi sửa đổi prompt flow.

---

## 1. Phân công Phạm vi Thực hiện qua Subagents

### Task 1: Subagent 1 — Chuẩn hóa Ngôn ngữ & Khử Sample Alpha trong Chẩn đoán Lỗi
- **Files:** `src/brain_research/application/theme_diversification.py`, `src/brain_research/application/dynamic_diagnostic.py`, `tests/unit/test_dynamic_diagnostic_reflection.py`, `tests/unit/test_hypothesis_and_theme_diversification.py`
- **Nội dung:**
  1. Dịch 100% mô tả 8 themes trong `THEME_GUIDANCE_CATALOG` sang tiếng Anh chuẩn.
  2. Xóa bỏ các sample alpha expressions (`"add(abs(x), 0.001)"`, `"rank(volume)"`, `"rank(cap)"`) trong `dynamic_diagnostic.py`, thay bằng tên toán tử tổng quát (`["add", "abs"]`, `["rank", "multiply"]`).
  3. Cập nhật `build_simulation_diagnostics` để nhận `policy: EvaluationPolicy | None` và sử dụng các ngưỡng động từ policy.
  4. Cập nhật các unit test tương ứng đảm bảo pass.

### Task 2: Subagent 2 — Khử Formula Patterns Priming, Khử Sample Directives & Dọn dẹp Hằng số Chết
- **Files:** `src/brain_research/application/generation.py`, `src/brain_research/graph/autonomous.py`, `src/brain_research/application/analysis.py`, `tests/unit/test_generation.py`
- **Nội dung:**
  1. Trong `generation.py`: Gỡ bỏ việc chèn `Formula patterns extracted from cited sources: ...` vào user prompt. Gỡ bỏ `*packet.formula_patterns` khỏi `raw_expressions` và xóa bỏ +100 priority score bonus.
  2. Trong `generation.py`: Viết lại các Remediation Directives dòng 1144, 1164 và Band 2 mutation dòng 1527 thành các chỉ dẫn toán học/cấu trúc trung lập không chứa tên toán tử hay công thức mẫu ép buộc.
  3. Trong `autonomous.py`: Viết lại `build_evaluation_reflection_feedback` (dòng 1809–1813) thành hướng dẫn trung lập không ép dùng `ts_mean`, `ts_decay_linear` hay `trade_when`. Xóa bỏ hằng số chết trong hypothesis system prompt dòng 546.
  4. Trong `generation.py`: Xóa bỏ `CORE_PROMPT_FIELDS` và chuẩn hóa selection hoàn toàn qua dynamic catalog.
  5. Trong `analysis.py`: Dọn dẹp các hằng số chết tại dòng 871.

## 2. Tiêu chí Nghiệm thu & Rollback
- `uv run pytest tests/unit -m "not slow" -q` pass 100%.
- `uv run ruff check src tests main.py` sạch 0 lỗi.
- `uv run mypy src/brain_research main.py` pass 100%.
- Không còn bất kỳ ký tự tiếng Việt nào trong toàn bộ chuỗi context sinh ra cho LLM.
