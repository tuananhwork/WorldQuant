# Quyết định 51: Chuẩn Hóa Dải Temperature [0.0, 2.0] Theo Chuẩn Gemini & OpenAI và Thiết Lập Rào Chắn Chống Tràn Token Trong LLM Reflection

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-09  
**Mục tiêu:** Mở rộng dải validation `temperature` trong toàn codebase lên `[0.0, 2.0]` theo chuẩn thực tế của Google Gemini 3.x và OpenAI API; nâng mức temperature mặc định cho suy luận reflection/hypothesis từ `0.0` lên `1.0` nhằm triệt tiêu hiện tượng greedy repetition degeneration (lặp token rác tràn context); bổ sung trần an toàn `max_tokens` cho structured completion.  
**Nguồn tham chiếu:**
- Trace Langfuse: `worldquant:autonomous_run: 93ddd2de02a883ee7303e1c4b7d3ef5f` (Observation: `5f288339535c6001`)
- Kết quả Probe trực tiếp trên `cli-proxy-api` (`http://127.0.0.1:8317/v1`)
- Tài liệu chuẩn của Google: `GenerateContentRequest.generation_config.temperature in [0.0, 2.0], default=1.0`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `src/brain_research/config.py`
- `src/brain_research/graph/state.py`
- `src/brain_research/application/llm.py`
- `src/brain_research/application/analysis.py`
- `src/brain_research/application/generation.py`
- `src/brain_research/agents/alpha_agent.py`
**Assumption:**
- Dải temperature `[0.0, 2.0]` là chuẩn chính thức của Google Gemini API và OpenAI `/v1/chat/completions`.
- Tại `temperature = 0.0` (Greedy Decoding), mô hình dễ rơi vào bẫy lặp vô tận (autoregressive repetition trap) khi gặp các token hiếm hoặc tàn dư checkpoint, dẫn đến tràn token (108KB).
- Tại `temperature = 1.0` (mức khuyến nghị chuẩn của Google), mô hình có đủ entropy ngẫu nhiên để tự phá vỡ chuỗi lặp rác mà vẫn đảm bảo độ chính xác của JSON schema.
- Việc đặt trần `max_tokens = 2048` cho reflection tạo thêm một lớp rào chắn an toàn cứng (hard constraint), ngăn ngừa xả rác bộ nhớ kể cả khi provider gặp sự cố.
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Architect Agent & Claude Code  
**Change log:** 2026-09-09 — Khởi tạo Quyết định 51 sau khi probe thực nghiệm dải temperature trên cli-proxy-api.

---

## 1. Bối cảnh và Dữ liệu Kiểm toán Thực nghiệm

### 1.1 Vấn đề thực tế từ Trace `93ddd2de02a883ee7303e1c4b7d3ef5f`:
Trong span `llm:SynthesisReflection` (ID: `5f288339535c6001`), mô hình đã sinh tới **108,624 bytes** (khoảng 27,000 tokens) do bị kẹt trong vòng lặp lặp lại token rác `alpha_rejectionnodecleanup_flagged_for_removal_...` hàng trăm lần cho đến khi cạn hạn ngạch token phản hồi. Hậu quả là chuỗi JSON bị cắt cụt giữa chừng, gây ra lỗi `structured completion did not match SynthesisReflection`.

### 1.2 Kết quả rà soát nguyên nhân:
- Trong `src/brain_research/application/analysis.py`, khi gọi `complete_json` cho `SynthesisReflection`, không có tham số `temperature` nào được truyền vào.
- Trong `src/brain_research/application/llm.py`, giá trị mặc định của `complete_json` là `temperature: float = 0.0`.
- Tại `0.0`, mô hình thực hiện **Greedy Decoding thuần túy**, khiến chuỗi lặp không thể tự ngắt.

### 1.3 Kết quả Probe thực nghiệm trên `cli-proxy-api` (`http://127.0.0.1:8317/v1`):
1. **Model `gemini-3.7-flash-high`**:
   - `temp = -0.1`: Lỗi 400 (`temperature must be in the range [0.0, 2.0]`).
   - `temp = 0.0, 0.5, 1.0, 1.5, 2.0`: **Thành công 200 OK**.
   - `temp = 2.1`: Lỗi 400 (`temperature must be in the range [0.0, 2.0]`).
2. **Model `gpt-5.6-luna-high`**:
   - Hỗ trợ dải `0.0 - 2.0` chuẩn OpenAI.

---

## 2. Quyết định Chốt (Final Decision)

1. **Chuẩn hóa Dải Validation Temperature lên `[0.0, 2.0]`:**
   - `src/brain_research/config.py`: Cập nhật `llm_generation_temperature = Field(default=0.7, ge=0.0, le=2.0)`.
   - `src/brain_research/graph/state.py`: Cập nhật `dynamic_temperature = Field(default=0.6, ge=0.0, le=2.0)`.
   - `src/brain_research/agents/alpha_agent.py` & `src/brain_research/application/generation.py`: Cập nhật hàm clamp trần `min(float(temp), 2.0)`.
2. **Nâng mức Temperature mặc định của `complete_json` và bổ sung `max_tokens`:**
   - `src/brain_research/application/llm.py`:
     - Chuyển `temperature: float = 0.0` thành `temperature: float = 1.0`.
     - Bổ sung tham số tùy chọn `max_tokens: int | None = None` vào `complete_json` và truyền vào payload gửi đến provider khi có giá trị.
3. **Cấu hình Reflection an toàn:**
   - `src/brain_research/application/analysis.py`:
     - Truyền rõ ràng `temperature=1.0` và `max_tokens=2048` khi gọi `complete_json` sinh `SynthesisReflection`.
4. **Bảo tồn tính chặt chẽ của biểu thức toán học:**
   - Giữ nguyên cơ chế **Dynamic Temperature** của `expression_agent` dao động trong khoảng `0.35 - 0.95` để cân bằng giữa tính hợp lệ cú pháp FASTEXPR và tính sáng tạo.
5. **Cập nhật Model trong `.env`:**
   - Cập nhật `LLM_MODEL_NAME=gemini-3.7-flash-high` để đồng bộ với phiên bản mới nhất đã được probe thành công.
