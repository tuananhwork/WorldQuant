# Đặc tả Kỹ thuật: Cải tiến Expression Agent, Batch Candidate Queue và Horizon-Lookback Alignment

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-10  
**Mục tiêu:** Thiết kế giải pháp kiến trúc và chuẩn hóa mã nguồn cho thành phần `expression_agent`, cơ chế quản lý hàng đợi ứng viên (`candidate_queue`), bộ lọc xếp hạng biểu thức (`_expression_priority`), chuẩn hóa trừu tượng hóa gợi ý khắc phục lỗi trong prompt (`remediation directives`), và kiểm định tính tương thích giữa khung thời gian nắm giữ (`holding horizon`) và tham số hồi quy thời gian (`lookback window`).  
**Tài liệu tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- Trace kiểm toán: `.local/trace_03a9d854f2f467798f8ba9f592e7e703.json` (Trace ID: `03a9d854f2f467798f8ba9f592e7e703`)
- Mã nguồn triển khai: `src/brain_research/agents/alpha_agent.py`, `src/brain_research/application/generation.py`, `src/brain_research/graph/autonomous.py`

**Giả định (Assumptions):**
- Mô hình LLM (Gemini 3.7 Flash High / Claude 3.5 Sonnet) có khả năng sắp xếp danh sách biểu thức theo thứ tự ưu tiên kinh tế giảm dần (primary intended candidate at index 0).
- Hệ thống LangGraph vận hành theo luồng DAG phi đồng bộ, trong đó việc mô phỏng một alpha trên WorldQuant Brain API mất từ 60 đến 180 giây mỗi ứng viên.
- Toàn bộ prompt gửi đến LLM phải duy trì 100% tiếng Anh kỹ thuật định lượng và không chứa biểu thức alpha mẫu theo chuẩn `LLM_PROMPT_RULES.md`.

**Câu hỏi mở (Open Questions):**
- Có nên cho phép mô phỏng song song đồng thời (Parallel Batch Simulation) trên nhiều worker hay giữ nguyên mô phỏng tuần tự (Sequential Batch Queueing) để tránh chạm hạn ngạch (rate limit) của WorldQuant Brain API?
- Ngưỡng tỷ lệ tối đa giữa `lookback window` và `holding horizon` là bao nhiêu (ví dụ: `lookback <= 5 * horizon`) trước khi AST gate đưa ra cảnh báo?

**Tác giả / Subagent:** Subagent 3 (Audit & Architecture Specialist)  
**Lịch sử thay đổi (Changelog):**
- 2026-09-10: Khởi tạo đặc tả kỹ thuật dựa trên kết quả audit trace thực tế `03a9d854f2f467798f8ba9f592e7e703`.

---

## 1. Bối cảnh & Bằng chứng Thực tế (Verified Facts from Trace)

Từ kết quả kiểm toán chuyên sâu trên trace Langfuse thực tế ID `03a9d854f2f467798f8ba9f592e7e703` (93 observations, 3 vòng lặp nghiên cứu), các sự thật sau đã được chứng minh bằng chứng cứ dữ liệu:

1. **FACT-1 (Cú pháp & Độ hợp lệ AST tuyệt đối):**
   - 3 lượt gọi LLM (`bef889d5c02e4a48`, `ea578dc48da63f6e`, `989e12db6f8ea250`) đã sinh ra tổng cộng 11 biểu thức FASTEXPR (4 ở Gen 1, 3 ở Gen 2, 4 ở Gen 3).
   - 100% biểu thức đều vượt qua bộ kiểm tra cú pháp AST `ExpressionCompiler` cục bộ (`is_valid: true`, `errors: []`).
   - Tất cả các trường dữ liệu sử dụng đều nằm trong tập 20 trường được cấp động qua catalog.

