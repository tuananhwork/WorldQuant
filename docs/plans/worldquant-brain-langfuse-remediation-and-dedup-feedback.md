# Kế hoạch Triển khai: Khắc phục Langfuse Observability và Cơ chế Phản hồi Tránh Trùng lặp Động

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-07  
**Mục tiêu:** Lập kế hoạch chi tiết từng bước (theo chuẩn TDD và Docs-first) để khắc phục toàn diện các khiếm khuyết trong tầng Langfuse Observability và triển khai cơ chế Adaptive Deduplication Feedback Loop nhằm giải phóng điểm nghẽn chu trình nghiên cứu.  
**Nguồn tham chiếu:**
- Bằng chứng thực tế: Trace Langfuse `90c964ca27f30dcde63bc6d4769d363a` (Run ID: `audit-trace-probe-01`).
- Đặc tả kỹ thuật: `docs/specs/worldquant-brain-langfuse-remediation-and-dedup-feedback.md`.
- Quyết định kiến trúc: `docs/decisions/worldquant-brain-langfuse-remediation-and-dedup-feedback.md`.  
**Assumption:**
- Các thay đổi code sẽ được thực hiện ở các lượt kế tiếp sau khi tài liệu này được phê duyệt.
- Môi trường chạy kiểm thử cục bộ có interpreter `uv`, container Langfuse và proxy LLM đang hoạt động.  
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Agent 3 (Langfuse Audit & Observability Specialist)  
**Change log:** 2026-09-07 — Khởi tạo kế hoạch triển khai chi tiết 4 pha.

---

## 1. Danh mục Tác động Mã nguồn (Impacted Files & Surfaces)

| Đường dẫn tệp tin | Loại tác động | Mục tiêu thay đổi |
| :--- | :--- | :--- |
| `src/brain_research/application/tracing.py` | Modification | Tiêm `user_id`, `release` (git SHA), `version` vào trace root; cập nhật output root observation; loại bỏ `output.status: null` trên các span. |
| `src/brain_research/application/llm.py` | Modification | Chuẩn hóa phép tính token: `total = prompt_tokens + completion_tokens`. |
| `src/brain_research/graph/state.py` | Modification | Mở rộng `GraphState` thêm các trường: `excluded_expressions`, `excluded_fingerprints`, `dedup_consecutive_failures`, `dynamic_temperature`. |
| `src/brain_research/graph/autonomous.py` | Modification | Bổ sung logic tại node `dedupe` để ghi nhận biểu thức trùng vào state; điều chỉnh logic chuyển bước sang `expression_agent`. |
| `src/brain_research/application/generation.py` | Modification | Nhồi `STRICT NEGATIVE CONSTRAINTS` vào Prompt Assembly; áp dụng thang nhiệt độ co giãn động (`dynamic_temperature`); ép đổi nhóm trường khi trùng lặp nhiều lần. |
| `tests/unit/test_tracing_remediation.py` | New Test File | Kiểm thử đơn vị cho việc trích xuất metadata và payload sạch trong `tracing.py` và `llm.py`. |
| `tests/unit/test_dedup_feedback.py` | New Test File | Kiểm thử cơ chế tích lũy biểu thức trùng và ép buộc phủ định trong prompt generation. |

---

## 2. Các Pha Thực hiện Chi tiết (Phased Execution Plan)

### Pha 1: Chuẩn hóa Tầng Giám sát Langfuse Observability (Tracing & LLM Accounting)
- **Mục tiêu**: Đảm bảo 100% trace và span sinh ra đều chứa metadata chuẩn, không còn trường null rác, phép toán token chính xác.
- **Các bước thực hiện**:
  1. **Bước 1.1 (Viết Unit Test Tracing)**:
     - Tạo `tests/unit/test_tracing_remediation.py`.
     - Test case 1: Kiểm tra `trace_run` truyền đúng `user_id` và `release` (Git SHA) vào attributes.
     - Test case 2: Kiểm tra `_extract_node_output_summary` không trả về key `"status": None` khi node delta state không chứa status.
     - Test case 3: Kiểm tra `llm.py` chuẩn hóa `usage_details['total'] == prompt + completion`.
     - *Xác nhận*: Test fail đỏ (RED).
  2. **Bước 1.2 (Thực thi Tracing Remediation)**:
     - Cập nhật `tracing.py` (hàm `trace_run`, `_extract_node_output_summary`).
     - Cập nhật `llm.py` (hàm `_record_usage` và gửi `usage_details` sang Langfuse).
     - *Xác nhận*: Test pass xanh (GREEN).
- **Dependency**: Không có.
- **Tiêu chí nghiệm thu**: `uv run pytest tests/unit/test_tracing_remediation.py -q` đạt 100% pass.
- **Rollback condition**: Nếu ảnh hưởng tới giao thức gửi trace OpenTelemetry, khôi phục lại git commit trước đó của `tracing.py`.

---

