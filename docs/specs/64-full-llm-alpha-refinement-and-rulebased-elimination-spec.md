# Đặc Tả Kỹ Thuật: Động Cơ Tinh Chỉnh Alpha Thuần LLM và Loại Bỏ Toàn Bộ Cơ Chế Sửa Công Thức Rule-Based (Full-LLM Alpha Refinement Engine Specification)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-21  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Quy định chi tiết hợp đồng giao tiếp (Contracts), cấu trúc Prompt, luồng trạng thái LangGraph và danh mục loại bỏ toàn bộ cơ chế sửa công thức bằng mẫu cứng (Rule-based Templates / AST String Manipulation) để trao 100% quyền quyết định cấu trúc toán học công thức cho LLM Alpha Refiner.  
**Nguồn tham chiếu:**
- `docs/decisions/64-eliminate-rulebased-remediation-and-enable-full-llm-formula-decisions.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `src/brain_research/graph/state.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/agents/alpha_agent.py`

---

## 1. Phạm Vi & Mục Tiêu Kỹ Thuật (Scope & Technical Objectives)

1. **Phạm vi áp dụng:**
   - Tái cấu trúc toàn bộ nhánh quyết định khi Alpha không đạt chuẩn (`EVALUATION_FAILED`, `NEEDS_STABILIZATION`, `NEAR_PASS_OPTIMIZATION`, `EXPLORATION_JUMP`) trong `decision_nodes.py`.
   - Bãi bỏ toàn bộ các hàm bọc mẫu cứng trong `domain/transformations.py` và `agents/alpha_agent.py`.
   - Thiết lập giao thức gọi LLM phản xạ chẩn đoán (`LLM Alpha Refiner`) có ngữ cảnh định lượng đầy đủ (metrics, checks, failure context, prior attempts).

2. **Nguyên tắc cốt lõi (Core Principles):**
   - **Zero Heuristic String Wrappers**: Không có bất kỳ dòng code Python nào tự động bọc `group_neutralize`, `ts_decay_linear`, hay `add(..., rank(...))` vào biểu thức nếu không do LLM sinh ra.
   - **Economic & Mathematical Reasoning**: LLM nhận toàn bộ chẩn đoán định lượng khách quan (độ lệch ngưỡng, các checks thất bại, phân tích nguyên nhân kinh tế) để tái cấu trúc trực tiếp vào lõi biểu thức (Core Expression).
   - **Strict AST Compiler Verification**: Compiler chỉ đóng vai trò chốt chặn kỹ thuật tĩnh (Static Guardrail), không tự ý sửa đổi biểu thức.

---

## 2. Hợp Đồng Dữ Liệu & Giao Diện Prompt (Prompt Contract & Schema)

### 2.1 Cấu Trúc Ngữ Cảnh Gửi Lên LLM (Refinement Prompt Input Contract)
Tất cả các prompt gửi cho LLM Alpha Refiner phải tuân thủ 100% Pure Standard English theo quy định tại `docs/dev_rules/LLM_PROMPT_RULES.md`:

```json
{
  "refinement_directive": "RESTRUCTURE_CORE_EXPRESSION_TO_RESOLVE_FAILURES",
  "current_candidate": {
    "candidate_id": "candidate-pkt-cc67ba9a103c-fb-4-fb1e83",
    "expression": "group_rank(multiply(zscore(adv20), zscore(returns)), country)",
    "hypothesis_statement": "Microstructure Friction & Illiquidity Premium Spread...",
    "factor_theme": "VOLUME_LIQUIDITY"
  },
  "simulation_scorecard": {
    "is_sharpe": 2.06,
    "is_fitness": 0.83,
    "is_turnover": 0.5852,
    "is_pnl": 4659424.0,
    "is_returns": 0.0942,
    "is_drawdown": 0.0540,
    "is_margin": 0.000322,
    "long_count": 1535,
    "short_count": 1536
  },
  "failed_checks_and_cues": [
    {
      "check_name": "LOW_SUB_UNIVERSE_SHARPE",
      "observed_value": -0.65,
      "required_threshold": 0.89,
      "severity": "CRITICAL",
      "economic_diagnostic": "Alpha leverages raw dollar volume (adv20) which disproportionately weights mega-cap equities, causing performance to severely degrade on non-mega cap sub-universes."
    },
    {
      "check_name": "LOW_FITNESS",
      "observed_value": 0.83,
      "required_threshold": 1.00,
      "severity": "CRITICAL",
      "economic_diagnostic": "Fitness is below the required 1.00 threshold due to excess churn relative to returns margin."
    }
  ],
  "negative_memory_prior_variants": [
    {
      "expression": "ts_decay_linear(group_neutralize(group_rank(multiply(zscore(adv20),zscore(returns)),subindustry),subindustry),4)",
      "outcome": "REJECTED_HIGH_TURNOVER_AND_SUB_UNIVERSE_FAIL"
    }
  ],
  "available_catalog_context": {
    "allowed_operators": ["group_rank", "group_neutralize", "group_zscore", "ts_zscore", "ts_decay_linear", "trade_when", "divide", "multiply", "subtract", "log", "rank"],
    "thematic_fields": ["volume", "adv20", "returns", "open", "close", "high", "low", "vwap"]
  }
}
```

### 2.2 Cấu Trúc Đầu Ra Chuẩn Từ LLM (Refinement Output Contract)
LLM phản hồi định dạng JSON có cấu trúc rõ ràng:

```json
{
  "economic_analysis": "The current alpha captures valid volume-return momentum (Sharpe 2.06), but using raw zscore(adv20) creates heavy capitalization bias. By replacing adv20 with relative intra-industry volume shocks (ts_zscore(volume, 20) or volume/adv20), we preserve the liquidity friction anomaly while eliminating the mega-cap concentration, enabling positive sub-universe Sharpe across all capitalization tiers.",
  "refined_candidates": [
    {
      "expression": "group_neutralize(group_rank(multiply(ts_zscore(volume, 20), returns), subindustry), subindustry)",
      "rationale": "Replaces raw cross-sectional dollar volume with 20-day time-series standardized volume shocks, removing market-cap bias.",
      "intended_improvements": ["Resolves LOW_SUB_UNIVERSE_SHARPE", "Elevates Fitness >= 1.00"]
    },
    {
      "expression": "ts_decay_linear(group_neutralize(group_rank(multiply(divide(volume, adv20), returns), subindustry), subindustry), 8)",
      "rationale": "Uses volume-to-ADV20 ratio to measure abnormal volume activity combined with 8-day decay to control turnover.",
      "intended_improvements": ["Dampens turnover below 0.50", "Maintains high Sharpe on liquid sub-universes"]
    },
    {
      "expression": "trade_when(ts_zscore(volume, 10) > 1.5, group_neutralize(group_rank(returns, subindustry), subindustry), -1)",
      "rationale": "Conditional trade trigger active only during extreme volume scarcity events, drastically cutting turnover.",
      "intended_improvements": ["Maximizes Fitness by trading only on high-conviction events"]
    }
  ]
}
```

---

## 3. Quy Trình Vận Hành Trong LangGraph (Graph Node Lifecycle)

```
                       ┌────────────────────────┐
                       │    browser_simulate    │
                       └───────────┬────────────┘
                                   │
                                   ▼
                       ┌────────────────────────┐
                       │        evaluate        │
                       └───────────┬────────────┘
                                   │
                 ┌─────────────────┴─────────────────┐
                 │                                   │
        [Passed All Checks]                [Failed Any Checks]
                 │                                   │
                 ▼                                   ▼
     ┌───────────────────────┐           ┌───────────────────────┐
     │  decision_promotion   │           │   alpha_refiner_node  │
     │  (promote / submit)   │           │   (100% LLM Decision) │
     └───────────────────────┘           └───────────┬───────────┘
                                                     │
                                                     ▼
                                         ┌───────────────────────┐
                                         │    static_validate    │
                                         │ (Compiler AST Check)  │
                                         └───────────┬───────────┘
                                                     │
                                         ┌───────────┴───────────┐
                                         │                       │
                                    [AST Valid]            [AST Invalid]
                                         │                       │
                                         ▼                       ▼
                             ┌───────────────────────┐ ┌───────────────────┐
                             │        dedupe         │ │ llm_repair_syntax │
                             └───────────┬───────────┘ └─────────┬─────────┘
                                         │                       │
                                         │◄──────────────────────┘
                                         ▼
                             ┌───────────────────────┐
                             │   browser_simulate    │
                             │   (Next Live Round)   │
                             └───────────────────────┘
