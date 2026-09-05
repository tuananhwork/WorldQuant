# Kế hoạch Triển khai — Nâng cấp Logic Remediation (Alpha Agent) và Đa Dạng Cấu Trúc AST Crossover (Autonomous Supervisor)

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-06  
**Mục tiêu:** Kế hoạch triển khai mã nguồn theo quy trình TDD (Red-Green-Refactor) cho 2 module: (1) Anti-bloat & Depth Guard trong `alpha_agent.py` và (2) AST Distance Selection cho Crossover trong `autonomous.py`.  
**Nguồn tham chiếu:**
- Đặc tả kỹ thuật `docs/specs/worldquant-brain-remediation-and-crossover-enhancements.md`
- Quyết định kiến trúc `docs/decisions/worldquant-brain-remediation-and-crossover-enhancements.md`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/graph/autonomous.py`
- `src/brain_research/domain/portfolio.py`

**Assumption:**
- Dự án tuân thủ Python 3.14, quản lý bởi `uv`.
- Phạm vi thay đổi tập trung tại 3 tệp nguồn và các tệp unit test tương ứng.
- Không sửa đổi các thư viện vendor trong `.claude/`.

**Người/agent tạo:** DeepSeek Harness Supervisor  
**Change log:** 2026-09-06 — Khởi tạo kế hoạch triển khai chi tiết.

---

## 1. Phân chia Phạm vi Công việc (Work Breakdown Structure)

Kế hoạch được chia thành 3 giai đoạn độc lập, có thể thực hiện tuần tự hoặc phân nhánh subagent:

```
                                  +---------------------------------------+
                                  | Giai đoạn 1: Chuẩn bị & AST Utilities |
                                  |  - get_ast_depth                      |
                                  |  - contains_operator_family           |
                                  |  - select_crossover_parent_b helper   |
                                  +-------------------+-------------------+
                                                      |
                         +----------------------------+----------------------------+
                         |                                                         |
                         v                                                         v
+-----------------------------------------------+       +-----------------------------------------------+
| Giai đoạn 2: Remediation & Anti-Bloat Guard   |       | Giai đoạn 3: AST Distance Crossover Selection |
| Module: alpha_agent.py                        |       | Module: autonomous.py                         |
| - Kiểm tra AST depth trước khi wrapping       |       | - Tích hợp ASTDistanceCalculator              |
| - Chặn lồng lặp toán tử đồng dạng             |       | - Lọc candidate similarity <= 0.60            |
| - Fallback sang subtree perturbation          |       | - Cơ chế graceful fallback                    |
+-----------------------+-----------------------+       +-----------------------+-----------------------+
                        |                                                         |
                        +----------------------------+----------------------------+
                                                     |
                                                     v
                                  +---------------------------------------+
                                  | Giai đoạn 4: Kiểm thử Tích hợp & Audit|
                                  | - Unit tests (Red-Green-Refactor)     |
                                  | - Ruff check, Mypy check              |
                                  | - Full regression test suite          |
                                  +---------------------------------------+
