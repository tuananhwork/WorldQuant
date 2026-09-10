# Đặc tả kỹ thuật: Chuẩn hóa Thiết lập Planner và Suy luận Đơn vị AST FASTEXPR

**Trạng thái:** DRAFT -> APPROVED
**Ngày cập nhật:** 2026-09-09
**Mục tiêu:** Khắc phục triệt để hiện tượng `neutralization = null`, `truncation = null` trong planner_agent và hiện tượng AST Unit Gate đánh rớt oan các biểu thức chuẩn hóa (z-score, rank) sử dụng toán tử `subtract`/`add`.
**Nguồn tham chiếu:**
- Langfuse trace `2900e53f1e36e240d7fe4db01e291578`
- `src/brain_research/domain/models.py`
- `src/brain_research/domain/alpha.py`
- `src/brain_research/application/planner.py`
- `src/brain_research/application/tracing.py`
**Assumption:**
- WorldQuant BRAIN FASTEXPR hỗ trợ hoàn toàn các phép toán trừ/cộng giữa các chỉ số không thứ nguyên (`dimensionless`) như percentile ranks (`rank`, `ts_rank`, `group_rank`) và standard scores (`zscore`, `ts_zscore`, `group_zscore`).
- Thiết lập mô phỏng mặc định (`DEFAULT_SIMULATION_SETTINGS`) cần có `neutralization="SUBINDUSTRY"` và `truncation="0.08"` để đồng bộ giữa Planner, Tracing telemetry và WQB Direct API adapter.
**Câu hỏi mở:** Có trường hợp nào hai biến dimensionless nhân với nhau sinh ra đơn vị mới không? Trong FASTEXPR tài chính, tích của các số chuẩn hóa hoặc tỷ số tài chính tiếp tục là dimensionless.
**Người/agent tạo:** subagent-trace-analyzer
**Change log:** 2026-09-09 — Khởi tạo đặc tả giải pháp sau phân tích trace 2900e53f1e36e240d7fe4db01e291578.

---

## 1. Bối cảnh và Vấn đề (Context & Problem Statement)

### 1.1. Sự cố `neutralization = null` và `truncation = null`
Trong trace `2900e53f1e36e240d7fe4db01e291578` (`18_AGENT_planner_agent_69fc883f.json`), output của planner ghi nhận:
```json
"simulation_settings": {
  "universe": "TOP500",
  "delay": "1",
  "neutralization": null,
  "decay": "10",
  "truncation": null
}
```
Nguyên nhân: `DEFAULT_SIMULATION_SETTINGS` trong `models.py` thiếu key `neutralization` và `truncation`. Mặc dù WQB adapter tại `direct_api.py` tự động bù đắp ngầm `SUBINDUSTRY` và `0.08`, điều này phá vỡ hợp đồng dữ liệu tường minh giữa Planner và hệ thống telemetry Langfuse.

### 1.2. Sự cố AST Unit Gate loại bỏ 75% batch ứng viên (`subtract` trên normalized scores)
Trong trace `14_GENERATION_llm_GeneratedAlphaBatch_866851e6.json`, LLM sinh 4 biểu thức. Nhưng 3 biểu thức (Expr 1, 2, 4) bị loại ngay tại `ExpressionCompiler.validate`:
```text
operator 'subtract' cannot combine operand units: [None, None]
```
Nguyên nhân:
1. Khi catalog được nạp từ WorldQuant BRAIN API hoặc snapshot JSON (`catalog_snapshot.json`), trường `output_unit` của các toán tử (`rank`, `ts_zscore`, `multiply`, v.v.) có giá trị `None`.
2. `CatalogOperator` không tự động chuẩn hóa `output_unit` cho các toán tử toán học/thống kê chuẩn.
3. Trong `ExpressionCompiler._validate_cached`, khi tính đơn vị:
   - `rank`, `zscore`, `ts_rank`, `ts_zscore`, `group_zscore` mang `unit: None` thay vì `"dimensionless"`.
   - `multiply(dimensionless, dimensionless)` trả về `unit: None`.
4. Toán tử `subtract` kiểm tra:
   `if any(unit is None for unit in units) or units[0] != units[1]: raise UNIT_UNKNOWN`
   dẫn đến việc từ chối các biểu thức hoàn toàn hợp lệ về mặt toán học và tài chính (ví dụ: hiệu của 2 z-score hoặc hiệu của 2 rank).
5. Hậu quả trực tiếp: `candidate_queue` bị rỗng (`length = 0`), tước đi toàn bộ phương án dự phòng của vòng lặp khi ứng viên số 3 thất bại.

---

## 2. Mục tiêu và Phạm vi (Scope & Acceptance Criteria)

