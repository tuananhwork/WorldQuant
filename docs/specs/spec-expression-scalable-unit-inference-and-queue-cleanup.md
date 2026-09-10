# Đặc tả Kỹ thuật: Cơ chế Suy luận Thứ nguyên Mở rộng (Scalable Unit Inference) và Tinh gọn Hàng đợi Fallback

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-10  
**Mục tiêu:** Thiết kế và triển khai giải pháp suy luận thứ nguyên tổng quát (Scalable Unit Inference) cho các toán tử số học (`add`, `subtract`, `+`, `-`) trong AST Compiler (`ExpressionCompiler`), loại bỏ false-positive `UNIT_UNKNOWN` khi kết hợp các trường ma trận liên tục có metadata `unit is None`, và loại bỏ hoàn toàn việc đẩy các biểu thức tĩnh cứu nguy (`fallback expressions`) vào `candidate_queue`.  
**Tài liệu tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- Trace kiểm toán: `.local/trace_63517010c5fdda303229b9b117f5af7e.json` (Trace ID: `63517010c5fdda303229b9b117f5af7e`)
- Mã nguồn liên quan: `src/brain_research/domain/alpha.py`, `src/brain_research/application/generation.py`, `src/brain_research/graph/autonomous.py`

**Giả định (Assumptions):**
- Trong catalog WorldQuant Brain, phần lớn các trường dữ liệu số liệu tài chính (`ANALYST`, `FUNDAMENTAL`, `MODEL`) không có nhãn `unit` rõ ràng (`unit = None`).
- Khi LLM thực hiện phép trừ/cộng giữa hai trường tài chính (ví dụ: `subtract(anl4_qfv4_eps_high, est_eps)`), đây là phép tính chênh lệch dự báo chuẩn trong kinh tế lượng định lượng.
- Phép cộng/trừ với hằng số numeric literal (`add(close, 0.001)`, `add(close, 1)`) là anti-pattern cần phải bị chặn vì làm méo mó phân phối giá trị khi chưa chuẩn hóa.

**Câu hỏi mở (Open Questions):**
- Có cần mở rộng suy luận thứ nguyên tự động cho các toán tử vector (`vec_avg`, `vec_sum`) trong tương lai khi có catalog vector data không?

**Tác giả / Subagent:** Subagent 3 (Expression Agent & AST Architect)  
**Lịch sử thay đổi (Changelog):**
- 2026-09-10: Khởi tạo đặc tả kỹ thuật dựa trên phân tích lỗi `UNIT_UNKNOWN` trong trace thực tế `63517010c5fdda303229b9b117f5af7e`.

---

## 1. Bối cảnh & Dẫn chứng Thực tế (Verified Facts from Trace 63517010c5fdda303229b9b117f5af7e)

Từ trace Langfuse thực tế ID `63517010c5fdda303229b9b117f5af7e` (254 observations), các sự thật kỹ thuật sau đã được xác minh:

1. **FACT-1 (Lookback Guidance & Remediation hoạt động xuất sắc):**
   - 10/10 lượt gọi LLM đều có chỉ dẫn `LOOKBACK HORIZON ALIGNMENT GUIDELINES`.
   - Với `holding horizon = 1 day`, LLM đã chọn đúng các tham số lookback ngắn (3–5 ngày).
   - 100% không còn hiện tượng chèn công thức thô vào Prompt (chỉ thị remediation đã được trừu tượng hóa định tính).

2. **FACT-2 (False-Positive Unit Mismatch gây tê liệt 6/10 Batch):**
   - LLM sinh ra các công thức chênh lệch dự báo cực kỳ triển vọng:
     - `subtract(anl4_qfv4_eps_high, est_eps)`
     - `subtract(anl4_fs_detail_estimates_basic_qf_v4_nd_eps_high, est_eps)`
     - `subtract(max_adjusted_net_profit_guidance, anl4_fs_detail_estimate_1qf_v4_nd_netprofita_mean)`
   - Nhưng do cả 2 trường đều có `unit = None` trong catalog snapshot, AST Compiler đã ném lỗi `UNIT_UNKNOWN: operator 'subtract' cannot combine operand units: [None, None]`.
   - Hậu quả: Toàn bộ 4/4 biểu thức trong 6 batch bị reject vô lý.

