# Quyết định: Chuẩn hóa Vệ sinh Toán tử (Operator Hygiene) & Cơ chế Làm mịn Đơn điểm (Single-Point Smoothing) cho WorldQuant BRAIN Alpha

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-06  
**Mục tiêu:** Xử lý triệt để bẫy lặp toán tử thừa thãi (Double Neutralization & Double Decay), loại bỏ hiện tượng trễ pha (phase lag) do tích chập decay bậc 2, giải phóng ngân sách toán tử (operator quota) và thiết lập nguyên tắc kiến trúc "Single-Point Smoothing & Root-level Neutralization Hygiene".  
**Nguồn tham chiếu:**
- WorldQuant BRAIN Simulation Engine Specification (Decay & Neutralization Pipeline).
- Nhật ký thực tế 36 Alpha Submissions trong database `.local/brain-research.db` (bảng `submission_operations`).
- Codebase: `src/brain_research/agents/alpha_agent.py`, `src/brain_research/domain/transformations.py`, `src/brain_research/domain/robustness.py`.  
**Assumption:**
- WorldQuant Brain Simulator tự động áp dụng Demean Group Neutralization theo setting `neutralization` (ví dụ: `SUBINDUSTRY`) sau bước truncation.
- WorldQuant Brain Simulator tự động áp dụng Linear Decay theo setting `decay` lên vị thế danh mục (portfolio position rebalancing). Setting `decay: 1` tương đương không làm mịn ở tầng danh mục.  
**Câu hỏi mở:** Có trường hợp nào cần giữ `group_neutralize` ở root khi setting đã có `SUBINDUSTRY` không? $\implies$ Không, vì toán tử chiếu trực giao có tính chất lũy đẳng ($P^2 = P$).  
**Người/agent đề xuất:** AI Quant Auditor & System Architect  
**Change log:** 2026-09-06 — Khởi tạo quyết định chuẩn hóa sau audit kiểm tra 31+ alpha submitted.

---

## 1. Bối cảnh & Bằng chứng thực nghiệm (Context & Empirical Evidence)

### 1.1. Bằng chứng thực tế từ hệ thống
Kiểm tra toàn bộ 36 bản ghi thực thi submission trong database dự án (`.local/brain-research.db`, bảng `submission_operations`):
- **32 / 36 alpha** đạt trạng thái `SUCCEEDED` ở giai đoạn `OS` (Submitted Alphas).
- **26 / 36 alpha** (72.2%) chứa toán tử `group_neutralize(..., subindustry)` ở vỏ ngoài, trong khi `settings_json` đã khai báo `"neutralization": "SUBINDUSTRY"`.
- **30 / 36 alpha** (83.3%) chứa `ts_decay_linear(..., 10/15)` ở vỏ ngoài, trong khi `settings_json` đã khai báo `"decay": 10` (hoặc 15).
- **25 / 36 alpha** (69.4%) mắc đồng thời cả 2 lỗi trên (**Double Neutralization AND Double Decay**).

### 1.2. Root Cause trong Codebase
Hiện tượng này phát sinh từ logic phản xạ khi sửa lỗi (mutation remediation) trong `AlphaAgent._mutate_alpha_on_failure` (`src/brain_research/agents/alpha_agent.py`, dòng 580–633) và `RobustnessSuite` (`src/brain_research/domain/robustness.py`):
Khi alpha gặp lỗi `HIGH_TURNOVER` hoặc `LOW_FITNESS`, hệ thống tự động bọc công thức bằng mẫu:
```python
expr_pool.append(f"{g_op}({s_op}({expression}, 10), {target_group})")
# g_op = group_neutralize, s_op = ts_decay_linear, target_group = subindustry
```
Trong khi đó, `DEFAULT_WQB_SETTINGS` và ma trận `wqb_simulation_matrix` đã mặc định gửi:
```json
{"decay": 10, "neutralization": "SUBINDUSTRY", "universe": "TOP3000"}
```

