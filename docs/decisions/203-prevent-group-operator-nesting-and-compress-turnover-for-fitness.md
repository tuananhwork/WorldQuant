# Quyết định Kiến trúc 203: Chống Bão Cú Pháp Lồng Group Operators, Điều Phối Chu Kỳ BCTC và Tối Ưu Hóa Nén Turnover Tăng Vọt Fitness (Prevent Group Operator Nesting Avalanche, Align Fundamental Delays, and Compress Turnover for Target Fitness)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-08  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Khắc phục triệt để 3 nguyên nhân đứt gãy được phát hiện trong forensic audit của trace `c41582d0931239713f85a6c115a68ffe`: (1) **Chống Bão Sửa Cú Pháp (Syntax Repair Avalanche):** Khắc phục lỗi kích hoạt 49 lần `SyntaxRepairResponse` do LLM lồng `group_rank` 3 tầng (`EXCESSIVE_GROUP_OPERATOR_NESTING: depth 3 > 2`). Cung cấp chỉ dẫn cú pháp nghiêm ngặt trong prompt của Modeler/Refinement và bổ sung bộ auto-patch làm phẳng `group_rank` lồng nhau bằng `rank()`; (2) **Khớp Chu Kỳ Báo Cáo Tài Chính (Fundamental Reporting Cadence):** Chặn đứng tình trạng lấy `ts_delta` ngắn ngày (như 65 ngày) trên dữ liệu kế toán quý (`cash`, `income`, `assets`), bắt buộc dùng trễ chu kỳ năm/quý đầy đủ `ts_delay(metric, 65)` hoặc tỷ lệ tăng trưởng năm; (3) **Chiến Lược Nén Turnover Tăng Vọt Fitness (Turnover Compression for Fitness $\ge 1.00$):** Khi candidate đạt Sharpe cao ($0.85 - 1.10$, PnL $> 3.5\text{M}$) nhưng kẹt Fitness $0.45 - 0.52$ do Turnover neo ở mức $0.30 - 0.36$, chỉ thị Optimizer mở rộng cửa sổ làm mượt `ts_decay_linear(expr, 15 - 22)` để nén Turnover xuống vùng $0.12 - 0.18$, đưa Fitness vượt mốc $1.00$ theo đúng công thức sàn.  

**Nguồn tham chiếu:**  
- docs/dev_rules/AI_DOCUMENT_RULES.md  
- docs/dev_rules/LLM_PROMPT_RULES.md  
- docs/decisions/196-circuit-breaker-motif-stagnation-and-robustness-early-stopping.md  
- docs/decisions/202-enforce-concept-coverage-and-factor-interaction-architectures.md  
- Forensic audit trace `c41582d0931239713f85a6c115a68ffe` (49 syntax repair calls, Sharpe 1.08, PnL +4.15M USD, Fitness 0.52).  

**Phạm vi tác động:**  
- `src/brain_research/agents/alpha/modeler.py`  
- `src/brain_research/llm_contracts/refinement/prompts.py`  
- `src/brain_research/domain/ast/stabilizers.py`  
- `src/brain_research/application/generation/generator.py`  
- `src/brain_research/application/optimizer.py`  
- `tests/unit/test_syntax_avalanche_and_turnover_compression_adr203.py`  

---

## 1. Bối cảnh & Điểm Gãy Kỹ Thuật (Context & Problem Statement)

Kiểm toán trace `c41582d0931239713f85a6c115a68ffe` (chạy 65 simulations, PnL đạt +4,147,909 USD, Sharpe 1.08) phát hiện 3 nút thắt khiến hệ thống không thể chốt nộp:
1. **Lỗi Cú Pháp Lồng Group Operators Khiến LLM Sa Lầy (49 lượt Syntax Repair):**
   - Bộ preflight validator có quy tắc `EXCESSIVE_GROUP_OPERATOR_NESTING` (độ sâu group operator tối đa là 2).
   - Tuy nhiên, LLM trong các lượt Refinement liên tục sinh ra cấu trúc 3 tầng:
     `group_neutralize(..., ts_decay_linear(group_rank(multiply(group_rank(A, ind), group_rank(B, ind)), ind)))`
   - Điều này làm kích hoạt **49 lần gọi `llm:SyntaxRepairResponse`**, tiêu tốn token và làm chậm pipeline.
