# Quyết định Kiến trúc: Khắc Phục Lỗi Cắt Cụt Prompt, Khử Thiên Kiến Biểu Thức Mẫu và Đồng Bộ Ngữ Nghĩa Giữa Giả Thuyết & Danh Mục Trường

**Mã quyết định:** DECISION-52  
**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-09  
**Mục tiêu:** Khắc phục triệt để các lỗi nghiêm trọng phát hiện qua phân tích span trace Langfuse `2900e53f1e36e240d7fe4db01e291578`:
1. Sửa lỗi cắt chuỗi thô bạo (`[:300]`, `[:350]`) làm què câu văn và sinh rác ngữ pháp (`", in"`, `"over a 20-day hor"`) trong prompt gửi tới LLM.
2. Khử bỏ hoàn toàn các biểu thức mẫu hardcoded (`add(field, 0.001)`, `subtract(1, price-expression)`) và mẫu cấu trúc (`*(*(*(...)))`, `ts_decay_linear(...)`) trong prompt theo chuẩn `docs/dev_rules/LLM_PROMPT_RULES.md`.
3. Gỡ bỏ 5 Archetypes cố định trong System Prompt để chấm dứt mâu thuẫn tự triệt tiêu trong prompt, đảm bảo tính generic sáng tạo.
4. Thiết lập Feasibility Gate đối chiếu Giả thuyết với Catalog fields khả dụng, ngăn chặn việc sinh giả thuyết đòi hỏi các trường vĩ mô/ngoài catalog (như T10Y2Y, vàng, inflation expectation) khi chạy trên universe cổ phiếu; đồng thời bảo tồn và truyền tiếp `hypothesis` do LLM điều chỉnh trong `GeneratedAlphaBatch`.
5. Chuẩn hóa schema và reflection context trong `SynthesisReflection` (bảo đảm trường `next_actions` luôn hiện diện; sửa lỗi chẩn đoán giả định quy chụp market cap là mẫu số không bị chặn).

**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- Trace Langfuse: `2900e53f1e36e240d7fe4db01e291578`
- Các file span: `19_GENERATION_llm_HypothesisFormulation_7b54171d.json`, `14_GENERATION_llm_GeneratedAlphaBatch_866851e6.json`, `08_GENERATION_llm_SynthesisReflection_afedce59.json`

**Assumption:**
- Các mô hình Foundation LLM (Gemini 3.6/3.7 Flash High) tuân thủ cú pháp FASTEXPR và JSON schema tốt nhất khi ngữ cảnh tiếng Anh hoàn chỉnh, mạch lạc về cú pháp (không có câu cụt) và giả thuyết thống nhất với danh mục trường thực tế.
- Việc cắt chuỗi văn bản nghiên cứu cần tôn trọng ranh giới câu (sentence boundary) hoặc từ hoàn chỉnh, không bao giờ cắt giữa chừng một từ hay để lại dấu phẩy lơ lửng.

**Người/agent tạo:** Subagent Trace & Remediation  
**Change log:** 2026-09-09 — Khởi tạo quyết định sau phân tích chuyên sâu trace Langfuse 2900e53f1e36e240d7fe4db01e291578.

---

## 1. Bối cảnh và Vấn đề (Context & Problem Statement)

Qua đợt kiểm tra độc lập trên trace Langfuse thực tế `2900e53f1e36e240d7fe4db01e291578` (vòng lặp `iteration-1`):
1. **Lỗi cắt cụt chuỗi thô bạo (String Truncation Bug):**
   - Tại `src/brain_research/application/context_compiler.py:173-174`, mã nguồn dùng `mechanism[:300]` và `empirical_text[:350]`. Hệ quả là cắt đôi từ *"institutional"* thành *"in"*, để lại câu cụt vô nghĩa: `", in"`.
   - Tại `src/brain_research/graph/autonomous.py:808`, mã nguồn dùng `h[:300]` cắt ngang các giả thuyết cũ trong bộ nhớ, để lại các từ cụt: `"over a 20-day hor"`, `"return spre"`, `"[Refined: Eliminate sub-universe "`.
