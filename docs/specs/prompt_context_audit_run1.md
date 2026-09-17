# Báo cáo Kỹ thuật Đánh giá Context & Prompt LLM (Run 1 Specification)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-17  
**Mục tiêu:** Chi tiết hóa các thông số kỹ thuật, vết thực thi (trace details), hợp đồng dữ liệu (contracts) và quy cách refactoring đối với luồng prompt và context LLM trong dự án WorldQuant BRAIN sau đợt kiểm toán lượt chạy `run-4b86ea9a-6ff1-417b-bd3b-2826007d3452`.  
**Nguồn tham chiếu:**  
- `docs/reports/iter1_audit_report.md`  
- `docs/dev_rules/LLM_PROMPT_RULES.md`  
- `.local/trace_iter1_fdd7677e.json`  
- Codebase: `src/brain_research/graph/nodes/`, `src/brain_research/application/`  
**Assumption:** Tất cả dữ liệu kiểm toán được trích xuất từ trace JSON nguyên bản `fdd7677e00b6d0b76bf37d773276df95` của Langfuse Telemetry.  
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Auditor Agent  
**Change log:** 2026-09-17 — Khởi tạo tài liệu đặc tả kỹ thuật chi tiết cho prompt & context audit run 1.

---

## 1. Phạm vi Kỹ thuật & Hợp đồng Đánh giá (Technical Scope & Audit Contract)

### 1.1 Bối cảnh Môi trường Vận hành
- **Run ID:** `run-4b86ea9a-6ff1-417b-bd3b-2826007d3452`
- **Trace ID:** `fdd7677e00b6d0b76bf37d773276df95`
- **Model Target:** `gemini-3.8-flash-high` via OpenAI-compatible local proxy (`http://127.0.0.1:8317/v1`)
- **Pipeline Mode:** Autonomous Research Graph (LangGraph)
- **Total Observations:** 145 spans/generations
- **Total LLM Calls:** 9 calls (4 Alpha Generation, 5 Synthesis Reflection)

---

## 2. Phân tích Kỹ thuật Chi tiết Theo Node/Span

### 2.1 Node `hypothesis_agent` (Hypothesis Formulation Node)
- **File nguồn:** `src/brain_research/graph/nodes/hypothesis_nodes.py`
- **Chức năng:** Chuyển hóa gói nghiên cứu (`ResearchPacket`) thành giả thuyết kiểm chứng được (`CanonicalHypothesisCard`).
- **Phát hiện Kiểm toán:**
  - Node này **HOÀN TOÀN KHÔNG GỌI LLM** trong trace `fdd7677e`.
  - **Lý do kỹ thuật (Root Cause):** Trong `_hypothesis_agent`, logic kiểm tra:
    ```python
    if opportunity_seed_hypothesis is None and client is not None and current_packet.has_falsifiable_contract:
        # LLM formulation call
    ```
    Khi `opportunity_seed_hypothesis` được khởi tạo thành công từ `ResearchOpportunityEngine`, biến này khác `None`, dẫn đến việc bỏ qua hoàn toàn block `client.complete_json`.
  - **Tác động Kỹ thuật:** Bằng chứng từ bài báo khoa học trong `ResearchPacket` bị văng khỏi luồng suy luận giả thuyết. Giả thuyết được tạo ra hoàn toàn dựa trên các template cứng (`opp-analyst_-f9bdbc`).

---

### 2.2 Node `expression_agent` (`llm:GeneratedAlphaBatch`)
- **File nguồn:** `src/brain_research/graph/nodes/expression_nodes.py`, `src/brain_research/application/generation.py`
- **Chức năng:** Nhận giả thuyết và danh mục trường, sinh ra danh sách biểu thức FASTEXPR (JSON schema `GeneratedAlphaBatch`).
- **Phát hiện Kiểm toán Kỹ thuật:**

#### A. Vi phạm Quy tắc Prompt (`LLM_PROMPT_RULES.md`):
1. **Hardcode Ngưỡng Định lượng trong System Prompt:**
   - Code tại `generation.py`:
     ```text
     Construct FASTEXPR expressions aggressively aimed at achieving high Sharpe ratio (target >= 1.25) and Fitness (target >= 1.00) while strictly controlling Turnover (target <= 0.70).
     ```
   - Vi phạm: Rule 4.1 cấm hardcode magic numbers (`1.25`, `1.00`, `0.70`).
2. **Prescriptive Remediation Directives:**
   - Code tại `generation.py`:
     ```text
     Return Factor Smoothing & Turnover Control: Raw daily return factors cause HIGH_TURNOVER violations (> 0.70). Smooth return inputs with time-series rank or decay transformations...
     ```
   - Vi phạm: Rule 2.3 cấm chỉ định phương thức khắc phục cưỡng bức (`ts_decay_linear`, `group_rank`).
   - Tác động: 100% công thức sinh ra trong Generations 0, 1, 5, 8 đều có dạng bọc `ts_decay_linear(...)`.

#### B. Mâu thuẫn Dữ liệu & Queue Discrepancy:
- Trong `_expression_agent` (obs 133):
  - State mang `hypothesis_id: hyp-cb53658b` ("Volume-Weighted Liquidity Imbalance").
  - Do `hyp-cb53658b` chứa các keyword `order_flow`, `depth` không khớp catalog, `active_intent_map.status` trả về `NOT_SUPPORTED`.
  - Hàm `_expression_agent` tự động thực hiện vòng lặp `while unsupp_remaining_queue: q_item = unsupp_remaining_queue.pop(0)`.
  - Kết quả: LLM Generation 1 được gọi với `hypothesis_id: hyp-b9a64740` ("Cash Flow Earnings Quality"), lệch hoàn toàn với `plan_id` và state `hypothesis_id` trong parent span.