2. **FACT-2 (Sắp xếp Heuristic `_expression_priority` làm lệch thứ tự LLM):**
   - Trong Gen 1 (Obs `bef889d5c02e4a48`), LLM sắp xếp:
     - Biểu thức [1] (tối ưu nhất về mặt tương quan & chuẩn hóa): `zscore(multiply(group_neutralize(mean_equity_sentiment_score, sector), multiply(mean_entity_relevance_score, unsystematic_risk_last_30_days)))`.
     - Biểu thức [4] (dạng điều kiện `if_else`): `if_else(greater(group_zscore(mean_equity_sentiment_score, sector), 1.0), ...)`.
   - Hàm `_expression_priority` (`src/brain_research/application/generation.py`, dòng 2038–2106) tính điểm heuristic dựa trên operator family entropy và subtree count, dẫn đến biểu thức [4] bị tráo lên đầu và gán thành `candidate-1` (`candidate-5798baed-79fc-464c-a523--1-e9475e`).

3. **FACT-3 (Lãng phí Candidate Queue khi chuyển đổi kế hoạch):**
   - LLM sinh ra batch 3–4 candidates trong mỗi lượt gọi, nhưng Graph chỉ mô phỏng `candidates[0]`. Các candidate còn lại được lưu vào `candidate_queue`.
   - Khi vòng lặp chuyển qua `planner_agent` tạo kế hoạch mới, `_expression_agent` được kích hoạt lại và sinh một batch mới, khiến các candidate chưa kịp mô phỏng trong `candidate_queue` cũ bị ghi đè hoàn toàn.

4. **FACT-4 (Vi phạm Nguyên tắc De-biasing do chèn công thức lỗi vào Prompt):**
   - Trong Gen 2 (Obs `ea578dc48da63f6e`), trường `diagnostic_culprits` chứa 2 công thức lỗi cụ thể từ vòng trước:
     `if_else(greater(group_zscore(mean_equity_sentiment_score, sector), 1), ...)` và `zscore(multiply(...))`.
   - Việc nhồi trực tiếp 2 chuỗi công thức này vào User Prompt dưới dạng blacklist đã gây hiện tượng thu hút sự chú ý (attention priming), khiến LLM ở Gen 2 tiếp tục sinh ra biểu thức [1] dạng `group_neutralize(if_else(...))`.

5. **FACT-5 (Lệch pha Khung thời gian Giả thuyết và Tham số Lookback):**
   - Trong Gen 1: Giả thuyết nghiên cứu xác định `Holding Horizon = 1 day`, nhưng LLM sử dụng các trường và toán tử với độ trễ lớn: `ts_zscore(..., 20)`, `unsystematic_risk_last_90_days`.
   - Trong Gen 3: Giả thuyết xác định `Holding Horizon = 20 days`, LLM áp dụng `ts_zscore(..., 60)`. Chưa có cơ chế hướng dẫn hoặc kiểm soát chặt chẽ tỷ lệ giữa horizon và lookback.

---

## 2. Phạm vi Thiết kế (Scope & Out-of-Scope)

### Trong phạm vi (In-Scope):
- Cải tiến hàm sinh và sắp xếp ứng viên trong `src/brain_research/application/generation.py`: loại bỏ việc ghi đè thứ tự của LLM bằng `_expression_priority` heuristic không cần thiết, bảo toàn LLM rank.
- Cải tiến node `_expression_agent` và cơ chế quản lý state `candidate_queue` trong `src/brain_research/graph/autonomous.py`: bảo đảm queue được ưu tiên tiêu thụ hết trước khi gọi LLM sinh batch mới nếu cùng lineage/hypothesis.
- Trừu tượng hóa logic phản hồi lỗi (`remediation feedback` / `diagnostic_culprits`): chuyển đổi các biểu thức cụ thể thành chỉ thị phân tích cấu trúc định tính (structural & behavioral descriptions), tuyệt đối không đưa chuỗi FASTEXPR thô vào prompt.
- Bổ sung chỉ dẫn Horizon-to-Lookback trong Prompt và kiểm định cảnh báo mềm trong AST Validator (`ExpressionCompiler`).

