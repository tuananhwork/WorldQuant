# Đặc tả Kỹ thuật — Nâng cấp Logic Remediation (Alpha Agent) và Đa Dạng Cấu Trúc AST Crossover (Autonomous Supervisor)

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-06  
**Mục tiêu:** Đặc tả kiến trúc kỹ thuật loại bỏ hiện tượng bloat/dập khuôn công thức trong Mutation/Remediation của `AlphaAgent` và đảm bảo khoảng cách cấu trúc (AST distance) khi thực hiện AST Crossover trong `autonomous.py`.  
**Nguồn tham chiếu:**
- `src/brain_research/agents/alpha_agent.py` (phương thức `mutate_expression` và `mutate`)
- `src/brain_research/graph/autonomous.py` (nhánh `CROSSOVER` và xử lý fallback `promising_alphas`)
- `src/brain_research/domain/portfolio.py` (`ASTDistanceCalculator`)
- `src/brain_research/domain/transformations.py` (`ASTGeneticEngine`)
- Báo cáo Audit nhận định "Vấn đề 3: Logic Remediation và Mutation phản tác dụng"
- Quyết định kiến trúc `docs/decisions/worldquant-brain-remediation-and-crossover-enhancements.md`

**Assumption:**
1. `ASTDistanceCalculator.compute_similarity(e1, e2)` đã được cài đặt và kiểm chứng với Weisfeiler-Lehman multiset Jaccard similarity trong thang đo `[0.0, 1.0]`.
2. Không làm gãy các unit test hiện có kiểm tra tính tương thích ngược của `mutate_expression` khi nhận tham số `rejection_reasons`.
3. Khi không có candidate nào trong `promising_alphas` thỏa mãn `AST Similarity <= threshold` (mặc định 0.60), supervisor phải có cơ chế fallback an toàn (fail-safe fallback) sang sinh mới hoặc đột biến thay thế thay vì crash.

**Người/agent tạo:** DeepSeek Harness Supervisor  
**Change log:** 2026-09-06 — Khởi tạo đặc tả kỹ thuật sau audit.

---

## 1. Bối cảnh & Vấn đề Kỹ thuật

### 1.1. Hiện tượng "Khoác áo" Bloat trong `AlphaAgent.mutate_expression`
Trong `src/brain_research/agents/alpha_agent.py` (dòng 556–646), khi gặp các mã lỗi như `HIGH_TURNOVER`, `LOW_FITNESS` hoặc kết hợp cả hai, hệ thống sử dụng các chuỗi format cố định (string template wrapping):
```python
expr_pool.append(f"{s_op}({g_op}(divide({expression}, ts_std_dev({ret_field}, 20)), {target_group}), 15)")
expr_pool.append(f"{g_op}(ts_decay_linear({expression}, 15), {target_group})")
```
- **Hệ quả 1 (AST Depth Explosion):** Qua các vòng mutation lặp, biểu thức bị bọc nhiều lớp lồng nhau (`group_neutralize(ts_decay_linear(group_neutralize(...)))`), vượt quá độ sâu tối ưu và làm tăng chi phí tính toán mô phỏng.
- **Hệ quả 2 (Mất tính độc lập kinh tế & Tương quan cao):** Tất cả các ứng viên lỗi đều bị ép về một dạng chuẩn toán tử bọc ngoài giống hệt nhau, làm triệt tiêu tín hiệu gốc và tạo ra cụm alpha tự tương quan cao.
- **Hệ quả 3 (Thiếu LLM Reflection):** Không có cơ chế gửi feedback lỗi về cho LLM hoặc Generator để tái cấu trúc tín hiệu dựa trên logic kinh tế.

### 1.2. Hiện tượng Tương đồng Cấu trúc trong AST Crossover (`autonomous.py`)
Trong `src/brain_research/graph/autonomous.py` (dòng 1817–1835), khi chọn `parent_b_expr` từ `promising_alphas`:
```python
candidates_b = [p for p in mem_obj.promising_alphas if p != current.candidate.expression]
if candidates_b:
    key = f"{current.random_seed}|{current.run_id}|{current.iteration_id}|{current.candidate.candidate_id}"
    index = int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], "big") % len(candidates_b)
    parent_b_expr = sorted(candidates_b)[index]
```
- Hệ thống chỉ lọc `p != current.candidate.expression` (khác chuỗi ký tự) mà không kiểm tra độ tương đồng cấu trúc AST.
- Nếu `parent_b` chỉ là biến thể tham số hoặc cùng họ công thức với `parent_a` (AST similarity > 0.60), việc lai ghép AST (sub-tree swapping) sẽ sinh ra con lai (offspring) gần như trùng lặp với cha mẹ, gây lãng phí quota mô phỏng và vi phạm tiêu chuẩn trực giao (orthogonality).

---

## 2. Đặc tả Kiến trúc Chi tiết

### 2.1. Nâng cấp `AlphaAgent.mutate_expression` (Khống chế Độ sâu & Anti-Bloat Guard)

#### Quy tắc 1: Kiểm soát độ sâu AST và cấu trúc hiện có (`AST Wrapping Guard`)
- Trước khi thêm bất kỳ toán tử bao bọc (wrapping operator như `ts_decay_linear`, `group_neutralize`), hệ thống phải phân tích AST của `expression`:
  - **Quy tắc trần độ sâu:** Nếu `ast_depth(expression) >= MAX_MUTATION_DEPTH` (mặc định: 4), cấm bọc thêm toán tử bao ngoài; chuyển sang cơ chế **Subtree Replacement** hoặc **Parameter Perturbation**.
  - **Quy tắc chống lặp toán tử đồng loại:** 
    - Nếu `expression` đã chứa toán tử làm mịn thời gian (`ts_decay_linear`, `ts_mean`, `ts_decay_exp_window`), không bọc thêm toán tử làm mịn khác.
    - Nếu `expression` đã chứa toán tử trung hòa nhóm (`group_neutralize`, `group_zscore`, `group_scale`), không bọc thêm toán tử trung hòa nhóm cùng cấp.

