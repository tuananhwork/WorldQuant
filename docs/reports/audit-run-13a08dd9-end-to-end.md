# Báo cáo kiểm toán end-to-end run-13a08dd9

**Trạng thái:** FINAL — evidence-limited
**Ngày cập nhật:** 2026-09-26
**Mục tiêu:** Kiểm toán luồng Research → Hypothesis → Generate → Validate → Simulate → Evaluate → Submit → Synthesis của run-13a08dd9-4699-4d9d-8ed5-281ee0e58fe2; không chỉnh sửa mã nguồn.
**Nguồn tham chiếu:** docs/dev_rules/CLAUDE.md; docs/dev_rules/AI_DOCUMENT_RULES.md; docs/dev_rules/GIT.md; main.py; src/brain_research/graph/nodes/persistence_nodes.py; .local/run-13a08dd9-audit-evidence.json; .local/brain-research.db; .local/checkpoints.sqlite; .local/notifications.jsonl; data/** simulation artifacts.
**Giả định:** JSON export là report đã export cho target run; artifacts có request key target run là response của operation tương ứng.
**Câu hỏi mở:** Không có stderr/trace thô, research packets/hypothesis lineage, full audit payload, final checkpoint hoặc DB snapshot trước run; provenance nghiên cứu và nguyên nhân 429 chưa xác minh độc lập.
**Tác giả / Agent:** Auditor 1
**Change log:** 2026-09-26 — tạo báo cáo audit theo persisted export, DB và operation artifacts.

## Phạm vi và cách làm
Đã đọc đầy đủ docs/dev_rules/CLAUDE.md, AI_DOCUMENT_RULES.md và GIT.md trước audit. Không sửa source, không chạy lại workflow. Run command được cung cấp là `uv run python main.py run --loop --max-iterations 1000`, kết thúc exit 0 sau emergency stop. Thu thập CLI report/status/queue, SQLite, artifacts có run key và graph routing.

## Kết quả đã xác minh
Export `.local/run-13a08dd9-audit-evidence.json` (export command exit 0 theo thông tin nhận được) ghi đúng run ID, status BLOCKED, 6 iterations, 20 candidates, 0 duplicates, 76 audit events, 20 simulations attempted/16 succeeded, 16 evaluation decisions/0 passed, 0 submission attempts/0 succeeded; prompt tokens 49,580, completion tokens 2,949, tổng 52,529. Runtime/export ghi iteration 6 simulation còn pending trong bối cảnh 429 backoff và emergency stop; raw stderr không có nên 429 không được xác minh độc lập.

CLI report, status, queue đều exit 0. Report cho thấy nhiều evaluation rejection do fitness/Sharpe thresholds và WQ checks; queue có STATIC_VALID/PENDING. 16 response files target-run-key được tìm thấy ở data/** cho iterations 1–5; một số response WARNING báo unit mismatch ở max(abs(cap),1).

DB có 7 submission_operations SUCCEEDED nhưng operation keys thuộc các run khác, timestamps đều trước run mục tiêu; target report nói 0 submit attempts/successes. Không coi các record cũ là output run này. Query domain DB cho target không trả run-scoped rows (Auditor 2 xác nhận 0 rows ở tám domain tables); checkpoint DB cũng không có thread khớp target. `.local/notifications.jsonl` có MEMORY_PERSISTED/BLOCKED. Do đó export report tồn tại nhưng full durable run trace/payload không đối chiếu được; notification không chứng minh synthesis content đầy đủ đã commit.

## Findings — evidence → issue → root cause → impact → recommended fix

### F1 — Novelty/tính độc lập nghiên cứu mỗi iteration chưa chứng minh được
**Evidence:** 6 iterations, 20 candidates, 0 exact duplicates. Trong artifacts iterations 1–5, nhiều expression lặp các trường EPS, cashflow/accounting, beta/correlation; riêng iteration 2 có bốn expression cùng cặp earnings_per_share_minimum và cashflow_efficiency_rank_derivative, khác chủ yếu group/aggregation. Không có research packets, source manifests, hypothesis lineage hoặc prompt/context trace trong DB/checkpoint đã kiểm tra.
**Issue:** Exact fingerprint uniqueness không chứng minh semantic/economic novelty; không thể kết luận mỗi iteration có research độc lập hoặc chỉ biến thể cùng thesis. Đây là thiếu bằng chứng, không phải khẳng định generator chắc chắn lặp.
**Root cause:** Run-scoped provenance artifacts không khả dụng trong các store đã kiểm tra.
**Impact:** Không thể đánh giá exploration quality hoặc gọi 20 candidates là 20 ý tưởng độc lập.
**Recommended fix:** Lưu packet, source URI/hash/as-of, hypothesis ID/parent, intent/factor family, lineage, prompt/context hash mỗi iteration; đo semantic novelty riêng exact dedupe.

### F2 — Unit mismatch được external simulator trả WARNING
**Evidence:** Bốn response artifacts iterations 4–5 báo incompatible unit tại max; expected Unit[CSPrice:1,CSShare:1], found Unit[]. Report tổng simulations 20/16 succeeded.
**Issue:** Ít nhất một số formula tới simulator mới lộ mismatch, tiêu hao request và không thành công.
**Root cause:** Artifact chứng minh lỗi unit formula, không định vị được static validator/catalog là nguyên nhân.
**Impact:** 4/20 attempts không succeeded; giảm throughput.
**Recommended fix:** Xem xét unit-aware preflight và regression tests; external WARNING/error phải phân loại non-success, không đánh giá như authoritative metrics.

### F3 — Evaluation chặn Submit
**Evidence:** 16 evaluation decisions, 0 passed; submissions 0 attempts/0 succeeded. Rejection reasons gồm fitness/Sharpe thresholds và WQ checks.
**Issue:** Không candidate nào mở được submit gate trong run này.
**Root cause:** Scorecards không đạt policy; không có chứng cứ evaluator hoặc policy sai.
**Impact:** Không có submission của target run; 7 SUCCEEDED local records thuộc run khác.
**Recommended fix:** Giữ gate fail-closed, nghiên cứu chất lượng/policy riêng, không nới threshold để ép pass; chỉ ghi nhận submit khi có operation đúng run và external confirmation.

### F4 — Export không đối chiếu được với run-scoped persistence
**Evidence:** Export có summary target; DB query target rows rỗng (Auditor 2 xác nhận tám domain tables), checkpoints không có thread target; chỉ notification MEMORY_PERSISTED/BLOCKED còn thấy. `src/brain_research/graph/nodes/persistence_nodes.py:266-281` định nghĩa BLOCKED terminal sau analyze; `:284-310` route terminal sang persist_memory; `:372` fallback persist_memory.
**Issue:** Không thể tái dựng node transitions, emergency-stop timing hoặc synthesis payload; notification đơn lẻ không chứng minh payload commit.
**Root cause:** Chưa xác định; có thể nguồn export khác, retention/pruning, hoặc persistence divergence—không đủ chứng cứ để phân biệt.
**Impact:** Audit trail không đầy đủ cho root-cause/run reconstruction.
**Recommended fix:** Gắn report với store provenance, reconcile terminal reports với run/audit rows, archive checkpoint/synthesis payload và ghi rõ retention/tombstone.

## Giai đoạn end-to-end
| Giai đoạn | Kết luận evidence-based |
|---|---|
| Research → Hypothesis | Packet/source/hypothesis lineage không còn; novelty mỗi iteration chưa xác minh. |
| Generate → Validate | 20 candidates, 0 exact dup; không có full node trace để xác nhận từng gate. |
| Simulate | 20 attempts, 16 succeeded; còn 16 response artifacts iterations 1–5, unit warnings; iteration 6 pending theo export/runtime hint. |
| Evaluate | 16 decisions, 0 pass; một số candidate pending/static-valid trong queue. |
| Submit | Target 0 attempt/0 success; 7 DB successes cũ thuộc run khác. |
| Synthesis | Notification MEMORY_PERSISTED/BLOCKED; payload và DB commit không xác minh được. |

## Lệnh và exit codes
| Lệnh/thao tác | Exit | Kết quả |
|---|---:|---|
| `uv run python main.py report --run-id run-13a08dd9-4699-4d9d-8ed5-281ee0e58fe2` | 0 | 6 iterations, 20 candidates, 0 dup, 76 audit events; 16 eval/0 pass; BLOCKED |
| `uv run python main.py status` | 0 | status inventory |
| `uv run python main.py queue --run-id ...` | 0 | evaluated và pending candidates |
| Export `.local/run-13a08dd9-audit-evidence.json` | 0 theo thông tin cung cấp | aggregates, token counts |
| SQLite/DB target run, submissions | 0 | target rows rỗng; 7 succeeded thuộc run khác |
| checkpoint lookup / artifact scan | 0 | 0 matching thread; 16 response files |
| Hai truy vấn đầu với quoting sai | 1 mỗi truy vấn | cú pháp lỗi; truy vấn sửa sau đó exit 0 |
| Run gốc | 0 theo thông tin cung cấp | hoàn tất sau emergency stop; không chạy lại |

## Kết luận và hạn chế
Persisted export ghi 6 iterations, 20 candidates, 0 duplicates, 76 audit events, 20 simulation attempts/16 success, 16 evaluations/0 pass, 0 submissions và BLOCKED. Run-scoped DB rows/checkpoint thiếu theo kiểm tra độc lập; do đó không khẳng định full durable trace, synthesis payload, hay novelty nghiên cứu từng iteration. 429/backoff là runtime telemetry được cung cấp nhưng stderr raw không có để xác minh. Không có implementation/source edits trong audit này.
