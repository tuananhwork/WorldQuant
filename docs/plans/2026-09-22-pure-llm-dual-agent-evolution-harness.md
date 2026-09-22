# Kế Hoạch Triển Khai: Hệ Thống Harness Thuần LLM Quyết Định Tiến Hóa Alpha (Plan 70)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-22  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Tái cấu trúc `decision_nodes.py`, xây dựng `SynthesisReflectionAgent`, tích hợp luồng Dual-Agent Cognitive Loop, và kiểm thử toàn diện.  
**Nguồn tham chiếu:**
- `docs/decisions/70-pure-llm-dual-agent-evolution-harness.md`
- `docs/specs/70-pure-llm-dual-agent-evolution-harness-spec.md`
**Phạm vi tác động:**
- `src/brain_research/domain/models.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `docs/decisions/README.md`
- `tests/unit/test_alpha_refiner_llm.py`

---

## 1. Phân Kỳ Triển Khai (Implementation Phases)

### Phase 1: Định Nghĩa Domain Models & SynthesisReflectionAgent (TDD)
1. **Nhiệm vụ 1.1**: Thêm `StrategicDecisionType`, `StrategicDirective`, `SynthesisReflectionDecision` vào `domain/models.py`.
2. **Nhiệm vụ 1.2**: Hiện thực hóa phương thức `AlphaAgent.reflect_and_decide_strategy(...)` trong `agents/alpha_agent.py`.
3. **Nhiệm vụ 1.3**: Hiện thực hóa phương thức `AlphaAgent.refine_with_strategic_directive(...)` tiếp nhận chỉ lệnh từ Strategist.

### Phase 2: Tái Cấu Trúc `decision_nodes.py` Thành Pure Harness
1. **Nhiệm vụ 2.1**: Thay thế toàn bộ cây `if-else` thủ công trong `_inner_research_decision_impl` bằng lời gọi `reflect_and_decide_strategy`.
2. **Nhiệm vụ 2.2**: Định tuyến máy trạng thái dựa trên `chosen_decision` của Strategist.

### Phase 3: Kiểm Thử & Chạy Vòng Lặp Nghiên Cứu Thực Tế
1. **Nhiệm vụ 3.1**: Viết unit tests kiểm chứng toàn bộ luồng Dual-Agent trong `tests/unit/test_alpha_refiner_llm.py`.
2. **Nhiệm vụ 3.2**: Chạy kiểm tra `ruff` và `pytest` đạt 100% pass rate.
3. **Nhiệm vụ 3.3**: Chạy `uv run python main.py run --loop --max-iterations 10` và audit trace thực tế.
