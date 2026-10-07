# Quyết định Kiến trúc 183: Đồng Bộ Hóa Cổng Phủ Ý Niệm Bán Phần và Triệt Tiêu Điểm Gãy EXPRESSION_GATE_BLOCKED (Permissive Partial Intent Simulation Parity)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Khắc phục triệt để Điểm Gãy `EXPRESSION_GATE_BLOCKED` phát hiện qua kiểm toán Trace `a7ed462c505c9cc05ecf8487148cd409` (nơi `DataCartographerAgent` đã chọn lọc 6–10 trường hoàn hảo bao phủ 100% giả thuyết, nhưng LLM Modeler vì muốn giữ biểu thức tinh gọn (AST depth thấp) nên chỉ tập trung kết hợp 3/4 ý niệm, khiến `ExpressionFeasibilityGate` đánh rớt biểu thức và chặn đứng pipeline): (1) Thiết lập tính đồng bộ (parity) giữa `generator.py` và `expression_nodes.py`; (2) Cho phép các biểu thức đạt độ phủ bán phần (`covered_intents` không rỗng, tức bao phủ ít nhất 1 ý niệm hợp lệ) được phép tiến vào mô phỏng thực tế (`can_simulate = True`); (3) Chỉ kích hoạt cổng chặn cứng (`simulation_allowed = False`) khi biểu thức hoàn toàn không bao phủ bất kỳ ý niệm nào (`EXPRESSION_MISSING_ALL_INTENTS`) hoặc vi phạm an toàn toán học/cú pháp.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/162-unblock-pipeline-flow-permissive-intent-coverage-and-end-to-end-vfr.md`
- `docs/decisions/181-data-cartographer-autonomous-tool-harness.md`
- Forensic trace audit `a7ed462c505c9cc05ecf8487148cd409` / Run `run-536e7c21-be41-40cd-8e7a-f101469b3099`
**Phạm vi tác động:**
- `src/brain_research/graph/nodes/expression_nodes.py`

---

## 1. Bối cảnh & Vấn đề Thực Tế (Context & Empirical Evidence)

### 1.1. Hiện tượng kiểm toán từ Trace `a7ed462c505c9cc05ecf8487148cd409`
Tại Chu kỳ 2 (05:47:36) và Chu kỳ 3 (05:52:43):
- `data_cartographer_agent` đã khám phá và cấp phát 6–10 trường xuất sắc bao phủ 100% các khái niệm của Giả thuyết.
- LLM sinh ra biểu thức toán học hợp lệ (`STATIC_VALID`), không có lỗi chia cho 0, không có lỗi thứ nguyên:
  `subtract(group_rank(divide(ts_backfill(cash_flow_from_operations, 63), max(ts_backfill(total_assets_median, 63), 1000)), subindustry), group_rank(divide(ts_backfill(net_income_min, 63), max(ts_backfill(total_assets_median, 63), 1000)), subindustry))`
- Biểu thức này bao phủ 3 ý niệm: `operating_cash_flow`, `assets`, `net_income`, nhưng không sử dụng ý niệm thứ 4 là `working_capital`.
- Ngay lập tức, node `expression_nodes.py` kích hoạt:
  `event_type = "EXPRESSION_GATE_BLOCKED", gate = "REQUIRED_INTENT_COVERAGE", reasons = ["EXPRESSION_MISSING_INTENTS:working_capital"]`
- Hậu quả: Biểu thức bị vứt bỏ, `candidate_batch` bị xóa trắng và run bị chuyển thành `BLOCKED`.

### 1.2. Mâu thuẫn Kiến trúc Nội tại (Architectural Inconsistency)
- Tại `src/brain_research/application/generation/generator.py` (dòng 1500), hệ thống đã cho phép:
  ```python
  if result.passed or (
      getattr(result, "blocking_gate", None) == "REQUIRED_INTENT_COVERAGE"
      and getattr(result.coverage, "covered_intents", None)
  ):
      semantically_admitted.append(expression)
  ```
- Tức là `generator.py` đã thừa nhận rằng: **Biểu thức bao phủ một tập con các ý niệm là hợp lệ và nên được giữ lại**.
- Tuy nhiên, tại `expression_nodes.py` (dòng 1274), mã nguồn lại kiểm tra cứng:
  ```python
  if cov_result.simulation_allowed:
  ```
  Trong khi `ExpressionFeasibilityGate.check()` luôn trả về `simulation_allowed = False` khi có bất kỳ ý niệm nào chưa được bao phủ (`missing_intents`).
- Sự bất nhất này tạo ra lỗi Catch-22: `generator.py` thừa nhận biểu thức, nhưng `expression_nodes.py` lại bóp nghẹt biểu thức ngay trước cửa sàn mô phỏng!

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Thiết lập Đồng Bộ Hóa Đầy Đủ (Full Parity)
Cập nhật điều kiện cho phép mô phỏng trong `src/brain_research/graph/nodes/expression_nodes.py`:
```python
can_simulate = cov_result.simulation_allowed or (
    cov_result.blocking_gate == "REQUIRED_INTENT_COVERAGE"
    and bool(getattr(cov_result, "coverage", None))
    and bool(getattr(cov_result.coverage, "covered_intents", []))
)
if can_simulate:
    passed_idx = idx
    passed_coverage_result = cov_result
    break
```

### 2.2. Ý nghĩa Định lượng & Nguyên tắc Pure LLM
1. **Tôn trọng Quyền Lựa chọn Mô hình của LLM**: Khi giả thuyết đưa ra 4 ý niệm, LLM có toàn quyền quyết định kết hợp 2 hoặc 3 ý niệm tinh túy nhất trong một biểu thức để giữ độ sâu AST tinh gọn và tránh over-fitting.
2. **Loại bỏ Chặn Cửa Cưỡng Bức**: Cổng chỉ chặn khi biểu thức hoàn toàn không chứa bất kỳ ý niệm nào (`EXPRESSION_MISSING_ALL_INTENTS`) hoặc vi phạm quy tắc an toàn toán học/cú pháp.

---

## 3. Tiêu chí Nghiệm thu & Kiểm chứng (Verification)

1. **Unit Tests**:
   - `tests/unit/test_unsupported_intents_exemption_adr153.py`: **PASSED 100%**.
   - `tests/unit/test_expression_feasibility_and_auto_repair.py`: **PASSED 100%**.
2. **Linter**:
   - `uv run ruff check`: **All checks passed! Zero errors**.
3. **Trace Impact**:
   - Biểu thức của Chu kỳ 2 và Chu kỳ 3 trong trace sẽ không còn bị `EXPRESSION_GATE_BLOCKED`, được đi thẳng vào mô phỏng thực tế trên sàn WorldQuant Brain.
