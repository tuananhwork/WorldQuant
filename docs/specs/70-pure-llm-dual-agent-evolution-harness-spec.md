# Đặc Tả Kỹ Thuật: Hệ Thống Harness Thuần LLM Quyết Định Tiến Hóa Alpha (Spec 70)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-22  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Quy định chi tiết cấu trúc dữ liệu Pydantic cho `SynthesisReflectionDecision`, quy trình giao tiếp giữa LLM Strategist và LLM Modeler, và tái cấu trúc `decision_nodes.py` thành một Harness điều phối thuần túy.  
**Nguồn tham chiếu:**
- `docs/decisions/70-pure-llm-dual-agent-evolution-harness.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/agents/alpha_agent.py`

---

## 1. Hợp Đồng Dữ Liệu Của LLM Strategist (SynthesisReflectionDecision)

```python
class StrategicDecisionType(str, Enum):
    DEEP_REFINE = "DEEP_REFINE"              # Tiếp tục đào sâu mài dũa alpha hiện tại
    ORTHOGONAL_PIVOT = "ORTHOGONAL_PIVOT"    # Giữ ý tưởng nhưng đổi nhóm nhân tố tương tác
    EXPLORATION_JUMP = "EXPLORATION_JUMP"    # Nhảy thăm dò nhân tố trực giao hoàn toàn mới
    NEW_HYPOTHESIS = "NEW_HYPOTHESIS"        # Chuyển sang giả thuyết kinh tế mới
    PROMOTE = "PROMOTE"                      # Alpha đã đạt chuẩn tối ưu, chuyển sang nộp
    ABANDON = "ABANDON"                      # Cạn kiệt ý tưởng, dừng an toàn

class StrategicDirective(StrictModel):
    action: str = Field(description="Actionable guidance for formula engineering")
    intended_improvement: str = Field(description="Target metric to improve, e.g. Sharpe, Turnover, Margin")

class SynthesisReflectionDecision(StrictModel):
    economic_diagnosis: str = Field(description="Deep qualitative and quantitative analysis of the observed market anomaly and failure bottlenecks")
    chosen_decision: StrategicDecisionType = Field(description="High-level strategic path selected by the LLM Strategist")
    target_candidate_id: str | None = Field(default=None, description="Specific candidate ID in lineage to evolve from, enabling natural peak rollback")
    confidence_score: float = Field(ge=0.0, le=1.0, description="Confidence in the proposed direction")
    strategic_directives: list[StrategicDirective] = Field(description="Specific, non-prescriptive mathematical instructions for the Modeler")
    forbidden_motifs: list[str] = Field(default_factory=list, description="Mathematical patterns or operators to avoid")
    suggested_operator_pool: list[str] = Field(default_factory=list, description="Allowed catalog operators relevant to this strategy")
```

---

## 2. Thiết Kế Luồng Quyết Định Trong `decision_nodes.py`

1. **Thu thập Ngữ Cảnh Toàn Cảnh (Dossier Collection)**:
   - Full Scorecard & Checks của batch gần nhất.
   - Toàn bộ lịch sử các experiments trong dòng họ (`lineage history`).
   - Danh mục toán tử và trường khả dụng (`catalog metadata`).
2. **Gọi LLM Strategist (`SynthesisReflectionAgent.reflect_and_decide`)**:
   - Nhận về `SynthesisReflectionDecision`.
3. **Thực Thi Quyết Định (Harness Execution)**:
   - Nếu `chosen_decision == PROMOTE`: chuyển sang `submit_preflight`.
   - Nếu `chosen_decision == NEW_HYPOTHESIS`: chuyển sang `hypothesis_agent` / `research_agent`.
   - Nếu `chosen_decision == ABANDON`: kết thúc với `COMPLETED_WITHOUT_SUBMISSION`.
   - Nếu `chosen_decision in (DEEP_REFINE, ORTHOGONAL_PIVOT, EXPLORATION_JUMP)`:
     - Lấy `target_candidate` tương ứng (`target_candidate_id` từ Strategist).
     - Gọi `AlphaRefinerAgent.refine_with_strategic_directive(decision=decision, target_candidate=...)`.
     - Xác thực kết quả qua `ExpressionCompiler` và đưa vào hàng đợi mô phỏng mới.

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **AC-1**: Unit test chứng minh `SynthesisReflectionDecision` được sinh ra hợp lệ từ LLM với đầy đủ chẩn đoán kinh tế và chỉ lệnh chiến lược.
2. **AC-2**: Unit test chứng minh `decision_nodes.py` điều phối trơn tru dựa trên quyết định của Strategist mà không cần bất kỳ nhánh `if-else` cứng nào.
3. **AC-3**: Toàn bộ unit test suite đạt 100% pass rate với 0 lỗi linter.
