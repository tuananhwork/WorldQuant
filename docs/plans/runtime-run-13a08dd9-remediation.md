# Kế hoạch khắc phục các run d53f8cac và 13a08dd9

**Trạng thái:** PROPOSED — chưa triển khai
**Ngày cập nhật:** 2026-09-25
**Mục tiêu:** Khắc phục root causes có thể sửa được từ các run `run-d53f8cac-62eb-4baf-bb66-cffe7361fe6f` và `run-13a08dd9-4699-4d9d-8ed5-281ee0e58fe2`, cải thiện hiệu quả candidate mà không nới cổng chất lượng và tăng provenance kiểm toán.
**Nguồn tham chiếu:** `docs/reports/audit-run-13a08dd9-end-to-end.md`; `docs/reports/audit-llm-run-13a08dd9.md`; `.local/run-13a08dd9-audit-evidence.json`; `docs/dev_rules/CLAUDE.md`; `docs/dev_rules/AI_DOCUMENT_RULES.md`; `docs/dev_rules/LLM_PROMPT_RULES.md`; `docs/dev_rules/GIT.md`.
**Assumption:** Export JSON là aggregate của run đích; report ghi 20 candidate, 0 duplicate, 20 simulation (16 succeeded), 16 evaluation (0 pass), 0 submission. Bốn artifact iteration 4–5 có WARNING unit mismatch; chưa chứng minh validator là nguyên nhân. Không giả định mọi candidate đều cùng thesis hoặc metric failures là policy bug.
**Câu hỏi mở:** Cần có raw trace/LLM call logs và run-scoped DB/checkpoint payloads như thế nào để lưu bền vững? Unit warning cụ thể nào có thể phát hiện tĩnh bằng catalog hiện hành? Iteration 6 pending là do rate limit hay stop control? Các câu hỏi này cần xác minh từ artifacts/logs, không suy đoán.
**Tác giả / Agent:** DeepSeek Harness — execution plan
**Change log:** 2026-09-26 — lập kế hoạch từ hai audit độc lập của run thật.

## Phạm vi
Ưu tiên defect schema của hypothesis batch/pivot, bỏ prompt archetype priming, hạn chế formula-pattern data chạm generation boundary, và chặn lãng phí do 429/timeout/auth churn bằng cơ chế retry có giới hạn. Bổ sung provenance raw/event/call nếu thiết kế được bảo vệ dữ liệu. Chỉ sửa queue-claim overwrite hoặc novelty logic sau khi test/trace tái dựng được hành vi. Không sửa metric policy/threshold, không bypass submit gate, không tự submit.

