# Kế hoạch triển khai — Sửa đổi Autonomous Loop: Mutate tức thì & Ổn định Mẫu số

**Trạng thái:** IMPLEMENTED  
**Ngày cập nhật:** 2026-09-13  
**Mục tiêu:** Khắc phục triệt để 3 nguyên nhân cốt lõi gây sụt giảm metrics trong autonomous loop (dựa trên phân tích trace `worldquant:autonomous_run: aa95f690a032f29a404bc4aa2d9ff5d5`):
1. **Nguyên nhân 1**: Cơ chế Pop Queue (`NEXT_CANDIDATE_FROM_QUEUE`) tiêu thụ mù quáng các candidate không liên quan trong hàng đợi thay vì Mutate tức thì công thức triển vọng.
2. **Nguyên nhân 2**: Thiếu cơ chế bảo tồn dòng giống (Lineage) và cấu trúc alpha hiệu suất cao (Sharpe $\ge 0.50$).
3. **Nguyên nhân 3**: Lỗi cấu trúc `UNSTABLE_DENOMINATOR` (mẫu số tiệm cận 0 như `abs(working_capital)`).
4. **Bổ sung**: Khắc phục lỗi thiếu `allocation_contract` trong `experiment_plan` gây ra lỗi `ALLOCATION_CONTRACT_PLAN_FIELDS_MISSING` (lỗi đợt Cand 5).

**Nguồn tham chiếu:**
- Trace `worldquant:autonomous_run: aa95f690a032f29a404bc4aa2d9ff5d5`
- `CLAUDE.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`

**Assumption:**
- LangGraph GraphState không bị thay đổi schema bất biến.
- Tiêu chuẩn đánh giá alpha tuân thủ chính sách của WorldQuant BRAIN.

**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Codex / Prime Agent  
**Change log:** 2026-09-13 — Triển khai hoàn tất đầy đủ 3 nguyên nhân cốt lõi (Mutate priority queue purging, UNSTABLE_DENOMINATOR stabilization, Allocation Contract completeness) và kiểm thử unit test pass 100%.

---

## 1. Phạm vi thay đổi (Scope of Changes)

### 1.1 Khắc phục Pop Queue & Ưu tiên Mutate công thức triển vọng (`src/brain_research/graph/autonomous.py`)
- Khi một candidate được đánh giá có chỉ số tốt (`eval_sharpe >= 0.50` hoặc `eval_fitness >= 0.30`), kiểm tra hàng đợi `candidate_queue`:
  - Nếu candidate trong queue là biến thể cấu trúc của candidate triển vọng -> Tiếp tục chạy.
  - Nếu candidate trong queue thuộc họ field/chủ đề khác không liên quan -> Xóa/bỏ qua queue không liên quan và chuyển ngay sang bước Mutate/Refine candidate triển vọng hiện tại.

### 1.2 Tự động ổn định mẫu số (`UNSTABLE_DENOMINATOR`) (`src/brain_research/domain/transformations.py`)
- Xây dựng hàm `stabilize_unstable_denominators(expression: str)` trong `transformations.py`:
  - Phát hiện các biểu thức dạng `divide(A, B)` hoặc `divide(A, abs(B))` mà mẫu số $B$ là các trường tài chính có nguy cơ tiệm cận 0 (chưa được bọc `max`, `add` với epsilon hay `rank`).
  - Biến đổi mẫu số $B$ thành `add(abs(B), 0.0001)` hoặc `max(abs(B), 0.01)` để triệt tiêu lỗi ngoại lệ do tiệm cận 0.

### 1.3 Đảm bảo Hợp đồng Phân bổ (`ALLOCATION_CONTRACT`) (`src/brain_research/application/planner.py`, `src/brain_research/graph/autonomous.py`)
- Cập nhật `planner_agent` và logic tạo `experiment_plan` trong `_research_decision`:
  - Đảm bảo `parameters["allocation_contract"]` luôn chứa đủ `candidate_fields`, `target_categories`, `target_keywords` kế thừa từ `allocation_contract` của run/hypothesis.

---

## 2. Tiêu chí nghiệm thu (Acceptance Criteria)

- **AC1 (Promising Mutation Priority)**: Nếu candidate vừa đánh giá đạt `eval_sharpe >= 0.50`, hệ thống không pop các candidate thuộc họ dữ liệu khác trong queue pre-batch mà kích hoạt ngay luồng tinh chỉnh/đột biến cho công thức triển vọng.
- **AC2 (Denominator Stabilization)**: Các biểu thức chứa phép chia có mẫu số tiệm cận 0 (`abs(working_capital)`, `working_capital`, `accruals`) được hàm `stabilize_unstable_denominators` tự động bổ sung epsilon/clipping an toàn.
- **AC3 (Allocation Contract Completeness)**: `experiment_plan` khởi tạo từ Planner luôn chứa đầy đủ `allocation_contract` với `candidate_fields`, loại bỏ hoàn toàn lỗi `ALLOCATION_CONTRACT_PLAN_FIELDS_MISSING`.
- **AC4 (Testing & Quality)**: Tất cả các unit test mới được viết theo chuẩn TDD, đạt pass 100% và không làm vỡ các module hiện có.

---

## 3. Rủi ro & Điều kiện dừng/Rollback (Risks & Rollback Plan)

- **Rủi ro**: Lọc queue quá tay có thể làm giảm tính đa dạng nếu ngưỡng Sharpe quá thấp.
- **Biện pháp**: Đặt ngưỡng lọc queue chỉ áp dụng cho `eval_sharpe >= 0.50` (mức thể hiện tín hiệu alpha rõ ràng).
- **Rollback**: Nếu test thất bại, revert commit về trạng thái trước khi sửa đổi `autonomous.py`.
