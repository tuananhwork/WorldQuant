# Kế hoạch Triển khai: Vệ sinh Toán tử & Cơ chế Single-Point Smoothing (Root-level Hygiene & AST Normalizer)

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-06  
**Mục tiêu:** Xây dựng bộ chuẩn hóa AST (AST Normalizer / Sanitizer) và tái cấu trúc các module sinh/đột biến alpha, nhằm loại bỏ 100% hiện tượng Double Neutralization và Double Decay, giải phóng từ 2–4 operators trên mỗi biểu thức, và ngăn ngừa trễ pha (phase lag) do tích chập làm mịn bậc 2.  
**Nguồn tham chiếu:**
- Quyết định kiến trúc: `docs/decisions/worldquant-brain-single-point-smoothing-and-neutralization-hygiene.md`
- Module AST Parser: `src/brain_research/domain/transformations.py`
- Bộ biến dị & sinh alpha: `src/brain_research/agents/alpha_agent.py`, `src/brain_research/domain/robustness.py`
- Đồ thị nghiên cứu tự động: `src/brain_research/graph/autonomous.py`  
**Assumption:**
- WorldQuant Brain Simulator hỗ trợ trường `decay` kiểu `int` (1 = không decay, $N > 1$ = linear position smoothing).
- Bóc tách toán tử bọc ngoài cùng (root node) không làm biến đổi cấu trúc các biểu thức toán học cốt lõi bên trong.  
**Câu hỏi mở:** Có cần tự động điều chỉnh ngưỡng turnover cảnh báo khi unwrap decay hay không? $\implies$ Có, việc đồng bộ $d$ vào `simulation_settings["decay"]` sẽ bảo toàn độ mượt danh mục ở mức tối ưu.  
**Người/agent lập kế hoạch:** AI Quant Architect & Lead Developer  
**Change log:** 2026-09-06 — Khởi tạo kế hoạch chi tiết gồm 4 giai đoạn triển khai (TDD).

---

## 1. Phạm vi & Giới hạn (Scope & Non-goals)

### 1.1. Trong phạm vi (In-Scope):
1. **Module `transformations.py` (AST Hygiene Engine):**
   - Xây dựng hàm chuẩn hóa `sanitize_ast_root_wrappers(expression: str, settings: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]`.
   - Bóc tách `group_neutralize(inner, group)` tại root nếu `group.upper() == settings.get("neutralization", "SUBINDUSTRY")`.
   - Bóc tách `ts_decay_linear(inner, window)` tại root và đồng bộ `settings["decay"] = int(window)`.
   - Hỗ trợ bóc tách lồng nhau ở root (ví dụ `group_neutralize(ts_decay_linear(core, 10), subindustry)` $\implies$ `core` kèm `decay=10`).
2. **Module `alpha_agent.py` (Remediation & Generation Hygiene):**
   - Tái cấu trúc `_mutate_alpha_on_failure` (loại bỏ việc tự động bọc cứng `group_neutralize(ts_decay_linear(...))`).
   - Tích hợp bước sanitize vào `compile_plan`.
3. **Module `robustness.py` (Robustness Suite Alignment):**
   - Không sinh biến thể `group_neutralize` nếu nhóm trùng với cấu hình neutralization hiện tại.
   - Chuyển đổi bộ biến thể decay sang điều chỉnh ma trận `settings["decay"]` thay vì bọc chuỗi AST.
4. **Kiểm thử hồi quy & Đơn vị (Unit & Regression Tests):**
   - Tạo mới `tests/unit/test_ast_hygiene.py` kiểm chứng toàn bộ các trường hợp unwrap, giữ nguyên sub-tree, và đồng bộ settings.

### 1.2. Ngoài phạm vi (Non-goals / Out-of-Scope):
- Không sửa đổi hoặc can thiệp vào các biểu thức đã submit trong quá khứ lưu ở cơ sở dữ liệu (Database Immutability).
- Không unwrap các toán tử `group_neutralize` hoặc `ts_decay_linear` nằm ở **tầng bên trong (inner subtrees)** vì chúng là một phần của logic định lượng nhân tố (factor conditioning).

---

## 2. Thiết kế Kỹ thuật Chi tiết (Technical Design)

### 2.1. Giải thuật `sanitize_ast_root_wrappers`
```python
def sanitize_ast_root_wrappers(
    expression: str,
    settings: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Sanitize redundant outermost AST wrappers matching simulation settings.
    
    Rules:
    1. If root is group_neutralize(X, G) and G.upper() == settings['neutralization']:
       Strip wrapper -> X, keeping inner expression intact.
    2. If root is ts_decay_linear(X, W):
       Strip wrapper -> X, update settings['decay'] = int(W).
    3. Loop iteratively to strip nested root wrappers (e.g. group_neutralize(ts_decay_linear(X, 10), subindustry)).
    4. Subtree operators (inside expressions) are strictly untouched.
    """
```

### 2.2. Ma trận Chuyển đổi (Transformation Matrix)

| Biểu thức đầu vào (Input AST) | Settings hiện tại | Biểu thức chuẩn hóa (Clean AST) | Settings sau chuẩn hóa |
|---|---|---|---|
| `group_neutralize(ts_decay_linear(core, 10), subindustry)` | `{"neutralization": "SUBINDUSTRY", "decay": 6}` | `core` | `{"neutralization": "SUBINDUSTRY", "decay": 10}` |
| `group_neutralize(core, subindustry)` | `{"neutralization": "SUBINDUSTRY"}` | `core` | `{"neutralization": "SUBINDUSTRY"}` |
| `ts_decay_linear(core, 15)` | `{"decay": 6}` | `core` | `{"decay": 15}` |
| `divide(group_neutralize(sales, sector), price)` | `{"neutralization": "SUBINDUSTRY"}` | *Giữ nguyên 100%* | *Giữ nguyên 100%* |
| `group_neutralize(core, market)` | `{"neutralization": "SUBINDUSTRY"}` | *Giữ nguyên (khác nhóm)* | *Giữ nguyên* |

