# Báo Cáo Kiểm Toán Context & LLM Nodes — Run 81c57cd5 & Chuỗi Ngữ Cảnh

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-25  
**Mục tiêu:** Kiểm toán chuyên sâu toàn bộ các LLM nodes trong trace (`research_synthesis`, `hypothesis_agent`, `generation`, `reflection`, `remediation`), kiểm tra thông tin ngữ cảnh vào/ra (I/O context, meaning preservation, downstream usage), đối chiếu sự tuân thủ quy tắc `docs/dev_rules/LLM_PROMPT_RULES.md` (100% Pure Standard English, Zero Sample Alpha Hardcoding) và xử lý ngoại lệ phản hồi từ LLM provider.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `src/brain_research/application/llm.py`
- `src/brain_research/application/research_synthesis.py`
- `src/brain_research/application/generation.py`
- `src/brain_research/agents/hypothesis_agent.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/domain/models.py`
**Assumption:**
- Các LLM nodes được cấu hình sử dụng `gemini-3.7-flash-high` qua `cli-proxy-api` tương thích chuẩn OpenAI Structured Completions.
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Auditor 2 (LLM Context Specialist)  
**Change log:** 2026-09-25 — Khởi tạo báo cáo kiểm toán context và LLM nodes dựa trên runtime evidence và phân tích mã nguồn.

---

## 1. Tổng quan Kiến trúc LLM Nodes

Hệ thống autonomous research bao gồm 5 LLM nodes chính trong chuỗi xử lý:
1. **Research Synthesis (`PureLLMResearchGenerator`)**: Sinh giả thuyết kinh tế định lượng, luận điểm thị trường, cơ chế bất cân xứng thông tin và gợi ý từ khóa trường dữ liệu.
2. **Hypothesis Planning (`hypothesis_agent.py`)**: Chuyển hóa research packet thành kế hoạch kiểm chứng toán học (target fields, expected direction, mathematical operator structure).
3. **Alpha Generation (`generation.py`)**: Kết hợp kế hoạch hypothesis với catalog trường dữ liệu retrieved từ vector store để sinh biểu thức FASTEXPR.
4. **AST Validation & Fixer (`ast_fixer.py`, `alpha_agent.py`)**: Chuẩn hóa cú pháp và kiểu dữ liệu AST.
5. **Remediation & Reflection (`reflection.py`, `remediation.py`)**: Phản hồi định lượng khi alpha thất bại kiểm tra mô phỏng để sinh thế hệ alpha kế thừa (genetic mutation / parameter optimization).

---

## 2. Chi tiết Các Phát hiện Kiểm toán (Findings)

### Finding 1: Robust JSON Parsing & Schema Extraction Cho Phản hồi Của LLM Provider
- **Evidence:**
  - Tại `src/brain_research/application/llm.py` (`chat_structured_completion`) và `research_synthesis.py`: Khi LLM trả về chuỗi JSON bọc trong markdown code fence (ví dụ ````json ... ````) hoặc có văn bản giải thích đi kèm, nếu parser trực tiếp gọi `json.loads(text)` mà không qua hàm bóc tách (`_extract_json_payload`), client sẽ ném `LLMContractError: LLM provider returned an unusable response`.
  - Kết quả tại Run 81c57cd5: Một chu kỳ gọi duy nhất bị trả về lỗi format nhỏ dẫn tới việc sập toàn bộ node nghiên cứu.
- **Issue:** Xử lý chuỗi phản hồi JSON chưa đủ mềm dẻo (lenient fallback extraction) để xử lý mọi định dạng phản hồi chuẩn và bán chuẩn của LLM.
- **Root Cause:** Chưa tích hợp logic làm sạch chuỗi (stripping markdown code fences, regex json search) đồng bộ ở tất cả các điểm parse pydantic model từ LLM response.
- **Impact:** Gây lỗi gián đoạn chu trình nghiên cứu khi provider có thay đổi nhỏ trong cách đóng gói JSON content.
- **Recommended Fix:** Áp dụng thống nhất hàm trích xuất JSON (`extract_json_payload`) trong `llm.py` và `research_synthesis.py` trước khi parse vào Pydantic model `LLMResearchIdea` / `AlphaFormulaBatch`.

---

### Finding 2: Bảo Toàn Ý Nghĩa (Meaning Retention) Trong Chuỗi `Research → Hypothesis → Generation`
- **Evidence:**
  - Kiểm tra thực nghiệm packet sinh ra:
    `Implied Volatility Skew-Confirmed Idiosyncratic Price Momentum` -> `target_field_keywords=['residual momentum', 'implied volatility skew', 'put call ratio', 'analyst estimate revisions']`.
  - Trong `generation.py`: Prompt nhận danh sách trường dữ liệu đã truy xuất từ `vector_store.py` dựa trên `target_field_keywords`.
  - Tuy nhiên, nếu số lượng trường được truyền vào prompt quá lớn (>50 trường) mà không kèm theo metadata mô tả ngắn gọn (`description`, `category`), LLM có thể chọn nhầm các trường rác hoặc không hiểu được đơn vị/tính chất chuỗi thời gian của trường.
- **Issue:** Ngữ cảnh trường dữ liệu trong prompt sinh biểu thức cần giữ đúng tính cô đọng, giàu ngữ nghĩa (rich metadata) mà không làm loãng prompt.
- **Root Cause:** Một số truy xuất vector trả về trường kỹ thuật phụ trợ nhưng thiếu giải thích ngắn gọn, khiến LLM suy đoán công dụng.
- **Impact:** Biểu thức sinh ra có thể phối hợp các trường dữ liệu không tương thích về mặt kinh tế (ví dụ: cộng trừ trực tiếp trường giá với trường tỷ lệ phần trăm).
- **Recommended Fix:** Đảm bảo prompt sinh biểu thức trong `generation.py` luôn kèm theo định dạng ngắn gọn: `fieldName: description (category, coverage)`.

---

### Finding 3: Kiểm Toán Tuân Thủ `LLM_PROMPT_RULES.md`
- **Evidence:**
  - Đã rà soát toàn bộ chuỗi system prompts và user prompts trong `research_synthesis.py`, `generation.py`, `reflection.py`, `remediation.py`.
  - Toàn bộ nội dung trao đổi với LLM đều là 100% Pure Standard English (chuẩn tiếng Anh kỹ thuật tài chính định lượng).
  - Không có bất kỳ công thức alpha mẫu nào bị hardcode trong prompt (Zero Sample Alpha Hardcoding).
  - Phản hồi từ chối mô phỏng (Remediation prompts) cung cấp dữ liệu định lượng (observed metrics vs thresholds) thay vì ép buộc công thức cố định.
- **Issue:** Không phát hiện vi phạm quy tắc ngôn ngữ hoặc thiên kiến mẫu.
- **Root Cause:** Hệ thống đã tuân thủ nghiêm ngặt tiêu chuẩn prompt kỹ thuật.
- **Impact:** Tích cực. LLM có đầy đủ không gian tự do sáng tạo để khám phá các biểu thức alpha mới lạ.
- **Recommended Fix:** Duy trì tiêu chuẩn này, tiếp tục kiểm toán tự động trong CI/CD.

---

## 3. Kết luận và Khuyến nghị Triển khai
1. Cải tiến `OpenAICompatibleClient` và `PureLLMResearchGenerator` với cơ chế bóc tách JSON an toàn (`extract_json_payload`) và retry nội bộ.
2. Tối ưu hóa việc truyền metadata trường dữ liệu trong `generation.py` để tối đa hóa độ chính xác kinh tế lượng của các alpha được sinh ra.
