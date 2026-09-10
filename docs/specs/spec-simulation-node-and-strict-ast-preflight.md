# Đặc tả Kỹ thuật: Nâng cấp Simulation Node & Local Strict AST Preflight Validator

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-10  
**Mục tiêu:** Nâng cấp toàn diện cơ chế kiểm thử tĩnh biểu thức AST trước mô phỏng (Local Strict AST Preflight), sửa đổi lỗi mapping telemetry, chuẩn hóa phân vùng dữ liệu mô phỏng In-Sample và tái cấu trúc định danh Simulation Node trên toàn hệ thống.  
**Tài liệu tham chiếu:**
- Langfuse Trace ID: `03a9d854f2f467798f8ba9f592e7e703` (`.local/trace_03a9d854f2f467798f8ba9f592e7e703.json`)
- Quy tắc sinh tài liệu: `docs/dev_rules/AI_DOCUMENT_RULES.md`
- Hướng dẫn phát triển: `CLAUDE.md` và `docs/dev_rules/CLAUDE.md`
- Module nguồn: `src/brain_research/application/ast_validator.py`, `src/brain_research/adapters/direct_api.py`, `src/brain_research/application/tracing.py`, `src/brain_research/domain/evaluation.py`, `src/brain_research/domain/models.py`, `src/brain_research/agents/evaluation_agent.py`.  
**Giả định (Assumptions):**
- WorldQuant BRAIN Simulation REST API chỉ trả về partition In-Sample (`is`) trong pha mô phỏng (Out-of-Sample `os` chỉ được đánh giá sau khi Submit hoặc qua probe).
- Hệ thống đang dùng 100% Direct REST API (`BrainDirectApiAdapter`), không phụ thuộc vào Browser Playwright/CDP UI click cho tác vụ mô phỏng.  
**Câu hỏi mở (Open Questions):**
- Có nên mở rộng Local AST Preflight để giả lập kiểm tra ma trận tương quan giữa 2 chuỗi thời gian hay chỉ dừng lại ở cú pháp/arity/grouping/type-safety?  
**Tác giả / Subagent:** Subagent 4 (Simulation & Evaluation Pipeline Audit)  
**Lịch sử thay đổi (Changelog):**
- 2026-09-10: Khởi tạo đặc tả kỹ thuật dựa trên dữ liệu audit thực tế từ trace `03a9d854f2f467798f8ba9f592e7e703`.

---

## 1. DẪN CHỨNG THỰC TẾ ĐÃ CHỨNG MINH (VERIFIED FACTS TỪ TRACE 03a9d854f2f467798f8ba9f592e7e703)

Từ dữ liệu trace thực tế gồm 93 observation (trong đó có 9 lượt chạy simulation, 6 lượt evaluate, 6 lượt analyze), các sự thật sau đã được kiểm chứng độc lập:

1. **Lãng phí Quota & Thời gian do lọt lưới lỗi cú pháp**:
   - 3 trong số 9 lượt simulation bị WorldQuant Brain API trả về trạng thái `FAILED` sau 25 - 76 giây polling vô ích:
     - *Observation `1c381351`* (`cand-plan-77d9fa85`): `group_mean(..., pv13_5l_scibr)` — trường `pv13_5l_scibr` không phải là grouping vector hợp lệ trên Brain platform.
     - *Observation `310d0453`* (`cand-plan-5fe672ce-mut-1-1`): `bucket(greater(...), multiply(...), subtract(...))` — hàm `bucket` bị planner dùng sai chữ ký hàm (arity=3 giống như `if_else` thay vì `bucket(x, range=...)`).
     - *Observation `4b9afe54`* (`candidate-c77b451f-2b58-494f-bfe6--2-5040dc`): `ts_regression(fscore_momentum, systematic_risk_last_30_days, 20, 0, 0)` — lỗi kiểu dữ liệu/ma trận tính toán hồi quy trên backend.
   - Tổng thời gian lãng phí do 3 lượt lỗi này là **~155.2 giây** cùng 3 lượt simulation quota.
