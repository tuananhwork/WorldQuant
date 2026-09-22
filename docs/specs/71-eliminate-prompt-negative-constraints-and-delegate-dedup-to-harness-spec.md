# Đặc Tả Kỹ Thuật: Loại Bỏ Ràng Buộc Tiêu Cực Khỏi Prompt và Giao Toàn Quyền Chống Trùng Lặp Cho Python Harness (Spec 71)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-22  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Đặc tả chi tiết các phần code cần loại bỏ trong `alpha_agent.py` và `generation.py`, và chuẩn hóa giao diện prompt sạch 100%.  
**Nguồn tham chiếu:**
- `docs/decisions/71-eliminate-prompt-negative-constraints-and-delegate-dedup-to-harness.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/application/generation.py`

---

## 1. Danh Mục Dọn Dẹp Mã Nguồn (Code Deprecation Matrix)

| Module / File | Khối Code Cần Xóa Bỏ | Lý Do | Cơ Chế Thay Thế |
| :--- | :--- | :--- | :--- |
| `src/brain_research/agents/alpha_agent.py` | Đoạn code tạo `neg_lines` chứa `STRICT NEGATIVE CONSTRAINTS (AVOID PRIOR MATHEMATICAL MOTIFS...)` và vòng lặp nhồi nhét `fingerprints` & `motifs` (dòng ~600). | Gây hiệu ứng neo chú ý (Anchor Bias), ép LLM sinh công thức dị dạng, tốn token. | Python Harness `dedupe` node tự động lọc AST fingerprint. |
| `src/brain_research/application/generation.py` | Đoạn code tạo `neg_directives` chứa `STRICT NEGATIVE CONSTRAINTS (AVOID PRIOR MATHEMATICAL MOTIFS):
` và danh sách `- {motif}` (dòng ~2870). | Bơm công thức cũ vào đầu LLM vi phạm `LLM_PROMPT_RULES.md`. | Chỉ thị tích cực: *"Focus on novel orthogonal factor synthesis..."* |

---

## 2. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **AC-1**: `grep -rn "STRICT NEGATIVE CONSTRAINTS" src/` không trả về bất kỳ kết quả nào trong mã nguồn hoạt động.
2. **AC-2**: Toàn bộ unit tests kiểm tra sinh alpha và deduplication đạt 100% pass rate.
3. **AC-3**: Linter `ruff check src tests main.py` sạch 0 lỗi.
