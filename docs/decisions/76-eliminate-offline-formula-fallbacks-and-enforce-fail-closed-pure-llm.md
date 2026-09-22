# Quyết định Kiến trúc 76: Bãi Bỏ Fallback Công Thức Ngoại Tuyến và Thực Thi Cơ Chế Fail-Closed Thuần LLM

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-22  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Xóa bỏ triệt để toàn bộ các cơ chế sinh biểu thức dự phòng khi mất mạng/ngoại tuyến (`_catalog_fallback_expressions`), loại bỏ vĩnh viễn các hàm bọc template cũ (`wrap_high_sharpe_expression`, `_generate_inner_subtree_and_window_mutations`), và thiết lập nguyên tắc Fail-Closed: khi LLM không khả dụng hoặc sinh lỗi, hệ thống phải dừng an toàn (Fail-Closed) thay vì tạo ra các alpha giả lập/kém chất lượng từ template quy tắc.  
**Nguồn tham chiếu:**
- `docs/decisions/64-eliminate-rulebased-remediation-and-enable-full-llm-formula-decisions.md`
- `docs/decisions/75-dynamic-intent-coherence-and-scale-normalization-context.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/README.md`
**Phạm vi tác động:** `application/generation.py`, `graph/nodes/expression_nodes.py`, `graph/nodes/decision_nodes.py`, `agents/alpha_agent.py`, `domain/transformations.py`, `application/planner.py`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

1. **Nguy cơ từ Fallback Ngoại Tuyến (`Offline Fallback Contamination`)**:
   Khi LLM client bị gián đoạn mạng, gặp lỗi xác thực hoặc trả về rỗng, hệ thống trước đây có các nhánh fallback tự động:
   - `_catalog_fallback_expressions`: Tự động ghép nối các trường trong catalog thành công thức cơ bản.
   - `active_agent.mutate(...)`: Gọi hàm biến đổi chuỗi thô sơ và bọc template tĩnh (`wrap_high_sharpe_expression`, `_generate_inner_subtree_and_window_mutations`).
2. **Hậu quả**:
   - Khiến hệ thống tiếp tục chạy và gửi mô phỏng các biểu thức "rác" sinh ra từ template tĩnh không có luận điểm kinh tế.
   - Làm loãng sổ cái thí nghiệm (`experiment_ledger`), tiêu tốn hạn ngạch mô phỏng vô ích, và che giấu trạng thái lỗi thực sự của kết nối LLM.
   - Vi phạm tôn chỉ **100% Pure LLM Alpha Generation** và **Zero Sample Formula Hardcoding**.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Bãi bỏ Toàn diện Fallback Công thức Ngoại tuyến (`Deprecate _catalog_fallback_expressions`)**:
   - Xóa bỏ hoàn toàn hàm `_catalog_fallback_expressions` trong `application/generation.py`, `graph/nodes/expression_nodes.py`, `application/planner.py`, và `benchmark/agents.py`.
   - Khi LLM client không khả dụng, không có kết nối hoặc không sinh được biểu thức hợp lệ, hệ thống áp dụng nguyên tắc **Fail-Closed**:
     - Nâng ngoại lệ có cấu trúc (`GenerationScopeUnsupportedError` hoặc `LLMContractError`).
     - Chuyển trạng thái Run sang `RunStatus.BLOCKED` / `RunStatus.FAILED` (hoặc `RunStatus.PAUSED` nếu là lỗi hạ tầng tạm thời) để dừng mô phỏng an toàn.

2. **Tiêu diệt Toàn bộ Hàm Bọc Template và Hoán đổi Regex Cũ (`Eliminate Legacy Template Wrappers`)**:
   - Xóa bỏ hoàn toàn hàm `wrap_high_sharpe_expression` trong `domain/transformations.py` và các lệnh gọi liên quan trong `alpha_agent.py`.
   - Xóa bỏ hoàn toàn hàm `_generate_inner_subtree_and_window_mutations` trong `agents/alpha_agent.py`.
   - Bãi bỏ nhánh gọi `active_agent.mutate(...)` trong `decision_nodes.py`: Tinh chỉnh alpha bắt buộc 100% phải đi qua LLM Modeler (`refine_with_strategic_directive`). Nếu LLM không thể tinh chỉnh, chuyển hướng sang `NEW_HYPOTHESIS` hoặc `ABANDON` theo quyết định của Strategist, tuyệt đối không dùng template chắp vá.

3. **Bảo đảm Tính Nhất quán 100% Pure LLM**:
   - Mọi biểu thức toán học FASTEXPR mới được sinh ra hoặc tinh chỉnh đều phải bắt nguồn từ LLM reasoning dựa trên ngữ cảnh catalog và chẩn đoán thực nghiệm.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tích cực**:
  - Hệ thống đạt **100% Pure LLM** trong toàn bộ chu trình sáng tạo công thức.
  - Không còn bất kỳ công thức rác nào từ template quy tắc lọt vào hàng đợi mô phỏng.
  - Minh bạch hóa trạng thái lỗi: khi LLM chết, hệ thống dừng ngay lập tức và báo cáo chính xác nguyên nhân thay vì âm thầm chạy tiếp bằng heuristic.
- **Rủi ro & Giảm thiểu**:
  - *Rủi ro*: Một số unit test cũ chạy ở chế độ offline (mock client trả về None) có thể thất bại vì mong đợi fallback.
  - *Giảm thiểu*: Cập nhật các test này để khẳng định hành vi Fail-Closed chuẩn hoặc cung cấp mock response hợp lệ cho LLM client.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Fail-Closed Test**:
   - Khi `client is None` hoặc LLM trả về rỗng, `AlphaGenerator.generate` và `_expression_agent` phải fail-closed (trả về rỗng / nâng lỗi có kiểm soát), không sinh ra biểu thức nào từ catalog fallback.
2. **Zero Template In Codebase**:
   - Không còn bất kỳ tham chiếu nào tới `wrap_high_sharpe_expression` hay `_generate_inner_subtree_and_window_mutations` trong mã nguồn ứng dụng `src/`.
3. **Regression Suite**:
   - `uv run pytest tests/unit -m "not slow" -q` pass 100%.
   - `uv run ruff check src tests main.py` sạch 0 lỗi.
   - `uv run python -m compileall -q src tests main.py` exit code 0.