2. **Lỗi Schema Telemetry `draw_down` vs `drawdown`**:
   - Tại `src/brain_research/application/tracing.py` (dòng 856), hàm `_extract_node_output_summary` gọi `"draw_down": sim_metrics.get("draw_down")`.
   - Trong khi đó, Brain API và `SimulationResult.metrics` trả về key chuẩn là `"drawdown"`.
   - Hậu quả: Toàn bộ 9 observation `browser_simulate` trong trace đều có `metrics_summary.draw_down = null`, dù tại node `evaluate` kế tiếp (`200e92a4`), metric `drawdown` nhận được giá trị hợp lệ là `0.2527`.
3. **Nhân bản giả lập Sub-periods làm sai lệch Evaluation Decision**:
   - `normalize_metric_sets` (`src/brain_research/domain/models.py:338-425`) tự động sao chép partition `is` sang `train`, `test`, `os`, `train_test` (dẫn đến `is.pnl = test.pnl = 1594113`, `is.sharpe = test.sharpe = 0.23`).
   - Hậu quả: Node `evaluate` (`200e92a4`) ghi nhận các lý do từ chối: `THRESHOLD_FAILED:test.sharpe` và `THRESHOLD_FAILED:test.fitness`. Đây là lỗi giả lập do dữ liệu test bị gán cưỡng bức bằng in-sample.
4. **Trùng lặp mã lỗi từ chối (`rejection_reasons`)**:
   - Quyết định đánh giá tại observation `200e92a4` chứa các phần tử trùng lặp: `WQ_CHECK_FAILED:CONCENTRATED_WEIGHT` và bare string `CONCENTRATED_WEIGHT`, `WQ_CHECK_FAILED:LOW_SHARPE` và `THRESHOLD_FAILED:sharpe`.
5. **Hiệu quả cao của Simulation Cache (Idempotency)**:
   - Tại observation `90212a00` (`cand-plan-5fe672ce`), hệ thống phát hiện biểu thức tương đương với candidate trước đó, trả về kết quả cache chỉ trong **0.036 giây**.

---

## 2. PHẠM VI (SCOPE)

### Trong phạm vi (In-Scope)
- **Nâng cấp `ast_validator.py`**: Xây dựng bộ quy tắc kiểm tra nghiêm ngặt chữ ký hàm (Arity), kiểm tra phạm vi tham số hợp lệ và xác thực định danh nhóm (`grouping vector`) cho các toán tử nhóm.
- **Sửa lỗi Telemetry Mapping trong `tracing.py`**: Chuẩn hóa việc đọc metric drawdown (`drawdown` / `draw_down` / `drawDown`).
- **Tái cấu trúc `normalize_metric_sets` & `domain/evaluation.py`**: Không tự động nhân bản `is` thành `test`/`os` khi không có holdout partition thực tế; tách bạch In-Sample simulation gating và Out-of-Sample verification gating.
- **Deduplicate Rejection Reasons**: Chuẩn hóa danh sách mã lỗi trả về trong `EvaluationDecision` và `EvaluationAgent`.
- **Refactor Định danh Node**: Đổi tên node `browser_simulate` thành `simulation_node` / `platform_simulate` trong LangGraph state machine, API routes và UI DAG mapping.

### Ngoài phạm vi (Out-of-Scope)
- Thay đổi cấu trúc FASTEXPR parser nội bộ của WorldQuant platform.
- Can thiệp vào quy trình nộp alpha thật (`submit_alpha` / `browser_submit`).

---

## 3. THIẾT KẾ KỸ THUẬT & HỢP ĐỒNG (TECHNICAL SPECIFICATION & CONTRACTS)

### 3.1. Nâng cấp Local Strict AST Preflight Validator (`ast_validator.py`)

