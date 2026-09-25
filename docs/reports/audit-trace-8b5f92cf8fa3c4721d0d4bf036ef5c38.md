# Audit context và quá trình tiến hóa alpha

- Status: Completed audit
- Updated: 2026-09-25
- Trace: worldquant:autonomous_run:8b5f92cf8fa3c4721d0d4bf036ef5c38
- Run: run-3eb25be9-acfc-4781-b3e5-b6d0d3df4a53
- Scope: context truyền giữa Research, Manager, Hypothesis, Planner, Expression, Reflection, Syntax Repair và Optimizer.

## 1. Kết luận điều hành

Luồng chưa bảo toàn thesis kinh tế từ đầu đến cuối. Research Idea tạo thesis FUNDAMENTAL_VALUATION về intangible capital, operating cash flow và enterprise value. Ngay sau đó research_manager chọn cơ hội MACRO_CROSS_ASSET, với allocation contract chỉ chứa beta, correlation, returns, volume và market. Hypothesis vẫn giữ cash-flow trong prose nhưng operational contract đã bị thu hẹp về Model và Price Volume. Planner tiếp tục cắt required_intents xuống chỉ còn earnings.

Vì vậy GeneratedAlphaBatch được đánh dấu SUPPORTED về mặt catalog nhưng không còn trung thành với thesis gốc. Các alpha dùng EPS/forward_price_360 cùng beta/returns/volume, không dùng cashflow_op hoặc cấu phần enterprise value. Reflection và optimizer chỉ sửa rank, neutralization, decay trên candidate sai primitive. Đây là context loss có tính hệ thống, làm lãng phí simulation budget và dẫn tới RATE_LIMITED.

## 2. Bằng chứng timeline

| Node | Bằng chứng |
|---|---|
| LLMResearchIdea | factor_category FUNDAMENTAL_VALUATION; target keywords gồm R&D, enterprise_value, operating_cash_flow, CapEx, EBITDA |
| research_manager | selected_theme MACRO_CROSS_ASSET; opportunity opp-macro_cr-8e411b; target contract beta/correlation/returns/volume/market |
| ResearchHypothesisBatch | prose nói enterprise cash flow yield nhưng target_keywords chỉ beta/correlation/returns/volume/market; target_intents có 5 intent |
| planner_agent | required_intents chỉ còn [earnings] |
| GeneratedAlphaBatch | required_intent_fields chỉ earnings_per_share_median_value; covered_intents chỉ earnings |
| evaluate | best Sharpe 1.13, Fitness 0.70, Turnover 0.2152; CONCENTRATED_WEIGHT fail |
| Reflection | chẩn đoán đúng rank multiplication, sector neutralization và turnover, nhưng giữ EPS/forward-price anchor |
| Syntax repair | 3 vòng sửa rank nesting, không có semantic re-grounding |
| optimize_agent | step 1, 15 variants, không cải thiện; nhiều simulation tuần tự |
| robustness_agent | INCONCLUSIVE do thiếu fitness, sharpe, turnover và train metric set |

## 3. Findings

### F-01 — research_manager thay thế allocation contract

Severity: Critical.

Research output có categories FUNDAMENTAL, ANALYST, PRICE VOLUME và các khái niệm R&D, enterprise value, operating cash flow. Manager lại materialize contract với selected_theme MACRO_CROSS_ASSET và candidate fields beta/correlation/returns/volume/market.

Objective vẫn mang tên Intangible Capital-Adjusted Enterprise Cash Yield, nhưng operational fields thuộc macro/market. Đây là hybrid context: prose của packet và contract của opportunity không cùng semantic branch. Downstream retrieval dùng contract, nên field universe bị quyết định bởi nhánh sai.

### F-02 — Hypothesis có intent nhưng planner không truyền đủ intent

Hypothesis output có target_intents:

- cash_flow
- enterprise_value
- market_beta
- market_correlation
- systematic_risk

Nhưng target_keywords chỉ là beta, correlation, returns, volume, market. Planner phát required_intents chỉ earnings. Đây là điểm mất context thứ hai và nghiêm trọng hơn việc thiếu keyword: field gate có thể kết luận SUPPORTED khi chỉ kiểm tra earnings.