#### Quy tắc 2: Tích hợp Fallback Generator / LLM Reflection khi cần tái cấu trúc
- Nếu `explicit_candidates` được cung cấp từ LLM Generator (thông qua prompt phản hồi failure mode), ưu tiên tuyệt đối các ứng viên này.
- Bổ sung cơ chế sinh biến thể dựa trên `ASTGeneticEngine.mutate_subtree` từ `domain/transformations.py` thay vì chỉ ghép chuỗi thô.

### 2.2. Nâng cấp AST Crossover Selection trong `autonomous.py`

#### Quy tắc 1: Lọc khoảng cách cấu trúc AST (`AST Distance Filter`)
Khi chọn `parent_b` từ `promising_alphas` (hoặc lịch sử `experiments`):
- Sử dụng `ASTDistanceCalculator.compute_similarity(parent_a, candidate_b)`:
  ```python
  sim = ASTDistanceCalculator.compute_similarity(current.candidate.expression, candidate_b)
  ```
- Ứng viên `candidate_b` chỉ hợp lệ khi:
  ```python
  MIN_AST_DISTANCE <= (1.0 - sim) <= MAX_AST_DISTANCE
  # Tương đương: 0.10 <= sim <= 0.60
  ```
  - `sim <= 0.60`: Đảm bảo `parent_b` có cấu trúc đủ khác biệt, tránh self-correlation và dập khuôn.
  - `sim >= 0.10`: Đảm bảo hai biểu thức có thể tương thích kiểu ngữ nghĩa tối thiểu cho AST recombination (không phải 2 cấu trúc hoàn toàn lạc quẻ không thể hoán vị node).

#### Quy tắc 2: Thuật toán Chọn lọc Tối ưu (Pareto Diversity Selection)
Nếu có nhiều `candidates_b` thỏa mãn điều kiện `sim <= 0.60`:
- Sắp xếp ưu tiên candidate có khoảng cách AST tối ưu (`sim` gần vùng `[0.30, 0.50]` - vùng vàng cho genetic crossover).
- Sử dụng hàm băm xác định (`deterministic hash`) theo seed phiên làm việc để đảm bảo tính tái lập (reproducibility) trong kiểm thử và vận hành.

#### Quy tắc 3: Cơ chế Fallback an toàn (Fail-Safe Fallback)
Nếu toàn bộ `promising_alphas` đều có `sim > 0.60` (quá giống nhau):
- Hệ thống không ép buộc thực hiện crossover để tránh tạo ra bản sao.
- Thay vào đó, supervisor tự động chuyển hướng quyết định sang:
  1. `SUBTREE_MUTATION` với `ASTGeneticEngine`, hoặc
  2. Fallback sang sinh hypothesis/alpha mới từ catalog fields chưa khai phá.

---

## 3. Hợp đồng Giao diện & Schema (Interface Contracts)

### 3.1. Hàm phụ trợ `has_ancestor_operator` và `get_ast_depth` trong `transformations.py`
```python
def get_ast_depth(expr: str) -> int:
    """Trả về độ sâu phân cấp tối đa của AST biểu thức."""
    ...

def contains_operator_family(expr: str, family: set[str]) -> bool:
    """Kiểm tra biểu thức đã chứa bất kỳ toán tử nào thuộc họ toán tử cho trước."""
    ...
```

### 3.2. Chữ ký hàm lọc Parent B trong `autonomous.py`
```python
def select_crossover_parent_b(
    parent_a: str,
    candidates: list[str],
    *,
    max_similarity: float = 0.60,
    min_similarity: float = 0.05,
    seed_key: str = "",
) -> str | None:
    """Chọn parent B thỏa mãn điều kiện khoảng cách cấu trúc AST với parent A."""
    ...
```

---

## 4. Tiêu chuẩn Kiểm thử & Nghiệm thu (Acceptance Criteria)

1. **Unit Test `test_alpha_agent_mutate_expression_prevents_operator_nesting`**:
   - Truyền biểu thức đã có `group_neutralize(ts_decay_linear(rank(close), 10), subindustry)`.
   - Gọi `mutate_expression` với `HIGH_TURNOVER`.
   - Kết quả đầu ra **không được chứa** thêm tầng `group_neutralize` hoặc `ts_decay_linear` thứ hai; độ sâu AST không vượt quá giới hạn cấu hình.
2. **Unit Test `test_crossover_enforces_ast_similarity_boundary`**:
   - Tạo `parent_a = "rank(close)"` và `promising_alphas = ["ts_rank(close, 5)", "group_neutralize(volume, sector)"]`.
   - Kiểm tra rằng candidate có `AST Similarity > 0.60` (`ts_rank(close, 5)`) bị loại bỏ khỏi danh sách ghép cặp.
   - Candidate có `AST Similarity <= 0.60` (`group_neutralize(volume, sector)`) được chọn làm `parent_b`.
3. **Unit Test `test_crossover_fallback_when_all_promising_alphas_too_similar`**:
   - Khi tất cả alphas trong bộ nhớ đều có độ tương đồng > 0.60, supervisor xử lý êm thuận (graceful fallback) mà không gây exception.
4. **Không làm gãy bộ test hồi quy hiện tại**:
   - `uv run pytest tests/unit -m "not slow" -q` đạt 100% pass.
