# Kế hoạch Triển khai: Phá Vỡ Bẫy Vòng Lặp Trạng Thái Rỗng (Ghost Robustness Loop Fix) - ADR-166

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-10-06  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Khắc phục triệt để bẫy vòng lặp vô tận (Ghost Robustness Loop) được phát hiện qua trace thực tế `0b55740091ebd1872904307bd218c049`, nơi `ResearchManager` liên tục phân bổ `RUN_ROBUSTNESS` cho một candidate rỗng (`PENDING_GENERATION`), khiến đồ thị LangGraph quay vòng liên tục giữa `research_agent -> research_manager -> robustness_agent -> persist_memory` mà không sinh bất kỳ biểu thức hay mô phỏng nào.

**Nguồn tham chiếu:**
- Trace thực tế: `0b55740091ebd1872904307bd218c049` (observations [74] đến [162+])
- File liên quan: `src/brain_research/application/manager.py`, `src/brain_research/graph/nodes/decision_nodes.py`, `src/brain_research/graph/nodes/decision_promotion.py`, `src/brain_research/graph/nodes/research_nodes.py`

---

## 1. Bản chất Kỹ thuật của Sự cố (Root Cause Anatomy)

Sự cố phát sinh từ sự lệch pha 3 tầng (3-layer desynchronization) giữa Lịch sử Thí nghiệm (`experiments`) và Trạng thái Hiện tại (`GraphState`):

1. **Tầng 1 (Kẹt điều kiện allocate)**:
   - Trong `manager.py:1444-1451`:
     ```python
     if experiments:
         latest_exp = experiments[-1]
         if latest_exp.evaluation and latest_exp.evaluation.passed:
             if latest_robustness is None or latest_robustness.status == RobustnessStatus.NOT_TESTED:
                 return ResearchAllocation(action=ResearchAction.RUN_ROBUSTNESS, ...)
     ```
   - Khi Alpha `qM0AYZ3P` đạt chuẩn (`passed=True`), nó được lưu vào mảng `experiments`. Sau đó, bước robustness đầu tiên đánh giá nó là `FRAGILE`.
   - Khi chuyển sang iteration mới, `current.robustness_report` bị gán đè một object rỗng mặc định có `status="NOT_TESTED"`.
   - Kết quả: `latest_robustness.status == NOT_TESTED` luôn luôn thỏa mãn, khiến `ResearchManager` vĩnh viễn phân bổ `RUN_ROBUSTNESS` ở mọi vòng lặp tiếp theo!

2. **Tầng 2 (Ghost Candidate rỗng)**:
   - Khi chuyển sang iteration mới, `current.candidate` là một candidate tạm rỗng `candidate-pending-9dc2eaf3f982` (`expression="PENDING_GENERATION"`).
   - Router điều hướng sang `robustness_agent`. Node này phát hiện candidate không có expression thật, nên lập tức trả về `ROBUSTNESS_SKIPPED` và ghi đè report mới có `status="NOT_TESTED"` trong 0.05 giây!

3. **Tầng 3 (Vòng lặp đóng kín vô tận)**:
   - `persist_memory` thấy `status=RUNNING`, lưu checkpoint và quay lại `research_agent -> research_manager`.
   - Vòng lặp đóng kín tạo ra hiện tượng trong ảnh chụp màn hình: hàng chục lượt gọi LLM Idea rỗng mà không có bất kỳ dòng mô phỏng sàn nào.

---

## 2. Kế hoạch Giải quyết Toàn diện (Remediation Plan)

### Bước 1: Khắc phục điều kiện phân bổ `RUN_ROBUSTNESS` trong `manager.py`
- **Hành vi mới**:
  - `ResearchManager` chỉ phân bổ `RUN_ROBUSTNESS` khi và chỉ khi:
    1. Candidate của `latest_exp` trùng khớp với candidate cần test.
    2. Candidate đó **CHƯA TỪNG** được test robustness (tức là không tồn tại báo cáo kết quả `ROBUST`, `FRAGILE`, hay `FAILED` trong lịch sử của candidate đó).
    3. Nếu kết quả robustness của candidate đó đã là `FRAGILE` hoặc `FAILED`, nó không được phép kích hoạt lại `RUN_ROBUSTNESS`. `ResearchManager` bắt buộc phải chuyển sang `EXPLORE_NEW_HYPOTHESIS` hoặc `DEEPEN_PROMISING_BRANCH`.

### Bước 2: Dọn sạch báo cáo Robustness cũ khi chuyển nhánh mới trong `decision_nodes.py`
- Khi `research_decision` quyết định `NEW_HYPOTHESIS` hoặc đổi nhánh, bắt buộc reset `output["robustness_report"] = None` và xóa cờ `passed` trên các candidate rỗng để không kích hoạt nhầm logic promotion/robustness.

### Bước 3: Bảo vệ cổng `robustness_agent` trong `decision_promotion.py`
- Nếu `current.candidate` là candidate rỗng (`PENDING_GENERATION`), `robustness_agent` không được phép tạo ra `RobustnessReport` có trạng thái `NOT_TESTED` làm mồi nhử cho `ResearchManager`.
- Nếu bị gọi nhầm, `robustness_agent` đánh dấu `SKIPPED_NO_CANDIDATE` và điều hướng êm dịu sang `hypothesis_agent`.

---

## 3. Kế hoạch Kiểm thử & Nghiệm thu (Verification & Acceptance Criteria)

1. Viết unit test tái hiện chính xác lỗi Ghost Loop:
   - Mô phỏng một experiment có `passed=True`, theo sau là robustness `FRAGILE`, xác nhận `manager.allocate()` bắt buộc phải trả về `EXPLORE_NEW_HYPOTHESIS`, tuyệt đối không lặp lại `RUN_ROBUSTNESS`.
2. Chạy toàn bộ test suite `tests/unit/` bảo đảm 100% pass và ruff clean.
