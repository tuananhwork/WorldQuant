# Kế Hoạch Triển Khai: Khôi Phục Chủ Quyền Duy Trì Giả Thuyết (Hypothesis Continuation Sovereignty) Và Tinh Giản Toàn Diện Input/Output Các Node LLM - ADR-172

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-10-06  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:**  
1. Khắc phục triệt để bẫy `target_horizon_days = 1` làm tước đoạt các trường BCTC cơ bản (`cashflow_op`, `assets`, `sales`) khỏi prompt Modeler, và khôi phục chủ quyền quyết định `CONTINUE_HYPOTHESIS` cho LLM Strategist trong `decision_nodes.py`.  
2. Cắt bỏ hoàn toàn các trường văn tự chết (Dead Narrative Weight) trong `LLMResearchIdea` (`falsification_criteria`) và `CandidateBatchDisposition` (`rationale`).  
3. Hợp nhất sự trùng lặp tam giác (`statement`, `rationale`, `mechanism`) trong `HypothesisFormulation` và loại bỏ mảng duplicate `target_field_descriptions`.  
4. Khử xung đột và làm sạch ngữ cảnh trong prompt `GeneratedAlphaBatch`.  

**Nguồn tham chiếu:**  
- Báo cáo Kiểm toán Thực nghiệm: `docs/reports/2026-10-06-audit-llm-nodes-io-and-trace-56c5bfc4.md`  
- Quyết định Kiến trúc: `docs/decisions/172-hypothesis-continuation-sovereignty-and-cross-node-io-pruning.md`  
- Quy tắc phát triển: `docs/dev_rules/LLM_PROMPT_RULES.md`, `docs/dev_rules/AI_DOCUMENT_RULES.md`, `docs/dev_rules/CLAUDE.md`  

**Assumption:**  
1. `target_horizon_days` cần phản ánh đúng chu kỳ kinh tế của giả thuyết nghiên cứu (thường là 20-30 ngày), không được gán cứng bằng 1 ngày gây kích hoạt bộ lọc loại trừ trường BCTC.  
2. Quyết định `CONTINUE_HYPOTHESIS` của LLM Strategist là hợp lệ và có cơ sở kinh tế; hệ thống phải cho phép thử nghiệm ít nhất 2 đến 3 candidate trước khi áp rule chuyển đề tài cưỡng bức (`SUB_THRESHOLD_SHARPE_PIVOT_NEW_HYPOTHESIS`).  
3. Có agent khác đang làm việc song song trên `context_compiler.py`, `hypothesis_nodes.py`, `formatting.py`. Kế hoạch này **tuyệt đối không đụng chạm** vào các file trên.  

**Phạm vi tác động (In-Scope):**  
- `src/brain_research/domain/manager.py` (`ResearchAllocationContract`)  
- `src/brain_research/application/manager.py` (`OpportunityEngine`)  
- `src/brain_research/graph/nodes/decision_nodes.py` (`research_decision`)  
- `src/brain_research/application/research_synthesis.py` (`LLMResearchIdea`)  
- `src/brain_research/domain/models.py` (`HypothesisFormulation`, `CandidateBatchDisposition`)  
- `src/brain_research/application/generation/generator.py` (`AlphaGenerator`)  
- Các unit test liên quan.  

**Phạm vi ngoài lề (Out-of-Scope - Không đụng chạm):**  
- `src/brain_research/application/context_compiler.py` (thuộc agent song song)  
- `src/brain_research/graph/nodes/hypothesis_nodes.py` (thuộc agent song song)  
- `src/brain_research/application/generation/formatting.py` (thuộc agent song song)  

---

## 1. Chi Tiết Các Giai Đoạn Triển Khai (Implementation Phases)

### Phase 1: Đồng Bộ Hóa Target Horizon & Giải Phóng Trường BCTC Cốt Lõi
- **Mục tiêu:** Ngăn chặn bộ lọc tần số `is_field_incompatible_with_short_horizon` loại bỏ nhầm các trường BCTC cơ bản (`cashflow_op`, `assets`, `sales`) khi nghiên cứu đề tài chất lượng/dòng tiền.
- **Tập tin:**
  * `src/brain_research/domain/manager.py`: Sửa mặc định `target_horizon_days: int = 20` trong `ResearchAllocationContract`.
  * `src/brain_research/application/manager.py`: Đồng bộ hóa `target_horizon_days` từ packet/hypothesis thay vì phụ thuộc giá trị mặc định.
- **Verification:** Unit tests kiểm tra hợp đồng phân bổ mang horizon hợp lý (20-30 ngày) cho đề tài BCTC.

### Phase 2: Khôi Phục Chủ Quyền Duy Trì Giả Thuyết Trong Decision Node
- **Mục tiêu:** Tôn trọng quyết định `CONTINUE_HYPOTHESIS` của LLM Strategist, cho phép Modeler sửa sai trường dữ liệu thay vì bị code Python cưỡng bức chuyển đề tài ngay ở candidate đầu tiên.
- **Tập tin:**
  * `src/brain_research/graph/nodes/decision_nodes.py`:
    Tại lines 1270-1275, bổ sung điều kiện kiểm tra số lần thử nghiệm của giả thuyết:
    ```python
    hypothesis_exp_count = sum(
        1 for e in (current.experiments or [])
        if getattr(e, "hypothesis_id", "") == getattr(current.current_hypothesis, "hypothesis_id", "")
    )
    if (
        refl_chosen in (ExperimentDecision.CONTINUE_HYPOTHESIS.value, "CONTINUE_HYPOTHESIS")
        and curr_sharpe < 0.70
        and peak_sharpe < 0.70
        and not is_peak_rollback
        and hypothesis_exp_count >= 2  # <-- Cấp ít nhất 2 cơ hội cho giả thuyết mới
    ):
    ```
