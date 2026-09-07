# KẾ HOẠCH TỔNG THỂ NÂNG CẤP HỆ THỐNG WORLDQUANT BRAIN RESEARCH
## Hợp nhất Lean Research, Prompt Debiasing và Langfuse Observability & Adaptive Deduplication

**Trạng thái:** SẴN SÀNG TRIỂN KHAI (READY FOR IMPLEMENTATION)  
**Ngày cập nhật:** 2026-09-07  
**Tác giả / Điều phối:** Parent Orchestrator Agent (hợp nhất từ Agent 1, Agent 2, Agent 3)  
**Tài liệu tham chiếu:**
- `docs/specs/worldquant-brain-lean-research-and-hypothesis-pipeline.md`
- `docs/decisions/worldquant-brain-lean-research-and-hypothesis-pipeline.md`
- `docs/plans/worldquant-brain-lean-research-and-hypothesis-pipeline.md`
- `docs/specs/worldquant-brain-prompt-debiasing-and-english-standardization.md`
- `docs/decisions/worldquant-brain-prompt-debiasing-and-english-standardization.md`
- `docs/plans/worldquant-brain-prompt-debiasing-and-english-standardization.md`
- `docs/specs/worldquant-brain-langfuse-remediation-and-dedup-feedback.md`
- `docs/decisions/worldquant-brain-langfuse-remediation-and-dedup-feedback.md`
- `docs/plans/worldquant-brain-langfuse-remediation-and-dedup-feedback.md`

---

## 1. MỤC TIÊU & BỐI CẢNH TỔNG THỂ

Dựa trên kết quả kiểm toán thực tế độc lập từ 3 subagent và phân tích trace vận hành `90c964ca27f30dcde63bc6d4769d363a`, hệ thống đang gặp 3 điểm nghẽn mang tính hệ thống:
1. **Khâu Research**: Cố gắng bóc tách công thức toán từ paper học thuật và giải mã nhị phân PDF thô sinh chuỗi rác; nút thắt timeout 3.0s khiến tỷ lệ drop kết nối rất cao; dữ liệu đưa vào prompt bị cắt xén còn tiêu đề cụt hoặc text bản quyền.
2. **Khâu LLM Prompt**: Lẫn lộn tiếng Việt trong ngữ cảnh tiếng Anh gây code-switching và lỗi JSON; định kiến cưỡng bức Alternative data; cấm đoán cảm tính `close-open`; magic constants mâu thuẫn trực tiếp với System Prompt; hardcode 89 trường tĩnh.
3. **Khâu Observability & Deduplication**: Langfuse trace bị khuyết thiếu metadata gốc, 19 spans bị `output.status: null`, lệch phép tính token; nghiêm trọng nhất là 100% candidate bị dedupe trùng lặp khiến chu trình dừng lại trước khi vào bước mô phỏng (Simulation).

Kế hoạch này thiết lập lộ trình triển khai kỹ thuật đồng bộ qua 4 pha chặt chẽ theo phương pháp **TDD (Red - Green - Refactor)**, đảm bảo không có rủi ro hồi quy và đưa chu trình nghiên cứu tự động tiến thẳng vào pha simulation thực tế.

---

## 2. NGUYÊN TẮC THIẾT KẾ & GIẢ THIẾT

1. **Ranh giới Ngôn ngữ Rõ ràng (Language Boundary Separation)**:
   - 100% tiếng Anh cho toàn bộ tầng tương tác với LLM (Prompt, Context, Feedback, JSON Schema, Reflection).
   - Bảo toàn tiếng Việt độc quyền cho tầng Human-Facing (Dashboard UI, PRD, Specs, Plans, CLI user messages).
2. **Phân định Trách nhiệm (Separation of Concerns)**:
   - Paper nghiên cứu chỉ cung cấp **Cơ chế Kinh tế & Anomaly (WHY)**.
   - LLM kết hợp Catalog 4,367 trường của WorldQuant BRAIN đảm nhận sinh **Công thức FASTEXPR (HOW)**.
3. **Phản hồi Tiêu cực Khép kín (Closed-Loop Negative Feedback)**:
   - Khi phát hiện trùng lặp AST, không ngắt luồng mà đưa trực tiếp biểu thức bị trùng vào Negative Constraints của prompt, kết hợp co giãn nhiệt độ động để ép mô hình sáng tạo.
4. **Không Hardcode, Hoàn toàn Hướng Chính sách (Policy-Driven)**:
   - Mọi ngưỡng số (Sharpe, Turnover, Fitness) và tập trường dữ liệu đều được tiêm động từ cấu hình và Catalog thời gian thực.

---

## 3. LỘ TRÌNH TRIỂN KHAI ĐỒNG BỘ 4 PHA

