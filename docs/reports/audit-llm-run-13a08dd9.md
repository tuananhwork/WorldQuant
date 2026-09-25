# Báo cáo kiểm toán LLM run-13a08dd9

**Trạng thái:** DRAFT — đã xác minh runtime summary; chi tiết trace per-call còn thiếu
**Ngày cập nhật:** 2026-09-25
**Mục tiêu:** Đối chiếu chứng cứ thực thi LLM của run-13a08dd9-4699-4d9d-8ed5-281ee0e58fe2, tập trung research → hypothesis → generation; không suy diễn thay cho trace không có.
**Nguồn tham chiếu:** docs/dev_rules/CLAUDE.md; AI_DOCUMENT_RULES.md; LLM_PROMPT_RULES.md; GIT.md; .local/notifications.jsonl; .local/brain-research.db; .local/checkpoints.sqlite; src/brain_research/graph/nodes/{research_nodes.py,hypothesis_nodes.py,persistence_nodes.py}
**Assumption:** Workspace đang là cùng bản dữ liệu local gắn với run id; không giả định artifact các run trước thuộc run này.
**Câu hỏi mở:** Trace per-call đầy đủ, danh sách audit events có event_id và stderr gốc của run đích có thể được cung cấp thêm không? Bản export summary đã có; raw trace vẫn không có.
**Người/agent tạo:** Auditor 2
**Change log:** 2026-09-25 — bổ sung exact-run export; xác nhận counts/runtime, giữ giới hạn audit per-call.

## Phạm vi và phương pháp

Đã đọc bốn rule bắt buộc. Kiểm tra exact id trên .local/, notifications, SQLite brain-research.db và checkpoint.sqlite, cùng source liên quan. Không sửa source. Rule đối chiếu: LLM_PROMPT_RULES.md:20-34,38-51,55-81; AI_DOCUMENT_RULES.md:36-40,75-84.

## Kết luận về khả năng xác minh

**FACT — target run:** `.local/notifications.jsonl:66` ghi MEMORY_PERSISTED, run id chính xác, candidate `candidate-pkt-2dee898bde82-fb-1-b4a4e9`, thời điểm 2026-09-25T06:38:14.644455+00:00, status BLOCKED. Exact summary `.local/run-13a08dd9-audit-evidence.json:2447` cũng ghi BLOCKED. Parent evidence ghi command exit 0 sau emergency stop; notification/export summary không tự ghi exit code. 429 có parent-reported evidence, chưa có stderr raw.

**FACT — raw persistence gap:** Trước khi export `.local/run-13a08dd9-audit-evidence.json` xuất hiện, truy vấn run id trong `.local/brain-research.db` trả 0 rows ở tám bảng kiểm tra và không có trace_<id>.json. Exact target export hiện xác nhận run-level status/counters, nhưng không kèm các rows đầy đủ/payload audit/LLM call records. `.local/checkpoints.sqlite` cũng chưa cung cấp trace payload có thể đối chiếu.

Có thể xác minh run counters và operational outcome từ exact export. Vẫn không thể audit từng LLM node/call hoặc tái dựng input-output để kiểm tra completeness/relevance/conflict/loss/overwrite/truncation/staleness/redundancy và downstream meaning. Không gán trace run khác cho target.

**FACT — authoritative export:** `.local/run-13a08dd9-audit-evidence.json` is the exact-run export. It records run_id at line 819, created_at line 19, updated_at line 2453, status line 2447, policy_version line 818. Counts: candidates 20 (18), duplicates 0 (20), iterations 6 (817), audit_events 76 (2); simulations attempted 20/succeeded 16 (2442–2445); evaluations 16, passed 0 (813–815); submissions attempted/succeeded 0 (2448–2452). Budget lines 3–16: prompt tokens 49,580, completion 2,949, total 52,529, supported 6, prompt fields 120, estimated prompt tokens 22,241.7, compatibility score 0.9625. User-provided counts are therefore verified against this target-run export. It is an aggregate, not a full trace or audit-event list: it contains no per-call prompt/response or individual audit-event identifiers.

**Operational reality:** 16 of 20 simulations succeeded; none of the 16 evaluation decisions passed; four iteration-6 simulations remain PENDING with empty metrics (JSON lines 2373–2439). `.local/notifications.jsonl:66` records MEMORY_PERSISTED/BLOCKED for candidate `candidate-pkt-2dee898bde82-fb-1-b4a4e9` at 06:38:14Z. Parent-supplied execution evidence says command exit 0 after emergency stop and 429 backoff; the JSON summary/notification do not themselves contain exit code/stderr, so these are attributed to the parent’s exact-run evidence. Submission attempts and successes are zero. Seven earlier SUCCEEDED submission records predate this run; they are not outcomes of this run.

**Persisted evaluation evidence:** Candidate `candidate-pkt-d7b590cb7243-1-a58386` has simulation_id `run-13a08dd9-4699-4d9d-8ed5-281ee0e58fe2:iteration-1:simulation:candidate-pkt-d7b590cb7243-1-a58386` (lines 915–916), status SUCCEEDED, execution_mode REAL, Sharpe -0.24, fitness -0.1; rejection reasons include threshold fitness/Sharpe and concentrated-weight checks (lines 24–34, 35–69). All 16 evaluation decisions passed=false (813–815). Run status BLOCKED: operational process returned exit 0, but this is not alpha success or submission.

## Finding 3 — Generation context lineage cannot be validated from aggregate export (MEDIUM)