### Pha 2: Mở rộng Trạng thái Đồ thị & Cơ chế Thu thập Trùng lặp (State & Dedupe Collection)
- **Mục tiêu**: Bắt giữ biểu thức trùng lặp tại node `dedupe` và lưu trữ có cấu trúc trong đồ thị LangGraph.
- **Các bước thực hiện**:
  1. **Bước 2.1 (Viết Unit Test Graph State & Dedupe)**:
     - Tạo test case trong `tests/unit/test_dedup_feedback.py`.
     - Test case: Khi node `dedupe` gặp candidate trùng lặp (`status == "DUPLICATE"`), trả về delta state chứa `excluded_expressions` được bổ sung biểu thức trùng và tăng `dedup_consecutive_failures`.
     - *Xác nhận*: Test fail đỏ (RED).
  2. **Bước 2.2 (Triển khai State & Dedupe Logic)**:
     - Thêm các trường `excluded_expressions`, `excluded_fingerprints`, `dedup_consecutive_failures` vào `GraphState` trong `src/brain_research/graph/state.py`.
     - Cập nhật node `dedupe` trong `src/brain_research/graph/autonomous.py`.
     - *Xác nhận*: Test pass xanh (GREEN).
- **Dependency**: Hoàn thành Pha 1.
- **Tiêu chí nghiệm thu**: `uv run pytest tests/unit/test_dedup_feedback.py -k test_dedupe_collects_excluded -q` pass.
- **Rollback condition**: Hoàn tác sửa đổi trong `state.py` và `autonomous.py`.

---

### Pha 3: Triển khai Vòng lặp Phản hồi Tiêu cực & Co giãn Nhiệt độ Động (Prompt Feedback & Dynamic Diversity)
- **Mục tiêu**: Nhồi ràng buộc cấm đoán vào Prompt và tăng độ ngẫu nhiên của mô hình để thoát khỏi vùng trũng trùng lặp.
- **Các bước thực hiện**:
  1. **Bước 3.1 (Viết Unit Test Prompt Negative Constraint)**:
     - Test case: Hàm sinh prompt trong `generation.py` nhận `excluded_expressions` và chèn mục `STRICT NEGATIVE CONSTRAINTS` chứa đầy đủ các biểu thức cấm.
     - Test case: Kiểm tra mức nhiệt độ tăng dần từ $0.60 	o 0.75 	o 0.85 	o 0.95$ khi số lần thất bại liên tiếp tăng.
     - *Xác nhận*: Test fail đỏ (RED).
  2. **Bước 3.2 (Triển khai Prompt Assembly & Dynamic Temperature)**:
     - Chỉnh sửa `src/brain_research/application/generation.py` / `alpha_agent.py`.
     - Triển khai logic ép đổi Subspace (Data Field Forcing) khi `dedup_consecutive_failures >= 2`.
     - *Xác nhận*: Test pass xanh (GREEN).
- **Dependency**: Hoàn thành Pha 2.
- **Tiêu chí nghiệm thu**: Toàn bộ unit tests trong `tests/unit/test_dedup_feedback.py` pass.
- **Rollback condition**: Tắt cơ chế nhồi blacklist bằng cờ cấu hình nếu LLM gặp lỗi suy diễn.

---

### Pha 4: Kiểm toán Thực tế Đầu-Cuối (End-to-End Probe & Live Trace Audit)
- **Mục tiêu**: Chạy một chu trình nghiên cứu thực tế hoàn chỉnh và audit trace trực tiếp từ Langfuse REST API để nghiệm thu.
- **Các bước thực hiện**:
  1. **Bước 4.1 (Chạy chu trình thực tế)**:
     - Lệnh CLI: `uv run python main.py run --run-id verify-dedup-feedback-01`.
  2. **Bước 4.2 (Audit Trace Langfuse)**:
     - Gọi Langfuse API kéo trace của session `verify-dedup-feedback-01`.
     - Kiểm tra các tiêu chí:
       * `userId` không null.
       * `release` mang Git short SHA thực tế.
       * Không còn bất kỳ `output.status: null` nào trên 19 spans.
       * Token math thỏa mãn $total = input + output$.
       * Có ít nhất 1 candidate vượt qua `dedupe` thành công.
       * Xuất hiện các spans downstream (`simulation` / `screening_simulate`, `evaluate`).
- **Dependency**: Hoàn thành Pha 1, 2, 3.
- **Tiêu chí nghiệm thu**: Toàn bộ tiêu chí kiểm toán đạt $100%$, không có regression trên test suite hiện hữu (`uv run pytest tests/unit -m "not slow" -q` pass).
- **Rollback / Stop condition**: Dừng thực thi nếu phát hiện vi phạm chính sách nộp bài an toàn của WorldQuant.

---

## 3. Đánh giá Rủi ro & Biện pháp Giảm thiểu (Risk Mitigation)

| Rủi ro tiềm ẩn | Mức độ | Biện pháp giảm thiểu |
| :--- | :---: | :--- |
| Danh sách biểu thức cấm quá dài làm tràn context window của LLM | Trung bình | Giới hạn chỉ đưa tối đa 10 biểu thức trùng lặp gần nhất vào prompt blacklist (`excluded_expressions[-10:]`). |
| Tăng nhiệt độ ($T ge 0.85$) làm tăng tỷ lệ lỗi cú pháp AST | Cao | Giữ nguyên AST Static Validator chặt chẽ; nếu lỗi cú pháp, LLM Reflection loop sẽ tự động sửa trước khi sang bước dedupe. |
| Xung đột kiểu dữ liệu `GraphState` với các checkpoint SQLite cũ | Thấp | Cung cấp default factory cho các trường mới trong `GraphState` (`default_factory=list`, `default=0`) để bảo toàn tương thích ngược. |
