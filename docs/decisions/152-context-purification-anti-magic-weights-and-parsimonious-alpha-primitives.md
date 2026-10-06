# Quyết định Kiến trúc 152: Làm Sạch Ngữ Cảnh Dữ Liệu Theo Đề Tài, Triệt Tiêu Trọng Số Ma Thuật và Chuẩn Hóa Mẫu Hình Toán Học Parsimonious

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-01  
**Tác giả / Agent:** Lead Quantitative Validation Engineer & System Architect  
**Mục tiêu:** Khắc phục triệt để sự cố suy giảm chất lượng Alpha do lỗi hợp thành 3 tầng (Compounding Failure) phát hiện qua kiểm toán Trace `c6c9d783b9dca49eecb6d39d3301e5bf` (11/15 alphas bị Sharpe âm, 100% rớt sàn):
1. **Làm sạch bộ lọc trường theo Đề tài & Chân trời đầu tư (`formatting.py`):** Khi đề tài là `VOLUME_LIQUIDITY` (hoặc các chủ đề tần số ngày), tuyệt đối không đưa vào Prompt các trường dữ liệu lạc quẻ (như `option_breakeven_1080` kỳ hạn 3 năm, `forward_price_90`, hay các trường ước tính tổng tài sản BCTC quý). Bắt buộc lọc trường khớp 100% với investment horizon và economic factor theme.
2. **Cấm tuyệt đối Trọng số Ma thuật (Anti-Magic Weights) trong Prompt Directive:** Cấm LLM tự bịa các hệ số nhân thực tùy tiện như `multiply(0.7, ...)`, `0.3`, `0.67`. Mọi trọng số danh mục phải được chuẩn hóa qua ranking (`group_rank`, `rank`) hoặc biến chuẩn hóa z-score, không dùng số cứng ngoài `0.0`, `1.0`, `-1.0`.
3. **Cấm lồng ghép bậc thang phân mảnh `if_else` trên Returns:** Cấm dùng các biểu thức gián đoạn bậc thang `if_else(greater(returns, 0), returns, 0)` lồng nhiều tầng gây triệt tiêu phương sai và làm nát phân phối xếp hạng cross-sectional.
4. **Cưỡng chế Mẫu hình Toán học Tối giản (Parsimonious Factor Primitives):** Hướng dẫn LLM tập trung vào 3 mẫu hình kinh tế tài chính tinh gọn đã được chứng minh hiệu quả trên WorldQuant Brain:
   - Order Flow Imbalance: `(close - open) / (high - low + eps) * log(volume)`
   - Price Impact Elasticity: `ts_corr(returns, log(volume), N)`
   - Relative Liquidity Shock: `volume / ts_mean(volume, 20)`
5. **Rào chắn AST Preflight Validator:** Từ chối các biểu thức lồng ghép `if_else` trên `returns` vượt quá độ sâu cho phép hoặc sử dụng hệ số nhân cứng tùy tiện kết hợp các tín hiệu.

**Nguồn tham chiếu:**
- Báo cáo kiểm toán: `docs/reports/audit-trace-0d16259d5bc9fad5cff5ac2037c373bd.md`
- Kế hoạch triển khai: `docs/plans/2026-10-01-context-purification-anti-magic-weights-and-parsimonious-alpha-primitives.md`
- Quyết định kiến trúc liên quan: ADR-135, ADR-137, ADR-142, ADR-149
- Quy tắc phát triển: `docs/dev_rules/LLM_PROMPT_RULES.md`, `CLAUDE.md`
- Bộ kiểm thử: `tests/unit/test_context_purification_adr152.py`

**Phạm vi tác động:**
- `src/brain_research/application/generation/formatting.py`
- `src/brain_research/application/generation/generator.py`
- `src/brain_research/agents/alpha/modeler.py`
- `src/brain_research/agents/alpha/strategist.py`
- `src/brain_research/application/ast_validator.py`
- `tests/unit/test_context_purification_adr152.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Kiểm toán Trace `c6c9d783b9dca49eecb6d39d3301e5bf` phát hiện hiện tượng chất lượng Alpha bị thoái hóa nghiêm trọng:
1. **Ô nhiễm trường dữ liệu (Context Pollution):** Với đề tài `VOLUME_LIQUIDITY`, có tới 80% (16/20) trường cung cấp cho LLM trong Prompt là rác không liên quan (quyền chọn 1080 ngày, forward price 90 ngày, tài sản BCTC quý). Do bị ép phải sử dụng các trường trong prompt, LLM ghép thanh khoản ngày với quyền chọn 3 năm, tạo ra các biểu thức "Frankenstein" vô nghĩa.
2. **Ảo giác số ma thuật (Magic Numbers Hallucination):** LLM tự sinh các hệ số nhân `0.7`, `0.3`, `0.67` để kết hợp các nhân tố mà không có căn cứ định lượng.
3. **Phân mảnh phân phối do `if_else`:** LLM lồng 4 tầng `if_else` để tách khối lượng ngày tăng và ngày giảm, tạo ra các bước nhảy bậc thang rời rạc, làm triệt tiêu tính liên tục của xếp hạng cross-sectional và kéo Sharpe xuống âm (-0.06 đến -0.41).

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Bộ lọc trường dữ liệu theo Đề tài (Thematic Horizon Filtering trong `formatting.py`):**
   - Loại trừ dứt điểm các trường có chu kỳ cập nhật dài hạn (`*1080*`, `*360*`, `*720*`, `*150*`) hoặc trường BCTC/Analyst khi chủ đề nghiên cứu là hành vi giá/khối lượng ngắn hạn (`VOLUME_LIQUIDITY`, `PRICE_MOMENTUM_REVERSAL`).
   - Ưu tiên các trường thanh khoản cốt lõi: `volume`, `vwap`, `adv20`, `adv60`, `turnover`, `close`, `open`, `high`, `low`.
2. **Cưỡng chế Cấm Số Ma Thuật & Bước Nhảy Bậc Thang trong System Prompt:**
   - Trong `modeler.py`, `strategist.py`, `generator.py`: Bổ sung điều khoản nghiêm ngặt:
     * `STRICTLY FORBIDDEN: Arbitrary magic floating-point weights (e.g. multiply(0.7, ...), 0.3, 0.67). Multi-factor weighting must be derived via rank uniformization or volatility normalization.`
     * `STRICTLY FORBIDDEN: Piecewise step-function signals with multiple nested if_else clauses on returns.`
     * `MANDATORY PARSIMONY (KISS): Prefer continuous economic relationships and parsimonious formulations.`
3. **Gia cố AST Preflight Validator (`ast_validator.py`):**
   - Bổ sung kiểm tra `check_parsimonious_structure`: Phát hiện và từ chối các biểu thức lồng ghép `if_else` trên `returns` > 1 tầng hoặc sử dụng các hằng số nhân cứng tùy tiện ngoài $\{-1.0, 0.0, 1.0\}$.

---

## 3. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

- Bộ test suite `tests/unit/test_context_purification_adr152.py` đạt 100% PASS.
- 100% các bài kiểm tra hồi quy của hệ thống tiếp tục đạt PASS.
- `uv run ruff check src tests main.py` đạt chuẩn.
- `uv run python -m compileall -q src tests main.py` biên dịch thành công 100%.
