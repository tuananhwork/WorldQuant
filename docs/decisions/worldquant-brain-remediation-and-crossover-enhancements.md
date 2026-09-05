# Quyết định Kiến trúc — Kiểm soát Bloat trong Logic Remediation và Đảm bảo Khoảng cách Cấu trúc trong AST Crossover

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-06  
**Mục tiêu:** Phê duyệt định hướng kỹ thuật xử lý triệt để hiện tượng dập khuôn/phình to biểu thức trong `AlphaAgent.mutate_expression` và loại trừ nguy cơ tự tương quan (self-correlation) do lai ghép các candidate quá giống nhau trong AST Crossover.  
**Nguồn tham chiếu:**
- Báo cáo Audit "Vấn đề 3: Logic Remediation và Mutation phản tác dụng"
- Đặc tả kỹ thuật `docs/specs/worldquant-brain-remediation-and-crossover-enhancements.md`
- Kế hoạch triển khai `docs/plans/worldquant-brain-remediation-and-crossover-enhancements.md`

**Người/agent ra quyết định:** DeepSeek Harness Supervisor & Architecture Board  
**Change log:** 2026-09-06 — Khởi tạo quyết định kiến trúc.

---

## 1. Bối cảnh & Lý do Ra Quyết định

1. **Vấn đề Remediation (Alpha Agent):**
   - Trước đây, khi gặp lỗi `HIGH_TURNOVER` hoặc `LOW_FITNESS`, hệ thống tự động bọc chuỗi template `group_neutralize` và `ts_decay_linear` một cách máy móc.
   - Khi chạy vòng lặp nghiên cứu tự hành (multi-iteration loop), candidate bị lồng nhiều lớp toán tử thừa thãi, làm biến dạng ý nghĩa kinh tế ban đầu và hội tụ về một khuôn mẫu duy nhất.
2. **Vấn đề Crossover Selection (Autonomous Graph):**
   - Nhánh lai ghép `CROSSOVER` trong `autonomous.py` lấy candidate từ `promising_alphas` mà chỉ kiểm tra khác biệt chuỗi ký tự (`p != expression`).
   - Điều này dẫn đến việc lai ghép hai alpha có cùng cấu trúc toán học (chỉ khác hằng số hoặc tham số ngày), tạo ra các con lai có tương quan rất cao với cha mẹ, vi phạm chính sách trực giao (orthogonal policy).

---

## 2. Quyết định Kiến trúc (Decisions)

### Quyết định 1: Thiết lập Giới hạn Độ sâu AST & Chống Bọc Toán tử Trùng Lặp trong `AlphaAgent`
1. Bổ sung cơ chế **AST Depth Guard**: Khống chế độ sâu tối đa của candidate sau khi mutate là `MAX_MUTATION_DEPTH = 4`. Cấm mọi hành vi bọc thêm toán tử bao ngoài nếu độ sâu hiện tại đã đạt hoặc vượt ngưỡng.
2. Bổ sung cơ chế **Operator Family De-duplication**: 
   - Không bọc thêm toán tử làm mịn (`smoothing`) nếu biểu thức đã có toán tử làm mịn thời gian.
   - Không bọc thêm toán tử trung hòa (`group neutralizing`) nếu biểu thức đã có toán tử nhóm.
3. Khi không thể bọc ngoài, hệ thống chuyển sang biến dị thay thế tham số hoặc biến dị nút cây (`subtree replacement`).

### Quyết định 2: Bắt buộc Lọc Khoảng cách Cấu trúc (`AST Distance`) trong AST Crossover
1. Tích hợp `ASTDistanceCalculator.compute_similarity` vào bước chọn `parent_b` từ `promising_alphas` trong `autonomous.py`.
2. Thiết lập dải tương đồng vàng cho Genetic Crossover:
   ```
   0.05 <= AST Similarity <= 0.60
   (Tương đương AST Distance nằm trong khoảng [0.40, 0.95])
   ```
3. Nghiêm cấm lai ghép nếu độ tương đồng `> 0.60` để triệt tiêu nguy cơ tự tương quan.
4. Trường hợp không tìm được `parent_b` thỏa mãn, thực hiện graceful fallback sang biến dị hoặc tạo mới, không cho phép sinh ra con lai dập khuôn.

---

## 3. Tác động Hệ thống (System Impact)

- **Độ đa dạng danh mục (Portfolio Diversity):** Tăng đáng kể tỷ lệ alpha trực giao, giảm thiểu vi phạm ngưỡng `Self-Correlation > 0.70` trên sàn WorldQuant BRAIN.
- **Chất lượng biểu thức (Expression Quality):** Loại bỏ hoàn toàn các alpha "rác" bị lồng 4–5 tầng toán tử làm mịn/trung hòa.
- **Tính ổn định (Runtime Stability):** Tận dụng các mô-đun đã được kiểm chứng (`ASTDistanceCalculator`, `ASTGeneticEngine`) mà không phát sinh thêm external dependency.
