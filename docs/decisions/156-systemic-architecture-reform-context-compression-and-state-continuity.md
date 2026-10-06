# Quyết định Kiến trúc 156: Cải Tổ Cơ Chế Tổng Thể: Tinh Gọn Ngữ Cảnh LLM, Khắc Phục Đứt Gãy Vòng Đời State Và Chuẩn Hóa Cổng Tối Ưu Hóa

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-02  
**Tác giả / Agent:** Lead Quantitative Systems Architect & Research Director  
**Mục tiêu:** Giải quyết triệt để 4 điểm nghẽn cơ chế tổng thể phát hiện qua kiểm toán toàn diện Trace `1ea4308ee5dea16bd524b27414b9eb2e` (47 LLM calls, 276.672 tokens, chỉ sinh được 13 alphas, 100% REJECTED, Sharpe trung bình âm -0.21, 0 lần chạy Optimizer):
1. **Khắc phục đứt gãy state khi đổi hypothesis (`CatalogContextUnsupportedError`):** Khi `research_decision` chuyển sang `NEW_HYPOTHESIS`, hệ thống bắt buộc phải dọn dẹp sạch `allocation_contract`, `field_intent_map`, `selected_prompt_fields` cũ khỏi `GraphState`. Trong `generator.py`, xóa bỏ việc áp đặt ràng buộc contract cũ lên hypothesis mới để chấm dứt tình trạng toàn bộ iteration bị `BLOCKED` ngay lập tức.
2. **Tinh gọn ngữ cảnh và giải phóng áp lực mô hình (Context Compression & Prompt Purification):** Cắt giảm kích thước System Prompt từ 11.103 ký tự xuống < 3.500 ký tự (giảm >65% token rác); xóa bỏ triệt để các chỉ thị mâu thuẫn như `"TRIVIAL PARAMETER MUTATION FORBIDDEN: You MUST perform structural mutation by altering core operators..."` trong `expression_nodes.py:630` vốn ép buộc modeler sinh công thức 5 tầng quái dị; áp đặt giới hạn độ sâu biểu thức AST $\le 5$ để đảm bảo tính tinh giản (parsimonious).
3. **Nâng ngưỡng kích hoạt Refine (Anti-Premature Refinement):** Chỉ kích hoạt nhánh `CONTINUE_HYPOTHESIS` / `REFINE` (Strategist + Modeler) khi ứng viên đạt Sharpe tối thiểu $\ge 0.70$ (hoặc $\ge 0.60 \times \text{min\_sharpe\_policy}$). Với các ứng viên Sharpe yếu (< 0.70), bắt buộc tiêu thụ hết `candidate_queue` hoặc sinh các góc nhìn trực giao (Exploration) thay vì dồn lực ép hàm phi tuyến gây sụp đổ thành Sharpe âm sâu (-0.73).
4. **Triệt tiêu bẫy sửa cú pháp (AST Syntax Pre-Sanitization):** Thay vì gọi `SyntaxRepairResponse` tới 13 lần tốn kém token và hợp thức hóa công thức độc hại, bổ sung bộ tiền xử lý cú pháp AST tự động chuyển đổi các toán tử so sánh infix (`>`, `<`, `>=`, `<=`, `==`, `!=`) thành các hàm FASTEXPR chuẩn (`greater`, `less`...) trước khi kiểm tra cú pháp; nếu biểu thức vẫn sai hỏng cấu trúc thì loại bỏ ngay (fail-fast).

**Nguồn tham chiếu:**
- Báo cáo kiểm toán trace Langfuse `1ea4308ee5dea16bd524b27414b9eb2e`
- Quy tắc thiết kế prompt: `docs/dev_rules/LLM_PROMPT_RULES.md`
- Quy tắc phát triển: `CLAUDE.md`, `docs/dev_rules/AI_DOCUMENT_RULES.md`
- Quyết định kiến trúc liên quan: ADR-112, ADR-124, ADR-149, ADR-152, ADR-154, ADR-155

