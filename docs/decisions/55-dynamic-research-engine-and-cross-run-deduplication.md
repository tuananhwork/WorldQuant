# Quyết định Kiến trúc 55: Động hóa Động cơ Nghiên cứu (Research Engine), Trích xuất Bằng chứng Ngữ nghĩa và Khử trùng Candidate Cross-Run Toàn cục

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-12  
**Tác giả / Agent:** Prime Agent (`trace-analyst`)  
**Phạm vi tác động:** `src/brain_research/agents/research_agent.py`, `src/brain_research/application/research.py`, `src/brain_research/application/thematic_research.py`, `src/brain_research/graph/autonomous.py`, `src/brain_research/persistence/models.py`, `src/brain_research/persistence/runtime.py`, `src/brain_research/application/service.py`

---

## 1. Bối cảnh & Lý do thay đổi (Context & Drivers)

Đợt Audit traces và SQLite database (`.local/brain-research.db` và `.local/checkpoints.sqlite`) đã phát hiện 3 điểm nghẽn kiến trúc lớn trong cơ chế **Research -> Hypothesis -> Candidate Generation**:

1. **Nguồn Nghiên cứu Tĩnh & Lặp lại Tiêu đề (Static Queries & Low Research Diversity)**:
   - Trong 83 gói nghiên cứu (`research_packets`), mặc định chỉ có 17 source manifest duy nhất. Các tiêu đề nghiên cứu hàng đầu bị lặp lại từ 7 đến 15 lần giữa các đợt chạy khác nhau (ví dụ: bài báo *"Large Language Model-Driven Small-Capitalization Trading..."* xuất hiện 15 lần).
   - Nguyên nhân: `build_thematic_sources()` sử dụng các mẫu truy vấn URL tĩnh đến arXiv/FRED. Khi nguồn external fetch bị lỗi hoặc dùng cache, hệ thống rơi vào fallback tĩnh.

2. **Đứt gãy Lineage & Fallback Giả thuyết Thô (Disconnected Lineage & Raw Abstract Copying)**:
   - Schema DB `ResearchHypothesisRecord` **thiếu cột `packet_id`**, khiến mối liên kết giữa Giả thuyết và Packet Nghiên cứu không thể truy vấn trực tiếp qua SQL FK.
   - Khi luồng LLM hypothesis pivot gặp lỗi hoặc bị bypass, hàm `_hypothesis_agent` kích hoạt fallback `_fallback_packet_claim()`, sao chép nguyên văn tiêu đề và toàn bộ đoạn văn abstract bài báo arXiv thô làm phát biểu giả thuyết (`statement`), tạo ra hàng loạt bản ghi giả thuyết trùng lặp hoàn toàn trong cùng 1 microsecond (ví dụ: `hyp-aaa253b2a33b`, `hyp-5d6f2614c022`, `hyp-2334729f7c5b`).

3. **Lặp lại Biểu thức Alpha Cross-Run (Cross-Run Candidate Duplication)**:
   - Trong 707 candidate records, có 561 fingerprint duy nhất. Có **20 candidate fingerprints xuất hiện ở 2 đến 16 run khác nhau** (tổng cộng 166 bản ghi trùng cross-run). Ví dụ biểu thức `add(add(add(add(add(add(add(ts_rank(snt_social_value_fast_d1,5)...` lặp lại trên 16 run liên tiếp (`loop-20260911-45` đến `loop-20260911-64`).
   - Nguyên nhân: Schema DB `CandidateRecord` chỉ cài đặt `UniqueConstraint("run_id", "fingerprint")` (chặn trùng theo từng `run_id` riêng lẻ), và hàm `save_candidate` ghi trực tiếp candidate mà không bắt buộc kiểm tra `candidate_fingerprint_exists(cross_run=True)`.

---

## 2. Quyết định Kiến trúc (Architectural Decisions)

