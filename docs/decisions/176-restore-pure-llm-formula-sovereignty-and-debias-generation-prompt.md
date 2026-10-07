# Quyết định Kiến trúc 176: Khôi phục Chủ quyền Công thức Pure LLM và Khử Thiên kiến Mớm bài trong Prompt Sinh Alpha (Restore Pure LLM Formula Sovereignty & De-bias Generation Prompt)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** AI Agent  
**Mục tiêu:** Khôi phục triệt để nguyên tắc "100% Pure LLM Formula Sovereignty" và tuân thủ nghiêm ngặt `docs/dev_rules/LLM_PROMPT_RULES.md`: (1) Xóa bỏ hoàn toàn mã can thiệp/bọc đè cây AST (`stabilize_unstable_denominators`) trong Python, trao 100% quyền quyết định cấu trúc biểu thức cho LLM; (2) Dọn dẹp sạch sẽ các mẫu công thức "mớm bài" trong prompt (`max(abs(denom), 1.0)`, `rank(denom)`); (3) Nới lỏng không gian toán học (mở rộng trần AST Depth từ 5 lên 8, dỡ bỏ các cấm đoán cảm tính như cấm nhân rank hay ép cứng group_neutralize); (4) Trao quyền sửa lỗi cho LLM thông qua vòng lặp Diagnostic Feedback Loop khách quan.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/150-refactor-ast-transformations-into-domain-ast-package.md`
- `docs/decisions/161-decommission-mechanical-optimizer-to-pure-llm-refinement.md`
- `docs/decisions/174-runtime-environment-transparency-and-quantitative-telemetry.md`
**Phạm vi tác động:**
- `src/brain_research/application/generation/generator.py`
- `src/brain_research/domain/ast/stabilizers.py`
- `src/brain_research/application/generation/feedback.py`
- `tests/unit/test_pure_llm_formula_sovereignty_adr175.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua quá trình kiểm toán chuyên sâu về nguyên nhân khiến các biểu thức do LLM sinh ra bị đơn điệu, lặp lại và không cải thiện được metrics qua nhiều chu kỳ (Trace `f9de9e0bd8284130f798ad5f4f3cd91e`):
1. **Vi phạm Chủ quyền Công thức của LLM (Violation of Formula Sovereignty)**:
   - Trong `generator.py`, khi phát hiện mẫu số trần (`has_unconstrained_divide`), hệ thống đã gọi `stabilize_unstable_denominators` để tự động chèn `max(abs(denom), 1.0)` vào cây AST.
   - Việc code Python tự ý chèn toán tử vào biểu thức biến hệ thống thành một cỗ máy lai tạp quy tắc cứng (Rule-based AST mutation), che giấu khiếm khuyết của mô hình và tạo ra các biểu thức cơ học thiếu logic tài chính thực tế (ví dụ: chia volume cho market cap).
2. **Vi phạm Mớm bài trong Prompt (Prescriptive Prompt Priming)**:
   - Trong system prompt và user prompt, xuất hiện câu lệnh mớm đích danh công thức:  
     `"Every divide(num, denom) must protect denom against zero using rank(denom), group_rank(denom, subindustry), or max(abs(denom), 1.0) (never divide by raw cap directly)."`
   - Điều này vi phạm trực tiếp Điều 2.1 của `LLM_PROMPT_RULES.md` ("Cấm đưa các biểu thức alpha mẫu cụ thể vào prompt").
   - Hậu quả: LLM sao chép nguyên si khuôn mẫu `max(abs(cap), 1.0)` vào mọi biểu thức, không còn tự suy luận kinh tế lượng.
3. **Bó hẹp Không gian Toán học (Mathematical Space Suffocation)**:
   - Prompt kẹp trần `AST Depth Limit: Maximum AST depth is 5` và cấm đoán cảm tính (*"Combine factors additively rather than multiplying ranks"*, *"Center and neutralize relative to subindustry"*).
   - Vì các toán tử bọc nhóm và chuẩn hóa đã chiếm 3-4 tầng AST, LLM chỉ còn đúng 1 tầng toán học để thể hiện giả thuyết, dẫn đến các công thức đơn điệu dạng trừ tuyến tính $A - B$.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Khôi phục Tuyệt đối Nguyên tắc Pure LLM Formula Sovereignty:
