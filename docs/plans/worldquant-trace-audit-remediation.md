# Kế hoạch khắc phục audit trace WorldQuant 8b5f92cf

- **Trạng thái:** PROPOSED
- **Ngày cập nhật:** 2026-10-02
- **Mục tiêu:** Khắc phục lỗi mất fidelity thesis, intent coverage, semantic repair/refinement và optimizer fan-out/rate-limit trong hai audit.
- **Nguồn tham chiếu:** hai audit trong docs/reports; pipeline_contracts.py; hypothesis_nodes.py; alpha_agent.py; optimizer.py.
- **Phạm vi:** Fail-closed semantic contract từ hypothesis đến expression; ngăn tự ý bỏ intent; bảo toàn economics khi repair/refine; chỉ optimize sau coverage pass và dừng sớm khi rate limited. Không ghi đè thay đổi chưa commit ngoài phạm vi.
- **Giả định:** Audit phản ánh lỗi runtime có thể kiểm tra bằng unit tests; không cho phép pivot proxy ngầm; không thực hiện live WorldQuant submission.
- **Dependencies:** Catalog metadata, canonical hypothesis card, expression gate, compiler repair và optimizer simulation adapter.
- **Acceptance criteria:** (1) Không thu hẹp required intents/fallback ngầm nếu thesis intent không map; fail rõ ràng. (2) SUPPORTED chỉ khi mọi required intent được map authoritative; expression gate chặn cả partial coverage trước simulation. (3) Syntax repair/refinement giữ nguyên semantic coverage, không che mismatch. (4) Optimizer không chạy expression semantic-fail và dừng variants còn lại khi rate limit. (5) Thiếu metric evidence được phân biệt rõ với robustness inconclusive. (6) Regression tests cùng focused lint/type checks pass.
- **Rủi ro:** Legacy hypotheses không map được sẽ bị chặn; proxy không rõ cần phê duyệt.
- **Rollback/điều kiện dừng:** Không nới fail-closed gate; dừng nếu mapping authoritative hợp lệ bị chặn hoặc public contract bị phá vỡ.
- **Câu hỏi mở:** Regression seams dự kiến FieldIntentMapper.map/ExpressionFeasibilityGate.check, hypothesis-agent boundary, alpha repair/refinement boundary và optimizer.optimize; ưu tiên seams công khai hiện có.
- **Tác giả/agent:** DeepSeek Harness
- **Change log:** 2026-10-02 — lập kế hoạch remediation từ hai audit.
