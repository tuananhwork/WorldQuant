# Báo cáo Trace: Tính liên tục Prompt/Context và Hypothesis Lineage

**Trạng thái:** COMPLETED — TRACE EVIDENCE REPORT
**Ngày cập nhật:** 2026-09-09
**Mục tiêu:** Ghi nhận trace LLM mới nhất, đánh giá continuity từ research hypothesis đến HypothesisFormulation và GeneratedAlphaBatch, đồng thời đề xuất contract/acceptance criteria. Không implement code.
**Phạm vi:** Langfuse GENERATION spans, prompt/context, output/schema, catalog resolution và diagnostic feedback.
**Nguồn tham chiếu:** Trace UI/API `ae637859b22be8f71e83dd4700261dc7`; endpoint `/api/public/traces/{traceId}` và `/api/public/observations?traceId={traceId}`; `docs/dev_rules/AI_DOCUMENT_RULES.md`; `docs/dev_rules/LLM_PROMPT_RULES.md`.
**Assumption:** Langfuse snapshot phản ánh runtime được yêu cầu; nguyên nhân prompt assembly chỉ là giả thuyết nếu không có span trực tiếp.
**Câu hỏi mở:** Vì sao formulation sinh Short Coverage nhưng batch nhận Asset Tangibility?
**Người/agent thực hiện:** DeepSeek Harness delegated agent.
**Change log:** 2026-09-09 — Tạo báo cáo từ trace; không sửa implementation.

---

## 1. Hiện trạng và kết luận

**FACT:** Root trace `ae637859b22be8f71e83dd4700261dc7`, timestamp `2026-09-09T10:04:58.776Z`, run `run-850f9e6e-9cb3-4732-83de-bc6889028ff0`. Root input có `findings_count=3`, `experiments_count=13`, `candidate_queue_length=0`, `consecutive_jump_failures=3`; output vẫn `RUNNING`/`NEW_HYPOTHESIS`.

**FACT:** Có 8 GENERATION spans, model `gemini-3.6-flash-high`: 6 `llm:SynthesisReflection`, 1 `llm:HypothesisFormulation`, 1 `llm:GeneratedAlphaBatch`.

**Strength:** Reflection đọc đúng evidence được cấp và nhất quán bác bỏ hypothesis: peak Sharpe 0.21, Fitness 0.06, zero passing experiments; phát hiện `days_from_last_change(accrued_liabilities_total)`, SPY beta và các `trade_when` zero-turnover.

**GAP lớn nhất:** Lineage discontinuity. `HypothesisFormulation` ID `a6c332390ef89970`, `2026-09-09T10:35:27.942Z–10:36:26.821Z`, sinh “Short Coverage Acceleration under High Borrow Constraints” với horizon 15 ngày. Ngay sau đó `GeneratedAlphaBatch` ID `f12dc0cee0937954`, `2026-09-09T10:36:27.299Z–10:36:33.112Z`, nhận hypothesis “Asset Tangibility & Book-to-Market Disparity Arbitrage” và sinh batch balance-sheet. Đây là FACT; nguyên nhân stale state/queue/branch là HYPOTHESIS, chưa được trace chứng minh.

## 2. Bằng chứng span

| Span ID | Name/time UTC | Usage | Output evidence |
|---|---|---:|---|
| `975ae6475aae54b0` | SynthesisReflection, 10:21:57.247–10:22:02.700 | 1763/236 | Reject; Sharpe 0.21, Fitness 0.06 |
| `9a67e1c00051589f` | SynthesisReflection, 10:24:07.176–10:24:14.117 | 1944/331 | Normalization không cải thiện; beta/accounting là nhiễu |
| `62e6a6737173c2c7` | SynthesisReflection, 10:25:40.101–10:28:43.183 | 0/0 | output `null` |
| `a21a5f76a00e5876` | SynthesisReflection, 10:31:13.077–10:31:17.128 | 2358/332 | 0/7 pass; trade_when zero turnover |
| `4e416ff8afbde708` | SynthesisReflection, 10:33:13.347–10:33:25.487 | 2664/5221 | 0/8 pass; output phình to |
| `b74fd3d9a969defe` | SynthesisReflection, 10:35:20.390–10:35:27.878 | 2917/323 | 0/9 pass; Sharpe 0.21/Fitness 0.06 |
| `a6c332390ef89970` | HypothesisFormulation, 10:35:27.942–10:36:26.821 | 677/64052 | Short Coverage Acceleration; 15 ngày |
| `f12dc0cee0937954` | GeneratedAlphaBatch, 10:36:27.299–10:36:33.112 | 3884/385 | Asset Tangibility batch; 4 expressions |