### Ngoài phạm vi (Out-of-Scope):
- Không thay đổi cấu trúc đồ thị tổng thể của LangGraph.
- Không thay đổi bộ chữ ký toán tử và metadata của sàn WorldQuant Brain.
- Không thay đổi chính sách đánh giá (`EvaluationPolicy`) hoặc logic kết nối trình duyệt headless mô phỏng.

---

## 3. Các Đề xuất Kỹ thuật (Proposals) & Quyết định (Decisions)

### Đề xuất 1: Quản lý Hàng đợi Ứng viên Đa tầng (Tiered Candidate Queue Management)
- **Vấn đề:** Lãng phí token và tài nguyên tính toán khi LLM sinh batch 4 candidates nhưng chỉ 1 candidate được mô phỏng trước khi đổi plan.
- **Giải pháp đề xuất:**
  - Khi `_expression_agent` được gọi: Kiểm tra xem trong `current.candidate_queue` có ứng viên hợp lệ nào thuộc cùng `hypothesis_id` hoặc tương thích với kế hoạch hiện tại hay không.
  - Nếu hàng đợi còn ứng viên hợp lệ (chưa mô phỏng, chưa bị dedupe): Lấy ngay ứng viên đầu hàng đợi ra làm `current.candidate` và chuyển tiếp sang `static_validate`, **không gọi LLM sinh batch mới**.
  - Chỉ gọi LLM sinh batch mới khi: (1) `candidate_queue` rỗng, hoặc (2) `hypothesis_id` thay đổi căn bản và cờ `force_new_generation` được bật, hoặc (3) toàn bộ ứng viên trong queue bị loại bởi `dedupe` / `static_validate`.
- **Quyết định (DECISION-1):** Áp dụng cơ chế **Queue-First Consumption**. Khi có kế hoạch mới cùng giả thuyết, hệ thống sẽ tái sử dụng các ứng viên đã được kiểm định tĩnh trong hàng đợi trước khi tiêu tốn ngân sách gọi LLM.

### Đề xuất 2: Loại bỏ Sắp xếp Ghi đè `_expression_priority` và Chuyển thành Safety Hygiene Filter
- **Vấn đề:** `_expression_priority` hiện tại chấm điểm dựa trên công thức toán học nội bộ (entropy toán tử, số lượng cây con) và tự ý đảo lộn thứ tự biểu thức mà LLM đã tính toán kỹ lưỡng theo mức độ bám sát giả thuyết.
- **Giải pháp đề xuất:**
  - Bảo toàn tuyệt đối thứ tự mảng `response.expressions` trả về từ LLM (với index 0 là ứng viên ưu tiên số 1).
  - `_expression_priority` chỉ được giữ lại dưới dạng **Bộ lọc Vệ sinh An toàn (Hygiene Gate)** để loại bỏ các biểu thức vi phạm nghiêm trọng (ví dụ: lặp hàm `rank` quá 2 lần, công thức trần tục rác như `subtract(close, open)`), không dùng để sắp xếp lại toàn bộ danh sách hợp lệ.
- **Quyết định (DECISION-2):** Giữ nguyên thứ tự ưu tiên của LLM cho các biểu thức hợp lệ. Thứ tự lưu vào candidate queue phản ánh chính xác đánh giá của LLM.

