# Kế hoạch Triển khai: Khử Thiên Kiến Toàn Diện (Comprehensive Debiasing) và Bộ Lọc Cú Pháp Đệ Quy (Deep AST Sanitizer)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-06  
**Mục tiêu:** Xử lý triệt để 5 nguyên nhân gây thiên kiến cốt lõi trong pipeline sinh Alpha WorldQuant BRAIN, chuẩn hóa prompt và memory hoàn toàn generic/trừu tượng hóa, khắc phục hàm phạt turnover quá mức và nâng cấp AST Sanitizer thành bộ duyệt đệ quy (Deep Recursive AST Sanitizer) xử lý triệt để biểu thức nhị phân và nhánh con.  
**Nguồn tham chiếu:**
- Báo cáo Audit 5 nguyên nhân thiên kiến cốt lõi của WorldQuant BRAIN Pipeline.
- `docs/decisions/worldquant-brain-single-point-smoothing-and-neutralization-hygiene.md`.
- `docs/plans/worldquant-brain-residual-expression-bias-fix.md`.
- Mã nguồn: `src/brain_research/application/generation.py`, `src/brain_research/domain/memory.py`, `src/brain_research/domain/transformations.py`, `src/brain_research/application/planner.py`.  
**Assumption:**
- WorldQuant BRAIN Simulation Engine xử lý tập trung `neutralization` và `decay` thông qua `simulation_settings`.
- Các biểu thức FASTEXPR tuân thủ nghiêm ngặt cú pháp của WorldQuant Brain, không làm vỡ các phép toán hợp lệ.
- Subtree operators có chủ đích (khác cấp neutralization hoặc feature transformation đặc thù) được bảo vệ nếu không trùng với setting danh mục.  
**Câu hỏi mở:** Cần đánh giá thực nghiệm tác động của dynamic operator subsetting lên tỷ lệ pass rate của Alpha tại môi trường LIVE/SIMULATE.  
**Người/agent tạo:** AI Quant Architect & System Auditor  
**Change log:** 2026-09-06 — Khởi tạo kế hoạch triển khai chi tiết cho 3 giai đoạn độc lập.

---

## 1. Phạm vi & Nguyên tắc Thiết kế (Scope & Principles)

### 1.1. Phạm vi triển khai
1. **Prompt Neutrality (Nguyên nhân 1 & 3):**
   - Khử hoàn toàn tên toán tử cụ thể (`ts_regression`, `trade_when`, `group_rank`, `group_mean`, `ts_decay_linear`, `ts_mean`) trong System Prompt.
   - Chuyển `Operator Arity & Syntax Guard` sang cơ chế generic suy luận từ catalog metadata.
   - Bổ sung `Exploration Diversity Mandate` và cơ chế chống thiên kiến của Foundation LLM.
2. **Memory & Feedback Neutrality (Nguyên nhân 2):**
   - Loại bỏ danh sách toán tử mồi sẵn trong `query_relevant_feedback` (`memory.py`).
   - Trừu tượng hóa Few-shot examples: Không truyền nguyên văn chuỗi biểu thức raw của các alpha passed; thay bằng giả thiết kinh tế trừu tượng (Skeleton/Hypothesis Masking).
   - Đưa các alpha OS lịch sử từ `hydrate_from_submitted_alphas` vào vùng benchmark trực giao (`PORTFOLIO_SATURATED_BENCHMARK`) làm negative constraints, không biến thành few-shot bắt chước.
3. **Turnover Risk & Priority Correction (Nguyên nhân 4):**
   - Cải cách `estimate_turnover_risk`: nhận diện dữ liệu cơ bản (Fundamental data có turnover thấp tự nhiên) và toán tử có lookback window lớn; loại bỏ cờ phạt rủi ro cao mặc định (`if not has_decay: return 'HIGH'`).
   - Tái cấu trúc `_expression_priority` trong `generation.py` và hàm đánh giá trong `SequentialMCTSOptimizer`: không phạt oan biểu thức mới lạ.
4. **Deep Recursive AST Sanitizer (Nguyên nhân 5):**
   - Nâng cấp `sanitize_ast_root_wrappers` thành `sanitize_ast_wrappers` (hỗ trợ cả root và duyệt đệ quy toàn cây AST).
   - Xử lý các biểu thức dạng tích/tổng/hiệu hai vế chứa `group_neutralize(..., subindustry)` hoặc `ts_decay_linear` ở các nhánh con.

### 1.2. Nguyên tắc bất biến
- **TDD (Test-Driven Development):** Viết unit test trước cho từng hành vi mới; đảm bảo toàn bộ unit test hiện hữu không bị regression.
- **Tính bất biến (Immutability):** Không sửa đổi in-place cấu trúc AST hay settings dict; luôn trả về đối tượng mới hoặc bản sao sâu (deep copy).
- **Phân tách trách nhiệm (Non-overlapping Delegation):** Phân chia thành 3 subagent chuyên trách, không xung đột file ghi.

---

## 2. Kế hoạch Phân công Subagents (Delegations)

