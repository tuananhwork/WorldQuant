# Kế hoạch mở rộng field contract cho Analyst Sentiment

- **Trạng thái:** IN_PROGRESS
- **Ngày cập nhật:** 2026-09-14
- **Mục tiêu:** Bảo đảm hypothesis Analyst Sentiment không bị khóa vào một
  intent `analyst_estimates` duy nhất khi allocation đã yêu cầu cả Analyst và
  News, để expression agent có thể kiểm chứng các cơ chế độc lập trong catalog
  hiện hành.
- **Nguồn tham chiếu:**
  `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`,
  `src/brain_research/graph/autonomous.py`,
  `src/brain_research/application/pipeline_contracts.py`, SQLite state của
  `run-analyst-sentiment-near-pass-optimizer-validation-live`.
- **Assumption:** Một hypothesis card có nhiều `required_intents` là contract
  AND: candidate phải cover các intent đó; vì vậy chỉ bổ sung intent khi catalog
  có mapping authoritative regular cho từng intent.
- **Câu hỏi mở:** Cần bao nhiêu intent cho từng theme ngoài Analyst Sentiment;
  remediation này chỉ xử lý evidence đã quan sát, không mở rộng toàn bộ theme
  cycle.
- **Người/agent tạo:** Codex
- **Phạm vi:** allocation-to-hypothesis intent seeding và contract tests;
  không sửa evaluation threshold, operator prescription, adapter, DB schema
  hoặc submit gate.
- **Phụ thuộc:** catalog runtime authoritative, `FieldIntentMapper`,
  `allocation_contract`, direct API live run và SQLite audit trail.
- **Acceptance criteria:**
  1. Với Analyst Sentiment và catalog live có mapping regular authoritative,
     allocation target giữ categories Analyst/News và card có cả
     `analyst_estimates` cùng `sentiment_score` (hoặc intent tương đương được
     catalog resolver xác nhận), không suy ra field name tĩnh.
  2. Nếu một intent không được catalog hỗ trợ, contract fail-closed hoặc dùng
     generalization đã được mapper chấp thuận; không silently đưa field event,
     unknown hoặc unrelated vào expression.
  3. Unit/graph tests kiểm chứng intent contract, semantic coverage và
     round-trip state; focused Ruff/compile/test pass.
  4. Live direct-API run ghi trong SQLite `required_intents`, selected fields,
     candidate field families và decision lineage; không coi field diversity tự
     nó là evaluation pass.
  5. Nếu run tạo candidate đạt evaluation/robustness/preflight, chỉ submit khi
     toàn bộ submit gate và real external reconciliation xác nhận; nếu không,
     report phải ghi rõ lý do terminal.
- **Rủi ro:** Contract AND có thể làm expression generation khó hơn hoặc tăng
  field coverage lỗi; dừng candidate trước external simulation khi map
  `UNSUPPORTED`/`PARTIAL`, và rollback riêng commit nếu live trace mất
  semantic consistency.
- **Rollback/stop condition:** revert commit implementation sau khi giữ nguyên
  report/DB evidence; không xóa audit log, không hạ threshold, không submit
  candidate chưa pass.
- **Lịch sử thay đổi:**
  - 2026-09-14 — SQLite state cho thấy Analyst/News card vẫn chỉ có
    `required_intents=["analyst_estimates"]`; 8 simulation đầu của live trace
    dùng cùng analyst-estimate family, bổ sung plan trước implementation.
  - 2026-09-14 — bounded implementation commit `6bc55cd` bổ sung intent
    `sentiment_score` khi allocation có category News và catalog resolver xác
    nhận mapping regular authoritative; independent audit đang chờ handoff.