---

## 2. Phân tích Kỹ thuật & Tác hại (Technical Analysis)

### 2.1. Double Neutralization (Trung hòa 2 lần)
- **Cơ chế:** Phép trung hòa theo nhóm (Group Neutralization / Demean) $P$ trong không gian vector vị thế là một **phép chiếu trực giao (orthogonal projection)**, có tính chất lũy đẳng (**Idempotent**):
  $$P(P(X)) = P(X)$$
- **Tác hại:** Việc bọc `group_neutralize(..., subindustry)` ở tầng ngoài cùng của biểu thức trước khi đưa vào simulator (vốn đã có `neutralization: SUBINDUSTRY`) là hoàn toàn thừa thãi. Nó làm lãng phí 2 token toán tử, tăng độ sâu cây cú pháp (AST depth), làm giảm điểm parsimony và vi phạm nguyên tắc mã sạch (clean code) của WorldQuant Brain.

### 2.2. Double Decay (Làm mịn 2 lần)
- **Cơ chế:**
  - `ts_decay_linear(X, 10)` trong biểu thức: Làm mịn chuỗi thời gian của raw factor $X_t$ trước khi chuẩn hóa trọng số cross-sectional.
  - `decay: 10` trong settings: Làm mịn vector vị thế $w_t$ trong 10 ngày giao dịch trước khi tái cân bằng danh mục.
- **Tác hại nghiêm trọng:**
  - Đây là **phép tích chập của hai bộ lọc tuyến tính bậc 1 (Triangular Filter Convolution)**: $(L_{10} * L_{10})(t)$.
  - Tích chập này tạo thành một bộ lọc bậc 2 dạng parabol với cửa sổ hồi quy thực tế lên tới $\sim 19$ ngày giao dịch.
  - **Trễ pha nghiêm trọng (Extreme Phase Lag):** Tín hiệu phản ứng chậm từ 5 đến 10 ngày so với giá thị trường, làm mất đi tính nhạy cảm với các biến động ngắn hạn và tín hiệu đảo chiều.
  - **Ảo giác giảm Turnover:** Tín hiệu bị over-smoothed, làm sụt giảm turnover danh mục một cách nhân tạo nhưng đồng thời làm mòn Sharpe và Fitness thực tế.

---

## 3. Các Phương án Cân nhắc (Trade-offs)

| Phương án | Ưu điểm | Nhược điểm | Đánh giá |
|---|---|---|---|
| **Phương án 1: Giữ nguyên hiện trạng** | Không phải sửa code; các alpha cũ đã qua kiểm duyệt tiếp tục chạy. | Công thức cồng kềnh, tốn operator quota, trễ pha nặng, không tối ưu cho cạnh tranh và QC của WQ Brain. | **BÁC BỎ (REJECT)** |
| **Phương án 2: Cấm và xóa cứng cả 2 toán tử ở mọi nơi** | Triệt tiêu hoàn toàn sự trùng lặp. | Phá vỡ các công thức dùng `group_neutralize` ở tầng bên trong (sub-expression feature conditioning), hoặc làm turnover tăng vọt nếu unwrap decay mà không bù setting. | **BÁC BỎ (REJECT)** |
| **Phương án 3 (CHỌN): Single-Point Smoothing & Root AST Hygiene** | - Chuẩn hóa thông minh: Chỉ bóc tách ở root node khi trùng khớp với simulation settings.<br>- Đồng bộ tham số: Nếu bóc `ts_decay_linear(expr, d)` ở root, tự động chuyển $d$ vào `simulation_settings["decay"]`.<br>- Tiết kiệm 2-4 operators trên mỗi alpha.<br>- Bảo vệ toàn vẹn các toán tử tầng con (subtrees). | Cần bổ sung logic chuẩn hóa AST (AST Sanitizer) vào pipeline trước khi compile và mô phỏng. | **ĐỒNG Ý (APPROVED)** |

---