System prompt reflection yêu cầu JSON `conclusion`, `confidence`, `evidence_summary`, `tags`, `next_actions`. Hypothesis prompt yêu cầu falsifiable thesis, directional mechanism, horizon, categories/keywords/proxies và phân biệt informed pressure với behavioral overreaction. Batch prompt yêu cầu chỉ JSON `GeneratedAlphaBatch`, catalog-resolved fields/operators và hypothesis fidelity.

**FACT:** Batch output gồm các expressions dựa trên working capital/cashflow, deferred tax assets, operating profit so với lease/debt và net deferred tax asset/cashflow; không có bằng chứng trong span về catalog snapshot, dependency mapping, AST/unit validation hoặc simulation trước khi chuyển tiếp.

## 3. GAP và phân loại

- **FACT/GAP:** Reflection lặp lại kết luận; span `62e6...` null; span `4e416...` output 5,221 tokens dù schema ngắn.
- **FACT/GAP:** Formulation output 64,052 tokens, không tương xứng object có schema. **HYPOTHESIS:** thiếu bounded structured-output enforcement hoặc provider serialization bất thường.
- **FACT/GAP:** Formulation → Batch đổi economic thesis. **HYPOTHESIS:** stale context hoặc branch/queue selection.
- **FACT/GAP:** Catalog-only instruction không đồng nghĩa catalog resolution đã thành công; trace chưa ghi resolution evidence.
- **FACT/GAP:** Latest evaluate span `82784474b4fa154b`, `10:35:20.050–10:35:20.371Z`, simulation `SUCCEEDED` nhưng metrics đều 0, fitness/test.fitness thiếu; verdict `REJECTED`. Không có evidence candidate đạt submission gate.

## 4. Contract đề xuất (PROPOSAL, chưa implement)

### Continuity
1. Mỗi hypothesis có immutable `hypothesis_id`, `lineage_id`, `parent_hypothesis_id`, `source_observation_id`, `research_decision_id`, `context_snapshot_hash`.
2. Formulation output đúng một object, có identity, canonical statement, rationale, direction, horizon, target categories/keywords/proxies, lineage.
3. Batch input phải echo formulation ID, hypothesis hash, lineage và context hash; mismatch tạo hard-stop `LINEAGE_MISMATCH`.
4. Batch không được đổi economic thesis nếu không tạo refinement lineage mới.

### Output/schema
1. Chỉ chấp nhận object parse đúng schema; null, extra prose, thiếu field hoặc vượt completion limit bị reject có mã lỗi.
2. Ghi schema version, prompt version, model, token usage, parse status và validation errors. Retry bounded, có idempotency key, không dùng output stale âm thầm.

### Catalog resolution
1. Resolve mọi field/operator trước generation; ghi catalog ID, category, signature/unit, availability và snapshot hash.
2. Batch output ghi dependency mapping expression → resolved catalog items. Unresolved/arity/unit lỗi tạo `CATALOG_UNRESOLVED` hoặc `AST_INVALID`, không simulate/submit.

### Diagnostic feedback
1. Feedback phải có candidate/simulation IDs, observed metrics, policy version/threshold, missing metrics, rejection codes và attribution confidence.
2. Tách fact khỏi proposal; không đưa raw expression hoặc recipe prescriptive vào diagnostic prompt.

## 5. Acceptance criteria, risks và stop conditions

1. 100% batch có cùng lineage ID và hypothesis hash với formulation; mismatch hard-stop có observation ID.
2. 100% successful LLM spans parse đúng schema; null/extra prose/overflow đều có rejection code.
3. 100% expression chuyển simulation có dependency mapping và catalog snapshot.
4. 100% rejection feedback có IDs, metric observed, threshold/policy version và code.
5. Có thể truy ngược research decision → formulation → batch → simulation qua IDs/hash.
6. Chỉ candidate pass AST/catalog/simulation/evaluation mới vào submission queue; local simulation không phải REAL submission.

**Risks:** stale context, output phình to, catalog cũ/unresolved, missing metrics và reflection prescriptive. **Stop conditions:** lineage mismatch, schema parse/null, unresolved catalog, AST/unit failure hoặc thiếu metric bắt buộc. **Rollback/containment:** quarantine candidate, bounded retry, giữ observation IDs/context hash, không submit khi external result không xác định.

**OPEN QUESTIONS:** nguồn state cấp Asset Tangibility; cơ chế provider max-token; catalog snapshot chứa fields; lý do root còn RUNNING; 64k output là provider/tool artifact hay không.

**Phân loại:** Mục 1–3 là FACT hoặc HYPOTHESIS được ghi nhãn; mục 4–5 là PROPOSAL/acceptance criteria, chưa phải behavior hiện hành.