- **Verification:** Khi candidate đầu tiên bị Sharpe âm nhưng Strategist chọn `CONTINUE_HYPOTHESIS`, node ra quyết định `MUTATE_CANDIDATE` hoặc `CONTINUE_HYPOTHESIS` để xếp hàng candidate tiếp theo thay vì ép chuyển `NEW_HYPOTHESIS`.

### Phase 3: Cắt Dead Narrative Trong `LLMResearchIdea` & `CandidateBatchDisposition`
- **Mục tiêu:** Giảm tỷ lệ token đầu ra tại `LLMResearchIdea` từ >4.5x xuống $< 1.5x$ và loại bỏ trường chết `rationale` trong disposition.
- **Tập tin:**
  * `src/brain_research/application/research_synthesis.py`:
    - Loại bỏ trường `falsification_criteria: list[str]` khỏi schema `LLMResearchIdea` (vì downstream code tại dòng 739-765 không hề sử dụng).
    - Thu hẹp `economic_rationale` (max_length=512) và `market_mechanism` (max_length=256).
    - Cập nhật prompt tương ứng để LLM sinh ngắn gọn súc tích.
  * `src/brain_research/domain/models.py`:
    - Trong `CandidateBatchDisposition`, loại bỏ trường `rationale: str` (downstream code chỉ đọc `candidate_id` và `disposition`).
- **Verification:** `LLMResearchIdea.model_json_schema()` và `CandidateBatchDisposition.model_json_schema()` không còn trường thừa.

### Phase 4: Tinh Giản Schema `HypothesisFormulation`
- **Mục tiêu:** Loại bỏ sự trùng lặp tam giác và mảng duplicate trong kết quả sinh giả thuyết, giảm >40% kích thước JSON output của `ResearchHypothesisBatch`.
- **Tập tin:**
  * `src/brain_research/domain/models.py`:
    - Cho phép `rationale` và `mechanism` nhận giá trị mặc định `""` (không bắt buộc LLM phải lặp lại nội dung đã diễn giải trong `statement`).
    - Loại bỏ trường duplicate `target_field_descriptions` (chỉ giữ duy nhất `target_data_descriptions`).
- **Verification:** Unit test sinh giả thuyết pass với JSON output gọn nhẹ.

### Phase 5: Khử Xung Đột & Làm Sạch Context Trong `GeneratedAlphaBatch`
- **Mục tiêu:** Triệt tiêu hiện tượng mâu thuẫn chỉ thị trong User Prompt của Modeler.
- **Tập tin:**
  * `src/brain_research/application/generation/generator.py`:
    - Lọc bỏ các dòng gợi ý trong `RECOMMENDED INTENT GUIDANCE` nếu trường đích không nằm trong danh sách `allowed_context_fields` thực tế.
    - Giới hạn danh sách `Explored fields so far` chỉ hiển thị tối đa 8 trường gần nhất thay vì in hàng chục trường cũ.
- **Verification:** Prompt gửi lên LLM không còn chứa các trường bị cấm trong mục khuyến nghị.

### Phase 6: Kiểm Thử Hồi Quy & Đánh Giá Toàn Diện
- Chạy toàn bộ test suites liên quan:
  `uv run pytest tests/unit -m "not slow" -q`
- Kiểm tra linting và syntax:
  `uv run ruff check src/ tests/`
  `uv run python -m compileall -q src tests`

---

## 2. Rủi Ro, Điều Kiện Dừng & Biện Pháp Giảm Thiểu

| Rủi Ro | Mức Độ | Biện Pháp Giảm Thiểu |
|---|---|---|
| **Xung đột file với Agent đang chạy song song** | CAO | Tuyệt đối tuân thủ ranh giới: KHÔNG chạm vào `context_compiler.py`, `hypothesis_nodes.py`, `formatting.py`. Các module trong scope ADR-172 hoàn toàn độc lập. |
| **Gãy các unit test phụ thuộc schema cũ** | TRUNG BÌNH | Với `HypothesisFormulation`, các trường cũ được chuyển sang optional/default thay vì xóa đột ngột để bảo toàn khả năng tương thích ngược (Backward Compatibility). |
| **Giả thuyết yếu bị lặp lại quá nhiều lần** | THẤP | Giới hạn `hypothesis_exp_count >= 2` đảm bảo nếu sau 2 lần thử mà Sharpe vẫn không vượt qua 0.70 thì hệ thống vẫn chuyển sang đề tài mới, tránh kẹt vô tận. |

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

- **AC-1 (Continuation Sovereignty):** Khi Strategist chọn `CONTINUE_HYPOTHESIS` ở lần thử đầu tiên, hệ thống không bị override thành `NEW_HYPOTHESIS`.
- **AC-2 (Horizon & Datafield Alignment):** Đề tài nghiên cứu dòng tiền được cấp horizon phù hợp (20-30 ngày), các trường `cashflow_op`, `assets`, `sales` không bị loại trừ oan uổng.
- **AC-3 (Idea Schema Leaning):** `LLMResearchIdea` không còn trường dead weight `falsification_criteria`, giảm >50% output tokens.
- **AC-4 (Prompt Coherence):** Prompt Modeler không còn gợi ý các trường không có trong danh mục `allowed_fields`.
- **AC-5 (Test Integrity):** 100% unit tests liên quan đều pass với exit code 0.