### 2.1. Phạm vi thay đổi (Scope)
1. **Domain Models (`src/brain_research/domain/models.py`)**:
   - Bổ sung `"neutralization": "SUBINDUSTRY"` và `"truncation": "0.08"` vào `DEFAULT_SIMULATION_SETTINGS`.
2. **Domain Alpha & Unit Inference (`src/brain_research/domain/alpha.py`)**:
   - Trong `CatalogOperator._normalize_operator_payload`: Tự động điền `output_unit` chuẩn nếu thiếu (cho các toán tử dimensionless như `rank`, `zscore`, `group_rank`, `group_zscore`, `ts_rank`, `ts_zscore`, `quantile`, `normalize`, `scale`, `winsorize`, v.v.).
   - Trong `_validate_cached` / `parse_primary`:
     * Nhận diện tập toán tử chuẩn `DIMENSIONLESS_OPERATORS` và `PROPAGATE_OPERATORS`.
     * Suy luận đơn vị cho phép nhân/chia: Nếu cả 2 toán hạng đều là `dimensionless`, kết quả của `multiply` và `divide` là `dimensionless`.
     * Cho phép `add` và `subtract` kết hợp 2 toán hạng `dimensionless`.
3. **Kiểm thử (Tests)**:
   - Viết unit tests kiểm chứng các biểu thức trong batch của trace 2900e53f1e36e240d7fe4db01e291578 đều hợp lệ.
   - Kiểm chứng `DEFAULT_SIMULATION_SETTINGS` và Planner sinh đúng setting với `neutralization` và `truncation`.

### 2.2. Tiêu chí nghiệm thu (Acceptance Criteria)
- **AC-1**: `DEFAULT_SIMULATION_SETTINGS["neutralization"] == "SUBINDUSTRY"` và `DEFAULT_SIMULATION_SETTINGS["truncation"] == "0.08"`.
- **AC-2**: `ExperimentPlanner.plan_next_experiment` trả về plan có `settings` chứa `neutralization` và `truncation` không phải `None`.
- **AC-3**: `CatalogOperator(name="rank", min_args=1, max_args=1).output_unit == "dimensionless"` ngay cả khi payload đầu vào có `output_unit=None`.
- **AC-4**: Cả 4 biểu thức trong trace `14_GENERATION` đều pass validation:
  1. `group_neutralize(multiply(ts_zscore(ts_delta(est_eps, 60), 60), subtract(rank(divide(cashflow_op, debt)), rank(divide(interest_expense, assets)))), subindustry)` $ightarrow$ VALID.
  2. `subtract(group_zscore(ts_delta(est_sales, 60), subindustry), group_zscore(ts_std_dev(returns, 60), subindustry))` $ightarrow$ VALID.
  3. `group_neutralize(multiply(ts_zscore(ts_delta(est_ebitda, 60), 60), ts_zscore(divide(cashflow_op, cap), 60)), subindustry)` $ightarrow$ VALID.
  4. `group_neutralize(subtract(ts_zscore(ts_delta(est_eps, 60), 60), multiply(ts_zscore(high_price_standard_deviation_excess, 60), rank(divide(debt, assets)))), subindustry)` $ightarrow$ VALID.
- **AC-5**: Toàn bộ unit test suite vượt qua, độ bao phủ mã nguồn $ge 80\%$, không có lỗi ruff/mypy.

---

## 3. Phân tích Rủi ro và Biện pháp Giảm thiểu (Risks & Mitigations)

| Rủi ro | Tác động | Biện pháp giảm thiểu |
| :--- | :--- | :--- |
| Suy luận dimensionless quá lỏng lẻo dẫn đến chấp nhận biểu thức cộng trừ sai đơn vị vật lý (ví dụ: `add(price, volume)`) | Nghiêm trọng | Chỉ gán `dimensionless` cho các toán tử chuẩn hóa thực thụ (`rank`, `zscore`, `quantile`) hoặc tỉ số giữa hai đại lượng cùng đơn vị/dimensionless. Tuyệt đối không tự động coi các trường giá (`close`) hoặc khối lượng (`volume`) là dimensionless. |
| Phá vỡ tương thích với các test case hiện tại về kiểm tra lỗi đơn vị | Trung bình | Chạy toàn bộ test suite hiện hành để đảm bảo các test case reject `add(price, 0.001)` hoặc `subtract(price, volume)` vẫn được giữ nguyên vẹn. |

---

## 4. Điều kiện Dừng và Rollback (Stop & Rollback Conditions)
- Nếu bất kỳ test nào trong `tests/unit/test_unit_validation.py` hoặc `tests/unit/test_alpha_compiler.py` bị phá vỡ mà không phải do cập nhật kỳ vọng của spec, dừng lại và hoàn nguyên.