## 4. Quyết định Chốt (Final Architecture Decision)

Hệ thống WorldQuant BRAIN Alpha Factory chính thức áp dụng 3 quy tắc chuẩn hóa:

1. **Root-Level Neutralization Hygiene:**
   - Nếu `simulation_settings["neutralization"] == "SUBINDUSTRY"` (hoặc cấp ngành tương ứng), AST Normalizer **bắt buộc bóc tách (unwrap)** toán tử `group_neutralize(..., subindustry)` nếu nó nằm ở root node của biểu thức.
   - Giữ nguyên `group_neutralize` nếu nó nằm bên trong biểu thức (như một feature transformation phụ).

2. **Single-Point Smoothing Policy (Chính sách Làm mịn Đơn điểm):**
   - Chỉ duy trì việc làm mịn ở **1 tầng duy nhất**: Ưu tiên tầng Portfolio Simulation Settings (`simulation_settings["decay"] = d`).
   - Nếu biểu thức sinh ra có root node là `ts_decay_linear(inner_expr, window)`:
     - AST Normalizer sẽ bóc tách lấy `inner_expr`.
     - Tự động cập nhật `simulation_settings["decay"] = window`.
   - Nếu người dùng hoặc chiến lược chỉ định rõ muốn giữ `ts_decay_linear` trong công thức, hệ thống bắt buộc cấu hình `simulation_settings["decay"] = 1` (tắt decay danh mục của Brain).

3. **Mutation Template Refactoring:**
   - Tái cấu trúc hàm `_mutate_alpha_on_failure` trong `AlphaAgent` và `RobustnessSuite` để không sinh ra mẫu bọc lồng kép `group_neutralize(ts_decay_linear(...))`.

---

## 5. Tác động Kiến trúc & Phạm vi Module (Scope & Impact)

1. **`src/brain_research/domain/transformations.py`:**
   - Bổ sung hàm `sanitize_ast_root_wrappers(expression: str, settings: dict[str, Any]) -> tuple[str, dict[str, Any]]`.
2. **`src/brain_research/agents/alpha_agent.py`:**
   - Xóa bỏ mẫu sinh kép trong `_mutate_alpha_on_failure`.
   - Gọi `sanitize_ast_root_wrappers` trong `compile_plan`.
3. **`src/brain_research/domain/robustness.py` & `src/brain_research/application/robustness.py`:**
   - Kiểm tra trùng lặp trước khi sinh biến thể neutralization suite.
   - Sinh biến thể decay bằng cách điều chỉnh `settings["decay"]` thay vì bọc chuỗi biểu thức.
4. **`src/brain_research/graph/autonomous.py`:**
   - Áp dụng vệ sinh AST trước khi bước vào node simulation.

---

## 6. Kế hoạch Kiểm chứng & Điều kiện Rollback

### Kiểm chứng (Verification):
1. **Unit test:** Viết test suite kiểm tra `sanitize_ast_root_wrappers` với các case:
   - Root có `group_neutralize(ts_decay_linear(x, 10), subindustry)` $\implies$ unwrap thành `x` và cập nhật `decay = 10`.
   - `group_neutralize` nằm ở node con (ví dụ `divide(group_neutralize(x, sector), y)`) $\implies$ giữ nguyên không unwrap.
   - Expression không có wrapper $\implies$ giữ nguyên 100%.
2. **Regression test:** Chạy toàn bộ test suite `pytest tests/unit -q` bảo đảm không gãy các luồng hiện tại.
3. **AST Complexity metric:** So sánh số lượng toán tử trung bình giảm từ 2–4 operators/alpha.

### Điều kiện Rollback:
- Nếu tỷ lệ vượt qua mô phỏng (simulation pass rate) của các candidate mới bị suy giảm nghiêm trọng do thiếu hụt độ mượt sau khi unwrap, khôi phục lại cơ chế nhưng chuyển `settings["decay"] = 1` để bảo toàn logic toán học đơn điểm.
