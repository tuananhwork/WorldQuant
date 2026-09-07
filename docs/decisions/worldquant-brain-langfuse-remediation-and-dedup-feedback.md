# Quyết định Kiến trúc: Nâng cấp Độ tin cậy Observability Langfuse và Cơ chế Phản hồi Tránh Trùng lặp Động

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-07  
**Mục tiêu:** Quyết định phương án kiến trúc nhằm giải quyết triệt để vấn đề rác dữ liệu/thiếu sót trong tầng giám sát Langfuse và phá vỡ điểm nghẽn trùng lặp 100% (Deduplication Deadlock) khiến pipeline nghiên cứu bị ngắt sớm trước khi vào mô phỏng.  
**Nguồn tham chiếu:**
- Dữ liệu trace thực tế: `90c964ca27f30dcde63bc6d4769d363a` (Session: `audit-trace-probe-01`).
- Tài liệu quy tắc: `docs/dev_rules/AI_DOCUMENT_RULES.md`.
- Đặc tả kỹ thuật: `docs/specs/worldquant-brain-langfuse-remediation-and-dedup-feedback.md`.  
**Assumption:** Hệ thống tuân thủ nguyên tắc "Docs-first" và các quy định an toàn submitting của nền tảng WorldQuant BRAIN.  
**Câu hỏi mở:** Không có. Các giải pháp đều nằm trong ranh giới kiểm soát cục bộ của runtime.  
**Người/agent tạo:** Agent 3 (Langfuse Audit & Observability Specialist)  
**Change log:** 2026-09-07 — Ban hành quyết định kiến trúc chuẩn hóa Observability và Adaptive Deduplication Feedback.

---

## 1. Bối cảnh & Vấn đề Thực tế (Evidence-Based Problem)

Trong đợt vận hành thử nghiệm kiểm toán ngày 2026-09-07 với chu trình `audit-trace-probe-01`, hệ thống đã phát hiện hai vấn đề nghiêm trọng:

1. **Quan sát từ Trace Langfuse (`90c964ca27f30dcde63bc6d4769d363a`)**:
   - Trace metadata thiếu thông tin định danh truy vết cốt lõi (`userId: None`, `release: None`, `version: None`).
   - Root Observation `worldquant:autonomous_run` có `output: null`, gây hiểu nhầm rằng chu trình bị crash hoặc treo.
   - 19 Spans/Agents (như `dedupe`, `static_validate`, `expression_agent`, `planner_agent`...) chứa `output.status: null`, gây ô nhiễm dashboard giám sát và làm giảm giá trị phân tích lỗi.
   - Thống kê token bị lệch logic: Token prompt (4033) + completion (447) = 4480, nhưng tổng token hiển thị lại là 15983 do proxy tính lũy kế hoặc gộp cache.

2. **Điểm nghẽn Trùng lặp (Deduplication Deadlock)**:
   - Toàn bộ 3 lần sinh candidate trong chu trình đều sinh ra các biểu thức mẫu quen thuộc (`ts_decay_linear(anl4_capex_std, 5)`, `ts_zscore(anl4_ebitda_std, 5)`, `group_zscore(adv20, subindustry)`).
   - Cả 3 lượt sinh đều bị node `dedupe` gán nhãn `is_duplicate: true`.
   - Vì prompt của `expression_agent` không nhận được bất kỳ phản hồi nào về việc biểu thức vừa sinh bị trùng, mô hình lặp lại chính xác các công thức cũ ở các vòng sau.
   - **Hệ quả**: Pipeline dừng ngay sau 3 lượt sinh mà không có bất kỳ candidate nào tiến vào các bước `simulation`, `evaluation`, hay `submission`.

---

## 2. Các Phương án Cân nhắc & Đánh đổi (Tradeoffs)

### Vấn đề 1: Chuẩn hóa Tracing Payload
- **Phương án 1A (Giữ nguyên mặc định, chỉ filter trên UI Langfuse)**:
  - *Ưu điểm*: Không cần sửa code tracing của backend.
  - *Nhược điểm*: Dữ liệu trong database ClickHouse/Postgres bị ô nhiễm trường null; trace root thiếu tính toàn vẹn khi audit compliance.
- **Phương án 1B (Chuẩn hóa tại tầng Tracing Adapter & LLM Client - CHỌN)**:
  - *Ưu điểm*: Đảm bảo dữ liệu gửi vào Langfuse hoàn toàn sạch; loại bỏ hoàn toàn các trường null vô nghĩa; toán học token chuẩn xác; tự động gắn release git SHA và user_id.
  - *Nhược điểm*: Phải sửa một số hàm trích xuất tóm tắt trong `tracing.py` và `llm.py`.

