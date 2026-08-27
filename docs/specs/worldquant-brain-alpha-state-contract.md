# Đặc tả state contract — WorldQuant Brain Alpha Factory

**Trạng thái:** IMPLEMENTED — fixture và autonomous state contract
**Ngày cập nhật:** 2026-08-27
**Mục tiêu:** Định nghĩa state JSON được LangGraph checkpoint ở mỗi node.
**Tài liệu liên quan:** [`worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md), [`worldquant-brain-alpha-data-model.md`](worldquant-brain-alpha-data-model.md), [`worldquant-brain-alpha-adapter-contracts.md`](worldquant-brain-alpha-adapter-contracts.md)
**Assumption:** Checkpoint local dùng SQLite cho development/test; khi
`DATABASE_URL` là PostgreSQL, service inject PostgreSQL checkpointer. Docker
chạy Alembic migration trước khi khởi động API; SQLite local dùng
`Base.metadata.create_all`.
**Câu hỏi mở:** retention của checkpoint/artifact và policy dọn dữ liệu production.
**Người/agent tạo:** Codex
**Change log:** 2026-08-25 — tạo state contract và ánh xạ vào `src/brain_research/graph/state.py`.
2026-08-27 — đồng bộ fields, graph transitions và PostgreSQL migration/checkpointer với implementation.

## 1. Quy tắc chung

- State phải JSON-serializable và được validate tại biên node bằng Pydantic.
- `run_id`, `iteration_id`, `candidate_id`, `policy_version` và `current_node` luôn truy được trong state.
- `started_at` giữ mốc thời gian của toàn run; các external node phải kiểm tra
  `max_duration_seconds` trước khi hành động.
- `SIMULATED`, `REAL` và `UNKNOWN_EXTERNAL_RESULT` là các execution mode khác nhau.
- Timeout sau khi đã gọi browser tạo `UNKNOWN_EXTERNAL_RESULT`; không được đổi thành `FAILED` để retry tự động.
- Mọi node/external operation ghi một audit event; event không chứa credential, cookie, token hoặc password.

## 2. Trường bắt buộc và trường tùy chọn

| Trường | Kiểu | Ý nghĩa |
|---|---|---|
| `run_id` | `str` | Định danh run bền vững |
| `iteration_id` | `str` | Định danh vòng lặp |
| `started_at` | `datetime` | Mốc bắt đầu run dùng cho duration budget |
| `candidate_id` | `str` | Candidate hiện tại |
| `policy` | `PolicySnapshot` | Policy immutable của run |
| `policy_version` | `str` | Hash/version policy |
| `source_manifest` | `list[str]` | Các source artifact đã dùng |
| `prompt_model_version` | `str` | Version prompt/model |
| `prompt_hash` | `str` | SHA-256 canonical hash của system/user prompt thực tế đã gửi LLM |
| `budget_usage` | `dict[str, float]` | Cost/token/quota đã dùng |
| `candidate` | `AlphaCandidate` | Expression, fingerprint, lineage |
| `candidate_queue` | `list[AlphaCandidate]` | Candidate chờ thử tiếp trong bounded iteration |
| `experiments` | `list[CandidateExperiment]` | Projection bất biến của candidate, simulation và evaluation |
| `simulation_settings` | `dict[str, str]` | Profile region/universe/delay/instrument hiện tại |
| `catalog` | `BrainCatalog?` | Catalog field/operator đã load |
| `evaluation_policy` | `EvaluationPolicy` | Threshold và metric-set policy của run |
| `workflow_mode` | `str` | `fixture` hoặc `autonomous` |
| `research_topic` | `str` | Chủ đề dùng khi research provider cần |
| `next_candidate_queued` | `bool` | Cho biết iteration còn candidate cần validate |
| `research_packet` | `ResearchPacket?` | Evidence và leakage metadata |
| `simulation` | `SimulationResult?` | Kết quả simulation/reconciliation |
| `evaluation` | `EvaluationDecision?` | Decision theo policy |
| `submission_request` | `SubmissionRequest?` | Intent đã qua preflight |
| `submission` | `SubmissionRecord?` | Idempotency record |
| `last_external_operation` | `ExternalOperation?` | Operation có thể mơ hồ |
| `status` | `RunStatus` | Trạng thái điều khiển graph |
| `current_node` | `str` | Node cuối cùng đã ghi vào state |
| `errors` | `list[str]` | Lỗi đã redact |
| `audit_events` | `list[AuditEvent]` | Event append-only trong run |

## 3. Trạng thái chuyển tiếp chính

```text
START -> load_policy -> load_catalog -> research_agent
research_agent -> hypothesis_agent -> expression_agent
expression_agent -> static_validate -> dedupe -> browser_simulate
browser_simulate(SUCCEEDED) -> evaluate -> improve_or_queue
improve_or_queue -> submit_preflight
improve_or_queue(queued) -> static_validate
browser_simulate(UNKNOWN) -> reconcile(NEEDS_REVIEW) -> END
submit_preflight(POLICY_DISABLED/MISSING_EVIDENCE) -> BLOCKED -> END
submit_preflight(approved) -> browser_submit -> reconcile
browser_submit(SUCCEEDED) -> COMPLETED
browser_submit(UNKNOWN) -> NEEDS_REVIEW -> END
* -> persist_memory -> END
```

## 4. Acceptance invariant

1. Checkpoint sau `load_policy` đủ để worker mới resume bằng cùng `thread_id`.
2. Không có `submission_request` nếu policy submit tắt hoặc evidence thiếu.
3. Không có browser retry tự động sau `UNKNOWN_EXTERNAL_RESULT`.
4. `SubmissionRequest.operation_key` là khóa idempotency duy nhất của external write.
5. `prompt_hash` phải khớp với prompt version/model và packet/catalog context của lần generation.
6. `budget_usage` ghi token/cost provider nếu provider trả về; vượt token/cost/duration
   sẽ tạo `BUDGET_EXCEEDED` và không gọi browser.