### Subagent 1: Prompt & Memory Debiasing (Nguyên nhân 1 & 2)
- **Scope:** `src/brain_research/application/generation.py` (System prompt, User prompt, `_build_prior_feedback`, `_build_correlation_feedback`), `src/brain_research/domain/memory.py` (`query_relevant_feedback`, `hydrate_from_submitted_alphas`).
- **Nhiệm vụ:**
  1. Loại bỏ toàn bộ tên toán tử cố định trong System Prompt (`generation.py`).
  2. Bỏ danh sách `smooth_ops`, `group_ops`, `ts_ops` hardcode trong `query_relevant_feedback` (`memory.py`).
  3. Che giấu raw expression trong Few-shot feedback `_build_prior_feedback` để LLM không sao chép cú pháp.
- **Tests phụ trách:** `tests/unit/test_debiasing_generation.py`, `tests/unit/test_submitted_memory_hydration.py`, `tests/unit/test_research_memory.py`.

### Subagent 2: Turnover Risk & Expression Priority Refactoring (Nguyên nhân 3 & 4)
- **Scope:** `src/brain_research/application/generation.py` (`estimate_turnover_risk`, `_expression_priority`, `SequentialMCTSOptimizer`, `deterministic_fallback_expressions`).
- **Nhiệm vụ:**
  1. Viết lại `estimate_turnover_risk`: nhận diện trường Fundamental, lookback window $\ge 20$, không phạt `HIGH` mặc định khi thiếu decay.
  2. Điều chỉnh hàm `_expression_priority`: tăng điểm cho AST Novelty và Category Entropy, giảm phạt turnover.
  3. Cải tiến `SequentialMCTSOptimizer` và `deterministic_fallback_expressions` để không chỉ ưu tiên mỗi `ts_decay_linear` và `group_neutralize`.
- **Tests phụ trách:** `tests/unit/test_debiasing_generation.py`, `tests/unit/test_genetic_mcts_mutation.py`.

### Subagent 3: Deep Recursive AST Sanitizer (Nguyên nhân 5)
- **Scope:** `src/brain_research/domain/transformations.py` (`sanitize_ast_root_wrappers` / deep walker), `tests/unit/test_ast_hygiene.py`.
- **Nhiệm vụ:**
  1. Nâng cấp bộ bóc tách AST: duyệt đệ quy (tree walk/transform) trên toàn bộ cây ASTNode.
  2. Bóc tách `group_neutralize` ở mọi vị trí node (kể cả trong biểu thức nhị phân `A * group_neutralize(B, subindustry)`) nếu trùng với `neutralization` trong settings.
  3. Thu thập và hoist tham số decay ở các nhánh con lên `settings['decay']` nếu nhất quán.
  4. Đảm bảo backward compatibility cho các module đang gọi `sanitize_ast_root_wrappers`.
- **Tests phụ trách:** `tests/unit/test_ast_hygiene.py`.

---

## 3. Tiêu chí Nghiệm thu (Acceptance Criteria)

1. **Prompt & Feedback:**
   - System prompt không chứa bất kỳ chuỗi tên toán tử cụ thể nào (`ts_regression`, `trade_when`, `group_rank`, `group_mean`, `ts_decay_linear`, `ts_mean`).
   - Feedback trong memory không chứa các chuỗi mồi tên toán tử (`ts_decay_linear`, `group_neutralize`).
   - Few-shot examples không đưa nguyên văn biểu thức raw của alpha đã pass để tránh in-context copying.
2. **Turnover & Priority:**
   - Biểu thức dữ liệu Fundamental (ví dụ: `divide(sales, assets)`) hoặc biểu thức có lookback lớn (ví dụ: `ts_rank(volume, 60)`) không bị đánh nhãn `HIGH` turnover risk khi không có `ts_decay_linear`.
   - Hàm `_expression_priority` không đánh tụt điểm các biểu thức sáng tạo không chứa toán tử decay.
3. **Deep AST Sanitizer:**
   - Biểu thức `(rank(close) + rank(volume)) * group_neutralize(returns, subindustry)` khi đi qua sanitizer với setting `neutralization='SUBINDUSTRY'` sẽ được bóc tách thành `(rank(close) + rank(volume)) * returns`.
   - Cài đặt setting và các biểu thức hợp lệ khác không bị biến dạng hoặc mất ngoặc.
4. **Chất lượng toàn diện:**
   - Toàn bộ test suite `uv run pytest tests/unit -m 'not slow' -q` pass 100%.
   - `uv run ruff check src tests main.py` sạch 0 lỗi.
   - `uv run mypy src/brain_research main.py` sạch type error.

---

## 4. Rủi ro & Phương án Rollback (Risks & Rollback)

- **Rủi ro 1:** Bóc tách `group_neutralize` bên trong biểu thức có thể làm thay đổi ý nghĩa kinh tế nếu người dùng cố tình trung hòa ở cấp độ khác (ví dụ: trung hòa theo `sector` trong khi setting là `SUBINDUSTRY`).
  - *Biện pháp giảm thiểu:* Chỉ bóc tách khi và chỉ khi trường nhóm trùng khớp tuyệt đối (case-insensitive) với `settings['neutralization']`.
- **Rủi ro 2:** Biểu thức không có decay có thể bị WQB từ chối do turnover thực tế vượt 0.70.
  - *Biện pháp giảm thiểu:* WQB Simulation engine áp dụng `settings['decay'] = 10` mặc định ở tầng danh mục, tự động làm mịn vector trọng số mà không cần bọc trong công thức.
- **Rollback:** Sử dụng Git để hoàn nguyên các commit tương ứng nếu có bất kỳ tiêu chí kiểm thử an toàn nào bị vi phạm.