#### A. Xác thực Chữ ký hàm & Số lượng tham số (Arity & Signature Validation)
Tích hợp từ điển `BRAIN_OPERATORS_CATALOG` và quy tắc chữ ký hàm bắt buộc:
- Bắt lỗi các hàm có arity cố định bị gọi sai số lượng tham số:
  - `bucket(x, range="...")`: Arity = 1 hoặc 2 (tham số thứ hai là range spec string hoặc bucket count). Cấm gọi dạng 3 tham số `bucket(cond, true_val, false_val)`.
  - `if_else(cond, true_val, false_val)`: Arity = 3.
  - `trade_when(cond, alpha, exit)`: Arity = 3.
  - `ts_regression(y, x, d, lag, rettype)`: Bắt buộc tham số `rettype` phải là hằng số nguyên (`0, 1, 2`).
  - `group_rank(x, group)`, `group_zscore(x, group)`, `group_neutralize(x, group)`, `group_mean(x, group)`: Arity = 2.

#### B. Xác thực Toán tử Nhóm & Trường Phân nhóm (Grouping Vector Validation)
Đối với tham số `group` trong tất cả các toán tử `group_*`:
- Chỉ cho phép các trường phân nhóm hợp lệ trong FASTEXPR:
  `ALLOWED_GROUP_FIELDS = {"market", "sector", "industry", "subindustry", "country", "exchange"}`
- Các trường dữ liệu dạng chuỗi thời gian hoặc tín hiệu (ví dụ `pv13_5l_scibr`, `fscore_momentum`) khi truyền vào vị trí `group` sẽ bị từ chối ngay tại local với mã lỗi: `INVALID_GROUPING_FIELD`.

#### C. Hợp đồng Module:
```python
class StrictAstPreflightValidator:
    def validate_expression(
        self, expression: str, catalog: BrainCatalog | None = None
    ) -> tuple[bool, list[str]]:
        """Validate syntax, operator arity, parameter types, and grouping fields locally.
        
        Returns:
            (is_valid, list_of_error_messages)
        """
        ...
```

---

### 3.2. Sửa lỗi Telemetry Mapping trong `tracing.py`

Cập nhật `_extract_node_output_summary` tại `src/brain_research/application/tracing.py`:
```python
# Trích xuất drawdown chuẩn xác hỗ trợ đa định dạng key
drawdown_val = (
    sim_metrics.get("drawdown")
    if sim_metrics.get("drawdown") is not None
    else (
        sim_metrics.get("draw_down")
        if sim_metrics.get("draw_down") is not None
        else sim_metrics.get("drawDown")
    )
)
output["metrics_summary"] = {
    "sharpe": sim_metrics.get("sharpe"),
    "fitness": sim_metrics.get("fitness"),
    "turnover": sim_metrics.get("turnover"),
    "returns": sim_metrics.get("returns"),
    "margin": sim_metrics.get("margin"),
    "drawdown": drawdown_val,
}
```

---

### 3.3. Chuẩn hóa Phân vùng Mô phỏng trong `normalize_metric_sets`

1. **Ngừng sao chép cưỡng bức**: Khi simulation chỉ trả về partition `is`, hàm `normalize_metric_sets` chỉ duy trì `is` và alias `train` (phục vụ tương thích ngược). Tuyệt đối **không** tự tạo partition `test` hoặc `os`.
2. **Đánh dấu nguồn gốc holdout**: Thêm cờ `has_explicit_holdout: bool` trong `SimulationResult`.
3. **Evaluation Policy Gating**:
   - Trong giai đoạn mô phỏng (In-Sample): Chỉ kiểm tra các ngưỡng `min_sharpe`, `min_fitness`, `max_turnover`, `max_drawdown`, `min_margin`.
   - Các ngưỡng `min_test_sharpe`, `min_test_fitness` chỉ được kiểm tra khi `has_explicit_holdout == True`.

---

### 3.4. Chuẩn hóa và Deduplicate Rejection Reasons