**Phạm vi tác động:**
- `src/brain_research/graph/nodes/expression_nodes.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/application/generation/generator.py`
- `src/brain_research/application/ast_validator.py`
- `tests/unit/test_systemic_architecture_reform_adr156.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Kiểm toán Trace `1ea4308ee5dea16bd524b27414b9eb2e` cho thấy các điểm nghẽn nghiêm trọng sau:

1. **Hiện tượng Chết Tức Thì Do Dữ Liệu Rác Cũ (`CatalogContextUnsupportedError`):**
   - Tại cuối `worldquant:iteration-1` và giữa `worldquant:iteration-2`, sau khi các ứng viên cũ bị loại, `research_decision` quyết định `NEW_HYPOTHESIS`.
   - Tuy nhiên, trong đồ thị LangGraph, `GraphState` truyền sang node `expression_agent` vẫn giữ nguyên `allocation_contract` của hypothesis cũ.
   - Khi `generator.generate()` chạy (tại `generator.py:937-945`), nó kiểm tra `allocation_contract_data and not compat_dict.get("catalog_supported", False)` và ném ra `CatalogContextUnsupportedError: the scoped catalog cannot support the requested hypothesis`.
   - Node `expression_agent` bị `BLOCKED`, nhảy thẳng sang `persist_memory` và kết thúc iteration mà không sinh được một alpha nào! Cả 2 iteration đều bị cụt ngủn, chỉ có 13 alpha được mô phỏng.

2. **Quá Tải Ngữ Cảnh & Đội Ngũ Chỉ Thị Mâu Thuẫn (Context Bloat & Pressure):**
   - System prompt dài tới 11.103 ký tự, User prompt dài 17.700 ký tự (~6.800 tokens).
   - Trong `expression_nodes.py:630`, hệ thống nhồi chỉ thị:
     `"TRIVIAL PARAMETER MUTATION FORBIDDEN: You MUST perform structural mutation by altering core operators... or combining independent new signal factors"`
   - Đồng thời Strategist ra lệnh văn xuôi đòi hỏi nhân tỷ số tái đầu tư vốn với độ phân tán ước tính và z-score giá.
   - Modeler bị áp lực phải kết hợp tất cả các thành phần này, sinh ra biểu thức 5 tầng lồng nhau:
     `group_neutralize(ts_decay_linear(multiply(divide(multiply(group_rank(sales_estimate_dispersion,subindustry),group_rank(cashflow_efficiency_rank_derivative,subindustry)),max(group_rank(divide(multiply(-1,cashflow_invst),max(cashflow_op,10000)),subindustry),0.05)),group_rank(ts_zscore(close,20),subindustry)),10),subindustry)`
     Biểu thức này sụp đổ hoàn toàn trong mô phỏng: **Sharpe = -0.73, Fitness = -0.43, Lỗ -$2.17 Triệu**.

3. **Cạm Bẫy Sửa Cú Pháp (The Syntax Repair Trap):**
   - Modeler liên tục sinh toán tử infix `>` trong `if_else(...)`. Hệ thống phải gọi LLM sửa cú pháp tới 13 lần (tiêu tốn ~40.000 tokens output vô ích).
   - Việc sửa cú pháp chỉ bọc thêm hàm `max()`, hợp thức hóa một biểu thức độc hại về mặt kinh tế để đưa vào mô phỏng.

4. **Refine Quá Sớm Cho Ứng Viên Yếu:**
   - Ứng viên ban đầu chỉ đạt Sharpe = 0.29 nhưng đã kích hoạt toàn bộ chu trình Refinement phức tạp thay vì tiếp tục khám phá các góc nhìn khác trong `candidate_queue`.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Làm Sạch State Khi Chuyển Sang `NEW_HYPOTHESIS`
1. Trong `src/brain_research/graph/nodes/decision_nodes.py`:
   Khi `research_decision` quyết định `NEW_HYPOTHESIS`:
   - Reset hoàn toàn các trường: `allocation_contract = None`, `field_intent_map = None`, `selected_prompt_fields = None`, `hypothesis_card = None`, `candidate_queue = []`, `candidate = None`.
2. Trong `src/brain_research/application/generation/generator.py`:
   - Không kiểm tra ràng buộc `allocation_contract_data` nếu contract đó không khớp với `packet.packet_id` hoặc `hypothesis_id` hiện tại.

### 2.2. Tinh Gọn Ngữ Cảnh & Xóa Bỏ Chỉ Thị Mâu Thuẫn
1. Xóa bỏ hoàn toàn chuỗi chỉ thị `"TRIVIAL PARAMETER MUTATION FORBIDDEN..."` trong `src/brain_research/graph/nodes/expression_nodes.py`.
2. Nén và cô đọng `system_prompt` trong `generator.py`:
   - Loại bỏ các đoạn văn giải thích dài dòng trùng lặp về Fitness và Denominator.
   - Giữ lại các nguyên lý toán học cốt lõi (Dimensionless Ratio, Directional Symmetry) ngắn gọn, súc tích (<3.500 ký tự).
   - Bổ sung ràng buộc cú pháp: Giới hạn độ sâu AST $\le 5$ (AST depth limit), cấm lồng quá 2 tầng toán tử nhân chia liên tiếp.

### 2.3. Chuẩn Hóa Cổng Kích Hoạt Refinement (Anti-Premature Refinement)
1. Trong `src/brain_research/graph/nodes/decision_nodes.py`:
   - Chỉ cho phép đưa ra quyết định `CONTINUE_HYPOTHESIS` (kích hoạt Refine) nếu ứng viên đạt:
     $$\text{Sharpe} \ge \max(0.70, 0.60 \times \text{min\_sharpe\_policy})$$
   - Nếu Sharpe $< 0.70$: Bắt buộc tiếp tục tiêu thụ các ứng viên độc lập trong `candidate_queue`. Nếu queue rỗng, chuyển hướng sang `NEW_HYPOTHESIS`.

### 2.4. Tiền Xử Lý Cú Pháp Tự Động & Chấm Dứt Vòng Lặp Syntax Repair
1. Trước khi đưa biểu thức do LLM sinh ra vào `compiler.validate()`, tự động áp dụng hàm tiền xử lý AST Regex chuẩn hóa:
   - Chuyển đổi `a > b` thành `greater(a, b)`
   - Chuyển đổi `a < b` thành `less(a, b)`
   - Chuyển đổi `a >= b` thành `greater_equal(a, b)`
   - Chuyển đổi `a <= b` thành `less_equal(a, b)`
2. Nếu biểu thức vẫn không hợp lệ sau khi chuẩn hóa cơ bản, loại bỏ ngay (fail-fast) mà không gọi `SyntaxRepairResponse` quá 1 lần.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Ưu điểm:**
  - Tiết kiệm 60-70% chi phí token và thời gian suy luận của LLM.
  - Loại bỏ hoàn toàn lỗi đứt gãy `CatalogContextUnsupportedError`, đảm bảo vòng lặp 5 iteration chạy trơn tru từ đầu đến cuối.
  - Ngăn chặn việc sinh ra các biểu thức quái thai 5 tầng lồng nhau gây Sharpe âm nặng.
  - Tập trung năng lực tính toán và quota mô phỏng vào các alpha thực sự có triển vọng (Sharpe $\ge 0.70$).
- **Rủi ro & Giảm thiểu:**
  - *Rủi ro:* Một số alpha Sharpe 0.30 - 0.60 sẽ không được refine.
  - *Giảm thiểu:* Bản chất alpha Sharpe < 0.70 thường là tín hiệu nhiễu; việc tiêu thụ các nhánh thăm dò khác trong queue mang lại xác suất tìm thấy alpha thực sự tốt cao hơn nhiều.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Unit Tests (`tests/unit/test_systemic_architecture_reform_adr156.py`):**
   - Xác nhận khi chuyển sang `NEW_HYPOTHESIS`, state cũ được làm sạch và `CatalogContextUnsupportedError` không bị ném ra.
   - Xác nhận System Prompt trong `generator.py` có độ dài $< 4.000$ ký tự và không chứa chỉ thị `TRIVIAL PARAMETER MUTATION FORBIDDEN`.
   - Xác nhận ứng viên Sharpe < 0.70 không bị ép vào nhánh Refine mà tiêu thụ queue tiếp theo.
   - Xác nhận tiền xử lý cú pháp tự động chuyển `>` thành `greater` thành công.
2. **Bộ Kiểm thử Toàn diện:**
   - 100% fast unit tests đạt PASS.
   - Ruff linting và compileall kiểm tra cú pháp sạch lỗi 100%.