3. **FACT-3 (Ô nhiễm Candidate Queue do Static Fallbacks):**
   - Khi toàn bộ batch LLM bị reject, `_catalog_fallback_expressions` đã sinh ra 4 candidate fallback (`-fb-1-`, `-fb-2-`, `-fb-3-`, `-fb-4-`).
   - 3 candidate sau bị đẩy vào `candidate_queue`. Vì đều là các công thức tĩnh (`ts_decay_linear(anl4_capex_std, 5)`, `adv20`), chúng bị `dedupe` từ chối liên tiếp, làm nghẽn vòng lặp mô phỏng.

---

## 2. Giải pháp Kỹ thuật Mở rộng (Scalable Technical Solution)

### 2.1. Quy tắc Suy luận Thứ nguyên Mở rộng (Scalable Unit Inference Rules)
Thay vì hardcode tên trường hoặc danh sách ngoại lệ cụ thể, hệ thống áp dụng bộ quy tắc suy luận đại số (Algebraic Unit Inference):

1. **Quy tắc 1 (Identical Known Units):**  
   Nếu cả 2 toán hạng có `unit` rõ ràng và bằng nhau (`u1 == u2`) $\rightarrow$ Hợp lệ (`result_unit = u1`).
2. **Quy tắc 2 (Unspecified Continuous Series Compatibility):**  
   Nếu cả 2 toán hạng là biểu thức/trường dữ liệu và cả hai đều có `unit is None` $\rightarrow$ Coi là các ma trận định lượng tương thích ngầm định $\rightarrow$ Hợp lệ (`result_unit = None`).
3. **Quy tắc 3 (Dimensionless Normalizers):**  
   Các toán tử chuẩn hóa/ranking (`rank`, `group_rank`, `zscore`, `group_zscore`, `ts_rank`, `ts_zscore`, `quantile`, `normalize`) luôn có `output_unit = "dimensionless"`. Kết hợp giữa các đại lượng không thứ nguyên luôn hợp lệ.
4. **Quy tắc 4 (Strict Anti-Literal-Shift Protection):**  
   Nếu một toán hạng là hằng số numeric literal (ví dụ: `0.001`, `1`) và toán hạng còn lại là trường có đơn vị vật lý rõ ràng (như `price`, `volume`, `shares`) hoặc trường có `unit is None` $\rightarrow$ Chặn với lỗi `UNIT_INCOMPATIBLE` hoặc `UNIT_UNKNOWN`.
5. **Quy tắc 5 (Conflict Incompatibility):**  
   Chỉ ném lỗi `UNIT_INCOMPATIBLE` khi cả 2 toán hạng đều có đơn vị khác nhau và không thể quy đổi (ví dụ: `USD` vs `shares`, `price` vs `volume`).

### 2.2. Loại bỏ Hoàn toàn Static Fallback khỏi Candidate Queue
- Trong `AlphaGenerator.generate()`: Khi toàn bộ ứng viên LLM bị reject, chỉ sinh tối đa **1 candidate fallback duy nhất** để phục vụ khẩn cấp cho vòng lặp hiện tại, tuyệt đối **không sinh batch fallback** để nhồi vào `candidate_queue`.
- `candidate_queue` sẽ hoàn toàn rỗng khi có lỗi fallback, ngăn chặn triệt để hiện tượng chuỗi trùng lặp `dedupe`.

---

## 3. Hợp đồng Mã nguồn (Code Implementation Contracts)

### 3.1. AST Compiler Unit Validation trong `src/brain_research/domain/alpha.py`

