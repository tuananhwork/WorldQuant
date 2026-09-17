# Kế hoạch Khắc phục Prompt/Context LLM & Data Flow (Iteration 2)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-17  
**Mục tiêu:** Khắc phục lỗi phá hủy cơ chế Pivot do cổng `_hypothesis_statement_consistent`, đồng bộ hàng đợi `hypothesis_queue` với LLM pivot, loại bỏ hoàn toàn các hướng dẫn toán tử hardcode còn sót lại trong `analysis.py` và `expression_nodes.py`, và đảm bảo pipeline V2 hoạt động thuần thục.  
**Nguồn tham chiếu:**
- `docs/reports/iter2_audit_report.md`
- `docs/specs/prompt_context_audit_run2.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

**Giả định (Assumptions):**
- Đã hoàn tất các sửa đổi từ Iteration 1.
- Không thay đổi hợp đồng API WorldQuant Brain hay kiến trúc LangGraph Checkpoint.

**Người/Agent thực hiện:** Implementation Agent

---

## 1. Phạm vi Sửa đổi (Scope)

### 1.1 Khôi phục Cơ chế Pivot tại `hypothesis_nodes.py`
- Lỗi: Khi LLM pivot sinh ra một giả thuyết mới (với statement hoàn toàn khác với giả thuyết cũ đã bị falsified), cổng `_hypothesis_statement_consistent` phát hiện sự khác biệt và loại bỏ `formulation`, ghi đè lại statement cũ của packet.
- Giải pháp: Chỉ áp dụng kiểm tra `_hypothesis_statement_consistent` khi đang refine cùng một giả thuyết. Khi `is_pivot` là True hoặc khi tạo giả thuyết mới, chấp nhận statement mới do LLM sinh ra mà không so sánh từ vựng với statement cũ đã bị rejection.

### 1.2 Ưu tiên Gọi LLM Pivot trước Hàng đợi Queue Cũ
- Lỗi: Hàng đợi `hypothesis_queue` chứa các giả thuyết cũ bị pop ra sử dụng trước khi node kiểm tra `should_formulate_llm`, khiến LLM không được gọi để pivot.
- Giải pháp: Khi quyết định là PIVOT hoặc NEW_HYPOTHESIS, ưu tiên gọi LLM formulation call trước để tạo giả thuyết mới mang cơ chế trực giao với failure mode trước đó.

### 1.3 Loại bỏ Triệt để Hướng dẫn Toán tử Hardcode trong Diagnostic Prescriptions
- Lỗi: `analysis.py` và `expression_nodes.py` vẫn tạo các câu hướng dẫn chứa tên toán tử cụ thể (như `ts_mean`, `group_neutralize`, `ts_decay_linear`, `clip`, `quantile`, `max(abs(...))`).
- Giải pháp: Chuyển toàn bộ câu hướng dẫn phản hồi chẩn đoán thành thông điệp đánh đổi định lượng tổng quát (generic quantitative trade-offs).

---

## 2. Tiêu chí Chấp nhận (Acceptance Criteria) & Kiểm thử

1. Giả thuyết mới sinh ra từ LLM pivot (`PIVOT`) không bị hủy bỏ bởi `_hypothesis_statement_consistent`.
2. Không còn bất kỳ tên toán tử hardcode nào trong chuỗi `actionable_prescription` hoặc `forbid_triv_msg`.
3. AST validator bác bỏ các biểu thức có tham số time-series `< 1` (ví dụ `0`).
4. Tất cả unit tests liên quan pass 100% (`uv run pytest tests/unit -m "not slow" -q`).

---

## 3. Kế hoạch Hoàn tác (Rollback / Stop Conditions)

Nếu có bất kỳ lỗi regression nào phát sinh trong quá trình chạy test, revert commit và khôi phục trạng thái làm việc an toàn.
