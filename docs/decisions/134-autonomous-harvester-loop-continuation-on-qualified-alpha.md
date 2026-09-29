# Quyết định Kiến trúc 134: Chế Độ Thu Hoạch Tự Hành Liên Tục (Autonomous Harvester Mode: Loop Continuation On Policy-Deferred Submission)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-29  
**Tác giả / Agent:** Principal Quantitative Architect & Research Engineer  
**Mục tiêu:** Chuyển đổi cơ chế dừng khi tìm thấy Alpha thành **Chế độ Thu hoạch Tự hành Liên tục (Autonomous Harvester Mode)**. Khi khóa tự động nộp bài được kích hoạt an toàn (`WQB_AUTONOMOUS_SUBMIT_ENABLED=false`), Alpha đạt chuẩn vẫn được thăng cấp (`PROMOTED`, `QUALIFIED_FOR_PROMOTION`), lưu trữ toàn vẹn số liệu vào cơ sở dữ liệu (`data/brain-research.db`) và ghi nhận thông báo `ALPHA_READY_FOR_SUBMIT`. Thay vì dừng lại ở trạng thái `BLOCKED`, hệ thống điều phối vòng lặp (`run_loop`) sẽ xem đây là một lượt thu hoạch thành công (`COMPLETED_WITHOUT_SUBMISSION`) và **tiếp tục chuyển sang Iteration tiếp theo** để khai thác thêm nhiều Alpha đạt chuẩn khác cho đến khi đạt giới hạn `max_iterations` hoặc tín hiệu dừng của người dùng. Bổ sung tiện ích CLI `harvested` trong `main.py` để truy vấn danh sách toàn bộ Alpha đã thu hoạch.  
**Nguồn tham chiếu:**
- `docs/plans/2026-09-29-autonomous-harvester-loop-continuation.md`
- `docs/decisions/133-event-field-exclusion-in-research-synthesis-and-allocation-contract.md`
- `src/brain_research/application/service.py`
- `src/brain_research/graph/nodes/decision_promotion.py`
- `src/brain_research/application/notifications.py`
**Phạm vi tác động:**
- `src/brain_research/application/service.py`
- `src/brain_research/graph/nodes/decision_promotion.py`
- `src/brain_research/graph/workflow.py`
- `main.py`
- `tests/unit/test_autonomous_harvester_loop.py`
- `tests/unit/test_service_loop.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Khi người dùng cấu hình an toàn tắt tính năng tự động nộp bài (`WQB_AUTONOMOUS_SUBMIT_ENABLED=false`):
1. **Hành vi cũ (Ngắt đột ngột):**
   - Khi hệ thống tạo ra một Alpha chất lượng cao (vượt qua kiểm định In-Sample, Optimizer, Robustness và Promotion), node `submit_preflight` phát hiện cờ an toàn tắt và trả về `status: BLOCKED (reason: POLICY_DISABLED)`.
   - Trong hàm điều phối đa chu kỳ `run_loop` (`service.py`), trạng thái `RunStatus.BLOCKED` nằm trong tập hợp ngắt vòng lặp (`break`).
   - Hậu quả: Dù người dùng yêu cầu chạy 50 iterations (`main.py run --loop --max-iterations 50`), vòng lặp lại bị ngắt ngay ở iteration đầu tiên tìm thấy Alpha đạt chuẩn. Người dùng phải liên tục chạy lại lệnh thủ công sau mỗi lần tìm thấy Alpha.
2. **Nhu cầu thực tế (Autonomous Harvester):**
   - Người vận hành muốn hệ thống đóng vai trò một "Máy gặt tự động" (Harvester): cứ tìm thấy Alpha đạt chuẩn thì tự động lưu vào kho, gắn nhãn sẵn sàng nộp (`QUALIFIED_FOR_PROMOTION`), rồi tự động chuyển sang chủ đề tiếp theo để đào tiếp. Đến cuối ngày, người vận hành chỉ cần kiểm tra kho danh sách và chọn nộp hàng loạt.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Đổi Trạng Thái Hoàn Thành An Toàn Tại `submit_preflight`
- Tại `src/brain_research/graph/nodes/decision_promotion.py` và `src/brain_research/graph/workflow.py`:
  - Khi `not current.policy.autonomous_submit_enabled`:
  - Hệ thống vẫn phát sự kiện kiểm toán `SUBMISSION_BLOCKED (reason="POLICY_DISABLED")` để lưu vết an toàn, nhưng chuyển trạng thái thực thi thành:
    ```python
    output["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
    ```
  - Trạng thái `COMPLETED_WITHOUT_SUBMISSION` phản ánh chính xác 100% bản chất kinh tế: Vòng nghiên cứu đã hoàn tất trọn vẹn và thành công, chỉ có lệnh nộp bài ra bên ngoài là được hoãn lại theo chính sách an toàn.

### 2.2. Cơ Chế Tiếp Nối Vòng Lặp Trong `service.py` (`run_loop`)
- Tại `src/brain_research/application/service.py`:
  - Khi kiểm tra trạng thái kết thúc của từng iteration:
  - Nếu `result.status == RunStatus.BLOCKED` nhưng lý do duy nhất là `POLICY_DISABLED` (hoặc nếu là `COMPLETED_WITHOUT_SUBMISSION`):
    ```python
    is_policy_submit_blocked = (
        result.status == RunStatus.BLOCKED
        and any(
            (isinstance(e, dict) and (e.get("payload", {}) or {}).get("reason") == "POLICY_DISABLED")
            or (getattr(e, "payload", {}) or {}).get("reason") == "POLICY_DISABLED"
            for e in (result.audit_events or [])
        )
    )
    if not is_policy_submit_blocked:
        break
    logger.info(
        "Autonomous Harvester: Alpha %s harvested and queued for manual approval. Continuing loop to next iteration...",
        getattr(result.candidate, "candidate_id", "unknown"),
    )
    ```
  - Nhờ đó, vòng lặp nghiên cứu sẽ không bao giờ bị đứt gãy vô lý khi tìm thấy Alpha thành công.

### 2.3. Lệnh CLI Tra Cứu Alpha Đã Thu Hoạch (`main.py harvested`)
- Bổ sung lệnh CLI trực quan:
  ```bash
  uv run python main.py harvested [--min-sharpe 1.25] [--limit 20]
  ```
  - Truy vấn trực tiếp từ SQLite DB `data/brain-research.db` toàn bộ các Alpha đạt chuẩn In-Sample (`evaluations.passed = 1`) có `alpha_id`.
  - Hiển thị đầy đủ phổ chỉ số: Sharpe, Fitness, Turnover, Returns, Drawdown, Margin, PnL.
  - Cung cấp sẵn câu lệnh 1-click để nộp: `uv run python main.py approve-submit <alpha-id>`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **An toàn tuyệt đối:** Vẫn tuân thủ nghiêm ngặt nguyên tắc `WQB_AUTONOMOUS_SUBMIT_ENABLED=false`. Không một request nộp bài nào được gửi lên WorldQuant Brain nếu không có lệnh `approve-submit` từ con người.
- **Tăng năng suất nghiên cứu:** Người dùng có thể treo máy chạy qua đêm (`--max-iterations 50`), hệ thống sẽ gom được hàng chục Alpha đạt chuẩn vào cơ sở dữ liệu thay vì dừng lại ngay ở tiếng đầu tiên.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria)

1. **Unit Test TDD (`tests/unit/test_autonomous_harvester_loop.py`):**
   - Vòng lặp `run_loop(max_iterations=3)` tiếp tục chạy đủ 3 iterations khi các iteration đạt chuẩn bị hoãn nộp bài bởi `POLICY_DISABLED`.
   - Vòng lặp vẫn dừng lập tức nếu gặp các lỗi nghiêm trọng khác (như `ALLOCATION_CONTRACT_BLOCKED`).
2. **Lệnh CLI `main.py harvested`:**
   - Trả về danh sách JSON hợp lệ các Alpha đạt chuẩn từ cơ sở dữ liệu với mã thoát `0`.
3. **Linter & Syntax Check:** `uv run ruff check src tests main.py` và `uv run python -m compileall -q src tests main.py` exit code 0.
