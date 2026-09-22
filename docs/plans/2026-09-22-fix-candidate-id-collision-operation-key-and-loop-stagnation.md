# Kế Hoạch Triển Khai: Khắc Phục Xung Đột Định Danh Ứng Viên, Trì Trệ Vận Hành và Bẫy Vòng Lặp Trong Pipeline Nghiên Cứu

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-22  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Kế hoạch hành động chi tiết từng bước (TDD Red-Green-Refactor) để khắc phục 5 lỗi logic cốt lõi trong pipeline nghiên cứu alpha đã được phát hiện qua audit vết thực thi trace `7928631dfd811e818105d866921f2ce3`.  
**Nguồn tham chiếu:**
- `docs/decisions/74-fix-candidate-id-collision-operation-key-and-loop-stagnation.md`
- `docs/dev_rules/TDD_RULES.md`
- `docs/dev_rules/CLAUDE.md`
**Phạm vi tác động:**
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/domain/alpha.py`
- `src/brain_research/graph/workflow.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/graph/nodes/simulation_nodes.py`
- `src/brain_research/graph/nodes/expression_nodes.py`
- `tests/unit/test_candidate_id_entropy.py`
- `tests/unit/test_iteration_progression.py`

---

## 1. Phân Kỳ Triển Khai (Implementation Phases)

### Phase 1: Content-Hashed Candidate ID & Elimination of ID Collisions (TDD Red-Green)
1. **Nhiệm vụ 1.1**: Viết unit test `tests/unit/test_candidate_id_entropy.py`:
   - Kiểm tra `_safe_candidate_id` với các biểu thức khác nhau từ cùng một `base_id` và `action` phải trả về các `candidate_id` khác biệt.
   - Kiểm tra `AlphaAgent.refine_with_strategic_directive` sinh ra danh sách `AlphaCandidate` có `candidate_id` độc nhất cho từng công thức.
2. **Nhiệm vụ 1.2**: Cập nhật `_safe_candidate_id` trong `src/brain_research/agents/alpha_agent.py` và `safe_candidate_id` trong `src/brain_research/graph/nodes/common.py` để tích hợp hash biểu thức vào entropy seed:
   ```python
   def _safe_candidate_id(base_id: str | None = None, action: str = "cand", extra: str = "", max_len: int = 48) -> str:
       ...
       seed_str = f"{base_id}_{action}_{extra}"
       entropy_hash = hashlib.sha256(seed_str.encode("utf-8")).hexdigest()[:8]
       ...
   ```
   Khi gọi từ compiler/refiner, truyền `extra=norm_expr` hoặc hash biểu thức để đảm bảo tính độc nhất tuyệt đối.

### Phase 2: Iteration Progression & Operation Key Uniqueness
1. **Nhiệm vụ 2.1**: Cập nhật `src/brain_research/graph/workflow.py` & `src/brain_research/graph/state.py`:
   - Đảm bảo khi bắt đầu chu kỳ nghiên cứu/tinh chỉnh mới (`decision_nodes` hoặc `planning_nodes`), `iteration_id` được cập nhật tương ứng với số bước hoặc định danh vòng lặp duy nhất.
2. **Nhiệm vụ 2.2**: Đảm bảo `_simulation_operation_key` luôn sinh khóa độc nhất theo từng biểu thức / candidate ID.

### Phase 3: State Cleansing & Bounded Rollback Circuit Breaker
1. **Nhiệm vụ 3.1**: Trong `src/brain_research/graph/nodes/decision_nodes.py`:
   - Khi chuyển sang candidate batch mới hoặc khởi tạo tinh chỉnh, làm sạch `current.simulation` và `current.evaluation` (`None`).
   - Thêm giới hạn số lần rollback liên tiếp về cùng một parent candidate ($\ge 3$ lần sẽ ép chuyển sang `EXPLORATION_JUMP` hoặc `NEW_HYPOTHESIS`).

### Phase 4: Infrastructure Error Resilience & Hypothesis Queue Protection
1. **Nhiệm vụ 4.1**: Trong `src/brain_research/graph/nodes/expression_nodes.py` & `simulation_nodes.py`:
   - Bắt các lỗi hạ tầng (HTTP 302 captive portal, HTTP 503 LLM outage, Timeout).
   - Thiết lập trạng thái `RunStatus.PAUSED` hoặc `RunStatus.RATE_LIMITED` thay vì nuốt chửng hàng đợi giả thuyết (`hypothesis_queue`).

---

## 2. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **Tính Độc Nhất Của Ứng Viên**: Hai biểu thức khác nhau được tinh chỉnh từ cùng một ứng viên gốc không bao giờ có cùng `candidate_id`.
2. **Tính Toàn Vẹn Của Sổ Cái**: Mỗi bản ghi trong `experiment_ledger` có liên kết chính xác 1-1 giữa `expression` và `metrics`.
3. **Không Bị Kẹt Rollback**: Không có hiện tượng dao động vô tận giữa 2 candidate giống nhau.
4. **Bảo Toàn Hàng Đợi**: Khi mất mạng / proxy intercept, `hypothesis_queue` được bảo toàn nguyên vẹn.
5. **Chất Lượng Mã Nguồn**:
   - `uv run pytest tests/unit -m "not slow" -q` pass 100%.
   - `uv run ruff check src tests main.py` sạch 0 lỗi.
   - `uv run mypy src/brain_research main.py` pass.