2. **Vi phạm Nguyên tắc 2 của `LLM_PROMPT_RULES.md` (Sample Formula & Structural Bias):**
   - Tại `src/brain_research/application/generation.py:1813`, System Prompt chứa: `"Never use add(field, 0.001) or subtract(1, price-expression) as an unverified denominator guard..."`. Nêu đích danh biểu thức mẫu vi phạm quy chuẩn khử thiên kiến.
   - Tại `src/brain_research/application/context_compiler.py:1364-1402`, feedback tương quan in ra các mẫu như `*(*(*(...)))`, `ts_decay_linear(*(-(...)))`, `ts_decay_linear(...)`, trực tiếp mớm tên toán tử và cấu trúc cho LLM.
3. **Mâu thuẫn nội tại trong System Prompt về Archetypes (Nguyên tắc 3):**
   - Tại `src/brain_research/application/generation.py:1822-1827`, prompt áp đặt cứng "5 Orthogonal Structural Archetypes", nhưng ngay dòng sau (1828) và cuối prompt (1878) lại yêu cầu "without forcing any named archetype".
4. **Mâu thuẫn ngữ nghĩa nghiêm trọng giữa Giả thuyết và Catalog:**
   - Giả thuyết sinh ra từ bài báo học thuật đòi hỏi độ nhạy đường cong lợi suất (`T10Y2Y`), lạm phát vàng/hàng hóa và giá mục tiêu chuyên gia (`target_price`). Nhưng Catalog cổ phiếu TOP500 USA chỉ có các trường báo cáo tài chính cơ bản và giá khối lượng, không có bất kỳ chuỗi vĩ mô hay `target_price` nào.
   - LLM trong `GeneratedAlphaBatch` buộc phải tự chế ra một giả thuyết khác trong output để khớp với fields. Tuy nhiên, hệ thống điều phối lại bỏ rơi giả thuyết này, tiếp tục truyền giả thuyết T10Y2Y cũ cho khâu đánh giá và phản chiếu.
5. **SynthesisReflection lỗi schema và chẩn đoán phi lý:**
   - Output của `SynthesisReflection` bỏ sót hoàn toàn trường bắt buộc `next_actions`.
   - Hệ thống chẩn đoán gán lỗi "mẫu số không bị chặn" cho `cap` (vốn hóa thị trường TOP500 US) – một giả định phi lý về mặt tài chính.

---

## 2. Quyết định Kỹ thuật (Architectural & Technical Decisions)

### 2.1. Cắt chuỗi tôn trọng ranh giới câu (Sentence-Boundary Aware Truncation)
- Xây dựng hàm tiện ích chuẩn `truncate_at_sentence_boundary(text: str, max_chars: int, fallback_min_chars: int = 60) -> str`:
  - Tìm ranh giới kết thúc câu gần nhất (`. `, `! `, `? `, hoặc xuống dòng) không vượt quá `max_chars`.
  - Nếu không có dấu câu phù hợp, ngắt tại ranh giới từ (word boundary) gần nhất và thêm dấu chấm, tuyệt đối không cắt ngang giữa từ.
  - Loại bỏ hoàn toàn mọi biểu thức cắt cứng `str[:300]` tại `context_compiler.py` và `autonomous.py`.

### 2.2. Khử bỏ toàn bộ Formula Patterns & Operator Priming trong Prompts
- Trong `src/brain_research/application/generation.py`:
  - Thay thế chỉ thị cấm `add(field, 0.001)` bằng nguyên tắc định tính generic:
    *"Never insert arbitrary numerical smoothing constants or ungrounded scalar shifts as denominator guards; rely on catalog unit bounds, mathematical definitions, and policy-gated operators."*
