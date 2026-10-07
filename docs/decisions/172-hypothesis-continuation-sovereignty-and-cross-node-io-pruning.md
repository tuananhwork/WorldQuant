# Quyết định Kiến trúc 172: Khôi Phục Chủ Quyền Duy Trì Giả Thuyết (Hypothesis Continuation Sovereignty) Và Tinh Giản Toàn Diện Input/Output Các Node LLM

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-06  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:**  
1. Khôi phục chủ quyền duy trì giả thuyết cho LLM Strategist (`CONTINUE_HYPOTHESIS`), triệt tiêu bẫy cưỡng bức chuyển đề tài sớm (`SUB_THRESHOLD_SHARPE_PIVOT_NEW_HYPOTHESIS`) sau đúng 1 lần thử; đồng thời sửa lỗi gán cứng `target_horizon_days = 1` làm tước đoạt các trường dữ liệu dòng tiền cốt lõi.  
2. Cắt bỏ hoàn toàn các trường văn tự thừa thãi (Dead Narrative Fields) trong `LLMResearchIdea` (`falsification_criteria`) và `CandidateBatchDisposition` (`rationale`).  
3. Hợp nhất sự trùng lặp văn tự tam giác (`statement`, `rationale`, `mechanism`) và loại bỏ mảng nhân bản `target_field_descriptions` trong `HypothesisFormulation`.  
4. Làm sạch ngữ cảnh prompt trong `GeneratedAlphaBatch`, loại bỏ xung đột giữa các trường được khuyến nghị (`recommended_intents`) và danh sách trường được phép sử dụng (`allowed_fields`).  

**Nguồn tham chiếu:**  
- Báo cáo Kiểm toán Thực nghiệm: `docs/reports/2026-10-06-audit-llm-nodes-io-and-trace-56c5bfc4.md`  
- Langfuse Trace ID: `56c5bfc4ec521dee05de1e668a591a1f`  
- Quyết định liên quan: `docs/decisions/169-output-schema-leaning-and-dead-narrative-pruning.md`, `docs/decisions/156-systemic-architecture-reform-context-compression-and-state-continuity.md`  
- Quy tắc phát triển: `docs/dev_rules/LLM_PROMPT_RULES.md`, `docs/dev_rules/AI_DOCUMENT_RULES.md`, `docs/dev_rules/CLAUDE.md`  

**Phạm vi tác động:** `domain/manager.py`, `application/manager.py`, `graph/nodes/decision_nodes.py`, `application/research_synthesis.py`, `domain/models.py`, `application/generation/generator.py`, `tests/unit/`.  

---

## 1. Bối cảnh & Bằng chứng Thực Tế (Context & Empirical Evidence)

Qua kiểm toán độc lập trên trace thực nghiệm `56c5bfc4ec521dee05de1e668a591a1f` và mã nguồn hệ thống:

### 1.1. Chuỗi Lỗi "Bức Tử" Đề Tài Sau Đúng 1 Lần Thử
1. **Lỗi Gán Cứng Horizon (`domain/manager.py:101`):** Lớp `ResearchAllocationContract` đặt mặc định `target_horizon_days: int = 1`. Khi một cơ hội nghiên cứu về dòng tiền và lợi nhuận được phân bổ, giá trị 1 ngày này bị nạp vào hợp đồng sinh biểu thức.
2. **Bộ Lọc Tần Số Đói Dữ Liệu (`generator.py:335-348`):** Nhận `target_horizon_days <= 15`, bộ lọc `is_field_incompatible_with_short_horizon` tự động loại bỏ các trường kế toán cơ bản (`cashflow_op`, `assets`, `sales`) với lý do sai lệch là `unresolved_catalog_field`.
3. **Mô Phỏng Sụp Đổ:** LLM Modeler buộc phải dùng trường dự báo cổ tức `anl4_..._div_mean`, dẫn đến Alpha mô phỏng (ID: `kqg0o03O`) sụp đổ với **Sharpe -0.95, Fitness -0.52**, vi phạm `LOW_SUB_UNIVERSE_SHARPE`.
4. **LLM Strategist Bị Phủ Quyết (`decision_nodes.py:1270-1275`):** LLM Strategist phát hiện chính xác lỗi lệch primitive do trường cổ tức và chỉ thị `CONTINUE_HYPOTHESIS` để tiếp tục thử nghiệm với trường dòng tiền. Tuy nhiên, code Python kiểm tra `curr_sharpe < 0.70 and peak_sharpe < 0.70`, lập tức ép buộc chuyển sang `NEW_HYPOTHESIS`, hủy hoại toàn bộ đề tài nghiên cứu chỉ sau đúng 1 ứng viên.