2. **Lệch Chu Kỳ Dữ Liệu Báo Cáo Tài Chính:**
   - Dữ liệu BCTC cập nhật theo quý (90 ngày). Khi Modeler lấy `ts_delta(cash, 65)` trên ma trận hàng ngày, tín hiệu bị bằng 0 trong 65 ngày và giật cục ở ngày thứ 66, làm Sharpe âm.
3. **Turnover Cao Khiến Fitness Bị Ghìm Dưới 1.00:**
   - Alpha `ZYAm8xw0` đạt Sharpe 1.08, PnL +4.15M USD nhưng Turnover là 36.48%.
   - Theo công thức của sàn:
     $$\text{Fitness} = \text{Sharpe} \times \sqrt{\frac{|\text{Annualized Returns}|}{\max(\text{Turnover}, 0.125)}} = 1.08 \times \sqrt{\frac{0.085}{0.3648}} = 0.52 < 1.00$$
   - LLM giữ nguyên cửa sổ decay ngắn (5-10 ngày) nên không nén được Turnover, khiến Alpha bị từ chối vì thiếu Fitness.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### A. Triệt Tiêu Lỗi Lồng Group Operator (Max Depth $\le 2$)
1. **Cập nhật Prompts (`modeler.py`, `refinement/prompts.py`, `generator.py`):**
   - Bổ sung quy tắc ngữ pháp rõ ràng:
     `CRITICAL GROUP OPERATOR NESTING LIMIT (MAX DEPTH <= 2): Never nest group operators (group_rank, group_neutralize, group_zscore, group_scale) more than 2 levels deep. When combining factors inside a group_neutralize wrapper, use simple rank() or ts_rank() for inner operands, reserving group_rank or group_neutralize strictly for the outer portfolio layer.`
2. **Deterministic Auto-Patch AST Stabilizer (`domain/ast/stabilizers.py`):**
   - Viết hàm `auto_flatten_nested_group_ranks(expression)`: tự động chuyển các `group_rank(x, group)` bên trong thành `rank(x)` nếu độ sâu lồng nhau $> 2$, giải quyết ngay tại chỗ mà không cần gọi LLM Syntax Repair.

### B. Chuẩn Hóa Chu Kỳ Dữ Liệu Kế Toán (Quarterly Cadence Alignment)
1. **Chỉ dẫn toán tử cho dữ liệu Fundamental:**
   - Cấm dùng `ts_delta` hoặc `ts_av_diff` với lookback $< 60$ trên các trường kế toán quý (`cash`, `income`, `assets`, `liabilities`, `sales`).
   - Bắt buộc chuẩn hóa tỷ số trên quy mô tài sản (`assets`) hoặc trễ chu kỳ năm `ts_delay(metric, 252)` / `ts_delay(metric, 65)`.

### C. Cơ Chế Tối Ưu Hóa Nén Turnover Cho Candidate Near-Pass
1. **Chỉ thị Optimizer Nén Turnover Khi Sharpe $\ge 0.85$ & Fitness $< 1.00$:**
   - Trong `AlphaModeler._build_system_prompt` và `optimizer.py`: Khi nhận diện candidate có Sharpe cao nhưng fail `LOW_FITNESS` do Turnover $> 0.20$, ưu tiên các biến thể:
     - Tăng tham số `ts_decay_linear` lên 15 - 22 ngày.
     - Tăng lookback trung bình `ts_mean(returns, 60)` lên 90 ngày.
     - Nén Turnover từ $\sim 35\%$ xuống vùng $12\% - 18\%$, lập tức nhân đôi giá trị Fitness lên $> 1.00$.

---

## 3. Tiêu chí Nghiệm thu (Acceptance Criteria)

1. **Unit Test TDD (`tests/unit/test_syntax_avalanche_and_turnover_compression_adr203.py`):**
   - Kiểm chứng `auto_flatten_nested_group_ranks` tự động sửa biểu thức lồng depth 3 thành depth 2 hợp lệ.
   - Kiểm chứng prompt của Modeler và Refinement chứa chỉ dẫn cấm lồng group operators depth $> 2$.
   - Kiểm chứng chỉ dẫn Turnover Compression xuất hiện trong hướng dẫn của Modeler.
2. **Kiểm tra Chất lượng Toàn Diện:**
   - `uv run pytest tests/unit/ -v` đạt PASSED 100%.
   - `uv run ruff check src tests main.py` đạt 0 lỗi.
   - `uv run python -m compileall -q src tests main.py` đạt exit code 0.
