# Đặc tả data model — WorldQuant Brain Alpha Factory

**Trạng thái:** IMPLEMENTED — SQLAlchemy/Alembic projection contract
**Ngày cập nhật:** 2026-08-27
**Mục tiêu:** Định nghĩa dữ liệu domain cần lưu để restart, audit và reconcile.
**Tài liệu liên quan:** [`worldquant-brain-alpha-state-contract.md`](worldquant-brain-alpha-state-contract.md), [`worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md)
**Assumption:** PostgreSQL là source of truth production; JSON columns giữ payload versioned đã redact.
**Câu hỏi mở:** Retention/artifact store và policy dọn dữ liệu production.
**Người/agent tạo:** Codex
**Change log:** 2026-08-25 — tạo model SQLAlchemy trong `persistence/models.py`.
2026-08-27 — chốt migration deployment: Docker chạy Alembic trước API, SQLite local dùng `create_all`.

## 1. Quan hệ dữ liệu

```text
Run 1---N Iteration
Run 1---N ResearchPacket
Run 1---N Candidate 1---N Simulation
Candidate 1---N Evaluation
Candidate 1---N SubmissionOperation
Run 1---N AuditEvent
```

LangGraph checkpoint blob nằm trong checkpointer backend. Domain tables không
thay thế checkpoint; chúng lưu evidence, operation identity và báo cáo có thể
truy vấn độc lập.

## 2. Bảng và invariant

| Bảng | Khóa | Invariant bắt buộc |
|---|---|---|
| `runs` | `run_id` | Có policy version, status và state snapshot |
| `iterations` | `iteration_id` | Thuộc một run, `state_version` tăng khi update |
| `research_packets` | `packet_id` | Có source manifest, snapshot artifact refs, hash và `as_of` |
| `candidates` | `candidate_id` | `(run_id, fingerprint)` unique để loại duplicate |
| `simulations` | `simulation_id` | `operation_key` unique; reservation/kết quả và mode/status không được mơ hồ hóa |
| `evaluations` | `evaluation_id` | Gắn với policy version và scorecard/rejection reason |
| `submission_operations` | `operation_key` | Unique atomic idempotency key; unknown không tự retry |
| `audit_events` | `event_id` | Append-only, gắn run/node/event type |

## 3. Quy tắc lưu trữ

- Không lưu credential, cookie, token, password hoặc raw browser profile.
- `result_json`, `state_json`, `payload` phải là dữ liệu đã redact và có version ở tầng contract.
- Submission record được tạo `PENDING` trước external write; sau đó chỉ chuyển `IN_FLIGHT`, `SUCCEEDED`, `UNKNOWN_EXTERNAL_RESULT` hoặc `BLOCKED`.
- Simulation record được reserve `PENDING` trước external action; reservation chưa reconcile khi worker resume phải chuyển thành `UNKNOWN_EXTERNAL_RESULT`, không bấm lại.
- Mọi unique constraint phải được xử lý như một kết quả idempotent, không coi là lỗi để retry mù.
- `ExternalOperation.request_hash` của simulation là SHA-256 canonical JSON của toàn bộ `SimulationRequest` (operation key, candidate, expression và settings), kể cả khi kết quả timeout/unknown.
- `UNKNOWN_EXTERNAL_RESULT` yêu cầu reconciliation thủ công hoặc một query read-only trước quyết định tiếp theo.

## 4. Ánh xạ implementation

Model SQLAlchemy nằm tại `src/brain_research/persistence/models.py`; migration
Alembic nền nằm tại `migrations/versions/0001_initial_runtime.py`. Dockerfile
chạy `alembic upgrade head` trước Uvicorn; `initialize_database` chỉ gọi
`Base.metadata.create_all` cho SQLite local.
