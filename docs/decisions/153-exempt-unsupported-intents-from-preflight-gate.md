# Quyết định Kiến trúc 153: Miễn Trừ Kiểm Tra Độ Phủ Đối Với Các Ý Niệm (Intents) Không Có Trường Dữ Liệu Trong Catalog

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-01  
**Tác giả / Agent:** Lead Quantitative Validation Engineer & System Architect  
**Mục tiêu:** Xóa bỏ triệt để bẫy nghịch lý logic (Catch-22) tại cổng tiền kiểm ngữ nghĩa `ExpressionFeasibilityGate` phát hiện qua kiểm toán observation `b5faa2ce0b06eed4` (Trace `829e96bb`):
1. **Bản chất lỗi Catch-22:** Khi `hypothesis_agent` sinh ra ý niệm kinh tế trừu tượng (ví dụ: `analyst_estimates`, `revision_velocity`) mà Catalog WorldQuant Brain không có trường dữ liệu tương ứng (`UNSUPPORTED_INTENT`), hệ thống đánh dấu intent này là Unsupported. Tuy nhiên, tại chốt tiền kiểm `ExpressionFeasibilityGate.check` trước khi gọi simulate, code lại kiểm tra cứng `missing_intents = [v for v in intent_map.required_intents if v not in covered_intents]` và kích hoạt `REQUIRED_INTENT_COVERAGE` chặn đứng biểu thức. Vì Catalog vốn không có trường cho intent đó nên biểu thức không thể nào chứa nó, dẫn tới 100% biểu thức hợp lệ bị hủy bỏ trong 1.49 giây và nhảy cóc qua bước mô phỏng.
2. **Quyết định kiến trúc:** Cổng tiền kiểm `ExpressionFeasibilityGate.check` chỉ bắt buộc biểu thức phải bao phủ các ý niệm (intents) THỰC SỰ ĐƯỢC CATALOG HỖ TRỢ (`mapping_kind != UNSUPPORTED` và có `selected_fields`). Tuyệt đối không đòi hỏi biểu thức phải bao phủ các ý niệm mà Catalog không có trường dữ liệu. Biểu thức chỉ cần sử dụng các trường hợp lệ được cấp trong Prompt là đủ điều kiện mô phỏng.

**Nguồn tham chiếu:**
- Báo cáo kiểm toán observation `b5faa2ce0b06eed4`
- Quyết định kiến trúc liên quan: ADR-144, ADR-149, ADR-152
- Quy tắc phát triển: `CLAUDE.md`, `docs/dev_rules/AI_DOCUMENT_RULES.md`
- Bộ kiểm thử: `tests/unit/test_contract_first_pipeline_v2.py`, `tests/unit/test_remediation_trace_0d16259d.py`

**Phạm vi tác động:**
- `src/brain_research/application/pipeline_contracts.py`
- `tests/unit/test_contract_first_pipeline_v2.py`
- `tests/unit/test_unsupported_intents_exemption_adr153.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong quan sát thực tế tại Observation `b5faa2ce0b06eed4`:
1. Giả thuyết nghiên cứu yêu cầu: `['volatility', 'liquidity', 'revision_velocity', 'analyst_estimates']`.
2. Catalog mapping xác định: `analyst_estimates` và `revision_velocity` là `UNSUPPORTED`.
3. LLM sinh biểu thức chuẩn: `ts_decay_linear(group_neutralize(...), 10)` sử dụng các trường hợp lệ được cấp trong Prompt (`returns`, `volume`, `implied_volatility_mean_skew_30`).
4. Tại node `browser_simulate`, hàm `_simulation_semantic_errors` gọi `ExpressionFeasibilityGate.check`. Cổng này phát hiện biểu thức không chứa trường của intent `analyst_estimates` nên báo lỗi `EXPRESSION_GATE:REQUIRED_INTENT_COVERAGE`, trả về lỗi trong 1.49 giây, hủy lệnh mô phỏng và nhảy cóc sang `persist_memory`.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Chuẩn hóa Tính toán `missing_intents` trong `ExpressionFeasibilityGate.check`:**
   - Trích xuất danh sách các intent yêu cầu thực sự được Catalog hỗ trợ:
     ```python
     supported_required_intents = [
         binding.intent
         for binding in intent_map.bindings
         if binding.intent in intent_map.required_intents
         and binding.mapping_kind is not MappingKind.UNSUPPORTED
         and bool(binding.selected_fields)
     ]
     intents_to_check = supported_required_intents if supported_required_intents else intent_map.required_intents
     missing_intents = [v for v in intents_to_check if v not in covered_intents]
     ```
   - Nếu biểu thức đã bao phủ đầy đủ các intent mà Catalog hỗ trợ, biểu thức hoàn toàn hợp lệ và được phép đưa vào mô phỏng trên sàn Brain.
2. **Cập nhật Điều kiện Transferability:**
   - Cho phép `is_transferable = True` khi `intent_map.status` là `PARTIAL` và có ít nhất một intent hợp lệ được bao phủ (`bool(intent_map.covered_intents)`).

---

## 3. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

- Biểu thức chứa các trường hợp lệ của các intent được Catalog hỗ trợ sẽ vượt qua `ExpressionFeasibilityGate.check` với `simulation_allowed = True`.
- Cập nhật test contract `test_simulation_semantic_errors_block_partial_intent_dispatch` cho phù hợp với đặc tả mới (chỉ chặn khi thiếu intent mà Catalog CÓ hỗ trợ).
- 100% test suite đạt PASS.
