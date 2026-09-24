# Quyết định Kiến trúc 99: Khắc Phục Rò Rỉ Trạng Thái Mô Phỏng, Thẩm Định Hàng Đợi An Toàn Và Bổ Sung Chỉ Thị Bảo Vệ Mẫu Số (Fix Simulation Preflight Leakage, Queue Validation, and Denominator Guard)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-24  
**Tác giả / Agent:** Principal AI & Distributed Systems Architect  
**Mục tiêu:** Khắc phục triệt để hiện tượng rò rỉ trạng thái mô phỏng ma (Phantom Simulation Leakage) và vòng lặp rỗng phát hiện qua trace `c39130677e9ed9a37bb67ad2f66c7143`:
1. Bổ sung chỉ thị bảo vệ mẫu số an toàn (`Mandatory Safe Denominator Protection`) vào System Prompt của `AlphaAgent.build_refinement_prompt`, hướng dẫn LLM luôn chủ động bọc mẫu số bằng `add(abs(denom), 0.0001)` hoặc phân vị xếp hạng `rank(denom)`.
2. Khắc phục lỗi rò rỉ trạng thái trong `browser_simulate` (`simulation_nodes.py`): Khi phát hiện lỗi ngữ nghĩa `SEMANTIC_VALIDATION_FAILED` (như mẫu số trần `UNCONSTRAINED_DIVIDE`), node mô phỏng bắt buộc phải làm sạch trạng thái: `simulation = None`, `simulation_batch = []`, `simulation_status = 'FAILED'`, `graph_status = 'FAILED'`, ngăn chặn việc lưu giữ kết quả mô phỏng cũ của vòng trước.
3. Sửa đổi Router `_route_after_simulation` (`persistence_nodes.py`): Khi candidate bị từ chối preflight (`REJECTED_PREFLIGHT`, `BLOCKED`) hoặc `simulation_status == 'FAILED'`, router lập tức rẽ nhánh về `persist_memory`, tuyệt đối không đi vào `evaluate`.
4. Hoàn thiện thẩm định hàng đợi trong `_static_validate` (`expression_nodes.py`): Khi pop candidate từ `candidate_queue`, bắt buộc phải thẩm định tính hợp lệ ngay lập tức bằng `validate_candidate`. Nếu candidate không hợp lệ, tiếp tục pop cho đến khi tìm được candidate hợp lệ hoặc cạn hàng đợi; không bao giờ trả về candidate chưa qua kiểm duyệt để lọt vào `dedupe` hay `browser_simulate`.
5. Rào chắn biên dịch trong `decision_nodes.py`: Khi biên dịch danh sách ứng viên đột biến, từ chối nạp các candidate có `has_unconstrained_divide(expr) == True`.

**Nguồn tham chiếu:**
- Trace kiểm toán thực nghiệm: `.local/trace_c3913067.json` (Trace ID: `c39130677e9ed9a37bb67ad2f66c7143`)
- `docs/decisions/98-ast-integrity-adaptive-rollback-and-topic-scaffolded-findings.md`
- `src/brain_research/graph/nodes/simulation_nodes.py`
- `src/brain_research/graph/nodes/persistence_nodes.py`
- `src/brain_research/graph/nodes/expression_nodes.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/agents/alpha_agent.py`

**Phạm vi tác động:**
- `src/brain_research/graph/nodes/simulation_nodes.py`
- `src/brain_research/graph/nodes/persistence_nodes.py`
- `src/brain_research/graph/nodes/expression_nodes.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/agents/alpha_agent.py`
- `docs/decisions/README.md`

**Assumption:**
- Sau khi gỡ bỏ cơ chế tự động sửa chuỗi (ADR-98), LLM phải được cung cấp đầy đủ ranh giới an toàn toán học ngay trong System Prompt để chủ động tạo ra các biểu thức có mẫu số tự bảo vệ.
- Khi một lượt mô phỏng bị hủy bỏ do vi phạm tiền thẩm định (Preflight Failure), toàn bộ trạng thái viễn trắc của lượt đó phải được đánh dấu FAILED rõ ràng để đồ thị điều phối không chạy lại số liệu của vòng trước.

**Câu hỏi mở:** Không có.