- **Evidence:** Export budget_usage includes `llm_event_fields_excluded_count=996`, `llm_prompt_fields_count=120`, fallback pool 256, fallback selected 8, required-field preservation 2, incompatible required intent fields 0, supported 6, regular-input-only 6, compatibility score 0.9625 (lines 3–16). Export contains run-level aggregates and simulation results, not per-call inputs/outputs, research packet/hypothesis records, audit IDs, or token/context mapping.
- **Issue:** Counters show filtering/fallback but cannot establish which research claims, hypothesis intents, catalog fields or memory items each call received, or whether relevant/conflicting/stale items were dropped, reordered, truncated, overwritten, repeated, or preserved into generated candidates. Excluded=996 is not itself proof of harmful loss; incompatible required intent fields=0 is favorable but does not prove faithful output use.
- **Root cause:** Available export is summarized; target raw trace/event payloads are absent.
- **Impact:** The requested research→hypothesis→generation semantic lineage audit and downstream meaning preservation remain unresolved even though run totals are verified.
- **Recommended fix:** Retain/export redacted call input/output with node/call/audit IDs, source packet/hypothesis IDs and hashes, selected/excluded field names and reasons, fallback selection, truncation limits, model/version, retries and candidate lineage. Compare semantic intents with exact downstream outputs; never infer from aggregate counters.

## Finding 1 — Thiếu trace per-call/audit event payloads để tái dựng quyết định (BLOCKER)

- **Bằng chứng:** notifications.jsonl:66 và exact-run summary `.local/run-13a08dd9-audit-evidence.json` cung cấp status/counters; summary không liệt kê audit event IDs/LLM call IDs hay raw node payloads. Truy vấn SQLite trước đó trả 0 rows theo run id; không có trace id-specific.
- **Vấn đề:** Summary đủ xác định run BLOCKED và counts, nhưng không đủ giải thích nguyên nhân chi tiết hay chất lượng truyền ngữ nghĩa giữa LLM nodes; 429/emergency-stop context bổ sung là parent-supplied, không nằm trong summary.
- **Nguyên nhân gốc:** Snapshot DB và trace của run không có trong workspace hoặc không được persist/export.
- **Tác động:** Run-level metrics đã xác minh; vẫn không kết luận đáng tin về context quality, bias, downstream preservation/use, chính xác 429 attempts hoặc raw stderr.
- **Khuyến nghị:** Bổ sung export bất biến trace/calls (IDs, input/output, timestamps, usage, model, retries/status), từng audit_event payload/ID, stderr/run log và hash snapshot; redact dữ liệu nhạy cảm. Không dùng trace run khác thay thế.

## Finding 2 — Prompt generation có chỉ dẫn công thức/archetype cứng trong trace ngoài run (không quy kết target)

- **Bằng chứng đối chứng, KHÔNG phải run đích:** .local/audit/trace_d6c50f2b/full_trace.json:616,620 chứa chỉ dẫn công thức/topology, target metric và quy tắc lựa chọn trường 2–3. Trace này có id d6c50f2b; không có bằng chứng gắn với run đích.
- **Vấn đề:** Nếu prompt tương tự xuất hiện ở target thì có nguy cơ vi phạm generic/no prescriptive recipes, dynamic threshold/catalog theo LLM_PROMPT_RULES.md:38-51,55-81. Không thể quy kết khi thiếu target trace.
- **Nguyên nhân gốc:** Chưa rõ đối với target. Trace khác chỉ chứng minh prompt pattern ở run riêng.
- **Tác động:** Cảnh báo cần kiểm tra, không khẳng định ảnh hưởng target.
- **Khuyến nghị:** Khi có trace target, so từng message với prompt rules, xác định source và phiên bản code đúng thời điểm chạy.

## Source paths cần đối chiếu khi bổ sung trace

- src/brain_research/graph/nodes/research_nodes.py — _research_agent (line 55), _research_manager (line 151).
- src/brain_research/graph/nodes/hypothesis_nodes.py — _hypothesis_agent (line 157), intent feasibility (line 113).
- src/brain_research/graph/nodes/persistence_nodes.py — routing (lines 52, 284, 420), _persist_memory (line 568).

Đây là vị trí cần đối chiếu, không đủ để gán diễn biến/call cho target run. Reports hoặc traces khác là evidence riêng.

## Kiểm chứng runtime hints

| Hint | Kết quả kiểm chứng độc lập |
|---|---|
| candidates=20, iterations=6, audit_events=76 | Đã xác minh từ exact export lines 2, 18, 817 |
| prompt tokens=49,580; completion=2,949; supported=6 | Đã xác minh từ budget_usage lines 11, 13, 15; đây là tổng hợp, chưa có per-call breakdown |
| stderr 429 | Parent reports verified 429 backoff; exact summary contains no stderr/raw retry records |
| exit 0 sau emergency stop | Parent reports command exit 0 after emergency stop; summary/notification do not include process exit code |
| cuối run BLOCKED ở persist_memory | Summary status BLOCKED + notification MEMORY_PERSISTED/BLOCKED xác nhận một phần; JSON không chứa payload/event ID để định danh node code-path |

## Tiêu chí hoàn tất audit

Run-level facts đã đối chiếu với exact export. Để hoàn tất requested LLM-node audit vẫn cần raw trace/LLM-call payloads và audit event list có identifiers; map call qua research, hypothesis, generation; so input/output, nguồn/hash nghiên cứu, catalog/policy thực dùng; đo truncation/retry/token usage và đối chiếu 429; lập bảng event IDs cùng code path/version. Hiện tại không suy diễn từ aggregate counters.
