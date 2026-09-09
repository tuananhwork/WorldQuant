# Báo cáo khoảng trống orchestration và exploration loop

**Trạng thái:** PROPOSED — phân tích và thiết kế đề xuất, chưa implement  
**Ngày cập nhật:** 2026-09-09  
**Mục tiêu:** Ghi nhận bằng chứng trace Langfuse và repository cho run uv run python main.py run --loop --max-iterations 10; xác định khoảng trống trong orchestration/code gates và đề xuất contract kiểm thử cho lineage, exploration, duplicate, fail-fast, activity preflight và terminal observability.
**Phạm vi:** Chỉ orchestration, validation, deduplication, simulation, evaluation, gating và submission path; không sửa code.
**Nguồn tham chiếu:** Trace Langfuse tại http://localhost:3000/project/worldquant-project/traces?peek=ae637859b22be8f71e83dd4700261dc7&timestamp=2026-09-09T10%3A04%3A58.776Z; src/brain_research/graph/autonomous.py; src/brain_research/graph/workflow.py; src/brain_research/domain/evaluation.py; src/brain_research/config.py; src/brain_research/agents/alpha_agent.py; src/brain_research/adapters/direct_api.py; src/brain_research/adapters/browser.py; docs/dev_rules/AI_DOCUMENT_RULES.md.
**Assumptions:** Trace là nguồn quan sát runtime đáng tin cậy cho span đã ghi; thiếu span được ghi là không quan sát được, không tuyệt đối khẳng định node không chạy. Simulation không được coi là production submission.
**Câu hỏi mở:** Graph nào được CLI chọn giữa autonomous.py và workflow.py; vì sao metric IS/train/test/OS lặp; policy runtime có bật screening/progressive suite và readiness certificate hay không.
**Người/agent tạo:** DeepSeek Harness delegated agent, subagent của session-cacd3df6-38c4-4d5b-80a1-72ae2f9a8dc0.
**Change log:** 2026-09-09 — tạo báo cáo từ trace ae637859 và đối chiếu source; không thay đổi implementation.

## 1. Phân biệt FACT, ASSUMPTION và PROPOSAL

### FACT — trace
- Trace có 132 observations, requested_iterations=10, iteration_limit=10, adapter mode direct_api. Có static_validate, dedupe, browser_simulate, evaluate, research_decision, expression_agent và planner_agent.
- Không có promotion_agent, submit_preflight hoặc browser_submit; root output cuối chỉ là candidate static-valid/fingerprint, không có external submission ID. Vì vậy không quan sát được submission request/call.
- Catalog live-rich-2026-09-04: 4.367 fields, 66 operators. Research lấy arXiv hash 4a5588222f5cefce5da060750a3e03c2c12971bc635252cd3ce91ca2d89cb147 và FRED hash 523acd69a9c72e95af9203b96e372d2fbc8c75353f34459acf0c734a5d997740.
- Candidate đầu: group_neutralize(multiply(rank(analyst_revision_rank_derivative),ts_av_diff(earnings_per_share_max_guidance,60)),subindustry), fp 11b252...; simulation external 3mhyEcdBG4IJamhRemLk1kh; Sharpe 0.21, fitness 0.08, turnover 0.0703, DD 0.1871, margin 0.000565; reject threshold Sharpe/fitness (kể cả test), CONCENTRATED_WEIGHT và LOW_*.
- Các candidate sau đều không pass: Sharpe/fitness -0.45/-0.21; -0.01/0; 0.06/0.01; 0.21/0.06; -0.28/-0.10; một simulation FAILED; nhiều trade_when có Sharpe 0, missing fitness và turnover 0; hypothesis mới đạt -1.05/-1.94, DD 2.6423, long/short 2/2.
- Có duplicate bị bắt khoảng 10:18:11; decisions chuyển MODIFY_HYPOTHESIS, MUTATE_CANDIDATE, EXPLORATION_JUMP rồi NEW_HYPOTHESIS sau ba jump failures.

### FACT — repository
- autonomous.py:1386-1562 có dedupe process seen, experiments, audit events và external callback; :1437-1448 miễn dedupe cho ROBUSTNESS_TEST; :1567-1578 semantic revalidation trước simulation; :1730-2011 screening/simulation/result identity.
- autonomous.py:3355-3466 yêu cầu contract, policy, research evidence, readiness, evaluation, simulation và correlation trước SubmissionRequest. workflow.py:335-423 có path tương tự nhưng event/chi tiết gate khác, tạo nguy cơ drift.
- domain/evaluation.py:33-65,135-219 enforce required metrics, WQ checks, partitions và thresholds. config.py:162-168 mặc định Sharpe 1.25, fitness .70, turnover .70, correlation .70, train-test gap 1.5.
- alpha_agent.py:630-721,723-774 dùng smoothing/group/genetic mutation với validation/depth filter, nhưng không yêu cầu feature-family hoặc mechanism novelty. direct_api.py:1071-1127 dùng simulation store/cache; browser.py:54-80 fixture fallback trả Sharpe 0 và SIMULATED.

