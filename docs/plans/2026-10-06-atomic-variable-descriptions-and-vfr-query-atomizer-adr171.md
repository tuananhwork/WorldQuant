# Kế hoạch Triển khai: Phân Tách Mô Tả Dữ Liệu Đơn Nguyên Tử (Atomic Variable Descriptions) Và Bóc Tách Bộ Truy Vấn Đa Khái Niệm - ADR-171

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-06  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** 
1. Giải quyết triệt để lỗi "Mô tả gộp đa khái niệm" (Multi-Concept Compound Description Trap) phát hiện qua kiểm toán Trace `56c5bfc4ec521dee05de1e668a591a1f`, nơi LLM gộp 3 biến số khác nhau vào 1 câu văn dài ("Quarterly cash flow, deferred taxes, and asset scale metrics") làm loãng vector embedding và khiến Qdrant match nhầm sang biến cổ tức/EBITDA thay vì trường dòng tiền thật (`cashflow_op`).
2. Thiết lập cơ chế phòng vệ 2 lớp:
   - **Lớp 1 (Chỉ thị trừu tượng trong Prompt)**: Cưỡng chế nguyên lý "Mỗi phần tử trong `target_data_descriptions` chỉ được mô tả đúng 1 biến số tài chính duy nhất (Atomic Single-Variable Directive)".
   - **Lớp 2 (Bộ tiền xử lý Python Deterministic)**: Tự động tách các câu ghép (chứa liên từ `and`, `with`, dấu phẩy) thành các truy vấn đơn nguyên tử trước khi gọi Qdrant Vector Search.
3. Tuyệt đối tuân thủ `docs/dev_rules/LLM_PROMPT_RULES.md`: 100% tiếng Anh, generic, không hardcode tên trường cụ thể.

**Nguồn tham chiếu:** ADR-165, ADR-170; Trace thực nghiệm `56c5bfc4ec521dee05de1e668a591a1f`; `src/brain_research/graph/nodes/hypothesis_nodes.py`; `src/brain_research/application/context_compiler.py`.  
**Phạm vi tác động:** `hypothesis_nodes.py`, `context_compiler.py`, `tests/unit/`.

---

## 1. Bản chất Kỹ thuật & Bằng chứng Thực nghiệm (Root Cause Analysis)

### 1.1. Hiện tượng từ Trace `56c5bfc4`
- Giả thuyết: *Cash Flow-Driven Operating Profitability Persistence*.
- Mô tả LLM xuất ra: `"Quarterly cash flow from operations, deferred taxes, and asset scale metrics from fundamental statements"`.
- **Hậu quả Vector Embedding**:
  - Khi nhúng một câu gộp cả *cash flow* + *deferred taxes* + *asset scale*:
  - Vector trung bình bị kéo lệch tâm (centroid drift), khoảng cách cosine similarity tới `cashflow_op` bị tụt hạng.
  - Qdrant lại match trúng `avg_ebitda_quarterly_estimate` và `anl4_fs_detail_estimates_basic_af_v4_nd_div_mean` (Dự báo cổ tức).
  - Kết quả: Alpha mất đi chân kiềng dòng tiền thực tế, sinh ra biểu thức tăng trưởng cổ tức khiến **Sharpe âm -0.95 (Sim #1)**.

### 1.2. Giải pháp Phòng vệ Hai Lớp (Two-Layer Defense Architecture)

#### Lớp 1: Atomic Variable Description Directive trong Hypothesis System Prompt
- Bổ sung nguyên lý trừu tượng vào System Prompt của `hypothesis_agent` (cả luồng khởi tạo và luồng pivot):
  ```
  - ATOMIC VARIABLE DESCRIPTIONS: Every item in target_data_descriptions MUST describe exactly ONE single financial variable or accounting concept in isolation (e.g. 1 item for operating cash flow, 1 item for total assets, 1 item for option implied volatility skew). NEVER combine multiple variables or conjunctions ('and', 'alongside', 'as well as') into a single compound description item.
  ```

#### Lớp 2: Deterministic Pre-Splitter trong Python (`context_compiler.py`)
- Trước khi thực hiện Stratified VFR:
  - Nếu một chuỗi mô tả $D_i$ chứa các liên từ gộp (`", and "`, `" alongside "`, `" as well as "`, `", with "`), hàm `_atomize_data_descriptions` tự động tách câu đó thành các truy vấn đơn lẻ:
    - Câu gốc: *"Quarterly cash flow from operations, deferred taxes, and asset scale metrics"*
    - Tách thành:
      1. *"Quarterly cash flow from operations"* $ightarrow$ Vector match chuẩn xác 100% vào `cashflow_op`!
      2. *"Deferred taxes from fundamental statements"* $ightarrow$ Match vào thuế hoãn lại.
      3. *"Asset scale metrics from fundamental statements"* $ightarrow$ Match vào `total_assets`.
- Điều này bảo đảm ngay cả khi LLM vô tình viết câu dài, hệ thống Python vẫn tự động phân tách thành các atomic query để Vector Search hoạt động với độ chính xác cao nhất.

---

## 2. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. `_atomize_data_descriptions` tách chính xác các câu ghép phức thành danh sách các truy vấn đơn nguyên tử.
2. Vector search với truy vấn đơn nguyên tử `"Quarterly cash flow from operations"` luôn thu về trường dòng tiền cơ bản (`cashflow_op`).
3. Bộ linter prompt (`test_prompt_lint_comprehensive.py`) đạt 100% PASS (Zero sample alpha, 100% English).
4. Toàn bộ test suite unit tests đạt 100% PASS (`exit code 0`).