Trace xác nhận:

- required_intent_fields: earnings_per_share_median_value
- matched_proxies: beta, correlation, returns, volume, market
- unmatched_proxies: []
- covered_intents: earnings
- field_gate_status: SUPPORTED

unmatched_proxies=[] chỉ chứng minh allocation proxies match; không chứng minh 5 hypothesis intents đã được cover.

### F-03 — GeneratedAlphaBatch triển khai thesis khác

Các candidate dùng anchor:

rank(divide(ts_backfill(earnings_per_share_median_value,60),max(abs(forward_price_360),0.01)))

Các candidate không dùng cashflow_op, operating cash flow, FCF, R&D/SG&A, hay cấu trúc enterprise-value-compatible. Field coverage của expression đầu tiên là beta, correlation, EPS, forward_price_360, grouping field và returns; expression_coverage báo covered_intents chỉ earnings.

Hypothesis yêu cầu negative residual returns và volume contraction. Expression không xây residual return rõ ràng; có candidate không dùng volume; volume rank trong phép trừ cũng không tương đương trực tiếp với contraction. Đây là semantic mismatch, không chỉ formula quality issue.

### F-04 — target_data_descriptions chỉ còn narrative

Research mô tả R&D, SG&A, enterprise value, operating cash flow và CapEx. Hypothesis tạo data descriptions mới, nhưng không có coverage gate bắt buộc description phải map thành catalog fields. Prompt fields cuối cùng chứa beta/correlation/returns/forward price/operating_income/working_capital nhưng không có cashflow_op hay enterprise-value proxy bắt buộc.

Descriptions vì thế tạo cảm giác context đầy đủ nhưng không ràng buộc generator.

### F-05 — Reflection chẩn đoán local đúng nhưng không phục hồi semantic anchor

Metrics tốt nhất: Sharpe 1.13, Fitness 0.70, Turnover 0.2152, CONCENTRATED_WEIGHT fail. Reflection xác định positive-rank multiplication, coarse sector neutralization và short-term volume/return churn.

Tuy nhiên AlphaRefinementResponse vẫn dùng EPS/forward_price_360. Nó sửa local shape mà không kiểm tra candidate còn cover cash_flow và enterprise_value hay không. Đây là local optimization around the wrong primitive.

### F-06 — Syntax repair chỉ bảo toàn syntax, không bảo toàn economics

Có 3 SyntaxRepairResponse liên tiếp. Chúng xử lý rank nesting count/depth bằng cách bỏ rank hoặc đổi sang zscore. Nhưng không có invariant kiểm tra semantic signature, required intents hay field coverage trước và sau repair. Candidate hợp lệ cú pháp vẫn có thể sai thesis và vẫn được simulate.

### F-07 — Optimizer tiêu budget sau semantic failure

optimizer chạy step 1 với variant_count 15 và không cải thiện initial score 0.85358. Trace đã có child spans nên observability mới hoạt động. Nhưng optimizer chỉ mutate rank, group neutralization, decay và wrappers; không thể bổ sung cashflow/enterprise-value vì optimizer không làm semantic re-grounding.

Do đó sequence hiện tại là:

semantic mismatch → syntax repair → simulation → reflection → optimizer

Cần là:

semantic mismatch → fail closed → re-ground hypothesis/context → generate new alpha batch.

### F-08 — Robustness nhận evidence không đầy đủ

robustness_agent kết thúc INCONCLUSIVE với MISSING_METRIC fitness/sharpe/turnover và MISSING_METRIC_SET train. Đây là evidence propagation failure. Trạng thái này không nên được hiểu là robustness của alpha chưa biết; nó là metric contract bị thiếu.

## 4. Root-cause graph

Research Idea: FUNDAMENTAL_VALUATION + cash flow/enterprise value

↓ contract replacement

Research Manager: MACRO_CROSS_ASSET + beta/correlation/returns/volume/market

↓ keyword narrowing

Hypothesis: prose còn cash-flow, nhưng target keywords market-only

↓ intent truncation

Planner: required_intents = earnings

↓ field retrieval

GeneratedAlphaBatch: EPS/forward_price + beta/returns/volume

↓ local remediation