### Vấn đề 2: Xử lý Điểm nghẽn Deduplication
- **Phương án 2A (Chỉ tăng nhiệt độ LLM Temperature lên cố định 0.9)**:
  - *Ưu điểm*: Rất đơn giản, không cần thay đổi cấu trúc state.
  - *Nhược điểm*: Vẫn có rủi ro sinh lại biểu thức cũ; nhiệt độ cao cố định làm tăng tỷ lệ sinh biểu thức sai cú pháp (syntax error) ngay từ đầu.
- **Phương án 2B (Cơ chế Phản hồi Thích ứng: Negative Feedback Loop + Dynamic Temperature + Subspace Forcing - CHỌN)**:
  - *Ưu điểm*: 
    - Nhồi danh sách biểu thức trùng vào prompt dưới dạng cấm đoán cứng (hard negative constraint) triệt tiêu khả năng sinh lại biểu thức đã biết.
    - Nhiệt độ chỉ tăng khi có va chạm trùng lặp (bảo toàn độ chính xác cú pháp ở lần đầu).
    - Tự động ép đổi sang các trường dữ liệu và toán tử mới khi bế tắc kéo dài.
  - *Nhược điểm*: Tăng nhẹ số token prompt do danh sách blacklist được nhồi vào ngữ cảnh.

---

## 3. Quyết định Kiến trúc Chốt (Architectural Decisions)

1. **Quyết định 1: Chuẩn hóa Toàn diện Langfuse Observability**:
   - Cập nhật `LangfuseTracer.trace_run()` tự động tiêm `user_id`, `release` (Git short SHA) và `version` vào root trace attributes.
   - Cập nhật kết quả cuối cùng cho Root Observation trước khi đóng context manager.
   - Tái cấu trúc hàm `_extract_node_output_summary`: Chỉ ghi nhận trường có giá trị thực tế; nếu node hoàn thành không có status riêng thì gán `node_status: "SUCCESS"`.
   - Chuẩn hóa phép toán token tại `llm.py`: `total = prompt_tokens + completion_tokens`.

2. **Quyết định 2: Thiết lập Vòng lặp Phản hồi Tiêu cực (Negative Deduplication Feedback Loop)**:
   - Mở rộng `GraphState` lưu trữ `excluded_expressions`, `excluded_fingerprints` và `dedup_consecutive_failures`.
   - Khi `dedupe` phát hiện trùng, lập tức ghi nhận biểu thức vào danh sách cấm và cập nhật state đồ thị.
   - `expression_agent` đọc danh sách cấm và chèn vào System Prompt khối ràng buộc `STRICT NEGATIVE CONSTRAINTS`.

3. **Quyết định 3: Thang Nhiệt độ Động & Ép đổi Không gian Dữ liệu (Adaptive Diversity Escalation)**:
   - Áp dụng thang co giãn nhiệt độ tự động: Lần 1 ($0.60$) $	o$ Lần 2 ($0.75$) $	o$ Lần 3 ($0.85$) $	o$ Lần 4+ ($0.95$).
   - Nếu trùng liên tiếp $ge 2$ lần, áp dụng Subspace Forcing: cấm các data fields thuộc biểu thức trùng và ép buộc xoay vòng sang các category dữ liệu khác.

---

## 4. Tác động Kiến trúc & Hệ quả (Architectural Consequences)

- **Tích cực**:
  - Tầng Observability đạt chuẩn chất lượng dữ liệu cao (clean data), truy vết được người chạy, phiên bản git commit, và thời lượng thực tế của toàn bộ DAG.
  - Phá vỡ hoàn toàn trạng thái "treo vòng lặp" do trùng lặp biểu thức; tăng xác suất có candidate hợp lệ tiến vào bước mô phỏng lên $> 90%$.
  - Tận dụng tối đa ngân sách token nghiên cứu (không lãng phí token sinh lại các biểu thức đã tồn tại trong database).
- **Đánh đổi / Giới hạn**:
  - Prompt sinh biểu thức sẽ dài hơn khoảng 50 - 150 tokens khi có danh sách các biểu thức cấm. Đây là chi phí chấp nhận được để đổi lấy tính đa dạng và tính liên tục của luồng nghiệp vụ.

---

## 5. Kế hoạch Kiểm chứng & Rollback

- **Kiểm chứng (Verification Gate)**:
  - Chạy lại chu trình kiểm toán thực tế với run ID mới: `uv run python main.py run --run-id verify-dedup-feedback-01`.
  - Kiểm tra trace trên Langfuse API: Không còn trường null trên root và spans; có candidate vượt qua dedupe và xuất hiện span `simulation` / `screening_simulate`.
- **Điều kiện Dừng & Rollback (Stop/Rollback Condition)**:
  - Nếu việc nhồi negative prompt làm tăng tỷ lệ lỗi cú pháp AST (`static_validate`) vượt quá $50%$, dừng leo thang nhiệt độ và giới hạn trần $T le 0.80$.
  - Khôi phục nhanh bằng cách ngắt cờ `DEDUP_FEEDBACK_ENABLED=false` nếu có sự cố tương thích với prompt cũ.