### Đề xuất 3: Trừu tượng hóa Chỉ thị Khắc phục (Abstract Remediation Directives)
- **Vấn đề:** Nhồi nguyên văn chuỗi biểu thức lỗi (`diagnostic_culprits`) vào User Prompt gây vi phạm `LLM_PROMPT_RULES.md` và tạo thiên kiến lặp lại cấu trúc lỗi.
- **Giải pháp đề xuất:**
  - Viết hàm chuyển đổi `abstract_diagnostic_culprit(expression: str) -> str`:
    - Phân tích cú pháp AST của biểu thức lỗi để rút ra cấu trúc chính: ví dụ `if_else` lồng ghép, toán tử `group_neutralize` đa tầng, hoặc tỷ lệ phương sai không chuẩn hóa.
    - Tạo thông điệp định tính bằng tiếng Anh kỹ thuật:
      - *Thay vì:* `if_else(greater(group_zscore(mean_equity_sentiment_score, sector), 1), ...)`
      - *Chuyển thành:* `"Avoid threshold-gated if_else conditional switches on raw sentiment scores; use continuous non-linear transforms or percentile rankings instead."`
- **Quyết định (DECISION-3):** 100% chuỗi biểu thức thô trong `diagnostic_culprits` và `failure_patterns` phải được trừu tượng hóa thành hướng dẫn cấu trúc định tính trước khi lắp ghép vào User Prompt.

### Đề xuất 4: Horizon-Lookback Consistency Alignment
- **Vấn đề:** LLM sinh lookback 60–90 ngày cho giả thuyết siêu ngắn hạn (1 ngày), gây nhiễu động học tín hiệu.
- **Giải pháp đề xuất:**
  - **Trong Prompt:** Cung cấp hướng dẫn định lượng tỷ lệ lookback:
    ```text
    LOOKBACK HORIZON ALIGNMENT GUIDELINES:
    - Holding Horizon = 1-2 days (Ultra-Short): Recommended time-series lookbacks: 3 to 10 days.
    - Holding Horizon = 5-15 days (Short): Recommended time-series lookbacks: 10 to 30 days.
    - Holding Horizon = 20-60 days (Medium): Recommended time-series lookbacks: 20 to 120 days.
    Ensure time-series operators (ts_mean, ts_delta, ts_zscore) match the underlying economic reaction frequency.
    ```
  - **Trong AST Compiler:** Thêm cảnh báo mềm (soft diagnostic flag) `horizon_lookback_mismatch: bool` nếu lookback window vượt quá `max(10, 5 * horizon)`, dùng làm metadata phục vụ phân tích chẩn đoán mô phỏng.
- **Quyết định (DECISION-4):** Tích hợp hướng dẫn tỷ lệ Horizon-Lookback vào User Prompt và ghi nhận telemetry cảnh báo trong AST Compiler.

---

## 4. Hợp đồng Kỹ thuật & Data Flow (Technical Interface Contracts)

### 4.1. Hợp đồng State Management trong LangGraph (`autonomous.py`)

```python
# Luồng xử lý mới của node _expression_agent
def _expression_agent_optimized(state: GraphState) -> GraphState:
    current = GraphStateModel.from_state(state)
    
    # 1. Kiểm tra nếu có candidate hợp lệ sẵn trong queue thuộc cùng lineage/hypothesis
    if current.candidate_queue:
        next_cand = current.candidate_queue[0]
        remaining_queue = current.candidate_queue[1:]
        
        # Xác minh tính hợp lệ với catalog hiện tại
        compiler = ExpressionCompiler(current.catalog or default_catalog())
        val = compiler.validate(next_cand.expression)
        if val.valid:
            output = _with_event(current, "expression_agent", "QUEUE_CANDIDATE_POPPED", candidate_id=next_cand.candidate_id)
            output.update({
                "candidate": next_cand.model_dump(mode="json"),
                "candidate_id": next_cand.candidate_id,
                "candidate_queue": [c.model_dump(mode="json") if hasattr(c, "model_dump") else c for c in remaining_queue],
                "status": RunStatus.RUNNING.value,
            })
            return output

    # 2. Nếu queue rỗng -> Kích hoạt LLM AlphaGenerator.generate() để tạo batch mới
    # ... (gọi generator với abstract remediation và bảo toàn thứ tự ban đầu)
```