#### C. Lãng phí Token & Dư thừa Context:
- **Prompt Size:** 24,000+ characters (~6,000 tokens) mỗi request.
- **Trùng lặp:**Danh sách trường được in 2 lần: `Allowed fields: ...` và `Allowed fields by Category: ...`.
- **System Prompt:** Verbatim manual documentation của 66 toán tử chiếm ~2,000 tokens trong mỗi request.

---

### 2.3 Node `analyze` (`llm:SynthesisReflection`)
- **File nguồn:** `src/brain_research/graph/nodes/evaluation_nodes.py`, `src/brain_research/application/analysis.py`
- **Chức năng:** Tổng hợp kết quả mô phỏng thất bại, rút ra kết luận kinh tế (`SynthesisReflection`).
- **Phát hiện Kiểm toán Kỹ thuật:**
  - Node thực hiện 5 cuộc gọi LLM trong trace.
  - Kết quả reflection sinh ra đúng cấu trúc JSON (`conclusion`, `confidence`, `evidence_summary`, `tags`, `next_actions`).
  - **Điểm gãy:** Biến `next_actions` không được truyền ngược trở lại `hypothesis_agent` để định hướng giả thuyết mới do `hypothesis_agent` bị bypass LLM call.

---

## 3. Bảng Kiểm Tra Tuân thủ Prompt (Prompt Compliance Checklist Audit)

| Tiêu chí | Trạng thái | Ghi chú & Dẫn chứng từ Trace |
|---|---|---|
| **English Purity (100% Tiếng Anh)** | **PASS** | Tất cả system prompts, user prompts và JSON responses đều thuần 100% tiếng Anh kỹ thuật. |
| **Zero Magic Numbers in Prompts** | **FAIL** | System Prompt chứa hằng số cứng `1.25`, `1.00`, `0.70`. |
| **No Prescriptive Remediation** | **FAIL** | System Prompt bắt buộc dùng `ts_decay_linear` và `group_neutralize` để giảm turnover/churn. |
| **No Sample Alphas / Formulas** | **PASS** | Không có công thức mẫu cứng dạng `rank(volume)` trong prompt. |
| **Dynamic Field Catalog Retrieval** | **PARTIAL** | Có retrieval động nhưng bị lặp lại 2 lần và chứa proxy keywords không tồn tại trên sàn. |
| **Dossier Mechanism Preservation** | **FAIL** | Chuỗi `research → hypothesis` không bảo tồn mechanism từ Dossier bài báo. |

---

## 4. Quy cách Refactoring Kỹ thuật (Technical Refactoring Specification)

### 4.1 Refactoring `src/brain_research/application/generation.py`
1. **Xóa bỏ Hằng số Cứng:**
   - Thay thế các đoạn văn bản chứa `1.25`, `1.00`, `0.70` bằng dynamic string format đọc từ `policy`:
     ```python
     policy_directives = (
         f"Optimize expressions to meet active policy criteria: "
         f"Sharpe >= {policy.min_sharpe:.2f}, Fitness >= {policy.min_fitness:.2f}, "
         f"Turnover <= {policy.max_turnover:.2f}."
     )
     ```
2. **Loại bỏ Directives Cưỡng bức Formular:**
   - Thay thế đoạn bắt buộc dùng `ts_decay_linear` bằng định hướng trade-off tổng quát:
     ```python
     turnover_guidance = (
         "High daily signal churn degrades risk-adjusted fitness. Consider mathematical transformations "
         "or cross-sectional smoothing appropriate to your economic thesis."
     )
     ```

### 4.2 Refactoring `src/brain_research/application/context_compiler.py`
1. **Deduplicate Danh sách Trường:**
   - Format danh sách trường 1 lần duy nhất theo định dạng JSON compact:
     ```json
     [{"name": "close", "category": "Price Volume", "description": "Daily close price"}]
     ```
2. **Lọc Toán tử Động (Dynamic Operator Subsetting):**
   - Không chèn toàn bộ 66 toán tử vào system prompt. Chỉ chèn toán tử cơ bản và các toán tử thuộc danh mục mà giả thuyết yêu cầu.

### 4.3 Refactoring `src/brain_research/graph/nodes/hypothesis_nodes.py`
1. **Ép buộc Luồng Gọi LLM cho Hypothesis:**
   - Xóa bỏ logic bypass LLM khi `opportunity_seed_hypothesis` khác `None`.
   - Mọi giả thuyết mới phải được thông qua `client.complete_json(response_model=HypothesisFormulation)` với System Prompt tuân thủ `LLM_PROMPT_RULES.md`.

---

## 5. Tiêu chí Nghiệm thu Kỹ thuật (Acceptance Criteria for Fixes)

1. **Trace Audit Pass Rate:** 100% prompt trong trace mới không chứa hằng số viết cứng (`1.25`, `1.00`, `0.70`) và không chứa directive cưỡng bức (`ts_decay_linear`).
2. **Hypothesis LLM Call Count:** `hypothesis_agent` có ít nhất 1 GENERATION span trong mỗi lượt chạy sinh giả thuyết mới.
3. **Queue State Parity:** ID giả thuyết trong State, Plan, và Prompt gửi tới LLM phải khớp 100%.
4. **Prompt Token Budget:** Tổng độ dài Prompt gửi tới `expression_agent` không vượt quá 10,000 ký tự (~2,500 tokens).