Tại `src/brain_research/agents/evaluation_agent.py` và `src/brain_research/domain/evaluation.py`:
- Chuẩn hóa mã lỗi theo chuẩn danh mục: `THRESHOLD_FAILED:<metric>` hoặc `WQ_CHECK_FAILED:<check>`.
- Loại bỏ các bare string trùng lặp (ví dụ không để cùng tồn tại cả `CONCENTRATED_WEIGHT` và `WQ_CHECK_FAILED:CONCENTRATED_WEIGHT`).
- Khử trùng lặp có thứ tự: `rejection_reasons = list(dict.fromkeys(reasons))`.

---

### 3.5. Refactor Định danh Node: `browser_simulate` -> `simulation_node`

- Đổi tên node trong LangGraph DAG (`src/brain_research/graph/autonomous.py`, `workflow.py`) sang `platform_simulate` hoặc `simulation_node`.
- Cung cấp alias chuyển tiếp (backward-compatible edge) trong UI visualization và REST API để không làm gãy giao diện Dashboard hiện hành.

---

## 4. TIÊU CHÍ NGHIỆM THU (ACCEPTANCE CRITERIA)

| Mã AC | Tiêu chí nghiệm thu | Phương pháp kiểm chứng |
| :--- | :--- | :--- |
| **AC-1** | Biểu thức chứa `bucket(a, b, c)` bị chặn tại local và báo lỗi `INVALID_ARITY:bucket` trước khi gọi simulation API. | Unit test với AST validator trên tập biểu thức lỗi từ trace. |
| **AC-2** | Biểu thức chứa toán tử nhóm với trường không hợp lệ (ví dụ `group_mean(x, pv13_5l_scibr)`) bị chặn với mã `INVALID_GROUPING_FIELD`. | Unit test với AST validator kiểm tra danh sách `ALLOWED_GROUP_FIELDS`. |
| **AC-3** | Toàn bộ các lượt chạy hợp lệ trong trace trích xuất đầy đủ giá trị `drawdown` trong telemetry observation output mà không bị `null`. | Kiểm tra output của `tracing.py` trên payload mẫu. |
| **AC-4** | Khi simulation API chỉ trả về partition `is`, không xuất hiện lỗi `THRESHOLD_FAILED:test.sharpe` hay dữ liệu nhân bản `test.pnl`. | Test đánh giá `evaluate_simulation` với In-Sample metrics. |
| **AC-5** | `EvaluationDecision.rejection_reasons` không chứa bất kỳ phần tử trùng lặp nào. | Test assert `len(reasons) == len(set(reasons))`. |
| **AC-6** | Bộ kiểm thử toàn hệ thống (`uv run pytest`) và type check (`uv run mypy`) vượt qua 100% không có lỗi regression. | Chạy lệnh kiểm thử CI cục bộ. |

---

## 5. RỦI RO & KẾ HOẠCH ROLLBACK (RISKS & ROLLBACK PLAN)

### 5.1. Rủi ro Phân tích
- **Rủi ro 1: Chặn nhầm biểu thức hợp lệ (False Positives trong AST Preflight)**:
  - *Mức độ*: Trung bình.
  - *Nguyên nhân*: Một số toán tử Brain mới cập nhật hoặc có cú pháp overloading hợp lệ bị validator chặn nhầm.
  - *Biện pháp giảm thiểu*: Cho phép cờ fallback `STRICT_AST_PREFLIGHT=true/false` qua cấu hình môi trường (`Settings`), log cảnh báo chi tiết khi chặn.
- **Rủi ro 2: Gãy tương thích giao diện UI Dashboard do đổi tên node**:
  - *Mức độ*: Thấp.
  - *Biện pháp giảm thiểu*: Thiết lập mapping alias kép: UI hỗ trợ cả `browser_simulate` lẫn `platform_simulate`.

### 5.2. Kế hoạch Rollback
- Trường hợp phát hiện false positive chặn các alpha hợp lệ: Tắt chế độ strict preflight bằng biến môi trường `WQB_STRICT_AST_PREFLIGHT=false`.
- Khôi phục mã nguồn về commit trước đó thông qua Git rebase/revert nhánh tính năng.
