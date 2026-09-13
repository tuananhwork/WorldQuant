# Kế hoạch remediation routing near-pass và finalization

- **Trạng thái:** IN_PROGRESS
- **Ngày cập nhật:** 2026-09-14
- **Mục tiêu:** Bảo đảm candidate bị evaluation reject không phát ra decision `PROMOTE`, mọi `NEEDS_REVIEW`/external-unknown đều có terminal summary nhất quán, và optimizer có deadline động theo run budget trước mỗi external variant.
- **Tài liệu tham chiếu:** `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`; `src/brain_research/graph/autonomous.py`; `src/brain_research/application/tracing.py`; SQLite evidence của `run-price-momentum-live`.
- **Phạm vi:** decision routing sau evaluate/analyze; reconciliation/terminal summary cho external-unknown; bounded optimizer deadline; test contract cho `evaluation.passed`; live verification với direct API; kiểm tra bounded telemetry/finalization.
- **Ngoài phạm vi:** thay đổi ngưỡng Sharpe/Fitness, hardcode công thức alpha, bật autonomous submit, hoặc bỏ qua robustness/preflight gates.
- **Giả định:** `PROMISING_FOR_OPTIMIZATION` chưa cần thêm enum mới nếu có thể dùng decision hiện hành khác `PROMOTE` mà vẫn giữ compatibility; submit chỉ được coi là thành công khi có external alpha ID và reconciliation.
- **Phụ thuộc:** catalog/policy runtime hiện hành, direct API adapter, SQLite audit trail, local LLM proxy.
- **Acceptance criteria:**
  1. Khi `evaluation.passed=false`, `research_decision` không được phát `PROMOTE` và không được route vào optimization/submission.
  2. Near-pass được ghi bằng decision/readiness không gây hiểu nhầm là pass; failure context vẫn được forward cho recovery path.
  3. Unit test đỏ trước implementation, xanh sau implementation; targeted lint/compile pass.
  4. Live run ghi được DB evidence nhất quán cho evaluation, decision và terminal routing.
  5. `NEEDS_REVIEW`/`UNKNOWN_EXTERNAL_RESULT` ghi `graph_status`, `terminal_summary`, queue còn lại và khả năng resume nhất quán.
  6. Optimizer kiểm tra deadline trước mỗi variant; hết deadline không tạo thêm external operation và trả state bounded, không để graph bị interrupt giữa vòng.
  7. Finalization/telemetry timeout không làm mất terminal state đã persist; nếu telemetry lỗi, workflow vẫn trả result bounded.
- **Rủi ro:** thay đổi decision có thể làm giảm số lần optimizer thử near-pass; đây là chủ ý để tuân thủ safety contract, không được bù bằng threshold relaxation.
- **Bằng chứng live mới:** `run-price-momentum-routing-fixed-live` đã chặn optimizer đúng, nhưng `NEEDS_REVIEW` còn `terminal_summary=NULL`, `graph_status=FAILED`, queue length `4`.
- **Rollback/stop condition:** dừng live run trước external submit nếu lineage, evaluation, queue hoặc terminal summary mâu thuẫn; rollback riêng commit remediation nếu targeted contract test hoặc direct API smoke phát hiện route sai.
- **Handoff:** implementation sẽ chỉnh decision routing trước; một audit độc lập kiểm tra finalization và acceptance criteria sau đó.
- **Lịch sử thay đổi:**
  - 2026-09-14: tạo kế hoạch sau khi SQLite live evidence cho thấy `passed=false` nhưng `DECISION_MADE=PROMOTE`.
