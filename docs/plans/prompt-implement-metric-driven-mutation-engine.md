# Kế Hoạch & Instruction Prompt: Xây Dựng Metric-Driven Mutation Engine Cho Alpha

**PRD/Spec tham chiếu:** [`docs/prds/worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md), [`docs/reports/worldquant-brain-system-evaluation-and-roadmap.md`](../reports/worldquant-brain-system-evaluation-and-roadmap.md)  
**Trạng thái:** READY_FOR_IMPLEMENTATION  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-08-27  
**Mục tiêu:** Xây dựng cơ chế tự động đột biến Alpha có hướng đích dựa trên lý do thất bại (Sharpe thấp, Turnover cao, Concentrated Weight) để tăng tỷ lệ Alpha thành công lên > 60%.  
**Assumptions:** Kết quả simulation ghi nhận đầy đủ lý do thất bại trong `SimulationResult.checks` hoặc `verdict`; các toán tử làm mượt (`ts_decay_linear`, `ts_mean`, `group_neutralize`) tương thích hoàn toàn với ngữ pháp WorldQuant BRAIN.  
**Câu hỏi mở:** Tham số decay mặc định khi chữa lỗi Turnover nên là `d=5`, `d=10` hay tự động thử ma trận tham số `[4, 8, 16]`?  
**Tác giả:** AI Assistant  
**Change log:** 2026-08-27 — Khởi tạo Prompt hướng dẫn agent thực thi Metric-Driven Mutation Engine.

---

## 📌 Prompt Dành Cho Agent Lập Trình (Copy nguyên văn phần dưới đây cho Agent tiếp theo)

```markdown
Bạn là một Agent lập trình Python chuyên nghiệp. Hãy nâng cấp Alpha Mutation Engine dựa trên phản hồi chỉ số đo lường (Metric-Driven Mutation) theo các yêu cầu chi tiết dưới đây:

### 1. Phạm vi & Tệp Cần Thay Đổi
- `src/brain_research/agents/evaluation_agent.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/domain/transformations.py`
- `src/brain_research/application/generation.py`
- `tests/unit/test_metric_driven_mutation.py` (Tạo mới)

### 2. Yêu cầu Chi tiết
1. **Phát triển Module Đột biến Theo Lỗi (`transformations.py` & `alpha_agent.py`):**
   - Cung cấp hàm `apply_metric_remediation(expression: str, failure_reasons: list[str]) -> list[str]` hỗ trợ 3 kịch bản chính:
     - **Kịch bản `HIGH_TURNOVER` (> 0.70):** Tự động bọc biểu thức bằng các toán tử làm mượt chuỗi thời gian: `ts_decay_linear(expr, 5)`, `ts_mean(expr, 10)`, `ts_delay(expr, 1)`. Gửi lại biểu thức đã làm mượt.
     - **Kịch bản `CONCENTRATED_WEIGHT` / High Variance:** Tự động áp dụng chuẩn hóa phân vị nhóm: `group_rank(expr, subindustry)`, `group_neutralize(expr, subindustry)`.
     - **Kịch bản `LOW_SHARPE` (< 1.25):** Kết hợp tín hiệu ngắn hạn với tín hiệu trung hạn bằng cách cộng/nhân với `ts_rank(close, 20)` hoặc `ts_zscore(returns, 10)`.

2. **Tích hợp Feedback Loop vào `AlphaGenerator` (`generation.py`):**
   - Khi nhận dữ liệu từ `EvaluationAgent`, nếu Alpha trượt tiêu chuẩn, nạp trực tiếp kết quả `metrics` (Sharpe, Turnover, Fitness, Checks) vào Context Prompt của lượt đột biến tiếp theo.
   - Hướng dẫn LLM: *"Biểu thức `{old_expr}` đạt Sharpe={sharpe} nhưng bị vi phạm Turnover={turnover}. Hãy áp dụng toán tử ts_decay_linear hoặc ts_mean để kéo Turnover xuống dưới 0.70 mà vẫn duy trì Sharpe > 1.25."*

3. **Bổ sung Unit Tests (`tests/unit/test_metric_driven_mutation.py`):**
   - Test case 1: Đột biến 1 biểu thức vi phạm `HIGH_TURNOVER` tạo ra biểu thức có chứa `ts_decay_linear` hoặc `ts_mean`.
   - Test case 2: Đột biến 1 biểu thức vi phạm `CONCENTRATED_WEIGHT` tạo ra biểu thức có chứa `group_neutralize` hoặc `group_rank`.
   - Test case 3: Đảm bảo AST Fingerprint nhận diện biểu thức đột biến là duy nhất và hợp lệ.

### 3. Lệnh Kiểm Trả Độc Lập Sau Khi Hoàn Thành (Verification Commands)
Chạy chính xác các lệnh sau từ thư mục gốc repository:
```bash
uv run pytest tests/unit/test_metric_driven_mutation.py -q
uv run pytest -q
uv run mypy src/brain_research
uv run ruff check src tests main.py
```
```