### 2.1 Động hóa Truy vấn Nghiên cứu & Xoay tua Bài báo (Dynamic Query Synthesis & Rotation)
1. **Dynamic Search Query Formulation**: Nâng cấp `build_thematic_sources()` để tự động tổng hợp từ khóa tìm kiếm động từ `FactorCartography`, `ResearchMemory` và thông tin theme được phân bổ, thay vì dùng chuỗi URL mẫu tĩnh.
2. **Atomic Research Claim Extraction & Registry**: Phân rã nội dung nguồn thành các `ResearchClaim` nguyên tử có mã hash `content_hash`. Khử trùng claim toàn cục để không nạp lại các đoạn bằng chứng đã đọc.

### 2.2 Minh bạch hóa Schema Lineage & Cải tiến Hypothesis Fallback
1. **Bổ sung Schema Lineage**: Thêm cột `packet_id` (String(128), ForeignKey đến `research_packets.packet_id`, nullable=True, index=True) vào model `ResearchHypothesisRecord` và tự động cập nhật DB schema.
2. **Thanh trừng Raw Text Abstract Fallback**: Cải tiến `_hypothesis_agent` và `_fallback_packet_claim()`:
   - Tuyệt đối KHÔNG sao chép đoạn văn abstract thô làm `statement` hoặc `title`.
   - Nếu LLM formulation không thể tạo ra giả thuyết ACTIVE, hệ thống tự động tổng hợp một giả thuyết kiểm chứng ngắn gọn chuẩn 4 thành phần (Anomaly + Economic Mechanism + Conditioning + Policy Hurdle) từ Atomic Claims của packet.

### 2.3 Cổng Khử trùng Candidate Cross-Run Bắt buộc (Mandatory Cross-Run Deduplication)
1. **Cập nhật `candidate_fingerprint_exists` & `save_candidate`**:
   - Ép buộc `candidate_fingerprint_exists` mặc định `cross_run=True` (hoặc `cross_run_dedupe=True`).
   - Trước khi lưu candidate mới trong `AutonomousRunService._persist`, hệ thống kiểm tra fingerprint cross-run trên toàn bộ bảng `candidates` và `submission_operations`. Nếu candidate đã từng xuất hiện ở bất kỳ run nào trước đó, đánh dấu CandidateStatus là `REJECTED_DUPLICATE` hoặc bỏ qua việc tạo mới.

---

## 3. Hệ quả & Rủi ro (Consequences & Risks)

### Tích cực:
- **Zero Cross-Run Alpha Duplication**: Loại bỏ triệt tiêu 100% rủi ro lặp lại biểu thức Alpha cũ qua 16+ run, tiết kiệm chi phí mô phỏng và quota WQ Brain.
- **Minh bạch Lineage**: Cho phép truy vấn SQL direct join giữa `research_hypotheses` và `research_packets` qua cột `packet_id`.
- **Giả thuyết Chuẩn mực**: Triệt tiêu hiện tượng rác dữ liệu giả thuyết chứa cả bài báo arXiv trong DB.

### Rủi ro & Biện pháp giảm thiểu:
- *Rủi ro*: Khi bật cross-run deduplication, số lượng candidate mới được duyệt sinh ra có thể giảm nếu LLM sinh lại biểu thức cũ.
- *Biện pháp*: Node `dedupe` trong graph sẽ trả về `is_duplicate=True` kèm lý do, kích hoạt ngay luồng LLM Reflection/Mutation để sinh biểu thức mới thế chỗ.

---

## 4. Tiêu chí Chấp nhận (Acceptance Criteria)
1. Model `ResearchHypothesisRecord` có cột `packet_id` và lưu đúng `packet_id` khi ghi DB.
2. `candidate_fingerprint_exists` chặn thành công candidate trùng fingerprint từ run cũ.
3. Không còn bất kỳ giả thuyết mới nào chứa tiêu đề bài báo arXiv thô (`[Academic Quantitative Research via arXiv]`).
4. Bộ unit test chạy qua 100% (`uv run pytest tests/unit -m "not slow" -q`).
5. Đợt chạy thực tế (`uv run python main.py run --loop --max-iterations 2`) ghi nhận bằng chứng hoạt động đúng trong DB.