**Change log:**
- 2026-09-24: Khởi tạo và ban hành quyết định kiến trúc 99 khắc phục triệt để hiện tượng rò rỉ trạng thái mô phỏng ma và vòng lặp rỗng từ trace c3913067.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong trace `c39130677e9ed9a37bb67ad2f66c7143`, người dùng ghi nhận hiện tượng: *"Sau refactor, các sim node ở phía sau đều rỗng, chỉ sim đầu chạy"*.
Kiểm toán dữ liệu thô cho thấy:
1. **Lượt 1 chạy thành công:** Sinh ra biểu thức mẫu số có bọc `max(abs(sales), 0.0001)` nên mô phỏng thành công trên sàn WorldQuant Brain.
2. **Các lượt 2, 3, 4, 5 phía sau rỗng hoàn toàn:** Các node `browser_simulate` trả về `metrics: {}` và không sinh ra sub-span `simulate_alpha`. Tuy nhiên node `evaluate` phía sau vẫn chạy và hiển thị số liệu cũ của lượt 1.
3. **Nguyên nhân chuỗi phản ứng:**
   - Prompt của `AlphaAgent` thiếu chỉ thị bảo vệ mẫu số, khiến LLM ở các lượt refine thoải mái sinh mẫu số trần: `divide(assets_curr, assets)`.
   - Khi vào `browser_simulate`, `_simulation_semantic_errors` phát hiện `UNCONSTRAINED_DIVIDE` nên dừng khẩn cấp mô phỏng để bảo vệ tài khoản khỏi lỗi chia cho 0.
   - Nhưng `browser_simulate` không gán `output["simulation"] = None`, khiến state vẫn giữ nguyên kết quả từ lượt 1.
   - Router `_route_after_simulation` thấy simulation cũ còn tồn tại nên vẫn rẽ sang `evaluate`, tạo ra vòng lặp ma đánh giá lại số liệu cũ.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Bổ sung Quy tắc Mẫu số An toàn trong Prompt Refinement (`alpha_agent.py`)
Đưa quy tắc `Mandatory Safe Denominator Protection` vào System Prompt của `AlphaAgent.build_refinement_prompt`:
> *"6. Mandatory Safe Denominator Protection: Every division operation divide(num, denom) or ratio MUST strictly protect its denominator against zero division using catalog-supported absolute magnitude bounds or safe offset wrappers (e.g. divide(num, add(abs(denom), 0.0001)) or divide(num, rank(denom))). Bare unconstrained denominators like divide(x, assets) fail preflight validation and are never simulated."*

### 2.2. Làm Sạch Trạng Thái Khi Thất Bại Preflight (`simulation_nodes.py`)
Khi `browser_simulate` phát hiện lỗi ngữ nghĩa (`semantic_errors`):
```python
output["simulation"] = cast(Any, None)
output["simulation_batch"] = []
output["simulation_status"] = "FAILED"
output["graph_status"] = RunStatus.FAILED.value
```
Triệt tiêu 100% việc lưu giữ kết quả mô phỏng của các vòng lặp trước đó.

### 2.3. Định Tuyến An Toàn Sau Mô Phỏng (`persistence_nodes.py`)
Trong `_route_after_simulation`:
Nếu `current.candidate.status in {CandidateStatus.REJECTED_PREFLIGHT, CandidateStatus.BLOCKED}` hoặc `simulation_status == "FAILED"`:
Lập tức trả về `"persist_memory"`, tuyệt đối không đi vào `"evaluate"`.

### 2.4. Thẩm Định Chủ Động Khi Pop Hàng Đợi (`expression_nodes.py`)
Trong `_static_validate`:
Khi pop candidate từ `current.candidate_queue`, duyệt và kiểm tra `validate_candidate(next_cand)`. Chỉ trả về candidate khi đạt chuẩn `STATIC_VALID`; nếu không hợp lệ, tiếp tục pop cho đến khi tìm được candidate hợp lệ hoặc cạn hàng đợi (khi đó chuyển trạng thái `BLOCKED` và kết thúc sạch sẽ).

---

## 3. Tiêu chí Nghiệm thu & Kiểm chứng (Acceptance Criteria & Verification)

1. Khi biểu thức có mẫu số trần, `browser_simulate` đánh dấu `simulation_status = "FAILED"`, `simulation = None`, và router rẽ thẳng sang `persist_memory` (không vào `evaluate`). (**PASSED**)
2. Candidate pop từ queue luôn được thẩm định tĩnh trước khi chuyển sang dedupe. (**PASSED**)
3. Toàn bộ 126 unit tests liên quan đạt 100% PASSED. (**PASSED**)
4. Linter `ruff check` và bytecode `compileall` đạt 0 lỗi. (**PASSED**)
