# Kế hoạch Khắc phục Prompt/Context LLM & Data Flow (Iteration 3)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-17  
**Mục tiêu:** Giải quyết dứt điểm các mâu thuẫn chỉ thị trong System Prompt, bổ sung trường phân loại nhóm (`subindustry`, `sector`) vào phạm vi trường cho phép (`allowed_context_fields`), lọc bỏ các công thức âm Sharpe khỏi mục High-Performing Lineage, và làm sạch nhiễu tài liệu ngoài ngành trong gói nghiên cứu.  
**Nguồn tham chiếu:**
- `docs/reports/iter3_audit_report.md`
- `docs/specs/prompt_context_audit_run3.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

**Giả định (Assumptions):**
- Đã hoàn tất các sửa đổi từ Iteration 1 & 2.
- Giữ nguyên giao thức API WorldQuant Brain và hợp đồng dữ liệu GraphState.

**Người/Agent thực hiện:** Implementation Agent

---

## 1. Phạm vi Sửa đổi (Scope)

### 1.1 Khắc phục Mâu thuẫn Chỉ thị Smoothing & Chuẩn hóa Prompt tại `generation.py`
- Lỗi: System prompt chứa 2 câu chỉ thị mâu thuẫn về time-series smoothing (một câu bắt buộc smoothing, một câu cấm smoothing thừa).
- Giải pháp: Hợp nhất thành một chỉ thị nhất quán: *"Signal Persistence & Turnover Alignment: Temporal parameters and smoothing transformations should align with the economic horizon without forcing redundant time-series operators when structural persistence or long-window metrics are present."*

### 1.2 Bổ sung Trường Nhóm (`subindustry`, `sector`) vào `allowed_context_fields`
- Lỗi: Khi `allowed_context_fields` chỉ chứa 2 trường ma trận numeric, các biểu thức chứa toán tử nhóm như `group_neutralize(..., subindustry)` bị cổng `out_of_context` từ chối do thiếu `subindustry`.
- Giải pháp: Đảm bảo `allowed_context_fields` luôn chứa đầy đủ các trường phân loại nhóm chuẩn (`subindustry`, `sector`, `industry`, `market`) và toàn bộ các trường candidate từ `allocation_contract`.

### 1.3 Lọc bỏ Biểu thức Sharpe Âm khỏi High-Performing Signal Lineage Topology
- Lỗi: `validated_topology_section` trong `generation.py` nạp các công thức có Sharpe âm (-0.23) dưới nhãn "HIGH-PERFORMING SIGNAL LINEAGE TOPOLOGY".
- Giải pháp: Thêm điều kiện lọc nghiêm ngặt `sharpe >= 1.25` và `pnl > 0`, tuyệt đối không đưa các biểu thức thất bại/sharpe âm vào mục công thức mẫu thành công.

### 1.4 Lọc Nhiễu Bài báo Nghiên cứu Không Liên quan tại `ResearchAgent` / `thematic_research.py`
- Lỗi: Các bài báo NBER về an toàn lao động (OSHA), bảo hiểm lũ lụt, trợ cấp xã hội đi vào gói nghiên cứu định lượng.
- Giải pháp: Thêm bộ lọc từ khóa chủ đề tài chính / alpha định lượng trong `thematic_research.py` để loại bỏ các bài báo ngoài ngành.

---

## 2. Tiêu chí Chấp nhận (Acceptance Criteria) & Kiểm thử

1. Không còn câu chỉ thị mâu thuẫn trong System Prompt `llm:GeneratedAlphaBatch`.
2. Biểu thức có `group_neutralize(..., subindustry)` được chấp nhận bởi cổng `_is_in_expression_context`.
3. `validated_topology_section` không chứa biểu thức có Sharpe < 1.25.
4. Tất cả unit tests liên quan pass 100% (`uv run pytest tests/unit -m "not slow" -q`).

---

## 3. Kế hoạch Hoàn tác (Rollback / Stop Conditions)

Nếu phát sinh lỗi regression trong quá trình chạy test, revert commit và khôi phục trạng thái an toàn.