## Findings đã xác minh và hợp đồng
1. **Pivot response schema:** [1msrc/brain_research/graph/nodes/hypothesis_nodes.py:1345-1371[0m prompt yêu cầu `ResearchHypothesisBatch` nhưng fallback retries xác thực `HypothesisFormulation` đơn. Pivot path cũng có mismatch tại `:932-956`. Runtime stderr lượt sau có hai lỗi validation batch sau sáu retries; đây là runtime evidence, còn mismatch source được đọc trực tiếp. Acceptance: prompt, response_model và retry contract đồng nhất; có test batch/single/fallback.
2. **Prompt archetype priming:** báo cáo LLM ghi prompt buộc ghép structural quality anchors với catalysts/dual-force. Acceptance: prompt generic, không định sẵn công thức/archetype; kiểm thử tuân thủ `LLM_PROMPT_RULES.md`.
3. **Research diversity/provenance:** DB có 19 packet/hypothesis trong 23 iterations, mọi packet manifest dùng `synthetic://llm-research/...`; hypotheses lặp nhiều cụm quality/ROIC/margin + beta/correlation. Acceptance: không đánh đồng số packet với nghiên cứu độc lập; lưu source provenance và đo semantic diversity bằng evidence. Không suy đoán synthetic manifest là fabricated evidence ngoài fact manifest.
4. **Queue claims overwrite risk:** audited code path `hypothesis_nodes.py:274-299` có thể thay packet claims bằng synthetic rationale claim; nhánh target-run chưa được xác nhận. Acceptance: giữ source claims và phân loại rationale synthetic riêng; yêu cầu test/reproduction hoặc exact-run event trước patch.
5. **Evaluation funnel:** run mới 71 decisions, 0 pass; rejection counts 70 fitness failures, 70 Sharpe failures, 41 concentrated weight, 39 sub-universe Sharpe. Acceptance: không thay thresholds; chỉ sửa generation/validation khi test và root-cause evidence chứng minh.
6. **Rate limit/timeout/auth:** stderr có nhiều HTTP 429/backoff, ít nhất một simulation deadline timeout, nhiều 401 renewal attempts; run FAILED ở iteration 23. Acceptance: bounded retries/concurrency, honor stop/quota/auth, classify rate-limit terminally; không bypass hoặc retry vô hạn.
7. **Missing per-call provenance:** exact export có aggregate counters nhưng không có raw LLM input/output; audit không tìm thấy local trace JSON khớp ID. Acceptance: run mới persist node/call/event identifiers, redacted input/output references, model/version/retries/usage và candidate lineage.
8. **Submission:** run report ghi 0 submit attempts; 71 decisions đều failed. Acceptance: không mở submit gate để đạt số; chỉ tính ba mới sau API confirmation OS.

## Dependencies và kế hoạch
- Bước 1 — trích xuất/hash các 4 artifact WARNING từ `data/**`, xác định biểu thức và catalog metadata, viết regression tests fail trước thay code. Dependency: artifact availability; acceptance: reproducible test fixture và cùng unit semantics. Stop nếu response artifact không chứa expression/canonical inputs cần thiết.
- Bước 2 — thiết kế persistence/observability contract docs-first riêng nếu cần schema change; delegate agent riêng cho run/audit persistence, chỉ sau khi schema/migration/retention design có review. Acceptance: run ID, iteration/node/event/call IDs, redacted input/output refs, timestamps/status/usage, candidate lineage; không lưu secrets.
- Bước 3 — delegate implementation độc lập, scope không chồng: agent A unit compatibility preflight (`application/`/`domain/` + tests); agent B run-scoped audit/trace persistence (`persistence/`, tracing + migrations/tests). Không sửa `manager.py`/`pipeline_contracts.py` đang có user changes nếu không có diff baseline và explicit scope.
- Bước 4 — tests tập trung, full lint/type checks; independent audit fresh-context so plan/findings/diff/security. Acceptance: mọi check pass và no unresolved severe finding.
- Bước 5 — commit chỉ file/lines do task này tạo hoặc sửa, Conventional Commit; không stage existing dirty/unrelated files.
- Bước 6 — xác minh `emergency-stop`/pause/quota/rate-limit readiness trước khi rerun; chỉ chạy exact command sau khi stop control được owner/operator cleared. Thu run report + raw stderr + hashed trace/DB snapshot. Delegate đúng hai auditor mới. Acceptance runtime target: 3 alpha mới, platform-confirmed OS submissions; candidate/iteration evidence; audits không có critical issue.

## Rủi ro
- Unit metadata thiếu/unknown: chặn quá mức hoặc bỏ sót; giữ fail-closed semantics theo catalog contract, classify unknown rõ.
- Observability có thể ghi PII/credentials/prompts nhạy cảm; redact trước persistence, không lưu auth/session material.
- API rate limits hoặc external quotas có thể khiến run không hoàn tất; không retry vô hạn hoặc bypass.
- Hệ quả metric yếu không đồng nghĩa evaluator sai; không hạ standards.
- Workspace có nhiều thay đổi chưa commit trước task; không gom chúng vào commit.

## Stop/rollback conditions
- Dừng nếu emergency stop đang active, run policy chưa được approve, rate limits còn áp, API trả ambiguous/unknown external result, hoặc quota/auth chưa đủ. Không tự clear stop/approve policy.
- Revert riêng commit remediation nếu regression test, semantic gate, or privacy check fails; giữ lại logs/evidence đã redact.
- Không tiếp tục rerun cho tới khi report/export/log persistence được chứng minh và operator cho phép stop control clearance.

## Acceptance criteria tổng thể
- Mỗi issue code-level có exact runtime artifact, reproducing regression test, minimal patch và independent review.
- Evaluation thresholds unchanged.
- New run has full trace/run-scoped DB/audit evidence, no unsupported inference, and exactly three new successful WQ Brain OS submissions verified through authoritative API/platform.
- Không báo hoàn tất khi chỉ có run exit 0, simulated alpha, local submission row hoặc unit test evidence.