### 1.2. Lãng Phí Token Đầu Ra Tại `LLMResearchIdea` và `HypothesisFormulation`
1. **`llm:LLMResearchIdea` (Output/Input: 4.62x - 5.52x):** Yêu cầu sinh `falsification_criteria` dài hàng trăm token, nhưng mã nguồn downstream (`research_synthesis.py:739-765`) **hoàn toàn không đọc trường này** vì node sau tự sinh lại từ đầu.
2. **`HypothesisFormulation` (Output: 5,041 chars):** Bắt LLM viết lại 3 lần cùng một luận điểm kinh tế qua 3 trường `statement`, `rationale`, và `mechanism`; đồng thời bắt sinh hai mảng danh sách miêu tả trường trùng lặp `target_data_descriptions` và `target_field_descriptions`.
3. **`CandidateBatchDisposition`:** Bắt LLM viết `rationale` cho từng candidate trong batch nhưng downstream code tại `decision_nodes.py` chỉ đọc `candidate_id` và `disposition`.

### 1.3. Xung Đột Prompt Trong `GeneratedAlphaBatch`
- Khối `RECOMMENDED INTENT GUIDANCE` dài 3,559 ký tự đưa ra các trường gợi ý (`operating_income`, `ebitda`) mâu thuẫn với danh sách `allowed_fields` do các trường này đã bị tước bỏ bởi bộ lọc short horizon, tạo ra sự bối rối ngữ cảnh (Contextual Confusion) cho mô hình.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### Trụ cột 1: Khôi Phục Chủ Quyền Duy Trì Giả Thuyết (Continuation Sovereignty)
1. **Đồng bộ hóa Target Horizon:**
   - Trong `domain/manager.py`, thay đổi default `target_horizon_days: int = 20` (thay vì 1).
   - Trong `application/manager.py`, trích xuất `target_horizon_days` trực tiếp từ `packet.horizon.value` hoặc `hypothesis.holding_horizon_days`.
2. **Bảo vệ Quyết định `CONTINUE_HYPOTHESIS` Của Strategist:**
   - Trong `decision_nodes.py:1270-1275`, chỉ kích hoạt rule cắt cưỡng bức `SUB_THRESHOLD_SHARPE_PIVOT_NEW_HYPOTHESIS` khi đề tài đã trải qua **ít nhất 2 lần thử nghiệm** (`hypothesis_experiment_count >= 2`).
   - Nếu ở lần thử nghiệm đầu tiên (`experiment_count == 1`) mà LLM Strategist đưa ra chẩn đoán và chọn `CONTINUE_HYPOTHESIS`, hệ thống bắt buộc phải tôn trọng quyết định này để cho phép Modeler sửa sai trường dữ liệu.

### Trụ cột 2: Cắt Bỏ Dead Narrative Trong `LLMResearchIdea` & `CandidateBatchDisposition`
1. **Trong `LLMResearchIdea` (`research_synthesis.py`):**
   - Loại bỏ trường thừa `falsification_criteria: list[str]`.
   - Giới hạn trần ký tự `economic_rationale` (max_length=512) và `market_mechanism` (max_length=256).
2. **Trong `CandidateBatchDisposition` (`domain/models.py`):**
   - Loại bỏ trường `rationale: str`, chỉ giữ lại `candidate_id: str` và `disposition: CandidateDispositionType`.

### Trụ cột 3: Tinh Giản Schema `HypothesisFormulation`
1. **Trong `HypothesisFormulation` (`domain/models.py`):**
   - Loại bỏ trường duplicate `target_field_descriptions: list[str]` (chỉ giữ duy nhất `target_data_descriptions`).
   - Cho phép `rationale` và `mechanism` có giá trị mặc định là chuỗi rỗng (`default=""`), không bắt LLM phải lặp lại nội dung đã có trong `statement`.

### Trụ cột 4: Khử Xung Đột & Làm Sạch Context Trong `GeneratedAlphaBatch`
1. **Đồng bộ hóa Intent Guidance (`generator.py`):**
   - Lọc bỏ các dòng gợi ý trong `RECOMMENDED INTENT GUIDANCE` nếu trường đích không nằm trong tập `allowed_context_fields`.
2. **Nén danh sách Grouping Fields:**
   - Không in lặp lại danh sách trường grouping quá dài trong User Prompt nếu các trường này đã được liệt kê trong Allowed Catalog Fields.

---

## 3. Tiêu chí Nghiệm thu & Lộ trình (Acceptance Criteria)

1. **AC-1:** Một đề tài nghiên cứu mới khi gặp thất bại ở candidate đầu tiên với chẩn đoán lệch primitive và Strategist chọn `CONTINUE_HYPOTHESIS` sẽ tiếp tục được thử nghiệm ít nhất vòng thứ 2 thay vì bị chuyển `NEW_HYPOTHESIS` ngay lập tức.
2. **AC-2:** Tỷ lệ Output/Input tokens của `llm:LLMResearchIdea` giảm từ >4.5x xuống $< 1.5x$.
3. **AC-3:** Output JSON của `llm:ResearchHypothesisBatch` giảm ít nhất 40% dung lượng (từ ~5,000 chars xuống $< 3,000 chars).
4. **AC-4:** Không còn hiện tượng các trường BCTC cơ bản bị đánh dấu nhầm là `unresolved_catalog_field` khi đề tài yêu cầu chân trời trung hạn (>= 20 ngày).
5. **AC-5:** Toàn bộ test suites liên quan đều pass 100% với exit code 0.
