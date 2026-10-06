# Quyết định Kiến trúc 169: Tối Giản Hóa Schema Đầu Ra Của Các Node LLM (Output Schema Leaning) Và Cắt Bỏ Trọng Lượng Văn Tự Thừa (Dead Narrative Pruning)

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-10-06  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** 
1. Giải quyết triệt để sự mất cân đối kinh tế token (Token Economics Asymmetry) khi Output Tokens cao gấp 3-4 lần Input Tokens trên các node LLM, gây lãng phí chi phí API và làm chậm tiến trình vòng lặp (độ trễ 15-25 phút/iteration).
2. Cắt bỏ hoàn toàn 80% trường dữ liệu văn tự thừa thãi (Dead Narrative Weight) trong các Pydantic schema mà mã nguồn downstream không bao giờ sử dụng; chuyển đổi các node tầng thực thi (Modeler, SyntaxRepair, Refinement) sang chế độ Tinh gọn Toán học (Zero-Prose, Pure-Math).

**Nguồn tham chiếu:**
- Probe thực tế Langfuse Trace: `54604ac01b447a547f9cefb0fb6a031b` (hơn 90 observations thế hệ LLM)
- Mã nguồn liên quan: `src/brain_research/domain/models.py`, `src/brain_research/agents/alpha/modeler.py`, `src/brain_research/application/generation/generator.py`
- Quy tắc phát triển: `docs/dev_rules/LLM_PROMPT_RULES.md`, `docs/dev_rules/AI_DOCUMENT_RULES.md`, `docs/dev_rules/CLAUDE.md`

**Phạm vi tác động:** `domain/models.py`, `agents/alpha/modeler.py`, `application/generation/generator.py`, `tests/unit/`.

---

## 1. Bối cảnh & Bằng chứng Thực Tế (Context & Empirical Evidence)

### 1.1. Hiện tượng Token Bất Thường Từ Langfuse REST API (Trace `54604ac01b447a547f9cefb0fb6a031b`)
Qua phân tích định lượng trên hơn 90 cuộc gọi `GENERATION` của hệ thống:
1. **`llm:SyntaxRepairResponse` (Tỷ lệ Output/Input: 3.45x)**:
   - Trung bình: Input 531 tokens $\rightarrow$ Output lên tới **1,834 tokens** (thời gian sinh mất 18–25 giây).
   - Mã nguồn kiểm tra: Tại `modeler.py:788-790`, code Python downstream **chỉ đọc duy nhất 1 trường `repaired_resp.expression` (181 ký tự)**!
   - 100% các trường còn lại (`economic_analysis` 454 chars, `refined_candidates` 1,035 chars, `rationale` 208 chars) bị vứt bỏ hoàn toàn ngay sau khi parse.
2. **`llm:AlphaRefinementResponse` (Tỷ lệ Output/Input: 2.93x)**:
   - Trung bình Output: **8,049 tokens** (~5,010 ký tự).
   - Phần lớn độ dài bị chiếm bởi trường tự sự `economic_analysis` (hơn 1,200 ký tự) trong khi sàn WorldQuant chỉ nhận biểu thức toán học thuần túy.
3. **`llm:LLMResearchIdea` (Tỷ lệ Output/Input: 4.62x)**:
   - Trung bình Input 383 tokens $\rightarrow$ Output **1,770 tokens**.
   - Chứa các đoạn văn học thuật dài dặc (`falsification_criteria`, `economic_rationale`) nhưng các node sau chỉ cần tên ý tưởng (`anomaly_name`) và danh mục (`target_categories`).

### 1.2. Hậu quả Hệ Thống
- **Chi phí đắt đỏ**: Output tokens có đơn giá đắt gấp 3–4 lần Input tokens trên mọi nhà cung cấp LLM.
- **Nghẽn độ trễ (Latency Bottleneck)**: Mỗi iteration bị kéo dài lên 15–25 phút chỉ để chờ LLM gõ từng từ văn xuôi vô dụng.
- **Rủi ro đứt gãy JSON**: Output dài làm tăng nguy cơ chạm trần `max_tokens=2048/4096`, dẫn tới lỗi cắt cụt JSON cú pháp.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### Trụ cột 1: Rút Gọn Schema `SyntaxRepairResponse` Về Tinh Gọn Cực Hạn
Khai tử toàn bộ các trường copy thừa thãi, định nghĩa lại schema trong `domain/models.py`:
```python
class SyntaxRepairResponse(StrictModel):
    """Minimal schema for deterministic AST syntax repair."""
    expression: str = Field(min_length=1, max_length=2048)
```
- *Lợi ích*: Giảm 90% số lượng token, thời gian phản hồi giảm từ 20s xuống còn dưới 2s.

### Trụ cột 2: Tinh Giản Schema `GeneratedAlphaBatch` và `AlphaRefinementResponse`
1. **Trong `GeneratedAlphaBatch`**:
   - Loại bỏ trường danh sách `rationale: list[str]` (vốn không có node nào tiêu thụ).
   - Chỉ giữ lại:
     ```python
     class GeneratedAlphaBatch(StrictModel):
         hypothesis: str = Field(min_length=1, max_length=1024)
         expressions: list[str] = Field(min_length=1, max_length=16)
     ```
2. **Trong `AlphaRefinementResponse`**:
   - Loại bỏ trường văn tự dài `economic_analysis: str`.
   - Giữ lại danh sách ứng viên tinh chỉnh toán học:
     ```python
     class AlphaRefinementResponse(StrictModel):
         refined_candidates: list[RefinedAlphaCandidate] = Field(min_length=1, max_length=12)
     ```

### Trụ cột 3: Chuẩn Hóa Ranh Giới Narrative vs Computational
- Chỉ giữ lại trường văn xuôi ngắn gọn ở tầng cao nhất (`ResearchIdea` và `ResearchHypothesis`) nơi thực sự cần mô tả ngôn ngữ tự nhiên để làm query tìm kiếm vector (`target_data_descriptions`).
- Toàn bộ các tầng bên dưới (Modeler, Validator, Optimizer, Refinement, Syntax Repair) vận hành ở chế độ **Zero-Prose, Pure-Math**.

---

## 3. Tiêu chí Nghiệm thu & Lộ trình (Acceptance Criteria)

1. Tỷ lệ Output/Input tokens của `SyntaxRepairResponse` giảm từ 3.45x xuống $< 0.4x$ (Output $< 150$ tokens).
2. Tỷ lệ Output/Input tokens của `GeneratedAlphaBatch` giảm từ 1.46x xuống $< 0.5x$.
3. Tổng thời gian thực thi của một iteration giảm ít nhất 50% (từ ~20 phút xuống $< 10$ phút).
4. Không làm thay đổi bất kỳ hành vi toán học hay kết quả tính toán biểu thức nào trên sàn WorldQuant Brain.
