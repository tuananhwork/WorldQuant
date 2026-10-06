# Kế hoạch Triển khai: Đột Biến Sâu AST, Thăm Dò Tín Hiệu Hai Chiều và Khử Mớm Bài Cấu Trúc Khỏi Prompt (ADR-154)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-02  
**Tác giả / Agent:** Lead Quantitative Researcher & System Architect  
**Mục tiêu:** Thực thi các quyết định kiến trúc tại ADR-154 nhằm khắc phục tình trạng alpha chất lượng kém qua 3 trụ cột kỹ thuật:
1. Thanh lọc Prompt theo `docs/dev_rules/LLM_PROMPT_RULES.md`: 100% English, 0 sample alphas, xóa bỏ mớm bài cấu trúc `structural_guidance`.
2. Nâng cấp Optimizer Đột biến sâu (`AlphaOptimizerEngine`): Bổ sung `reverse` khi Sharpe âm, sweep dải decay rộng cho dữ liệu cơ bản/ước tính, và tự động sửa phép trừ biến kế toán thành tỷ số tài chính.
3. Mở rộng Cổng Viability trong `decision_promotion.py`: Tiếp nhận alpha inverted tiềm năng cao để chuyển qua Optimizer đảo chiều.

**Nguồn tham chiếu:**
- `docs/decisions/154-deep-ast-optimization-frequency-matched-decay-and-bidirectional-probing.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

**Phạm vi tác động:**
- `src/brain_research/application/generation/generator.py`
- `src/brain_research/application/optimizer.py`
- `src/brain_research/graph/nodes/decision_promotion.py`
- `tests/unit/test_deep_ast_optimizer_and_prompt_hygiene.py`

---

## 1. Các Giai đoạn Thực thi (Execution Phases)

### Giai đoạn 1: Thanh lọc Prompt trong `generator.py`
- Xóa bỏ đoạn `structural_guidance` cưỡng bức (lines 608-618).
- Bổ sung 2 nguyên lý toán học tổng quát vào `ABSTRACT_MATH_PRIMITIVES` (Scale Invariance on Extensive Financial Measures & Directional Hypothesis Symmetry).
- Đảm bảo 100% tiếng Anh chuẩn kỹ thuật định lượng và không có sample alpha nào.

### Giai đoạn 2: Nâng cấp `AlphaOptimizerEngine` trong `optimizer.py`
- Khi `has_negative_sharpe` hoặc `observed_sharpe < -0.30`: Tự động thêm `reverse(core_expr)` và `reverse(norm_expr)` vào `priority_variants`.
- Bổ sung dải decay sâu `[6, 8, 10, 12, 16]` khi alpha chứa dữ liệu báo cáo tài chính hoặc ước tính phân tích.
- Tích hợp `convert_subtractions_to_financial_ratios(core_expr)` khi phát hiện `subtract(` giữa các biến kế toán quy mô.

### Giai đoạn 3: Mở rộng Cổng Viability trong `decision_promotion.py`
- Cập nhật `is_candidate_viable` trong `_optimize_agent` để chấp nhận alpha có Sharpe <= -0.90 * min_sharpe và |PnL| >= $1,000,000.

### Giai đoạn 4: Viết Unit Tests & Kiểm chứng
- Tạo test suite mới `tests/unit/test_deep_ast_optimizer_and_prompt_hygiene.py`.
- Chạy toàn bộ test suite `uv run pytest tests/unit -m "not slow" -q`.
- Kiểm tra linting và typing: `uv run ruff check src tests main.py` và `uv run mypy src/brain_research main.py`.
