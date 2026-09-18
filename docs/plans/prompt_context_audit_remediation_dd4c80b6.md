# Kế hoạch Khắc phục 5 Vấn đề Kiểm toán Prompt & Context (Research Run run-dd4c80b6)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-18  
**Mục tiêu:** Triển khai triệt để và sạch sẽ 5 phương án khắc phục được xác định trong báo cáo kiểm toán `docs/reports/audit_prompt_context_run_dd4c80b6.md`, tuân thủ nghiêm ngặt `docs/dev_rules/` (CLAUDE.md, LLM_PROMPT_RULES.md, AI_DOCUMENT_RULES.md, GIT.md).  

**Nguồn tham chiếu:**  
- `docs/reports/audit_prompt_context_run_dd4c80b6.md`  
- `docs/dev_rules/LLM_PROMPT_RULES.md`  
- `docs/dev_rules/CLAUDE.md`  

---

## 1. Scope & Chi tiết Thay đổi

### Finding 1: Khử hardcode công thức tĩnh trong context_compiler và generation
- **Target files:** `src/brain_research/application/context_compiler.py` (dòng 257-268) & `src/brain_research/application/generation.py` (dòng 148-165).
- **Hành động:** 
  - Xóa các chuỗi công thức mẫu cứng trong `extract_academic_math_context` (`context_compiler.py`) và thay bằng hướng dẫn cơ chế kinh tế tổng quát & danh mục operator signatures từ catalog.
  - Cập nhật `FUNDAMENTAL_TAXONOMY` (`generation.py` và `alpha_agent.py`) từ chuỗi công thức cụ thể thành các mẫu ký hiệu toán tử định danh generic (generic economic mechanism directives & dynamic operator signatures), bảo toàn tính tương thích backward import.

### Finding 2: Cải tiến Prompt Đột biến cho Alpha Agent
- **Target files:** `src/brain_research/agents/alpha_agent.py` & các prompt đột biến/chẩn đoán liên quan.
- **Hành động:** 
  - Mở rộng prompt hướng dẫn đột biến khi Sharpe ứng viên dừng ở mức 0.85-0.87 (bị tắc ở mô thức cộng tuyến tính `add(rank(...), rank(...))`).
  - Gợi ý các hướng biến đổi toán học phi tuyến (`signed_power`, `ts_zscore`, `multiply`, tỷ lệ biến động volatility ratio) để giải phóng điểm nghẽn cấu trúc.

### Finding 3: Thiết lập Cổng Thẩm định Khả thi (Feasibility Gate) tại hypothesis_agent
- **Target files:** `src/brain_research/graph/nodes/hypothesis_nodes.py` & các module thẩm định liên quan.
- **Hành động:** 
  - Bổ sung Cổng Feasibility Gate trong `hypothesis_agent` để kiểm tra 100% các `required_intents` phải giải trình (resolve) thành công sang trường/danh mục hợp lệ trong `BrainCatalog` trước khi chấp nhận thẻ giả thuyết là ACTIVE.
  - Tránh tình trạng lọt các giả thuyết thiếu trường gây lỗi `EXPRESSION_MISSING_INTENT` hoặc `ALLOCATION_CONTRACT_BLOCKED`.

### Finding 4: Bóc tách cấu trúc dữ liệu chuẩn trong ResearchPacketBuilder
- **Target files:** `src/brain_research/application/research.py`.
- **Hành động:** 
  - Cập nhật `ResearchPacketBuilder` để phân tách rõ ràng các trường `title`, `abstract`, và `target_categories` thay vì lưu `None` và dồn toàn bộ văn bản thô vào `mechanism`.

### Finding 5: Lọc bỏ lỗi đã khắc phục trong Reflection Synthesis
- **Target files:** `src/brain_research/application/analysis.py`.
- **Hành động:** 
  - Cập nhật hàm tổng hợp chẩn đoán `SynthesisReflection` trong `analysis.py` để chỉ phản hồi các `rejection_reasons` chưa được giải quyết của candidate active gần nhất, loại bỏ các mã lỗi lịch sử đã khắc phục ở các candidate trước (như `LOW_SUB_UNIVERSE_SHARPE`).

---

## 2. Tiêu chí Nghiệm thu (Acceptance Criteria) & Kiểm thử

1. **TDD Red-Green-Refactor:** 
   - Thêm unit test mới dưới `tests/unit/` cho từng Finding trước khi sửa implementation.
2. **Bộ test suite:**
   - `uv run pytest tests/unit -m "not slow" -q` vượt qua 100%.
   - `uv run pytest -q` vượt qua 100%.
3. **Quy chuẩn Code & Prompt:**
   - `uv run ruff check src tests main.py` không có lỗi.
   - `uv run mypy src/brain_research main.py` không có lỗi.
   - 100% prompt thuần tiếng Anh, không hardcode sample alpha.

---

## 3. Rủi ro và Điều kiện Dừng/Rollback (Risks & Rollback Conditions)

- **Rủi ro:** Sửa `FUNDAMENTAL_TAXONOMY` có thể gây vỡ các unit tests phụ thuộc nếu key/cấu trúc dict thay đổi.  
- **Biện pháp:** Đảm bảo duy trì các keys dict (`leverage_assets`, `cashflow_profit`, `efficiency_turnover`) và số lượng phần tử phù hợp với các test contract hiện có nhưng các chuỗi phần tử mang tính generic signatures thay vì concrete formulas.
- **Rollback condition:** Nếu bất kỳ core test suite nào thất bại và không thể khắc phục trong phạm vi thiết kế, hoàn tác thay đổi về git commit trước đó.
