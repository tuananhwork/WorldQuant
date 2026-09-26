# Đặc tả Kỹ thuật: Động Hóa Thẩm Định Ý Định Dữ Liệu và Kế Thừa Hợp Đồng Ngữ Nghĩa Cho Module Tối Ưu (ADR-114)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-26  
**Tác giả / Agent:** Lead Quantitative Architect & Pipeline Integrity Specialist  
**Mục tiêu:** Thiết lập cơ chế kiểm tra động tương thích trường dữ liệu Catalog trong `ExpressionFeasibilityGate`, giải phóng 100% ứng viên tối ưu/đột biến bị chặn oan tại preflight, và bổ sung biến thể làm mượt dữ liệu tài chính dạng bậc thang (`ts_backfill`) trong `AlphaOptimizerEngine`.  
**Nguồn tham chiếu:**
- `docs/decisions/114-dynamic-catalog-aware-intent-resolution-and-mutation-inheritance.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

---

## 1. Phạm vi Triển Khai (Scope)

1. **`src/brain_research/application/pipeline_contracts.py`**:
   - Nâng cấp `ExpressionFeasibilityGate.check`:
     - Khi kiểm tra `covered_intents`, không giới hạn trong `binding.selected_fields` hoặc static dict `_approved_proxy_names`.
     - Tra cứu từng `used_field` trong `self.catalog.field_map`. Nếu trường thuộc catalog và có sự tương thích ngữ nghĩa (token overlap hoặc category tương ứng: `ANALYST_ESTIMATES`, `FUNDAMENTAL_BASIC`, `FINANCIAL_RATIOS`, `PRICE_VOLUME`, `SENTIMENT`) với `binding.intent`, công nhận trường đó thỏa mãn `intent`.
2. **`src/brain_research/graph/nodes/common.py`**:
   - Trong `_bind_candidate_to_current_contract`:
     - Nếu candidate là mutation/optimization variant (có `parent_candidate` hoặc `lineage` chứa `opt-s` / `refine`), cho phép kế thừa `field_intents` và `card_hash` từ candidate cha đã được duyệt.
3. **`src/brain_research/application/optimizer.py` & `src/brain_research/domain/transformations.py`**:
   - Trong `generate_optimization_variants`:
     - Bổ sung biến thể làm mượt chuỗi thời gian cho các trường `ts_backfill(..., 60)` qua `ts_zscore(ts_backfill(...), 60)` và `ts_rank(ts_backfill(...), 60)` để giải phóng lỗi `CONCENTRATED_WEIGHT`.
4. **`tests/unit/test_dynamic_intent_coverage.py`**:
   - Viết bộ kiểm thử đơn vị toàn diện kiểm chứng thẩm định động và mutation inheritance.

---

## 2. Tiêu chí Chấp Nhận (Acceptance Criteria)

- [x] Biểu thức chứa `earnings_per_share_minimum`, `earnings_per_share_median_value`, `fscore_momentum` pass qua `ExpressionFeasibilityGate` với intent `earnings`.
- [x] Biến thể sinh ra từ `AlphaOptimizerEngine` kế thừa hợp lệ hợp đồng của Alpha cha và không bị chặn `EXPRESSION_GATE:REQUIRED_INTENT_COVERAGE`.
- [x] Biến thể làm mượt `ts_zscore` được sinh tự động khi phát hiện `ts_backfill`.
- [x] 100% unit tests và linting pass.