```python
def _check_additive_units(
    operator: str,
    arg1: _Parsed,
    arg2: _Parsed,
) -> str | None:
    """Scalable additive unit inference for add, subtract, +, -."""
    u1, u2 = arg1.unit, arg2.unit
    is_lit1 = _numeric_literal(arg1.text) is not None
    is_lit2 = _numeric_literal(arg2.text) is not None

    # Case A: Both are numeric literals (e.g. 1 + 2)
    if is_lit1 and is_lit2:
        return UNIT_DIMENSIONLESS

    # Case B: One is a numeric literal and the other is a field/expression
    if is_lit1 or is_lit2:
        non_lit_unit = u2 if is_lit1 else u1
        # Literals can ONLY combine with explicitly dimensionless quantities
        if non_lit_unit == UNIT_DIMENSIONLESS:
            return UNIT_DIMENSIONLESS
        raise _semantic_failure(
            operator=operator,
            rule_code="UNIT_INCOMPATIBLE" if non_lit_unit is not None else "UNIT_UNKNOWN",
            message=f"operator '{operator}' cannot combine numeric literal with non-dimensionless operand unit: {non_lit_unit!r}",
            remediation="Ensure the field/expression is explicitly dimensionless (e.g. via rank or zscore) before adding/subtracting a numeric literal.",
        )

    # Case C: Both are fields/expressions with explicit known units
    if u1 is not None and u2 is not None:
        if u1 == u2:
            return u1
        raise _semantic_failure(
            operator=operator,
            rule_code="UNIT_INCOMPATIBLE",
            message=f"operator '{operator}' cannot combine conflicting operand units: {u1!r} and {u2!r}",
            remediation="Ensure both operands share the same authoritative physical unit.",
        )

    # Case D: Both operands have unspecified units (None, None)
    # Scalable resolution: continuous quantitative series without conflicting metadata are compatible
    return u1 or u2 or None
```

### 3.2. Generator Fallback Limiting trong `src/brain_research/application/generation.py`

```python
        if not candidates:
            # Generate at most 1 single emergency fallback, never populate candidate_queue with static fallbacks
            fallbacks = _catalog_fallback_expressions(self.compiler.catalog, 1)
            for fb_idx, expression in enumerate(fallbacks):
                entropy = uuid.uuid4().hex[:6]
                clean_pkt = re.sub(r"[^a-zA-Z0-9_-]", "", packet.packet_id)[:20]
                cand_id = f"candidate-{clean_pkt}-fb-{fb_idx + 1}-{entropy}"
                if len(cand_id) > 48:
                    cand_id = cand_id[:48]
                candidate = self.compiler.compile(
                    candidate_id=cand_id,
                    expression=expression,
                    lineage=[packet.packet_id, self.prompt_version],
                )
                if candidate.fingerprint not in seen:
                    seen.add(candidate.fingerprint)
                    candidates.append(candidate)
                    break
```

---

## 4. Tiêu chí Nghiệm thu (Acceptance Criteria)

1. **AC-1 (Unspecified Unit Difference Permitted):** Các biểu thức chênh lệch dự báo tài chính dạng `subtract(anl4_qfv4_eps_high, est_eps)` hoặc `subtract(field_a, field_b)` khi cả 2 trường có `unit is None` phải đạt `valid = True` và `errors = []`.
2. **AC-2 (Conflicting Physical Units Blocked):** Biểu thức kết hợp 2 trường có đơn vị xung đột (ví dụ: `add(price_field, volume_field)`) phải bị từ chối với `rule_code = "UNIT_INCOMPATIBLE"`.
3. **AC-3 (Literal-Field Mixing Guard Preserved):** Biểu thức cộng hằng số vào trường giá/khối lượng (ví dụ: `add(close, 0.001)`, `add(close, 1)`) phải bị từ chối với `UNIT_INCOMPATIBLE` hoặc `UNIT_UNKNOWN`.
4. **AC-4 (Queue Fallback Pollution Prevented):** Khi toàn bộ biểu thức do LLM sinh ra bị từ chối, `GenerationResult.candidates` chứa tối đa 1 ứng viên (`len(candidates) <= 1`) và không đẩy các fallback phụ vào `candidate_queue`.
5. **AC-5 (100% Test Suite Pass):** Toàn bộ bộ kiểm thử đơn vị (`1067+ tests`) và kiểm tra lint `ruff` đạt 100% pass.

---

## 5. Rủi ro & Kế hoạch Rollback

| Rủi ro | Mức độ | Biện pháp giảm thiểu |
| :--- | :---: | :--- |
| **Một số trường hoàn toàn khác bản chất (vd ID vs Price) bị trừ do cùng `unit=None`** | Thấp | Bổ sung kiểm tra `field_type != 'group'` và `field_type != 'event'` (đã có trong AST gate). |
| **Fallback bị giảm xuống 1 có thể làm tăng số lần thử lại nếu fallback trùng lặp** | Rất thấp | Hệ thống đã có cơ chế dynamic mutation và subspace forcing tự động thoát bế tắc. |

### Kế hoạch Rollback:
Nếu xuất hiện hành vi bất thường, khôi phục logic so sánh `units` nghiêm ngặt ban đầu và chạy lại `uv run pytest tests/unit`.