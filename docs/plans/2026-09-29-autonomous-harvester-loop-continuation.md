# Kế hoạch Triển khai: Chế Độ Thu Hoạch Tự Hành Liên Tục (Autonomous Harvester Mode: Loop Continuation On Policy-Deferred Submission)

**Trạng thái:** APPROVED  
**Ngày tạo:** 2026-09-29  
**Tác giả / Role:** Principal Quantitative Architect & Research Engineer  
**Mục tiêu:** Chuyển đổi cơ chế dừng khi tìm thấy Alpha thành **Chế độ Thu hoạch Tự hành Liên tục (Autonomous Harvester)**:
1. Khi `WQB_AUTONOMOUS_SUBMIT_ENABLED=false`, các Alpha đạt chuẩn (vượt qua evaluate, optimizer, robustness, promotion) được thăng cấp (`PROMOTED`, `QUALIFIED_FOR_PROMOTION`), lưu đầy đủ vào SQLite database (`data/brain-research.db`), và ghi nhận sự kiện `ALPHA_READY_FOR_SUBMIT`.
2. Thay vì gán trạng thái `BLOCKED` làm ngắt vòng lặp đa chu kỳ (`run_loop`), hệ thống coi đây là một lượt thu hoạch thành công (`COMPLETED_WITHOUT_SUBMISSION`) và **tiếp tục chuyển sang Iteration tiếp theo** để tiếp tục nghiên cứu và gom thêm nhiều Alpha khác mà không dừng lại giữa chừng.
3. Bổ sung lệnh CLI `uv run python main.py harvested` để người dùng dễ dàng truy vấn danh sách toàn bộ các Alpha đạt chuẩn đã được gom lại trong DB bất cứ lúc nào.

---

## 1. Phạm vi & Giả định (Scope & Assumptions)

- **Phạm vi tác động:**
  - `src/brain_research/graph/nodes/decision_promotion.py`: `submit_preflight`
  - `src/brain_research/graph/workflow.py`: `_submit_preflight`
  - `src/brain_research/application/service.py`: `run_loop`
  - `main.py`: subcommand `harvested`
  - `tests/unit/test_autonomous_harvester_loop.py`
  - `tests/unit/test_service_loop.py`
- **Giả định:**
  - `WQB_AUTONOMOUS_SUBMIT_ENABLED=false` vẫn là rào chắn an toàn tối cao: tuyệt đối không tự ý nộp lên sàn mà chỉ thu hoạch và lưu trữ cục bộ.
  - Vòng lặp chỉ dừng khi: đạt trần `max_iterations`, có tín hiệu khẩn cấp (`emergency-stop`), tạm dừng (`pause`), hoặc cạn kiệt quota.

---

## 2. Kế hoạch Thực hiện (TDD Red-Green-Refactor)

### Bước 1: Docs-First
- Tạo ADR 134 (`docs/decisions/134-autonomous-harvester-loop-continuation-on-qualified-alpha.md`) và cập nhật `docs/decisions/README.md`.

### Bước 2: TDD & Triển khai
- Chạy unit test `tests/unit/test_autonomous_harvester_loop.py` kiểm chứng:
  - Khi `submit_preflight` gặp `POLICY_DISABLED`, vòng lặp `run_loop` không bị ngắt mà tiếp tục chạy hết số iterations yêu cầu.
  - Khi gặp lỗi `BLOCKED` thực sự khác, vòng lặp vẫn dừng lại đúng thiết kế an toàn.
- Cập nhật `main.py` thêm lệnh `harvested`.

### Bước 3: Kiểm chứng Toàn diện
- Chạy pytest, ruff, compileall và commit sạch worktree.