- **Gỡ bỏ hoàn toàn việc gọi `stabilize_unstable_denominators` trong `generator.py`**. Không có bất kỳ dòng code Python nào được phép sửa đổi, chèn thêm, hay bọc đè AST của LLM.
- `stabilizers.py` được đưa về đúng chức năng ban đầu: **Chỉ phát hiện và kiểm tra tính hợp lệ (Detection/Validation Only)**, trả `stabilize_unstable_denominators` về dạng passthrough bảo tồn nguyên trạng biểu thức.

### 2.2. Dọn dẹp Sạch sẽ Các Mẫu "Mớm bài" trong Prompt:
- Xóa bỏ toàn bộ các công thức mẫu (`max(abs(denom), 1.0)`, `rank(denom)`).
- Thay thế bằng nguyên tắc toán học khách quan, tổng quát:  
  `"- Numerical Bounding & Scale Hygiene: Ensure ratio denominators maintain dimensional consistency and are mathematically bounded against extreme leverage or near-zero divisor instabilities."`
- Dỡ bỏ các cấm đoán cảm tính (không cấm nhân rank, không ép cứng phải dùng group_neutralize), trả lại quyền tự do lựa chọn toán tử cho mô hình.

### 2.3. Nới lỏng Không gian Toán học (Expand AST Depth Ceiling):
- Nâng trần `AST Depth Limit` từ 5 lên **8**.
- Cho phép LLM xây dựng các biểu thức có chiều sâu logic (như so sánh đa khung thời gian, tương tác phi tuyến, lọc chế độ thị trường `trade_when`).

### 2.4. Trao Quyền Sửa Lỗi cho LLM Thông qua Diagnostic Feedback:
- Khi một biểu thức bị từ chối do mẫu số trần hoặc vi phạm kiểm tra, hệ thống ghi nhận chẩn đoán định lượng khách quan:  
  `"Observed unconstrained divisor in division operation without numerical bounding."`
- LLM sẽ tự đọc phản hồi chẩn đoán này trong vòng lặp tinh chỉnh (`AlphaRefinementResponse`) và **chính LLM phải tự viết lại công thức** theo cách tối ưu nhất (chuẩn hóa z-score, lấy log, hoặc thay đổi toán tử).

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

### Tích cực:
- **100% Tuân thủ `LLM_PROMPT_RULES.md` và `CLAUDE.md`**.
- Triệt tiêu hoàn toàn sự can thiệp cơ học vào công thức toán học.
- Mở rộng không gian sáng tạo của LLM, giúp mô hình thoát khỏi bẫy lặp lại công thức $A - B$ đơn điệu.

### Rủi ro & Biện pháp kiểm soát:
- *Rủi ro*: Nếu LLM sinh ra mẫu số trần không an toàn, biểu thức sẽ bị từ chối ở cổng kiểm tra và không được tự động bọc hộ như trước.
- *Kiểm soát*: Vòng lặp phản hồi chẩn đoán (`remediation_feedback`) sẽ cung cấp thông tin lỗi khách quan để LLM tự sửa ở lượt kế tiếp mà không làm gián đoạn vòng lặp.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Zero AST Mutation**: Không có bất kỳ hàm biến đổi AST nào được gọi trong luồng sinh biểu thức của `generator.py`.
2. **Purity Checklist**: Toàn bộ chuỗi prompt không chứa bất kỳ công thức mẫu nào (`max(abs(`, `rank(denom)`, `add(field, 0.001)`).
3. **AST Depth Extended**: Trần AST depth được mở rộng lên 8.
4. **TDD Tests**: Kiểm chứng bằng test suite `tests/unit/test_pure_llm_formula_sovereignty_adr175.py`.
