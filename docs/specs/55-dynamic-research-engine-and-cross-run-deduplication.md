# Đặc tả Kỹ thuật 55: Động hóa Động cơ Nghiên cứu (Research Engine), Trích xuất Bằng chứng Ngữ nghĩa và Khử trùng Candidate Cross-Run Toàn cục

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-12  
**Mục tiêu:** Cung cấp đặc tả chi tiết cho việc cải tiến hệ thống nghiên cứu, bổ sung cột `packet_id` vào DB model, tinh chỉnh fallback giả thuyết và bắt buộc khử trùng candidate cross-run toàn cục.  
**Tài liệu tham chiếu:**  
- Decision 55: [`docs/decisions/55-dynamic-research-engine-and-cross-run-deduplication.md`](../decisions/55-dynamic-research-engine-and-cross-run-deduplication.md)  
- Audit Report: `audit_traces_report.md`  
**Giả định:**  
- Cơ sở dữ liệu SQLite tại `.local/brain-research.db` hỗ trợ tự động thêm cột missing via `_auto_migrate_missing_columns`.  
- Hệ thống chạy thông qua project interpreter `uv run`.  
**Câu hỏi mở:** Không.  
**Tác giả / Agent:** Prime Agent (`trace-analyst`)  

---

## 1. Phạm vi & Mục tiêu (Scope & Objectives)

### Phạm vi bao phủ:
1. **Schema & Model Persistence**:
   - Bổ sung cột `packet_id: Mapped[str | None] = mapped_column(ForeignKey("research_packets.packet_id"), nullable=True, index=True)` vào `ResearchHypothesisRecord` trong `src/brain_research/persistence/models.py`.
   - Cập nhật `save_hypothesis` trong `src/brain_research/persistence/runtime.py` để nhận và lưu `packet_id`.
   - Đảm bảo `AutonomousRunService._persist` truyền `packet_id` khi tạo và lưu `ResearchHypothesis`.

2. **Khử trùng Candidate Cross-Run (Cross-Run Deduplication)**:
   - Cập nhật `candidate_fingerprint_exists` trong `runtime.py` để luôn bật `cross_run=True` mặc định khi không chỉ định.
   - Thêm kiểm tra `candidate_fingerprint_exists` trong `save_candidate` và `AutonomousRunService._persist` để không bao giờ cho phép một Candidate bị lặp fingerprint từ run cũ lọt vào bảng `candidates` dưới dạng bản ghi tĩnh độc lập.

3. **Thanh trừng Abstract Fallback Thô trong Hypothesis**:
   - Cập nhật `_fallback_packet_claim()` và `_hypothesis_agent` trong `src/brain_research/graph/autonomous.py`.
   - Không cho phép copy đoạn văn abstract thô (ví dụ: `[Academic Quantitative Research via arXiv] - Paper 1: ...`) làm `statement` hoặc `title` của giả thuyết.
   - Tự động trích xuất ngắn gọn phát biểu bất thường và cơ chế kinh tế từ Atomic Claims của Research Packet.

4. **Động hóa Truy vấn Nghiên cứu (Dynamic Research Queries)**:
   - Cập nhật `build_thematic_sources` trong `src/brain_research/application/thematic_research.py` để bổ sung tham số xoay tua từ khóa theo `iteration_index` và hạt giống ngẫu nhiên deterministically, tránh trả về cùng 1 bộ URL arXiv tĩnh trên mọi lượt chạy.

---

## 2. Chi tiết Hợp đồng Kỹ thuật (Contracts & Interfaces)

### 2.1 Schema Migration (`src/brain_research/persistence/models.py`)
```python
class ResearchHypothesisRecord(Base):
    __tablename__ = "research_hypotheses"

    hypothesis_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.run_id"), nullable=False, index=True
    )
    packet_id: Mapped[str | None] = mapped_column(
        ForeignKey("research_packets.packet_id"), nullable=True, index=True
    )
    goal_id: Mapped[str | None] = mapped_column(String(128))
    title: Mapped[str] = mapped_column(String(256), default="")
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    rationale: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
```

### 2.2 Domain State Repository (`src/brain_research/persistence/runtime.py`)
```python
def save_hypothesis(
    self,
    *,
    run_id: str,
    hypothesis_id: str,
    packet_id: str | None = None,
    goal_id: str | None = None,
    title: str = "",
    statement: str = "",
    status: str = "EXPLORATION_ONLY",
    rationale: str = "",
    tags: list[str] | None = None,
) -> None:
    ...
```

### 2.3 Hypothesis Fallback Sanitizer (`src/brain_research/graph/autonomous.py`)
```python
def _sanitize_fallback_hypothesis_statement(claim_text: str) -> tuple[str, str]:
    """Extract clean title and statement without raw paper abstracts or headers."""
    ...
```

---

## 3. Tiêu chí Bác bỏ & Chấp nhận (Acceptance Criteria)

1. **DB Column Migration**: Cột `packet_id` xuất hiện trong bảng `research_hypotheses` tại `.local/brain-research.db` và lưu đúng `packet_id` khi chạy workflow.
2. **Cross-Run Candidate Deduplication**: Khi một candidate có fingerprint đã tồn tại trong DB từ bất kỳ run nào trước đó, `candidate_fingerprint_exists(cross_run=True)` trả về `True`, và node `dedupe` trong graph chặn candidate đó không cho mô phỏng lại.
3. **No Verbatim Paper Abstract**: Không có bản ghi giả thuyết mới nào chứa văn bản `[Academic Quantitative Research via arXiv]` hoặc copy nguyên đoạn abstract bài báo làm phát biểu giả thuyết.
4. **Test Suite Verification**: Tất cả các unit test cũ và mới đều vượt qua (`uv run pytest tests/unit -m "not slow" -q`).
5. **Live Evidence**: Chạy thành công đợt chạy thực tế (`uv run python main.py run --loop --max-iterations 2`) và kiểm tra DB thu được bằng chứng đạt chuẩn.

---

## 4. Nhật ký Thay đổi (Change Log)
- **2026-09-12**: Tạo đặc tả kỹ thuật 55 cho việc cải tiến Research Engine và Cross-run Candidate Deduplication.
