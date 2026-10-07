# Kế hoạch Triển khai: Khôi phục Chủ quyền Công thức Pure LLM và Khử Thiên kiến Mớm bài (ADR-176)

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-10-07  
**Tác giả:** AI Agent  
**Mục tiêu:** Thực hiện phẫu thuật triệt để khắc phục NGUYÊN NHÂN SỐ 2: (1) Loại bỏ 100% code tự ý bọc AST trong Python; (2) Dọn dẹp sạch sẽ các câu lệnh mớm công thức trong prompt; (3) Nới lỏng không gian toán học (AST Depth = 8) và dỡ bỏ các ràng buộc cảm tính; (4) Trao quyền sửa lỗi cho LLM thông qua Diagnostic Feedback Loop.  
**Tham chiếu:**
- docs/decisions/176-restore-pure-llm-formula-sovereignty-and-debias-generation-prompt.md
- docs/dev_rules/LLM_PROMPT_RULES.md
- docs/dev_rules/CLAUDE.md

---

## I. Chi tiết Các Hạng Mục Cần Sửa (Surgical Plan)

### Phase 1: Xóa Bỏ Hoàn Toàn Code Can Thiệp AST Biểu Thức (Zero Python AST Mutation)
**Mục tiêu**: Trả lại 100% chủ quyền biểu thức cho LLM. Không có bất kỳ hàm Python nào được phép sửa, chèn, hay bọc đè AST của LLM.

1. **File src/brain_research/application/generation/generator.py**:
   - Xóa bỏ việc import và gọi stabilize_unstable_denominators.
   - Biểu thức của LLM được giữ nguyên bản gốc từ validation.normalized_expression.

2. **File src/brain_research/domain/ast/stabilizers.py**:
   - Trả stabilize_unstable_denominators về dạng passthrough bảo tồn nguyên trạng.
   - Xóa bỏ hàm nội bộ _stabilize_node_denominators.

---

### Phase 2: Thanh Lọc Toàn Diện Prompt Sinh Alpha (De-bias & De-prime Prompts)
**Mục tiêu**: Tuân thủ tuyệt đối LLM_PROMPT_RULES.md: Zero Sample Alpha, Zero Operator Dictation, Generic & Structure-Agnostic.

1. **File src/brain_research/application/generation/generator.py**:
   - Xóa bỏ câu lệnh mớm bài mang tên toán tử cụ thể (max(abs(...)), rank(denom)).
   - Nới lỏng trần AST Depth từ 5 lên 8.
   - Dỡ bỏ các cấm đoán cảm tính (cấm nhân rank, ép buộc neutralization cụ thể).

---

### Phase 3: Trao Quyền Sửa Sai Cho LLM Qua Diagnostic Feedback (Pure Diagnostic Loop)
**Mục tiêu**: Khi biểu thức vi phạm mẫu số trần, hệ thống phản hồi chẩn đoán định lượng khách quan để LLM tự giác sửa chữa ở vòng lặp sau.

1. **File src/brain_research/application/generation/feedback.py**:
   - Khi phát hiện UNCONSTRAINED_DIVIDE, phản hồi chẩn đoán khách quan không chỉ định toán tử.

---

## II. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng

1. Zero AST Mutation: Biểu thức sinh ra giữ nguyên 100% không bị can thiệp.
2. Purity Checklist: Không có mẫu công thức cụ thể nào trong prompt.
3. Test Coverage: Kiểm chứng bằng unit test TDD.
