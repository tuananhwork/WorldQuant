# Kế Hoạch Triển Khai: Đồng Nhất Ý Định Giả Thuyết và Chuẩn Hóa Quy Mô Trong Ngữ Cảnh Sinh Alpha

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-22  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Kế hoạch hành động TDD chi tiết để loại bỏ bẫy ép buộc ghép ý định đa danh mục không tương thích, bổ sung các trường chuẩn hóa cơ sở vào prompt context và ngăn ngừa ô nhiễm các trường thưa thớt dễ gây lỗi đơn vị.  
**Nguồn tham chiếu:**
- `docs/decisions/75-dynamic-intent-coherence-and-scale-normalization-context.md`
- `docs/dev_rules/TDD_RULES.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
**Phạm vi tác động:**
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `src/brain_research/graph/nodes/hypothesis_formulation.py`
- `src/brain_research/application/pipeline_contracts.py`
- `src/brain_research/application/context_compiler.py`
- `src/brain_research/application/generation.py`
- `src/brain_research/agents/alpha_agent.py`
- `tests/unit/test_intent_coherence.py`
- `tests/unit/test_scale_normalization_context.py`

---

## 1. Phân Kỳ Triển Khai (Implementation Phases)

### Phase 1: Phân Cấp Ý Định Cốt Lõi & Tránh Ép Buộc Intent Đối Nghịch (TDD Red-Green)
1. **Nhiệm vụ 1.1**: Viết unit test `tests/unit/test_intent_coherence.py`:
   - Kiểm tra `from_hypothesis` và `_build_hypothesis_from_formulation`: `required_intents` chỉ giữ tối đa 1–2 ý định trọng tâm nhất tương thích với chủ đề nghiên cứu (thay vì nhét tất cả các intent phụ vào required list).
   - Kiểm tra `ExpressionFeasibilityGate.check`: Biểu thức tập trung vào ý định cốt lõi (hoặc proxy được phê duyệt) được chấp thuận, không bị chặn bởi việc thiếu intent phụ đối nghịch.
2. **Nhiệm vụ 1.2**: Cập nhật logic trích xuất `required_intents` trong `src/brain_research/domain/models.py` và `src/brain_research/graph/nodes/hypothesis_formulation.py` để phân biệt `required_intents` (trọng tâm) và `allowed_proxy_intents` (mở rộng/bổ trợ).

### Phase 2: Đảm Bảo Cung Cấp Trường Chuẩn Hóa Cơ Sở Trong Prompt Context
1. **Nhiệm vụ 2.1**: Viết unit test `tests/unit/test_scale_normalization_context.py`:
   - Kiểm tra `retrieve_semantic_fields` và `_select_prompt_fields` luôn cung cấp các trường chuẩn hóa nền tảng (`close`, `cap`, `adv20`, `volume`, `returns`, `equity`) trong danh sách trường gợi ý cho LLM.
2. **Nhiệm vụ 2.2**: Cập nhật `src/brain_research/application/context_compiler.py` (`retrieve_semantic_fields`) và `src/brain_research/application/generation.py` (`_select_prompt_fields`) để luôn kèm theo các trường chuẩn hóa cơ sở hợp lệ trong catalog.

### Phase 3: Hướng Dẫn Prompt 100% Tiếng Anh Chuẩn Về Chuẩn Hóa Kinh Tế & Kiểm Soát Trường Thưa Thớt
1. **Nhiệm vụ 3.1**: Cập nhật system prompt trong `src/brain_research/application/generation.py` (`_build_system_prompt`) và `src/brain_research/agents/alpha_agent.py` (`refine_with_strategic_directive`):
   - Bổ sung hướng dẫn định lượng thuần chuẩn tiếng Anh (100% Pure Standard English, Zero Formula Hardcoding):
     - *Scale Normalization Directive*: Khuyến nghị chuẩn hóa các chỉ tiêu doanh thu/lợi nhuận bằng vốn hóa (`cap`), giá (`close`), hoặc biến động lợi suất (`ts_std_dev(returns, 20)`) để bảo toàn tính so sánh chéo.
     - *Dimensionless Ratio Directive*: Khuyến nghị sử dụng các toán tử chuẩn hóa không thứ nguyên (`ts_zscore`, `group_zscore`, `rank`) thay vì đưa trực tiếp các trường tiền tệ thô vào mẫu số với hằng số nhỏ để tránh lỗi đơn vị.

---

## 2. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **Tính Nhất Quán Ý Định**: Biểu thức giải quyết đúng luận điểm kinh tế cốt lõi được phê duyệt thông qua cổng feasibility mà không bị ép ghép các trường tần suất đối nghịch.
2. **Đầy Đủ Ngữ Cảnh Chuẩn Hóa**: Prompt context luôn có sẵn các trường chuẩn hóa thị trường cơ bản (`cap`, `close`, `returns`, `adv20`, `volume`).
3. **Tuân Thủ Bộ Quy Tắc Prompt**: Prompt 100% tiếng Anh chuẩn, không hardcode công thức mẫu, không có số ma thuật tĩnh.
4. **Kiểm Thử Toàn Diện**:
   - `uv run pytest tests/unit -m "not slow" -q` pass 100%.
   - `uv run ruff check src tests main.py` pass (0 errors).
   - `uv run mypy src/brain_research main.py` pass.