### PHA 1: NỀN TẢNG GIÁM SÁT & CẤU HÌNH HỆ THỐNG
*Mục tiêu: Đảm bảo tầng quan sát Langfuse và cấu hình mạng hoạt động chuẩn xác trước khi can thiệp logic.*
- **Nhiệm vụ 1.1 (Langfuse Root Metadata & Summary Fix)**:
  - Cập nhật `src/brain_research/application/tracing.py`: tiêm `user_id`, `release` (git SHA), `version`.
  - Sửa hàm `_extract_node_output_summary`: xóa bỏ `status: null`, fallback về `status: "COMPLETED"`.
  - Cập nhật `output` cho root observation `worldquant:autonomous_run` trước khi đóng context.
- **Nhiệm vụ 1.2 (Chuẩn hóa Token Accounting)**:
  - Cập nhật `src/brain_research/application/llm.py`: chuẩn hóa `total_tokens = prompt_tokens + completion_tokens` tránh lệch số học do proxy trả token lũy kế.
- **Nhiệm vụ 1.3 (Gỡ bỏ Timeout Bottleneck & Chuẩn hóa Allowlist)**:
  - Sửa `src/brain_research/application/research.py:63`: thay `min(3.0, ...)` bằng `self.settings.source_timeout_seconds`.
  - Đồng bộ `.env` và `config.py` cho `RESEARCH_ALLOWED_HOSTS`, loại bỏ các host bị chặn vĩnh viễn (SSRN) khỏi luồng tự động mặc định.
- **Kiểm thử Pha 1**: `uv run pytest tests/unit/test_tracing_remediation.py tests/unit/test_research_config.py -q`.

---

### PHA 2: CHUYỂN DỊCH LEAN RESEARCH & HYPOTHESIS CONTRACT
*Mục tiêu: Loại bỏ hoàn toàn việc bóc tách công thức từ PDF; chỉ ingest giả thuyết kinh tế chuẩn xác.*
- **Nhiệm vụ 2.1 (SourceCollector Chặn PDF & Làm sạch Fetch)**:
  - Cập nhật `src/brain_research/application/research.py`: từ chối các URL chứa `.pdf` hoặc `application/pdf`, ngăn chặn giải mã nhị phân thô sinh rác.
- **Nhiệm vụ 2.2 (Thematic Research & arXiv HTTPS Ingest)**:
  - Sửa `src/brain_research/application/thematic_research.py`: chuyển endpoint arXiv sang `https://export.arxiv.org`.
  - Xóa bỏ regex tìm hàm FASTEXPR trên text tác giả; thay bằng extractor trích xuất 4 trường kinh tế: `anomaly_name`, `economic_mechanism`, `expected_direction`, `horizon`.
- **Nhiệm vụ 2.3 (Chuẩn hóa Research Packet Contract)**:
  - Cập nhật `src/brain_research/domain/research.py`: định nghĩa cấu trúc `ResearchHypothesisPayload` tinh gọn (~200 từ), bàn giao sạch cho khâu biên dịch ngữ cảnh.
- **Kiểm thử Pha 2**: `uv run pytest tests/unit/test_thematic_research.py tests/unit/test_source_collector.py -q`.

---

### PHA 3: CHUẨN HÓA LLM PROMPT (ENGLISH-ONLY, DEBIASING & DYNAMIC POLICY)
*Mục tiêu: Chấm dứt hiện tượng phân rã ngữ cảnh, xóa sạch bias và hardcoding trong khâu sinh biểu thức.*
- **Nhiệm vụ 3.1 (Chuẩn hóa 100% English & Khử Code-Switching)**:
  - Sửa `src/brain_research/application/generation.py`: xóa bỏ 100% các câu tiếng Việt tại dòng 1186–1242 và 1352–1408 trong `_build_prior_feedback`, thay bằng thông điệp kỹ thuật tiếng Anh chuẩn.
- **Nhiệm vụ 3.2 (Khử Positive & Negative Bias)**:
  - Cập nhật `src/brain_research/application/context_compiler.py:578`: đổi mandate cưỡng bức Alternative data thành exploration guidance gợi mở.
  - Cập nhật `generation.py:1638`: xóa lệnh cấm `close-open` và cấm lặp operator; dọn dẹp câu lặp 241 ký tự tại dòng 1642 & 1648.
  - Cập nhật `generation.py:1052`: nâng ngưỡng cảnh báo bão hòa Theme lên `count >= 5` và `fail_rate >= 0.80`.
- **Nhiệm vụ 3.3 (Dynamic Policy Injection & Dynamic Catalog Selection)**:
  - Tiêm đối tượng `EvaluationPolicy` vào hàm feedback, thay thế toàn bộ magic constants (`0.70`, `0.01`, `1.25`, `1.0`).
  - Xóa bỏ mảng tĩnh 89 trường `CORE_PROMPT_FIELDS`; tích hợp động cơ BM25 Semantic Retrieval kết hợp Group Classification từ Catalog thực tế.
- **Kiểm thử Pha 3**: `uv run pytest tests/unit/test_prompt_english_only.py tests/unit/test_dynamic_policy_prompt.py -q`.

---