```

---

## 4. Danh Mục Bãi Bỏ & Làm Sạch Code (Deprecation & Cleanup Matrix)

| Module / File | Hàm / Khối code cần loại bỏ | Lý do bãi bỏ | Cơ chế thay thế |
| :--- | :--- | :--- | :--- |
| `decision_nodes.py` | Khối `remediation_candidates.extend(...)` và `generate_near_miss_parameter_variants` | Bọc template cứng, giữ nguyên lỗi kinh tế trong biểu thức lõi | Gọi `alpha_refiner_node` chuyển ngữ cảnh đầy đủ cho LLM |
| `decision_nodes.py` | Khối `STAGNATION_DETECTED_EXPLORATION_JUMP` ghép chuỗi `add(..., rank(...))` | Ghép trường thô bạo phá nát cấu trúc tín hiệu | Yêu cầu LLM đề xuất yếu tố trực giao (Orthogonal factor injection) |
| `alpha_agent.py` | `apply_metric_remediation` | Bảng tra cứu chuỗi tĩnh không có suy luận | `AlphaAgent.refine_with_llm(...)` |
| `transformations.py` | `transform_high_pnl_expression`, `convert_subtractions_to_financial_ratios` | Thao tác regex/chuỗi cục bộ | LLM tự hiểu và chuyển đổi cấu trúc toán học |

---

## 5. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **AC-1 (No Rule-based Mutations)**: Không còn bất kỳ đoạn mã nào tự động chắp ghép biểu thức bằng template tĩnh trong toàn bộ cây quyết định của LangGraph.
2. **AC-2 (Refiner Diagnostic Completeness)**: Mọi lời gọi LLM Refiner đều chứa đầy đủ thông tin về các Checks bị fail và số liệu định lượng chi tiết.
3. **AC-3 (Zero Hallucination / Strict AST Pass)**: Mọi biểu thức từ LLM phải được xác thực hợp lệ qua `ExpressionCompiler` trước khi chuyển sang hàng đợi mô phỏng.
4. **AC-4 (Regression Test Pass)**: Toàn bộ bộ kiểm thử `pytest tests/unit -m "not slow" -q` đạt 100% pass rate.