- Trong `src/brain_research/application/context_compiler.py` (`compress_correlation_feedback`):
  - Thay vì in ra tên toán tử cụ thể (`ts_decay_linear`) và mẫu regex rác (`*(*(*(...)))`), hệ thống sẽ tóm tắt mức độ tương quan và định hướng đa dạng hóa mang tính trừu tượng toán học (ví dụ: điều chỉnh chân trời lookback, hoán đổi giữa ranking theo nhóm ngành và biến đổi chuỗi thời gian, đa dạng hóa nhân tố rủi ro).

### 2.3. Khử bỏ 5 Archetypes cố định, giải quyết triệt để mâu thuẫn Prompt
- Xóa bỏ danh sách cứng "5 Orthogonal Structural Archetypes" trong System Prompt của `generation.py`.
- Duy trì định hướng khám phá generic, khuyến khích LLM tự do áp dụng các phép biến đổi toán học phi tuyến, tương quan thống kê, hồi quy hoặc điều kiện hóa theo chế độ thị trường (regime conditioning) phù hợp với cơ chế kinh tế của giả thuyết.

### 2.4. Feasibility Check và Bảo Toàn Lineage Giả Thuyết
- Bổ sung kiểm tra tính khả thi danh mục (Catalog Feasibility Check) khi liên kết Giả thuyết và Catalog Fields:
  - Khi `_select_prompt_fields` phát hiện tỷ lệ khớp proxy của giả thuyết dưới ngưỡng tối thiểu, cảnh báo và ưu tiên các trường có tính năng kinh tế tương đương hoặc điều hướng giả thuyết.
  - Tại `src/brain_research/graph/autonomous.py`, khi `GeneratedAlphaBatch` trả về trường `hypothesis` đã được LLM điều chỉnh cho phù hợp với tập trường thực tế, hệ thống **bảo toàn và cập nhật** `hypothesis` này vào `AlphaCandidate` và `ResearchPacket`, truyền tiếp cho khâu Simulation, Evaluation và Reflection.

### 2.5. Schema Contract Guard cho SynthesisReflection & Sửa Chẩn Đoán Vốn Hóa
- Kiểm tra tính đầy đủ của JSON output từ `SynthesisReflection`. Nếu thiếu `next_actions`, tự động bổ sung danh sách hành động hợp lý dựa trên kết quả kiểm định.
- Trong hệ thống chẩn đoán (`diagnosis.py`), loại trừ trường `cap` (market capitalization) và các trường quy mô vốn hóa lớn khỏi danh sách "unconstrained denominator / zero division danger" khi chạy trên các Universe lớn (TOP500, TOP1000, TOP3000).

---

## 3. Kế hoạch Kiểm thử & Nghiệm thu (Acceptance Criteria)

1. **Sentence Boundary Truncation Test:** Các chuỗi văn bản dài được nén/cắt không bao giờ kết thúc bằng từ cụt hay dấu phẩy lơ lửng.
2. **Prompt Purity Test:**
   - 100% tiếng Anh kỹ thuật, không chứa bất kỳ từ ngữ tiếng Việt nào.
   - Không chứa `add(field, 0.001)`, `subtract(1, ...)`, `ts_decay_linear(...)`, `*(*(*(...)))` hay bất kỳ mẫu biểu thức hardcode nào.
   - Không chứa danh sách cứng 5 archetypes trong System Prompt.
3. **Hypothesis Propagation Test:** Khi LLM cập nhật hypothesis trong `GeneratedAlphaBatch`, Candidate lưu giữ đúng hypothesis đã cập nhật.
4. **Reflection Schema Test:** `SynthesisReflection` luôn trả về đầy đủ các trường bắt buộc, bao gồm `next_actions`.
5. **Test Suite:** Toàn bộ unit tests hiện có và tests mới viết phải pass 100%, `ruff` và `mypy` sạch.
