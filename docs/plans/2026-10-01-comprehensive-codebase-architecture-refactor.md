# Kế hoạch Tái cấu trúc Kiến trúc Toàn diện: Domain AST, Direct API Adapter & LangGraph Nodes (3 Giai đoạn)

- **Trạng thái:** APPROVED
- **Ngày cập nhật:** 2026-10-01
- **Tác giả / Agent:** Principal Quantitative Architect & Refactoring Engineer
- **Mục tiêu:**
  1. Phân rã "God Module" `src/brain_research/domain/transformations.py` (3,666 dòng), loại bỏ duplicate MCTS và tách thành package `src/brain_research/domain/ast/` chuyên biệt.
  2. Phân rã Monolithic Adapter `src/brain_research/adapters/direct_api.py` (3,112 dòng) thành package `src/brain_research/adapters/direct_api/` gồm 4 submodules nghiệp vụ (`client`, `catalog`, `simulation`, `submission`).
  3. Tinh giản các LangGraph Nodes cồng kềnh (`decision_nodes.py` và `expression_nodes.py`) thành các thin state dispatchers (~250 dòng), đẩy nghiệp vụ nặng về application services.
  4. Duy trì 100% tỷ lệ pass của toàn bộ 1,657 unit tests và integration tests, bảo toàn zero regression và chốt an toàn submit.
- **Phạm vi tác động:**
  - `src/brain_research/domain/ast/` (package mới)
  - `src/brain_research/domain/transformations.py` (facade)
  - `src/brain_research/adapters/direct_api/` (package mới)
  - `src/brain_research/adapters/direct_api.py` (facade)
  - `src/brain_research/graph/nodes/decision_nodes.py` & `src/brain_research/graph/nodes/expression_nodes.py`
  - `src/brain_research/application/decision_service.py` & `src/brain_research/application/expression_service.py`
- **Nguồn tham chiếu:**
  - `docs/decisions/146-prune-dead-code-benchmark-module-and-clean-runtime-artifacts.md`
  - `docs/decisions/147-refactor-generation-god-module-into-cohesive-package.md`
  - `docs/decisions/148-refactor-alpha-agent-dual-harness-into-cohesive-package.md`
  - `CLAUDE.md` (ECC guidelines & Clean Architecture)

---

## 1. Bối cảnh & Điểm nghẽn Cốt lõi

Qua các đợt phát triển tính năng dồn dập, codebase đạt đỉnh hiệu năng nghiên cứu nhưng tích tụ 3 khối nợ kỹ thuật (technical debt) lớn:
1. `domain/transformations.py` (3,666 dòng): Vừa là AST parser, vừa là bộ làm sạch root, vừa chứa bản copy thừa của MCTS mutation và các luật heuristic cổ điển.
2. `adapters/direct_api.py` (3,112 dòng): Gộp chung mọi khía cạnh giao tiếp WorldQuant Brain (HTTP session, rate limiter, catalog sync, simulation polling, submission safety gate).
3. `graph/nodes/` (>16,000 dòng trên 7 nodes): Các node vi phạm mô hình LangGraph tiêu chuẩn, ôm đồm quá nhiều logic nghiệp vụ thay vì đóng vai trò thin state dispatcher `(State) -> Delta`.

---

## 2. Kế hoạch Triển khai 3 Giai đoạn

### Giai đoạn 1: Phân rã `domain/transformations.py` thành `domain/ast/` (ADR-149)
1. Tạo package `src/brain_research/domain/ast/`:
   - `node.py`: Cây AST và định nghĩa `ASTNode`.
   - `parser.py`: Parser `parse_fast_expr`, tính toán độ sâu `get_ast_depth`, balanced parentheses calls.
   - `sanitizers.py`: Bóc tách root wrappers, khử double decay, khử trùng lặp neutralization.
   - `stabilizers.py`: Rào chắn bảo vệ mẫu số an toàn, chống chia cho 0 (`has_unconstrained_divide`, `stabilize_unstable_denominators`).
   - `genetic.py`: Động cơ lai ghép `ASTGeneticEngine` và crossover.
   - `remediation.py`: Các luật sửa lỗi định lượng (`apply_metric_remediation`, `SubUniverseStabilizer`).
2. Xóa bỏ bản sao duplicate của `MCTSNode`, `MCTSMutationEngine`, `estimate_turnover_risk` trong `transformations.py`, chuyển sang dùng từ `generation.mcts` và `taxonomy`.
3. Biến `domain/transformations.py` thành Thin Facade (<200 dòng) re-export toàn bộ symbols.
4. Chạy kiểm thử: 1,657 unit tests PASS $\rightarrow$ Lập ADR-149 $\rightarrow$ Commit.

### Giai đoạn 2: Phân rã `adapters/direct_api.py` thành `adapters/direct_api/` (ADR-150)
1. Tạo package `src/brain_research/adapters/direct_api/`:
   - `client.py`: Quản lý HTTP, Cookie auth, `ApiRatePacer` chống 429.
   - `catalog.py`: Đồng bộ operators & fields catalog, delta check, rich metadata validation.
   - `simulation.py`: Tạo lệnh mô phỏng (`POST /simulations`), polling tiến độ và giải mã metrics.
   - `submission.py`: Tiền kiểm tra (`/alphas/{id}/check`), giao thức submit 2 bước và đồng bộ OS tracking.
2. Biến `adapters/direct_api.py` thành Thin Adapter Facade `BrainDirectApiAdapter` (<350 dòng).
3. Chạy kiểm thử: 1,657 unit tests PASS $\rightarrow$ Lập ADR-150 $\rightarrow$ Commit.

### Giai đoạn 3: Tinh giản LangGraph Nodes thành Thin Dispatchers (ADR-151)
1. Tạo `application/decision_service.py` và `application/expression_service.py`.
2. Trích xuất logic UCB1 rollout, adaptive rollback ceiling, batch deduplication, hash checking từ `decision_nodes.py` và `expression_nodes.py` sang các services trên.
3. Rút gọn mỗi node thành thin dispatcher (~250 dòng).
4. Chạy kiểm thử: 1,657 unit tests PASS $\rightarrow$ Lập ADR-151 $\rightarrow$ Commit.

---

## 3. Tiêu chí Nghiệm thu & Chốt An toàn

- **Baseline Testing**: 1,657 / 1,657 unit tests phải duy trì 100% GREEN sau mỗi giai đoạn.
- **Safety Gates**: `WQB_AUTONOMOUS_SUBMIT_ENABLED=false` được bảo toàn tuyệt đối.
- **Code Standards**: `ruff check` và `compileall` 100% clean.
- **Atomic Commits**: Mỗi giai đoạn được ban hành 1 ADR độc lập (`ADR-149`, `ADR-150`, `ADR-151`) và commit độc lập, cho phép rollback tức thì nếu có bất kỳ rủi ro nào.
