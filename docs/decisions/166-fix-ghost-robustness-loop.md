# Quyết định Kiến trúc 166: Khắc Phục Triệt Để Bẫy Vòng Lặp Trạng Thái Rỗng (Ghost Robustness Loop)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-06  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Khắc phục triệt để bẫy vòng lặp vô tận (Ghost Robustness Loop) phát hiện qua trace thực tế `0b55740091ebd1872904307bd218c049`, nơi `ResearchManager` liên tục phân bổ `RUN_ROBUSTNESS` cho một candidate rỗng (`PENDING_GENERATION`), khiến đồ thị LangGraph quay vòng liên tục giữa `research_agent -> research_manager -> robustness_agent -> persist_memory` mà không sinh bất kỳ biểu thức hay mô phỏng nào.  
**Nguồn tham chiếu:** ADR-165; Báo cáo kiểm toán Trace `0b55740091ebd1872904307bd218c049`; `src/brain_research/application/manager.py`; `src/brain_research/graph/nodes/decision_nodes.py`; `src/brain_research/graph/nodes/decision_promotion.py`.  
**Phạm vi tác động:** `manager.py`, `decision_nodes.py`, `decision_promotion.py`, `tests/unit/`.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong Trace `0b55740091ebd1872904307bd218c049`, sau khi Alpha `qM0AYZ3P` đạt chuẩn (`passed=True`, Sharpe 1.61, Fitness 1.17, PnL +$11.73M), bước `robustness_agent` đánh giá nó là `FRAGILE` (đạt 66.7% < 70%).

Tuy nhiên, hệ thống bị rơi vào bẫy vòng lặp trạng thái vô tận:
1. Khi chuyển sang iteration mới, `current.robustness_report` bị gán đè một object rỗng có `status="NOT_TESTED"`.
2. Trong `manager.py:1444-1451`, điều kiện kiểm tra `latest_robustness.status == NOT_TESTED` luôn luôn thỏa mãn, khiến `ResearchManager` vĩnh viễn phân bổ `action = RUN_ROBUSTNESS`.
3. `current.candidate` lúc này là candidate rỗng `candidate-pending-*` (`PENDING_GENERATION`). Node `robustness_agent` thoát ngay trong 0.05s với lý do `NO_CANDIDATE` và tiếp tục trả về report `NOT_TESTED`.
4. Hậu quả: Đồ thị quay vòng liên tục qua hàng chục lượt gọi LLM Idea rỗng mà không sinh biểu thức, không mô phỏng sàn, làm lãng phí token và thời gian chạy.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Khóa điều kiện phân bổ `RUN_ROBUSTNESS` trong `ResearchManager`**:
   - Chỉ phân bổ `RUN_ROBUSTNESS` khi candidate của `latest_exp` trùng khớp với candidate cần test và **chưa từng được kiểm định robustness** trong lịch sử.
   - Nếu candidate đã có kết quả kiểm định `FRAGILE` hoặc `FAILED`, tuyệt đối không phân bổ lại `RUN_ROBUSTNESS`, bắt buộc chuyển sang `EXPLORE_NEW_HYPOTHESIS`.
2. **Dọn sạch trạng thái Robustness khi đổi đề tài trong `decision_nodes.py`**:
   - Khi ra quyết định `NEW_HYPOTHESIS`, reset toàn diện `output["robustness_report"] = None`.
3. **Bảo vệ cổng `robustness_agent` trong `decision_promotion.py`**:
   - Khi candidate rỗng (`PENDING_GENERATION`), không sinh report `NOT_TESTED` làm mồi nhử cho `ResearchManager`.

---

## 3. Tác động Hệ thống & Tiêu chí Nghiệm thu

- **Tác động tích cực**: Triệt tiêu 100% hiện tượng Ghost Loop, bảo đảm đồ thị luôn chuyển sang giả thuyết mới khi candidate không vượt qua vòng kiểm tra độ bền vững.
- **Tiêu chí nghiệm thu**: Unit test kiểm chứng mô phỏng experiment `passed=True` và robustness `FRAGILE` xác nhận `manager.allocate()` trả về `EXPLORE_NEW_HYPOTHESIS`. 100% unit tests pass.
