# Kế hoạch triển khai — Khắc phục Lỗi Concentrated Weight & Tích hợp Tự động Alpha Stabilization Pipeline

**PRD:** [`worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md)  
**Trạng thái:** IN_PROGRESS  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-09-16  
**Mục tiêu:** Sửa lỗi runtime `tuple` attribute error, đấu nối `SubUniverseStabilizer` vào luồng LangGraph decision/evaluation node, và cập nhật feedback diagnostic nhằm nâng cao tỉ lệ vượt quality gate của các Alpha Sharpe cao.  
**Nguồn tham chiếu:**
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/60-sub-universe-stabilizer-and-weight-concentration-remediation.md`

**Assumption:**
- Các candidate tiệm cận đạt có thể được sửa đổi tự động thông qua toán tử biến đổi thứ hạng cross-sectional (`group_rank`, `group_neutralize`) mà không cần thay đổi giả thuyết cốt lõi.

**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Codex / Prime Agent  
**Change log:** 2026-09-16 — Lập kế hoạch triển khai khắc phục lỗi runtime tuple và tự động hóa stabilization.

---

## Các Bước Triển khai Chi tiết

### Bước 1: Sửa Lỗi Runtime trong `expression_nodes.py` (Red-Green-Refactor)
- **Tác vụ**: Sửa đoạn truy cập `.lower()` trên tuple `auth_cands` tại dòng 169-170 trong `src/brain_research/graph/nodes/expression_nodes.py`.
- **Nghiệm thu**: Viết unit test trong `tests/unit/test_expression_nodes_tuple_fix.py` kiểm tra `_expression_agent` xử lý `auth_cands` dạng tuple không bắn ngoại lệ.

### Bước 2: Tích hợp `SubUniverseStabilizer` vào Decision Node & Evaluation Node
- **Tác vụ**: Trong `src/brain_research/graph/nodes/decision_nodes.py` và `src/brain_research/graph/nodes/evaluation_nodes.py`:
  - Khi candidate thất bại do lỗi `CONCENTRATED_WEIGHT` hoặc `LOW_SUB_UNIVERSE_SHARPE` nhưng Sharpe >= 1.0 (hoặc PnL > $200,000), tự động áp dụng `SubUniverseStabilizer.generate_stabilized_variants()` hoặc rank neutralization mutator để sinh ra phiên bản đã được chuẩn hóa.
- **Nghiệm thu**: Viết unit test trong `tests/unit/test_stabilization_integration.py` xác minh candidate có Sharpe cao bị concentated weight sẽ được chuyển đổi thành biến thể rank-stabilized.

### Bước 3: Cập nhật Feedback Reflection Diagnostic (Bảo đảm 100% tiếng Anh & Zero Sample Hardcoding)
- **Tác vụ**: Trong `src/brain_research/graph/nodes/evaluation_nodes.py` và `src/brain_research/application/generation.py`:
  - Cập nhật thông điệp diagnostic feedback khi `weight_concentration > 0.20` bằng tiếng Anh chuẩn kỹ thuật định lượng, gợi ý áp dụng toán tử chuẩn hóa phân bổ cross-sectional từ catalog mà không ví dụ công thức cụ thể.
- **Nghiệm thu**: Kiểm tra không có chuỗi tiếng Việt hoặc sample alpha hardcoded trong prompt payload.

### Bước 4: Kiểm thử Toàn bộ & Validation
- **Chạy Linting**: `uv run ruff check src tests main.py`
- **Chạy Type Checking**: `uv run mypy src/brain_research main.py`
- **Chạy Test Suite**: `uv run pytest -q`

---

## Kế hoạch Rollback & Stop Condition
- Nếu bất kỳ test suite cũ nào bị hỏng (broken contract) hoặc ruff/mypy báo lỗi, hoàn tác các thay đổi trên `decision_nodes.py` và khôi phục trạng thái ổn định.