### PHA 4: CƠ CHẾ PHẢN HỒI THOÁT TRÙNG (ADAPTIVE DEDUP) & KIỂM CHỨNG ĐẦU-CUỐI
*Mục tiêu: Đảm bảo không bao giờ bị nghẽn luồng do trùng lặp; chu trình chạy thực tế tiến thẳng vào simulation.*
- **Nhiệm vụ 4.1 (Mở rộng GraphState & Thu thập Negative Expressions)**:
  - Cập nhật `src/brain_research/graph/state.py`: bổ sung `excluded_expressions`, `dedup_consecutive_failures`, `dynamic_temperature`.
  - Cập nhật node `dedupe` trong `autonomous.py`: khi phát hiện trùng lặp, đẩy biểu thức vào danh sách cấm và tăng biến đếm thất bại.
- **Nhiệm vụ 4.2 (Negative Constraint Injection & Dynamic Temperature Scaling)**:
  - Nhồi danh sách `excluded_expressions` vào Prompt của `expression_agent`: *"STRICT: DO NOT generate duplicate expressions: [...]"*.
  - Tăng nhiệt độ động từ 0.60 lên 0.75 -> 0.85 -> 0.95 khi gặp trùng liên tiếp; ép đổi nhóm trường dữ liệu (Subspace Forcing) khi trùng $ge 2$ lần.
- **Nhiệm vụ 4.3 (Vận hành Kiểm chứng Đầu-Cuối & Audit Live Trace)**:
  - Thực thi: `uv run python main.py run --run-id verify-remediation-master-01`.
  - Query Langfuse API xác nhận: 0 spans bị null status, metadata đầy đủ, candidate vượt qua dedupe và các spans `simulation` / `evaluate` được kích hoạt thành công.
- **Kiểm thử Pha 4**: `uv run pytest tests/unit/test_dedup_feedback.py tests/integration/ -q`.

---

## 4. MA TRẬN RỦI RO & PHƯƠNG ÁN GIẢM THIỂU

| Mã | Rủi ro Tiềm ẩn | Mức độ | Phương án Giảm thiểu Chủ động |
| :--- | :--- | :--- | :--- |
| **R-1** | LLM sinh ra biểu thức quá phức tạp khi bỏ cấm operator | Trung bình | Đã có `StaticAstValidator` và `max_depth_guard` kiểm soát chặt chẽ ở tầng AST parser. |
| **R-2** | Semantic Retrieval trả về các trường thiếu dữ liệu lịch sử | Thấp | Kết hợp filter `is_active=True` và kiểm tra `coverage_pct` trong catalog metadata. |
| **R-3** | Nhiệt độ tăng cao ($T=0.95$) sinh biểu thức lỗi cú pháp | Trung bình | Đã có cơ chế retry và repair của `expression_agent` kết hợp kiểm tra compile trước khi nộp. |
| **R-4** | Tăng thời gian chờ mạng khi gỡ timeout 3.0s | Thấp | Cấu hình `source_timeout_seconds = 15.0` (hợp lý cho API học thuật, không quá dài). |

---

## 5. TIÊU CHÍ NGHIỆM THU TỔNG THỂ (ACCEPTANCE CRITERIA)

- [ ] **AC-1 (Zero Vietnamese in LLM Context)**: 100% prompt gửi tới LLM không chứa bất kỳ ký tự tiếng Việt nào (kiểm chứng bằng unit test regex tiếng Việt trên toàn bộ payload log).
- [ ] **AC-2 (Zero Garbage in Research Packet)**: `formula_patterns` không chứa byte rác nhị phân; `empirical_claim` chứa cơ chế kinh tế rõ ràng, không bị cắt xén tiêu đề hay chứa text bản quyền của web.
- [ ] **AC-3 (Dynamic Policy Feedback)**: Các thông báo vi phạm Sharpe, Turnover, Fitness phản ánh đúng 100% các con số cấu hình trong `Settings`.
- [ ] **AC-4 (Complete Langfuse Observability)**: Trace có `user_id`, `release` SHA hợp lệ; 0 observation bị `output.status: null`; phép cộng `prompt_tokens + completion_tokens == total_tokens`.
- [ ] **AC-5 (Unblocked Pipeline into Simulation)**: Khi chạy `uv run python main.py run`, pipeline không bị dừng chết ở `dedupe` mà kích hoạt thành công các node `screening_simulate` / `browser_simulate` đối với ít nhất 1 candidate hợp lệ.

---

## 6. KỊCH BẢN ROLLBACK AN TOÀN

Nếu trong quá trình triển khai bất kỳ pha nào làm phát sinh lỗi hồi quy nghiêm trọng:
1. **Lệnh Rollback Tức thì**:
   ```bash
   git restore src/ tests/ .env
   git clean -fd tests/unit/test_tracing_remediation.py tests/unit/test_dedup_feedback.py
   ```
2. **Khôi phục Checkpoint DB**:
   Xóa file cơ sở dữ liệu thử nghiệm cục bộ `.local/brain-research.db` và khôi phục từ snapshot sạch.
3. **Kích hoạt Circuit Breaker**:
   ```bash
   uv run python main.py emergency-stop
   ```
