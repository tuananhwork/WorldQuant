# Kế hoạch Triển khai 55: Động hóa Động cơ Nghiên cứu (Research Engine), Trích xuất Bằng chứng Ngữ nghĩa và Khử trùng Candidate Cross-Run Toàn cục

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-12  
**Mục tiêu:** Cung cấp các bước triển khai Red-Green-Refactor chi tiết và bằng chứng nghiệm thu từ lượt chạy thật cho việc nâng cấp Research Engine và Cross-Run Deduplication.  
**Tài liệu tham chiếu:**  
- Decision 55: [`docs/decisions/55-dynamic-research-engine-and-cross-run-deduplication.md`](../decisions/55-dynamic-research-engine-and-cross-run-deduplication.md)  
- Spec 55: [`docs/specs/55-dynamic-research-engine-and-cross-run-deduplication.md`](../specs/55-dynamic-research-engine-and-cross-run-deduplication.md)  
- Audit Report: `audit_traces_report.md`  
**Giả định:** Đã thực hiện Docs-first trước khi sửa code ứng dụng.  
**Tác giả / Agent:** Prime Agent (`trace-analyst`)  

---

## 1. Các Pha Triển khai (Execution Phases)

### Pha 1: Viết Unit Test Phòng Vệ (TDD - Phase Red)
- Viết unit test mới trong `tests/unit/test_research_and_dedup_enhancements.py`:
  1. Test `ResearchHypothesisRecord` có cột `packet_id` và hàm `save_hypothesis` lưu đúng `packet_id`.
  2. Test `candidate_fingerprint_exists` trả về `True` khi fingerprint tồn tại ở run khác và `cross_run=True`.
  3. Test `_sanitize_fallback_hypothesis_statement` lọc bỏ văn bản abstract bài báo arXiv thô.
  4. Test `build_thematic_sources` trả về danh sách URL xoay tua động theo `iteration_index`.
- Chạy test và xác nhận thất bại (Phase Red): `uv run pytest tests/unit/test_research_and_dedup_enhancements.py -q`.

### Pha 2: Triển khai Code Ứng dụng (TDD - Phase Green)
- **Bước 2.1**: Cập nhật `src/brain_research/persistence/models.py`: Thêm cột `packet_id` vào `ResearchHypothesisRecord`.
- **Bước 2.2**: Cập nhật `src/brain_research/persistence/runtime.py`:
  - Cập nhật `save_hypothesis` để nhận và lưu `packet_id`.
  - Cập nhật `candidate_fingerprint_exists` mặc định `cross_run=True`.
  - Cập nhật `save_candidate` và `AutonomousRunService._persist` để truyền `packet_id` và kiểm tra cross-run deduplication trước khi lưu.
- **Bước 2.3**: Cập nhật `src/brain_research/graph/autonomous.py`:
  - Thêm bộ lọc `_sanitize_fallback_hypothesis_statement` để loại bỏ đoạn văn abstract bài báo thô khỏi phát biểu giả thuyết.
  - Đảm bảo `_hypothesis_agent` xây dựng giả thuyết sạch có 4 thành phần kinh tế khi fallback.
- **Bước 2.4**: Cập nhật `src/brain_research/application/thematic_research.py`:
  - Động hóa câu truy vấn và xoay tua bài báo theo `iteration_index`.
- Chạy lại unit test và xác nhận tất cả vượt qua (Phase Green): `uv run pytest tests/unit/test_research_and_dedup_enhancements.py -q`.

### Pha 3: Tối ưu & Kiểm tra Tương thích (Phase Refactor & Checks)
- Chạy toàn bộ unit test suite: `uv run pytest tests/unit -m "not slow" -q`.
- Kiểm tra lint ruff: `uv run ruff check src tests main.py`.
- Kiểm tra type mypy: `uv run mypy src/brain_research main.py`.

### Pha 4: Thực thi Lượt chạy Thật & Trích xuất Bằng chứng (E2E Verification)
- Chạy lệnh thực thi thật: `uv run python main.py run --loop --max-iterations 2`.
- Truy vấn `.local/brain-research.db` để lấy bằng chứng thực tế:
  - Xác nhận các bản ghi trong `research_hypotheses` có cột `packet_id` lưu giá trị hợp lệ.
  - Xác nhận không có bản ghi candidate mới nào bị trùng fingerprint cross-run.
  - Xác nhận không có giả thuyết mới nào chứa văn bản abstract bài báo arXiv thô.

---

## 2. Kế hoạch Hoàn tất & Kiểm tra Hoàn thành (Goal Completion Audit)
Chỉ đánh dấu hoàn thành mục tiêu (`await goal.complete()`) khi:
1. Đã có đủ các file docs (`decisions`, `specs`, `plans`).
2. Code đã được triển khai và vượt qua toàn bộ unit tests, ruff check, mypy.
3. Đã chạy thử nghiệm thực tế và có bằng chứng trích xuất từ `.local/brain-research.db`.