```

---

## 2. Chi tiết Từng Giai đoạn Thực thi

### Giai đoạn 1: Bổ sung Tiện ích Phân tích Cấu trúc AST (`transformations.py` / `portfolio.py`)
1. **Mục tiêu:** Cung cấp các hàm kiểm tra nhẹ (zero runtime overhead) về độ sâu AST và kiểm tra sự hiện diện của họ toán tử.
2. **File tác động:**
   - `src/brain_research/domain/transformations.py` hoặc `src/brain_research/domain/portfolio.py`
   - `tests/unit/test_ast_depth_and_family.py`
3. **Các bước TDD:**
   - **Step 1.1 (Red):** Viết unit test cho `get_ast_depth(expr: str)` và `contains_operator_family(expr: str, ops: set[str])`.
   - **Step 1.2 (Green):** Cài đặt logic sử dụng `ast.parse` chuẩn hóa của Python; xử lý an toàn exception cho biểu thức lỗi cú pháp.
   - **Step 1.3 (Refactor):** Tối ưu hóa bộ nhớ và cache nếu cần thiết.

### Giai đoạn 2: Nâng cấp `mutate_expression` trong `AlphaAgent` (`alpha_agent.py`)
1. **Mục tiêu:** Loại bỏ hiện tượng "khoác thêm áo" vô tận; không bọc `group_neutralize` hoặc `ts_decay_linear` nếu biểu thức đã có toán tử cùng loại hoặc độ sâu AST >= 4.
2. **File tác động:**
   - `src/brain_research/agents/alpha_agent.py`
   - `tests/unit/test_alpha_pipeline.py`
   - `tests/unit/test_remediation_antibloat.py` (file test mới)
3. **Các bước TDD:**
   - **Step 2.1 (Red):** Viết test xác nhận rằng một biểu thức lồng sâu `group_neutralize(ts_decay_linear(rank(close), 10), subindustry)` khi truyền vào `mutate_expression` sẽ **không** bị bọc thêm một lớp `ts_decay_linear` hoặc `group_neutralize` bên ngoài.
   - **Step 2.2 (Green):**
     - Tại `alpha_agent.py`: Thêm kiểm tra `depth = get_ast_depth(expression)`.
     - Nếu `depth >= 4`, bỏ qua nhánh wrapping bên ngoài; thay vào đó thử thay đổi tham số cửa sổ (`parameter perturbation`) hoặc hoán đổi toán tử tương đương cấp thấp.
     - Kiểm tra nếu `contains_operator_family(expression, smoothing_ops)` thì không bọc thêm `s_op`.
     - Kiểm tra nếu `contains_operator_family(expression, group_ops)` thì không bọc thêm `g_op`.
   - **Step 2.3 (Refactor):** Tinh gọn hàm `mutate_expression`, giữ trọn vẹn khả năng tương thích với các test case cũ yêu cầu sinh biến thể khi gặp `HIGH_TURNOVER` trên các biểu thức nông (depth <= 2 như `rank(close)`).

### Giai đoạn 3: Nâng cấp Lựa chọn Parent B cho AST Crossover trong `autonomous.py`
1. **Mục tiêu:** Khi crossover lấy parent B từ `promising_alphas`, bắt buộc lọc theo tiêu chí độ tương đồng AST: `0.05 <= similarity <= 0.60`.
2. **File tác động:**
   - `src/brain_research/graph/autonomous.py`
   - `tests/unit/test_analyze_and_crossover_enhancements.py`
3. **Các bước TDD:**
   - **Step 3.1 (Red):** Viết test case trong `test_analyze_and_crossover_enhancements.py` với `mem.promising_alphas` chứa 2 alphas: 1 alpha có AST similarity = 0.95 (chỉ khác tham số) và 1 alpha có AST similarity = 0.35. Xác nhận hệ thống phải bỏ qua alpha 0.95 và chọn alpha 0.35.
   - **Step 3.2 (Green):**
     - Tại `autonomous.py` (dòng 1823–1831):
       ```python
       from brain_research.domain.portfolio import ASTDistanceCalculator

       candidates_b = []
       for p in mem_obj.promising_alphas:
           if p == current.candidate.expression:
               continue
           sim = ASTDistanceCalculator.compute_similarity(current.candidate.expression, p)
           if 0.05 <= sim <= 0.60:
               candidates_b.append(p)
       ```
     - Bổ sung graceful fallback: Nếu `candidates_b` rỗng (tất cả đều quá giống hoặc không có candidate phù hợp), không cố ép crossover mà chuyển trạng thái hoặc ghi nhận audit event phù hợp.
   - **Step 3.3 (Refactor):** Tách logic lựa chọn parent B thành hàm helper cô lập (`_select_crossover_parent_b`) để dễ unit test và mock.

### Giai đoạn 4: Đánh giá Toàn diện, Type Checking & Linting
1. **Chạy linter:**
   ```bash
   uv run ruff check src tests main.py
   ```
2. **Chạy type check:**
   ```bash
   uv run mypy src/brain_research main.py
   ```
3. **Chạy bộ test:**
   ```bash
   uv run pytest tests/unit -m "not slow" -q
   ```
4. **Kiểm tra độ phủ test (Coverage):**
   ```bash
   uv run pytest --cov=src/brain_research/agents/alpha_agent --cov=src/brain_research/graph/autonomous --cov-report=term-missing
   ```

---

## 3. Rủi ro & Kế hoạch Phòng ngừa (Risks & Rollback)

| Rủi ro | Mức độ | Kế hoạch Giảm thiểu & Phòng ngừa |
|---|:---:|---|
| **Làm gãy các test case cũ** (ví dụ `test_alpha_pipeline.py` kỳ vọng biểu thức sinh ra có `ts_decay_linear`) | Vừa | Đảm bảo logic anti-bloat chỉ kích hoạt khi biểu thức **đã có sẵn** toán tử đó hoặc độ sâu >= 4. Đối với các biểu thức gốc đơn giản (`rank(close)`, depth=2), logic sinh biến thể vẫn hoạt động như cũ. |
| **Không tìm được Parent B thỏa mãn điều kiện Crossover** | Thấp | Cài đặt cơ chế graceful fallback: Nếu danh sách `promising_alphas` không có alpha nào thỏa điều kiện similarity, hệ thống chuyển sang nhánh `MUTATE` hoặc sinh alpha mới thay vì bị crash. |
| **Suy giảm hiệu năng do parse AST nhiều lần** | Thấp | `ASTDistanceCalculator` đã được tối ưu hóa với `ast.parse` ở mode `eval`, thời gian tính toán cho 1 cặp công thức < 1ms, không gây ảnh hưởng đến tổng runtime. |
