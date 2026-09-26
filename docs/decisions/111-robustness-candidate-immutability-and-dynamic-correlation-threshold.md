# Quyết định Kiến trúc 111: Bảo Toàn Tính Bất Biến Biểu Thức trong Robustness Agent và Động Hóa Ngưỡng Tương Quan Decorrelation

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-26  
**Tác giả / Agent:** Lead Quantitative Architect & Pipeline Safety Specialist  
**Mục tiêu:** Khắc phục vi phạm tự ý bọc thêm toán tử ngoài cùng (`group_scale`) làm thay đổi biểu thức alpha đã tối ưu trong `robustness_agent`, và khử triệt để các magic numbers (ngưỡng tương quan tĩnh `0.65`, `0.75`) trong các cổng kiểm tra decorrelation theo đúng chuẩn mực `docs/dev_rules/`.  
**Nguồn tham chiếu:**
- `docs/reports/audit-llm-context-run-d26e3f0b.md`
- `docs/reports/audit-logic-flow-run-d26e3f0b.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- Trace ID: `8dc623db84eca25c35834aea71d97968`
**Phạm vi tác động:**
- `src/brain_research/graph/nodes/decision_promotion.py`
- `src/brain_research/application/submission.py`
- `src/brain_research/application/theme_diversification.py`
- `src/brain_research/domain/portfolio.py`
- `tests/unit/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong phân tích thực nghiệm từ Trace `8dc623db84eca25c35834aea71d97968`, hệ thống đã đạt bước đột phá lớn khi Pareto Optimizer tối ưu thành công Alpha `candidatepk-refine-696ca610-opt-s3v2` đạt Sharpe 1.64, Fitness 1.18. Tuy nhiên, khi đi qua các bước tiếp theo, đã phát hiện 2 điểm yếu kỹ thuật nghiêm trọng vi phạm nguyên tắc thiết kế:

1. **Vi phạm Immutability & Formula Sovereignty trong `_robustness_agent`:**
   * Khi ứng viên gốc đã được đánh giá và vượt qua chính sách hiệu năng (`current.evaluation.passed == True`), `_robustness_agent` chạy bộ kiểm thử độ bền (perturbation suite).
   * Trong quá trình đó, logic chọn `winning_candidate` dựa trên toán tử so sánh `>=` đã tự động thay thế ứng viên gốc bằng một biến thể con của bộ kiểm thử độ bền (`candidatepk-refine-696ca610-opt-s3v2-neut-scale-sector`), bọc thêm toán tử `group_scale(..., sector)` vào ngoài `group_rank(...)`.
   * Việc này tự ý làm thay đổi cấu trúc biểu thức toán học của Alpha đã được chứng nhận và tối ưu bởi LLM/Optimizer, vi phạm trực tiếp nguyên tắc **Immutability** và **100% Formula Sovereignty** trong `CLAUDE.md`.

2. **Tồn tại Magic Numbers trong Decorrelation Pre-Checks:**
   * Tại `decision_promotion.py` (dòng 683), giá trị `max_allowed_jaccard=0.75` bị hardcode cố định thay vì đọc động từ cấu hình `policy.max_jaccard_similarity` hoặc `settings`.
   * Tại `submission.py` (dòng 188), giá trị `threshold=0.65` bị viết cứng trong hàm `check_signal_correlation` thay vì sử dụng `self.max_self_correlation` được cấu hình.
   * Việc này vi phạm Nguyên tắc 4 (Dynamic Policy & Zero Magic Numbers) trong `docs/dev_rules/LLM_PROMPT_RULES.md`.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Bảo toàn Tính Bất Biến Biểu Thức trong `_robustness_agent`
- Khẳng định vai trò của `robustness_agent` là **Cổng Kiểm Thử Xác Nhận Độ Bền (Verification Gate)**, không phải là node chỉnh sửa hay tái cấu trúc biểu thức.
- Nếu ứng viên đi vào đã đạt chuẩn đánh giá (`current_passed = True`), trạng thái `output["candidate"]` và `output["candidate_id"]` **phải bảo lưu 100% ứng viên gốc**.
- Chỉ khi ứng viên đi vào chưa đạt chuẩn (`current_passed = False` - ví dụ trường hợp Near-Pass cần cứu viện bởi một biến thể phụ), hệ thống mới được phép cập nhật sang `best_variant` nếu biến thể đó vượt qua toàn bộ tiêu chuẩn.

### 2.2. Động Hóa Toàn Diện Các Ngưỡng Kiểm Tra Decorrelation
- Tại `src/brain_research/graph/nodes/decision_promotion.py`: Đọc động `max_allowed_jaccard` từ `current.policy.max_jaccard_similarity` hoặc `current.evaluation_policy.max_jaccard_similarity` hoặc `settings.evaluation_max_correlation`.
- Tại `src/brain_research/application/submission.py`: Sử dụng `self.max_self_correlation` thống nhất trong `check_signal_correlation`.
- Tại `src/brain_research/domain/portfolio.py`: Thiết lập default threshold đồng bộ với `settings.evaluation_max_correlation` (0.70) và luôn ưu tiên tham số động truyền vào.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Bảo toàn 100% tính toàn vẹn của biểu thức Alpha sau khi vượt qua Pareto Optimizer.
  - Loại bỏ hoàn toàn hiện tượng bọc thêm toán tử `group_scale` / `group_neutralize` ngoài ý muốn.
  - Tuân thủ 100% quy tắc không dùng magic numbers của dự án.
- **Rủi ro & Biện pháp kiểm soát:**
  - Rủi ro đối với các test cũ kỳ vọng hành vi ghi đè: Đã có test case chuyên biệt kiểm chứng cả hai trường hợp (candidate đã pass vs candidate chưa pass) để đảm bảo tính nhất quán của State Machine.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Preservation of Passed Candidate:** Khi một candidate có `evaluation.passed == True` đi qua `_robustness_agent`, `output["candidate"]["expression"]` sau khi hoàn thành phải giống hệt biểu thức ban đầu, không bị bọc thêm `group_scale` hay biến thể nào khác.
2. **Dynamic Decorrelation Parameters:** Không còn bất kỳ giá trị hardcode `0.65` hay `0.75` trong `decision_promotion.py` và `submission.py`.
3. **Unit Test Pass Rate:** 100% unit tests trong test suite tiếp tục chạy thành công.