### 4.2. Hợp đồng Trừu tượng hóa Remediation trong `generation.py`

```python
def abstract_formula_culprit(raw_expr: str, catalog: BrainCatalog) -> str:
    """Chuyển đổi biểu thức thất bại thành mô tả cấu trúc định tính chuẩn tiếng Anh kỹ thuật."""
    # Phân tích các toán tử chính
    tokens = re.findall(r"[a-zA-Z_][a-zA-Z0-9_]*", raw_expr)
    if "if_else" in tokens or "trade_when" in tokens:
        return "Discontinue hard binary regime thresholding; explore continuous scaling or ranking."
    if "group_neutralize" in tokens and "multiply" in tokens:
        return "Avoid high-dimensional interaction inside group neutralization; neutralize individual factors prior to composite interaction."
    if any(t.startswith("ts_") for t in tokens) and "divide" in tokens:
        return "Avoid volatile rolling denominator ratios; use robust rank differences or z-scores."
    return "Refactor factor combination to reduce turnover and avoid collinear structural skeletons."
```

---

## 5. Tiêu chí Nghiệm thu (Acceptance Criteria)

1. **AC-1 (Queue Preservation):** Khi vòng lặp chuyển từ `analyze` -> `planner_agent` -> `expression_agent` mà `candidate_queue` còn ít nhất 1 ứng viên hợp lệ cùng giả thuyết, hệ thống phải pop candidate từ queue và không tiêu tốn token LLM (`llm_input_tokens = 0`).
2. **AC-2 (Order Preservation):** Ứng viên đầu tiên trong danh sách JSON trả về từ LLM (`response.expressions[0]`) phải tương ứng chính xác với `candidates[0]` được gửi tới bước kiểm định và mô phỏng đầu tiên.
3. **AC-3 (Zero Raw Formula Priming in Prompts):** Toàn bộ chuỗi User Prompt được ghi nhận trong Langfuse Trace không được chứa bất kỳ chuỗi biểu thức hoàn chỉnh nào từ các lần chạy trước (kiểm tra regex `w+([^)]+)` trên phần remediation).
4. **AC-4 (Horizon Guidance Injection):** User prompt luôn chứa section `LOOKBACK HORIZON ALIGNMENT GUIDELINES` tương thích với holding horizon được trích xuất từ research hypothesis.
5. **AC-5 (100% English & Syntax Purity):** Tất cả các prompt mới phải đạt 100% tiếng Anh kỹ thuật và tất cả candidate sinh ra phải đạt 100% AST pass rate.

---

## 6. Rủi ro & Kế hoạch Rollback (Risks & Rollback Plan)

| Rủi ro | Mức độ | Biện pháp giảm thiểu |
| :--- | :---: | :--- |
| **Ứng viên cũ trong queue không còn tối ưu với phát hiện mới từ analysis** | Trung bình | Bổ sung điều kiện xóa queue nếu `research_decision` là `HYPOTHESIS_PIVOT` hoặc `THEME_MUTATION`. |
| **Trừu tượng hóa công thức làm mất thông tin chi tiết về lỗi** | Thấp | Báo cáo chi tiết định lượng (Sharpe, Turnover, Fitness) song song với thông điệp trừu tượng hóa. |
| **Horizon guidance làm giảm tính đa dạng của lookback window** | Thấp | Định nghĩa guidance dưới dạng dải khuyến nghị (range) thay vì ép buộc một con số duy nhất. |

### Kế hoạch Rollback:
- Nếu cơ chế Queue-First làm kẹt các candidate kém chất lượng trong queue, cấu hình cờ môi trường `WQB_QUEUE_FIRST_ENABLED=false` để quay về chế độ sinh batch mới mỗi lượt chạy.
- Toàn bộ thay đổi mã nguồn được bao bọc bởi unit test trong `tests/unit/test_generation_batch_queue.py` và `tests/unit/test_remediation_abstraction.py`.