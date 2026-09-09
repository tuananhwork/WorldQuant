# Kế hoạch Triển khai 50: Chẩn đoán Định lượng Negative Return Drift và Rào Chắn Ngắt Exploration Jump Khi Tín Hiệu Âm Sâu

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-09  
**Mục tiêu:** Hiện thực hóa Quyết định 50: Nâng cấp phản hồi chẩn đoán định lượng trong Prompt LLM khi tín hiệu bị trôi dạt lợi nhuận âm sâu (Negative Return Drift), bổ sung chỉ dẫn kinh tế hai chiều cho Hypothesis Agent, và cài đặt rào chắn ngắt bẫy Exploration Jump trong Control Plane theo chuẩn `docs/dev_rules/LLM_PROMPT_RULES.md`.  
**Nguồn tham chiếu:**
- `docs/decisions/50-negative-drift-diagnostic-and-jump-guardrails.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `src/brain_research/application/generation.py`
- `src/brain_research/graph/autonomous.py`
- `src/brain_research/application/planner.py`
**Assumption:**
- Thay đổi chỉ tác động đến logic sinh phản hồi chẩn đoán (Feedback Synthesis), prompt gợi ý giả thuyết ban đầu, và điều kiện chuyển trạng thái trong Control Plane; không làm thay đổi các model dữ liệu cốt lõi hay schema database.
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Architect Agent & Claude Code  
**Change log:** 2026-09-09 — Khởi tạo Kế hoạch Triển khai 50.

---

## 1. Phạm vi Công việc (Scope of Work)

### 1.1 In-Scope:
1. **Trụ cột 1 (Prompt Diagnostic Feedback)** tại `src/brain_research/application/generation.py`:
   - Nâng cấp hàm `_format_compact_experiment_feedback`:
     - Khi `sharpe <= -0.50`: Xuất directive `[FAILED - Severe Negative Return Drift (Sharpe: {sharpe:.2f})]` với chẩn đoán khách quan về tương quan âm cross-sectional và đánh đổi momentum vs contrarian.
     - Khi dính lỗi `CONCENTRATED_WEIGHT`: Cải tiến directive phản ánh độ thưa của trường dữ liệu (data sparsity).
2. **Trụ cột 2 (Dual-Sided Economic Hypothesis)** tại `src/brain_research/graph/autonomous.py`:
   - Nâng cấp system prompt của `hypothesis_agent` để yêu cầu LLM đánh giá cả hai chiều lực thị trường (Informed Directional Pressure vs Behavioral Overreaction/Squeeze).
3. **Trụ cột 3 (Control Plane Guardrails)** tại `src/brain_research/graph/autonomous.py`:
   - Tại logic quyết định `research_decision`: Nếu candidate vừa chạy có `sharpe <= -0.50`, **chặn tuyệt đối việc kích hoạt `EXPLORATION_JUMP`** nhân nối tiếp thừa số kế toán lên tín hiệu âm; tự động chuyển sang `NEW_HYPOTHESIS` để đổi hướng khám phá.
4. **Kiểm thử Unit Tests**:
   - Tạo `tests/unit/test_negative_drift_and_jump_guardrails.py` bao phủ đầy đủ các trường hợp kiểm thử cho cả 3 trụ cột.

### 1.2 Out-of-Scope:
- Không sửa đổi parser FASTEXPR hay các toán tử AST.
- Không sửa đổi logic kết nối WorldQuant Brain Direct API hay browser session.

---

## 2. Tiêu chí Chấp thuận (Acceptance Criteria)

1. **AC-1 (Negative Drift Directive)**:
   - Khi `_format_compact_experiment_feedback` nhận `sharpe = -1.50`, chuỗi trả về phải chứa `Severe Negative Return Drift` và phân tích đánh đổi kinh tế `momentum or contrarian`.
   - Khi `sharpe = 0.10` (dương nhưng nhỏ), không xuất hiện directive Negative Drift.
2. **AC-2 (Concentrated Weight Directive)**:
   - Khi `reasons` chứa `CONCENTRATED_WEIGHT`, chuỗi trả về phải nhắc đến `sparsity` và khuyến nghị kết hợp broad-coverage fields.
3. **AC-3 (Hypothesis System Prompt)**:
   - System prompt của `hypothesis_agent` chứa chỉ dẫn `Informed Directional Pressure` và `Behavioral Overreaction / Constraints`.
4. **AC-4 (Jump Guardrail)**:
   - Khi candidate có `sharpe <= -0.50`, bộ điều phối autonomous không chuyển sang `EXPLORATION_JUMP` mà chuyển sang `NEW_HYPOTHESIS`.
5. **AC-5 (Quality Standards)**:
   - Toàn bộ prompt và text directive là 100% tiếng Anh kỹ thuật chuẩn, zero Unicode tiếng Việt.
   - Không chứa bất kỳ công thức alpha mẫu nào (Zero Sample Alpha Bias).
   - Test suite chạy qua 100% (`uv run pytest tests/unit/test_negative_drift_and_jump_guardrails.py -q`).
   - Linter và Type checker hoàn toàn sạch sẽ (`uv run ruff check` và `uv run mypy`).

---

## 3. Kế hoạch Kiểm thử & Rollback

- **Kiểm thử tự động:**
  - Chạy `uv run pytest tests/unit/test_negative_drift_and_jump_guardrails.py -v`.
  - Chạy toàn bộ test nhanh: `uv run pytest tests/unit -m "not slow" -q`.
  - Chạy `uv run ruff check src tests` và `uv run mypy src/brain_research`.
- **Kế hoạch Rollback:**
  - `git checkout -- src/ tests/` nếu phát sinh bất kỳ lỗi hồi quy nào.