---

## 3. Các Bước Triển khai (Step-by-Step Implementation Plan)

### Giai đoạn 1: Xây dựng Bộ kiểm thử Đỏ (TDD Red Phase)
- **Mục tiêu:** Viết bộ test suite bao phủ toàn bộ các edge cases trước khi viết code triển khai.
- **File tạo mới:** `tests/unit/test_ast_hygiene.py`
- **Nội dung kiểm thử:**
  1. Test unwrap đơn lẻ: `group_neutralize(..., subindustry)`.
  2. Test unwrap đơn lẻ: `ts_decay_linear(..., 10)` kèm đồng bộ `decay = 10`.
  3. Test unwrap kép lồng nhau: `group_neutralize(ts_decay_linear(..., 12), subindustry)`.
  4. Test bảo vệ sub-expression: `group_neutralize` nằm trong hàm khác không bị xóa.
  5. Test không unwrap khi nhóm khác: `group_neutralize(..., sector)` khi setting là `SUBINDUSTRY`.
  6. Test fallback an toàn khi expression không hợp lệ.
- **Lệnh xác minh:**
  `uv run pytest tests/unit/test_ast_hygiene.py -q` (Kỳ vọng: FAILED / ModuleNotFoundError).

---

### Giai đoạn 2: Triển khai `sanitize_ast_root_wrappers` trong `transformations.py` (Green Phase)
- **Mục tiêu:** Cung cấp hàm chuẩn hóa AST chuẩn xác, an toàn, sử dụng parser có sẵn.
- **File sửa đổi:** `src/brain_research/domain/transformations.py`
- **Nội dung:**
  - Tận dụng `parse_fast_expr` và `ASTNode` hoặc token inspection cấp cao.
  - Xây dựng vòng lặp unwrap root node cho đến khi không còn wrapper trùng lặp.
  - Chuẩn hóa lại chuỗi qua `to_expr()` và kiểm tra tính hợp lệ bằng `ExpressionCompiler`.
- **Lệnh xác minh:**
  `uv run pytest tests/unit/test_ast_hygiene.py -q` (Kỳ vọng: PASSED).

---

### Giai đoạn 3: Tái cấu trúc Logic Sinh & Biến dị Alpha (Refactor Phase)
- **Mục tiêu:** Ngăn chặn bot chủ động sinh ra các vỏ bọc thừa ngay từ nguồn.
- **File sửa đổi:**
  1. `src/brain_research/agents/alpha_agent.py`:
     - Tinh chỉnh `_mutate_alpha_on_failure`: Khi xử lý `HIGH_TURNOVER`, thay vì bọc ngoài bằng `ts_decay_linear`, bot sinh ra chỉ dẫn tăng decay trong simulation profile hoặc bọc bộ lọc cross-sectional `rank` / `zscore`.
     - Tích hợp `sanitize_ast_root_wrappers` trong `compile_plan`.
  2. `src/brain_research/domain/robustness.py` & `src/brain_research/application/robustness.py`:
     - Bổ sung điều kiện lọc trong `generate_neutralization_variants` để không sinh biến thể trùng nhóm với `settings["neutralization"]`.
  3. `src/brain_research/graph/autonomous.py`:
     - Áp dụng vệ sinh trước khi đẩy candidate vào hàng đợi mô phỏng (Simulation Queue).
- **Lệnh xác minh:**
  `uv run pytest tests/unit -m "not slow" -q` (Kỳ vọng: All passed).

---

### Giai đoạn 4: Kiểm thử Tích hợp & Kiểm tra Chất lượng Hệ thống (System Audit & Quality Gates)
- **Mục tiêu:** Bảo đảm không vi phạm typing, linting và chất lượng toàn hệ thống.
- **Lệnh thực thi:**
  ```bash
  uv run ruff check src tests
  uv run mypy src/brain_research
  uv run pytest tests/unit -q
  ```
- **Kỳ vọng:** Zero lint errors, zero type errors, 100% tests passed.

---

## 4. Quản lý Rủi ro & Điều kiện Rollback (Risk & Rollback)

| Rủi ro | Mức độ | Biện pháp giảm thiểu |
|---|---|---|
| **Turnover tăng đột ngột sau khi unwrap** | Trung bình | Tự động đồng bộ `window` từ `ts_decay_linear` sang `settings["decay"]`. Không bao giờ xóa decay mà không bù vào settings. |
| **AST Parser bị lỗi với cú pháp lạ** | Thấp | Bọc khối `try...except Exception` trong hàm sanitizer. Nếu parse lỗi, trả về nguyên trạng `expression` và log warning (Fail-safe / Fail-closed). |
| **Ảnh hưởng đến các test cases cũ** | Thấp | Chạy toàn diện bộ unit test hiện tại (`tests/unit`) trước và sau mỗi bước sửa đổi. |

### Điều kiện Rollback:
Nếu sau khi deploy, tỷ lệ candidate hợp lệ bị sụt giảm quá 10% hoặc phát sinh lỗi cú pháp khi tương tác với WorldQuant Brain Direct API:
1. Revert git commit liên quan đến `sanitize_ast_root_wrappers` trong `autonomous.py`.
2. Giữ nguyên trạng biểu thức và fallback về cơ chế cấu hình tĩnh `decay: 10`.
