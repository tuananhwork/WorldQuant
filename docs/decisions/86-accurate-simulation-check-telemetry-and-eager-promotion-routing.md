# Quyết định Kiến trúc 86: Chuẩn hóa Viễn trắc Kiểm tra Mô phỏng (Accurate Simulation Check Telemetry), Điều phối Nộp Tức thì (Eager Promotion Routing) & Phòng vệ Trạng thái Null-Safety

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-23  
**Tác giả / Agent:** Quantitative System Architecture & Workflow Orchestration Team  
**Mục tiêu:** Khắc phục triệt để lỗi viễn trắc nhầm lẫn giữa check PASS và check FAIL gửi cho LLM Strategist, kích hoạt cơ chế nộp tức thì (Eager Promotion) cho các Alpha đạt chuẩn tối ưu, và bảo vệ an toàn trạng thái (Null-Safety Defense) khi chuyển đổi giả thuyết mới (`NEW_HYPOTHESIS`) để ngăn chặn lỗi ngắt mạch vòng lặp `AttributeError`.  
**Nguồn tham chiếu:**
- Audit Report Trace `b51798b2b3187b6c2e91762153888085` (Run ID: `run-bd736453-af07-495c-bab5-60914f7d0b15`)
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/graph/nodes/decision_promotion.py`
- `src/brain_research/graph/nodes/persistence_nodes.py`
**Phạm vi tác động:** `src/brain_research/agents/`, `src/brain_research/graph/nodes/`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong đợt kiểm toán thực thi Trace `b51798b2b3187b6c2e91762153888085`, hệ thống đã sản sinh ra hơn 25 Alpha đạt chỉ số định lượng đỉnh cao (Sharpe lên tới 1.69, Fitness 1.26, Turnover 6.30%, PnL $3.4M trên rổ TOP3000). Tuy nhiên, toàn bộ lượt chạy không thực hiện bất kỳ lệnh submit nào (0 submissions) và sập ở Iteration 16.

Kiểm toán chuyên sâu phát hiện 3 lỗi kiến trúc cốt lõi:
1. **Lỗi Viễn trắc Đánh lừa LLM Strategist (False Failure Telemetry):**  
   Trong `alpha_agent.py`, mảng `failed_checks` nhận toàn bộ danh sách `checks` từ mô phỏng (bao gồm cả các check `PASS`). Do thiếu điều kiện lọc kết quả, các check đạt chuẩn như `LOW_SHARPE: PASS (1.68 >= 1.25)` bị nhét vào mảng lỗi và format thành `"severity": "CRITICAL"`, `"economic_diagnostic": "Check LOW_SHARPE failed validation."`. LLM Strategist bị hiểu nhầm là Alpha vẫn đang trượt các ngưỡng kiểm tra nên liên tục chọn `DEEP_REFINE` thay vì `PROMOTE`.
2. **Lỗi Điều phối Trục xuất State Đánh giá (Evaluation Reset on Refine):**  
   Khi Strategist chọn `DEEP_REFINE`, node `_research_decision` chuẩn bị candidate con cho vòng sau và reset `output["evaluation"] = None`. Khi chuyển sang router `_route_after_research_decision`, router không nhận diện được Alpha cha vừa đạt chuẩn để kích hoạt nộp, khiến hệ thống rơi vào vòng lặp "học giỏi nhưng không nộp bài".
3. **Lỗi Null Pointer khi Chuyển `NEW_HYPOTHESIS` (Crash ở Iteration 16):**  
   Khi số lần rollback đỉnh chạm trần (3 lần), Circuit Breaker chuyển sang `NEW_HYPOTHESIS` và đặt `candidate = None`. Khi chuyển tiếp sang `research_manager` và `robustness_agent`, hàm `service.generate_full_suite(current.candidate)` gọi `candidate.expression` trên đối tượng `None`, gây ra `AttributeError: 'NoneType' object has no attribute 'expression'`.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Lọc Chính xác Viễn trắc Kiểm tra Mô phỏng (Accurate Check Telemetry)**:
   - Trong `src/brain_research/agents/alpha_agent.py` (`_build_refinement_prompt` và `reflect_and_decide_strategy`):
     - Mọi mảng `checks_raw` và `failed_checks` bắt buộc phải được lọc nghiêm ngặt qua điều kiện:  
       `str(chk.get("result", "")).upper() in ("FAIL", "FAILED", "ERROR") or chk.get("passed") is False`.
     - Tuyệt đối không đưa các check có `result == "PASS"` vào danh sách `formatted_failed_checks`.
     - Khi `evaluation.passed == True` và không có check nào thất bại, tiêm chỉ thị định hướng rõ ràng cho LLM Strategist:  
       `"ALL_CHECKS_PASSED: Candidate satisfies all scorecard metrics and platform simulation checks. It is fully qualified for PROMOTION."`
2. **Cơ chế Điều phối Nộp Tức thì (Eager Promotion Routing)**:
   - Trong `decision_nodes.py`: Khi candidate đạt `evaluation.passed == True` và thỏa mãn các ngưỡng chất lượng (Sharpe $\ge 1.25$, Fitness $\ge 1.00$, 0 failed checks), hệ thống định tuyến trực tiếp quyết định `StrategicDecisionType.PROMOTE`.
   - Trong `persistence_nodes.py` (`_route_after_research_decision`): Khi `decision_value == "PROMOTE"` hoặc candidate vừa đánh giá đạt chuẩn, ưu tiên chuyển hướng sang `submit_preflight` để hoàn tất nộp chính thức.
3. **Phòng vệ Trạng thái Null-Safety (Null-Safety Defense)**:
   - Trong `decision_promotion.py` (`_robustness_agent`): Bổ sung kiểm tra `if current.candidate is None or not current.candidate.expression: return early with ROBUSTNESS_SKIPPED`.
   - Trong `persistence_nodes.py` (`_route_after_manager`): Chỉ điều hướng sang `robustness_agent` hoặc `submit_preflight` nếu `current.candidate` tồn tại; nếu `candidate is None`, tự động chuyển hướng sang `hypothesis_agent` để tạo giả thuyết mới.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Tức thì mở khóa khả năng nộp tự động cho 100% các Alpha xuất sắc đạt chuẩn In-Sample.
  - LLM Strategist nhận được dữ liệu viễn trắc trung thực 100%, chấm dứt tình trạng lặp vô tận `DEEP_REFINE` trên các Alpha đã hoàn hảo.
  - Ngăn ngừa hoàn toàn lỗi sập `AttributeError` khi chuyển đổi giả thuyết giữa các iteration.
- **Rủi ro & Biện pháp kiểm soát:**
  - *Kiểm soát trùng lặp nộp:* Vẫn duy trì kiểm tra `self_correlation <= 0.70` và `check_submission` API của WQB trước khi gửi lệnh submit thật.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **AC-1:** Check có `result == "PASS"` không bao giờ xuất hiện trong `formatted_failed_checks` của prompt LLM.
2. **AC-2:** Candidate đạt `evaluation.passed == True` nhận được chỉ thị `ALL_CHECKS_PASSED` và được điều phối đúng sang `submit_preflight`.
3. **AC-3:** `_robustness_agent` và `_route_after_manager` xử lý an toàn khi `current.candidate is None` mà không ném ngoại lệ `AttributeError`.
4. **AC-4:** Toàn bộ unit test suite hồi quy đạt 100% pass rate.