## 2. GAP và thiết kế đề xuất
### GAP-1 — Hypothesis lineage chưa enforce đến candidate
FACT: Packet ban đầu là dynamic stock/bond/gold nhưng LLM chuyển sang analyst EPS/yield-beta; expression không có sovereign yield-curve field trực tiếp. Candidate vẫn ACTIVE/STATIC_VALID. PROPOSAL: lineage contract bất biến gồm research_packet_id, hypothesis_id, mechanism, direction, horizon, target categories/keywords, selected fields/operators và provenance; validator trả LINEAGE_PASS/MISMATCH/UNVERIFIABLE và mismatch chặn trước simulation.
### GAP-2 — Mutation bị coi như exploration mới
FACT: Trace lặp lõi analyst derivative/beta/profitability với group_scale, days_from_last_change, group_zscore, and/trade_when/multiply. PROPOSAL: phân loại MUTATION, PARAMETER_PERTURBATION, MECHANISM_VARIANT, NEW_EXPLORATION; ghi parent fingerprint, AST/field/operator/mechanism distance; fingerprint khác không đủ chứng minh novelty.
### GAP-3 — Duplicate chưa bắt semantic saturation
FACT: Exact dedupe hoạt động và bắt duplicate, nhưng robustness bypass :1437-1448 và queue tiếp tục biến thể cùng basin. PROPOSAL: exact fingerprint + semantic signature (canonical AST, field/operator families, lineage, settings); disposition riêng accepted/exact_duplicate/semantic_duplicate/robustness_exception/invalid/expired; exception không reset exploration counters.
### GAP-4 — Fail-fast chưa theo failure class
FACT: Temperature chỉ tăng khi batch toàn duplicate :1475-1500; metric rejects vẫn mutation, trace tới 13–14 experiments và chỉ đổi hypothesis sau ba jump failures. PROPOSAL: budget theo hypothesis và failure class; sau N rejects, K semantic duplicates hoặc M missing/zero metrics đóng lineage với FAIL_FAST_HYPOTHESIS; reset chỉ khi novelty và improvement đạt policy.
### GAP-5 — Activity preflight phân tán
FACT: Gate ở autonomous.py:3355-3466 và workflow.py:335-391 khác semantics; trace không ghi submit_preflight. PROPOSAL: contract duy nhất ở đầu iteration và ngay trước external action, kiểm tra stop/pause/auth/adapter/policy/contract/quota/evidence/readiness/correlation; trả blocked_gate, reasons, next_action và không gọi tool nếu fail.
### GAP-6 — Terminal gate không observe đầy đủ
FACT: Không có promotion/preflight/submit span; root output static-valid dù loop đã hoàn tất. PROPOSAL: mọi iteration/root run ghi terminal summary gồm terminal_gate, candidate/hypothesis, evaluation, readiness, preflight, submission_attempted/status, stop_reason, queue disposition, evidence và counters. Dùng status COMPLETED_WITHOUT_SUBMISSION/BLOCKED/NEEDS_REVIEW/SUBMITTED, không dùng COMPLETED mơ hồ.

## 3. Orchestration đề xuất
1. Lineage admission; 2. activity preflight; 3. candidate classification/novelty; 4. exact + semantic dedupe; 5. static + semantic validation; 6. simulation với source/mode/settings/evidence; 7. evaluation với explicit holdout; 8. failure controller; 9. promotion/readiness; 10. final preflight và submit/reconcile; 11. terminal observability flush.

## 4. Acceptance criteria
- AC lineage: mỗi candidate có packet/hypothesis/parent/signatures/provenance; mismatch bị chặn trước simulation.
- AC exploration: trace có class, parent, distance và novelty decision; wrapper khác fingerprint nhưng cùng basin không được NEW_EXPLORATION.
- AC duplicate: exact/semantic/robustness reason codes; queue counts reconcile audit và records.
- AC fail-fast: policy budgets cho reject, missing metrics, simulation fail, semantic saturation; chạm ngưỡng không tạo external simulation mới trong lineage đóng.
- AC activity preflight: một contract dùng ở đầu iteration và trước simulation/submit; test chứng minh không gọi adapter khi policy/auth/quota/pause/evidence fail.
- AC terminal: đúng một summary mỗi iteration và một root summary; không submit phải có attempted=false, gate và reason; REAL chỉ khi external ID/reconciliation evidence; phân biệt SIMULATED/REAL/UNKNOWN_EXTERNAL_RESULT.

## 5. Rủi ro, rollback và stop conditions
- Lineage/novelty quá chặt có thể loại tín hiệu hợp lệ: shadow mode và feature flag. Fail-fast quá ngắn có thể giảm breadth: budget theo theme. Hợp nhất graph có thể đổi behavior: dừng nếu safety/idempotency regression.
- Không implement trong báo cáo này. Khi triển khai, dừng rollout nếu external action sau preflight fail, thiếu terminal summary, hoặc fixture/simulation bị báo nhầm REAL.

## 6. Kết luận
FACT: Static validation, exact dedupe, simulation identity checks, deterministic evaluation và safety gates hiện diện; trace cho thấy nhiều reject và không có submit span. GAP: lineage, semantic novelty, failure controller, activity preflight thống nhất và terminal gate observability còn thiếu. PROPOSAL: ưu tiên contract lineage admission → novelty-aware queue → semantic dedupe → fail-fast → activity preflight → terminal summary; chỉ enforce production sau khi acceptance criteria đạt.