Reflection → SyntaxRepair → Optimizer: rank/neutralization/decay, không semantic recovery

↓

Sharpe/Fitness thấp, concentrated weight, simulation budget bị tiêu và RATE_LIMITED.

## 5. Positive findings

1. Optimizer tracing đã hoạt động: có optimizer:step:1 và per-variant/per-simulation spans.
2. Initial WorldQuant results có authoritative train/test metrics.
3. Evaluation phát hiện rõ LOW_SHARPE, LOW_FITNESS và CONCENTRATED_WEIGHT.
4. Guidance-field leakage không xuất hiện trong trace này.
5. Hypothesis prose vẫn có cơ chế kinh tế và falsification criteria; lỗi xảy ra khi chuyển prose thành operational contract.

## 6. Khuyến nghị theo mức ưu tiên

### P0 — Provenance-preserving allocation

Khi có fresh ResearchPacket, manager phải materialize theme/categories/keywords/intents từ cùng semantic branch. Nếu opportunity engine không có opportunity tương thích, phải tạo explicit compatible pivot hoặc fail closed; không ghép objective của packet với fields của opportunity khác.

Invariant bắt buộc: selected_theme, target_keywords, target_data_descriptions và candidate_fields phải cùng provenance.

### P0 — Planner phải truyền đủ required intents

Planner phải bảo toàn cash_flow, enterprise_value, market_beta, market_correlation và systematic_risk, modulo mapping catalog được ghi rõ. Không được tự rút xuống earnings chỉ vì một proxy dễ tìm.

### P0 — Semantic coverage gate trước GeneratedAlphaBatch

So sánh hypothesis target_intents, planner required_intents, required_intent_fields, selected_prompt_fields và fields_used_by_expression. Nếu cash_flow hoặc enterprise_value thiếu authoritative coverage, không gọi generator hoặc không cho expression vào simulation.

### P1 — Biến descriptions thành requirements

Normalize target_data_descriptions thành concept requirements và yêu cầu mỗi concept có catalog mapping. Narrative description không đủ để đánh dấu SUPPORTED.

### P1 — Syntax repair phải giữ semantic contract

Sau repair, semantic signature và mandatory intent coverage phải không giảm. Nếu field-bearing expression bị thay đổi làm mất intent, route về re-grounding thay vì tiếp tục simulate.

### P1 — Chặn optimizer khi semantic mismatch

Nếu diagnostic culprit là proxy thay thế cho mandatory intent, không chạy 15 mutation variants. Route sang semantic_regrounding/new expression batch.

### P1 — Fail closed cho robustness thiếu metrics

Nếu train/test/fitness/sharpe/turnover thiếu, dùng trạng thái UNKNOWN_EXTERNAL_RESULT hoặc METRICS_INCOMPLETE thay vì INCONCLUSIVE không phân biệt nguyên nhân.

## 7. Acceptance criteria cho trace tiếp theo

1. Research và Manager cùng semantic branch hoặc có compatible-pivot event rõ ràng.
2. Allocation contract giữ cash-flow và enterprise-value concepts.
3. Hypothesis intents, planner required intents và field-gate intents khớp nhau.
4. Selected fields có cashflow_op và enterprise-value-compatible fields.
5. Expression bắt buộc dùng cash-flow/enterprise-value component.
6. Không có SUPPORTED nếu coverage chỉ là earnings cho hypothesis 5 intents.
7. Reflection/refinement giữ mandatory economic anchor hoặc tạo branch mới rõ ràng.
8. Robustness nhận đủ authoritative metrics.
9. Optimizer chỉ chạy sau semantic coverage pass.

## 8. Final assessment

Trace này chứng minh observability của optimizer đã được cải thiện, nhưng core research-flow contract vẫn gãy. Điểm gãy đầu tiên là research_manager thay thế opportunity contract; điểm gãy thứ hai là planner làm mất 4/5 intents. Các node sau đó nhất quán với contract yếu hơn nên technical validation pass, nhưng alpha không còn đại diện cho research thesis ban đầu.

Ưu tiên tiếp theo là provenance-preserving context và fail-closed semantic intent coverage, không phải tăng số mutation hoặc tối ưu thêm formula wrappers.
