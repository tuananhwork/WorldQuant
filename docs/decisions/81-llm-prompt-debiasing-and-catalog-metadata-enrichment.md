# Quyết định Kiến trúc 81: Loại bỏ Thiên kiến Công thức Mẫu trong Prompts (Prompt De-biasing) & Bổ sung Metadata Trường Dữ liệu Động

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-23  
**Tác giả / Agent:** Prompt Engineering & LLM Architecture Auditor  
**Mục tiêu:** Loại bỏ triệt để các công thức mẫu / sample alpha hardcoded trong prompt của `GeneratedAlphaBatch` để tuân thủ tuyệt đối quy định `LLM_PROMPT_RULES.md`, làm giàu thông tin metadata trường dữ liệu (phân loại Category, Đơn vị, Bản chất dòng tiền vs vị thế, Độ phủ), và bổ sung cơ chế cắt tỉa ngữ cảnh (Context Compaction) cho các vòng lặp kéo dài.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- Audit Report Trace `c11ec7ff418bca39b026bcbdea048d58`
- `src/brain_research/application/generation.py`
- `src/brain_research/application/context_compiler.py`
- `src/brain_research/application/hypothesis_planning.py`
- `src/brain_research/application/research_synthesis.py`
**Phạm vi tác động:** `src/brain_research/application/`, `src/brain_research/agents/`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong đợt kiểm toán Trace `c11ec7ff418bca39b026bcbdea048d58`, Subagent kiểm toán Prompt đã phát hiện 3 điểm thiếu sót lớn:
1. **Vi phạm quy tắc cốt lõi `LLM_PROMPT_RULES.md`:**  
   Prompt `llm:GeneratedAlphaBatch` chứa sẵn một khối `HIGH-PERFORMING SIGNAL LINEAGE TOPOLOGY` với các công thức mẫu cụ thể:
   `rank(group_neutralize(ts_decay_linear(group_rank(multiply(group_rank(divide(sales,...)))))))`.  
   Điều này trực tiếp vi phạm nguyên tắc *"Zero Sample Alpha Hardcoding: Tuyệt đối không bias / hardcode các sample alpha hoặc công thức mẫu vào prompt"*.
2. **Context Starvation về Metadata Data Fields:**  
   Danh mục trường dữ liệu truyền cho AlphaAgent chỉ là danh sách tên chuỗi thô (`actual_sales_value_quarterly`, `implied_volatility_put_30`, `working_capital`). LLM không biết trường nào là dòng tiền quý (cần so sánh `ts_delta` hoặc chuẩn hóa theo tài sản), trường nào là giá trị tích lũy (stock variable), trường nào có thể mang giá trị âm hoặc 0 (cần `max(abs(...), 0.0001)`).
3. **Bùng nổ Token do Lịch sử Chưa Thu gọn (Context Explosion):**  
   Tại các vòng lặp sau (Iteration 15-18), prompt của `llm:SynthesisReflectionDecision` phình to lên tới 25,059 tokens (67.2 KB) do chèn toàn bộ danh sách thô của hàng chục thí nghiệm và phát hiện cũ mà không có cơ chế tóm tắt thu gọn.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Thanh lọc 100% Khối Sample Alpha Exemplars khỏi Prompt Templates**:
   - Trong `src/brain_research/application/generation.py` và `context_compiler.py`:
     - Xóa bỏ hoàn toàn khối `HIGH-PERFORMING SIGNAL LINEAGE TOPOLOGY` chứa công thức cụ thể.
     - Thay thế bằng mô tả trừu tượng về ngữ pháp toán tử FASTEXPR hợp lệ (`ALLOWED_OPERATOR_GRAMMAR`) và trực giác kinh tế tổng quát (economic intuition: e.g. Quality, Momentum, Value, Liquidity, Volatility).
2. **Làm giàu Metadata cho Danh mục Trường Động (Dynamic Field Metadata Injection)**:
   - Cung cấp cho LLM thông tin trường có cấu trúc:
     - `name`: Tên trường FASTEXPR.
     - `category`: Phân loại (e.g. Fundamental Income, Balance Sheet, Price-Volume, Option Implied Volatility, Analyst Sentiment).
     - `nature`: Bản chất dữ liệu (`FLOW_QUARTERLY`, `POINT_IN_TIME_STOCK`, `MARKET_DAILY`).
     - `handling_hint`: Gợi ý tiền xử lý an toàn (e.g. `Use max(abs(field), 1e-4) as denominator`, `Use ts_backfill(..., 60) for fundamental quarterly data`).
3. **Tích hợp Thu gọn Ngữ cảnh Tự động (Context Window Compaction)**:
   - Trong `research_synthesis.py` và `hypothesis_planning.py`: Giới hạn danh sách lịch sử truyền vào prompt chỉ giữ lại:
     - Top 5 thí nghiệm có Sharpe cao nhất.
     - Top 3 thất bại mang tính hệ thống gần nhất với tóm tắt 1 dòng.
     - Tóm tắt cô đọng (executive summary) của `research_memory` thay vì kết xuất toàn bộ JSON thô.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:** Đảm bảo 100% tuân thủ chính sách prompt chuẩn hóa của dự án, mở khóa năng lực sáng tạo của mô hình ngôn ngữ trên các nhóm toán tử phi truyền thống, giảm 60-70% chi phí token trong các vòng lặp dài.
- **Rủi ro & Biện pháp kiểm soát:**
  - *LLM sinh biểu thức không hợp lệ cú pháp:* Bắt buộc kiểm duyệt qua `fastexpr:ast_validation` trước khi chấp nhận.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **AC-1:** Không còn bất kỳ công thức mẫu hoặc ví dụ biểu thức cụ thể nào trong toàn bộ mã nguồn `generation.py`, `context_compiler.py`, `alpha_agent.py`.
2. **AC-2:** Prompt chứa metadata phân loại trường dữ liệu và gợi ý tiền xử lý an toàn.
3. **AC-3:** Độ dài prompt của `SynthesisReflectionDecision` tại các vòng lặp lớn không vượt quá 6,000 tokens.
4. **AC-4:** Kiểm tra linting và unit tests liên quan đến prompt compilation đạt 100% pass rate.
