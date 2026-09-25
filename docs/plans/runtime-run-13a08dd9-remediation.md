# Kế hoạch khắc phục run-13a08dd9

**Trạng thái:** PROPOSED — chưa triển khai
**Ngày cập nhật:** 2026-09-26
**Mục tiêu:** Xử lý các nguyên nhân đã xác minh từ run `run-13a08dd9-4699-4d9d-8ed5-281ee0e58fe2`, cải thiện tỷ lệ candidate hợp lệ mà không nới cổng chất lượng, và bảo đảm có provenance đủ để kiểm toán các lần chạy sau.
**Nguồn tham chiếu:** `docs/reports/audit-run-13a08dd9-end-to-end.md`; `docs/reports/audit-llm-run-13a08dd9.md`; `.local/run-13a08dd9-audit-evidence.json`; `docs/dev_rules/CLAUDE.md`; `docs/dev_rules/AI_DOCUMENT_RULES.md`; `docs/dev_rules/LLM_PROMPT_RULES.md`; `docs/dev_rules/GIT.md`.
**Assumption:** Export JSON là aggregate của run đích; report ghi 20 candidate, 0 duplicate, 20 simulation (16 succeeded), 16 evaluation (0 pass), 0 submission. Bốn artifact iteration 4–5 có WARNING unit mismatch; chưa chứng minh validator là nguyên nhân. Không giả định mọi candidate đều cùng thesis hoặc metric failures là policy bug.
**Câu hỏi mở:** Cần có raw trace/LLM call logs và run-scoped DB/checkpoint payloads như thế nào để lưu bền vững? Unit warning cụ thể nào có thể phát hiện tĩnh bằng catalog hiện hành? Iteration 6 pending là do rate limit hay stop control? Các câu hỏi này cần xác minh từ artifacts/logs, không suy đoán.
**Tác giả / Agent:** DeepSeek Harness — execution plan
**Change log:** 2026-09-26 — lập kế hoạch từ hai audit độc lập của run thật.

## Phạm vi
Chỉ xử lý (a) kiểm tra unit mismatch có bằng chứng từ response artifacts, (b) observability/provenance gaps khiến audit không thể tái dựng call/event/run state, và (c) generation/evaluation funnel sau khi có root cause trực tiếp. Không đổi công thức, không giảm tiêu chuẩn evaluation, không xóa semantic gate, không tự submit. Không tuyên bố novelty kém nếu không có source/hypothesis lineage.

## Findings đã xác minh và hợp đồng
1. **Unit warning:** 4 response artifacts ở iterations 4–5 trả warning `incompatible unit at max`; acceptance: candidate bị static gate chặn trước simulation khi cùng điều kiện unit incompatibility tái dựng được bằng catalog; mọi thay đổi có test red/green. Nếu không tái dựng được thì chỉ cải thiện phân loại/reporting, không suy rộng.
2. **Throughput/evaluation:** 16 quyết định, 0 pass; candidate có metrics thấp, ví dụ Sharpe -0.24/fitness -0.1; acceptance: giữ evaluation policy fail-closed; chỉ thay generation/validation nếu evidence/tests chứng minh root cause, không đổi thresholds nhằm đạt pass.
3. **Provenance:** aggregate export có counters nhưng không có per-call prompts/outputs hoặc audit event IDs, target domain rows/checkpoint thiếu theo hai audit; acceptance: mọi run mới có run-scoped persisted event IDs/payload references và trace LLM liên kết node/call/candidate; audit report đối chiếu được. Phân biệt summary/export với event trace.
4. **Iteration 6:** export cho thấy 4 simulation pending, metrics rỗng; acceptance: terminal status phải giữ pending/unknown, dừng retry/fanout theo rate-limit/stop policy và không đánh giá như metrics thành công. Chưa sửa trước khi xác định cause bằng raw operation state.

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