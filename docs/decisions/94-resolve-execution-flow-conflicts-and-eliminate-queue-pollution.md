# Quyết định Kiến trúc 94: Khắc phục Xung đột Luồng Điều phối và Loại bỏ Ô nhiễm Hàng đợi Ứng viên (Resolve Execution Flow Conflicts & Eliminate Candidate Queue Pollution)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-23  
**Tác giả / Agent:** Principal AI & Distributed Systems Architect  
**Mục tiêu:** Khắc phục triệt để hiện tượng ô nhiễm hàng đợi ứng viên (Queue Pollution) khi tạo nhánh biến dị (`MUTATE_CANDIDATE`); loại bỏ các khối mã điều phối trùng lặp trong router `_route_after_research_decision`; bảo đảm tính nhất quán dữ liệu và ranh giới lineage của các ứng viên giữa các chu trình nghiên cứu.  
**Nguồn tham chiếu:**
- `docs/decisions/87-llm-batch-evaluation-and-autonomous-candidate-disposition.md`
- `docs/decisions/88-pure-llm-batch-evaluation-parity-and-tracing-subspans.md`
- `docs/decisions/89-fix-evaluate-alpha-subspan-hierarchy-and-parent-nesting.md`
- Trace thực tế: `43895e4c1747bcc9a301e5c7f91b25c1` (`.local/trace_43895e4c.json`)
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/graph/nodes/persistence_nodes.py`
**Phạm vi tác động:** `src/brain_research/graph/nodes/decision_nodes.py`, `src/brain_research/graph/nodes/persistence_nodes.py`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong đợt kiểm toán chuyên sâu Trace viễn trắc `43895e4c1747bcc9a301e5c7f91b25c1` (`worldquant:autonomous_run`), hệ thống đã phát hiện 2 điểm xung đột và gãy vỡ trong luồng điều phối LangGraph:

1. **Hiện tượng Ô nhiễm Hàng đợi Ứng viên (Queue Pollution):**
   - Tại `src/brain_research/graph/nodes/decision_nodes.py:1076`, khi LLM Strategist đưa ra quyết định `MUTATE_CANDIDATE`, hệ thống sinh ra một tập ứng viên đột biến mới (`refined_candidates`) nhằm tập trung cải tiến ứng viên triển vọng (`target_cand`).
   - Tuy nhiên, đoạn code xây dựng `candidate_queue` lại nối đuôi toàn bộ các ứng viên chưa xử lý từ `current.candidate_queue` của các vòng trước:
     ```python
     "candidate_queue": (lambda: [
         *[c.model_dump(mode="json") for c in rest_candidates],
         *[c.model_dump(mode="json") for c in current.candidate_queue if ...]
     ])()
     ```
   - **Hậu quả trên trace thực tế:** Ở vòng lặp 8, một ứng viên khởi tạo ban đầu (`candidate-pkt-d75934406dd3-3-686abb`) không được mô phỏng và còn tồn đọng trong queue. Sang vòng 9, khi toàn bộ 4 ứng viên refine bị lỗi mô phỏng (`Operator ts_backfill does not support event inputs`), router kiểm tra thấy queue còn phần tử nên đã lôi ứng viên cũ của vòng 8 ra chạy trong ngữ cảnh của vòng 9. Ứng viên cũ này không cùng nguồn gốc cải tiến với nhánh biến dị đang xét, gây lẫn lộn lineage và tiêu tốn tài nguyên vô ích trước khi bị `dedupe` loại bỏ.

2. **Khối lệnh Trùng lặp Thừa (Dead Duplicate Logic) trong Router:**
   - Trong `src/brain_research/graph/nodes/persistence_nodes.py` tại hàm `_route_after_research_decision`, khối logic kiểm tra:
     ```python
     if current.evaluation is not None and current.evaluation.passed:
         return "submit_preflight"
     if decision_value == ExperimentDecision.NEW_HYPOTHESIS.value:
         if current.hypothesis_queue and not _should_refresh_packet_for_queue(current):
             return "hypothesis_agent"
         return "research_agent"
     if current.next_candidate_queued:
         return "persist_memory"
     ```
     bị sao chép lặp lại 2 lần liên tiếp (dòng 293-305 và dòng 306-322). Khối thứ hai hoàn toàn là dead code do khối thứ nhất đã bắt toàn bộ các điều kiện tương đương.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Cô lập Hàng đợi Biến dị (Purge Stale Candidates on Mutation):**
   - Khi `research_decision` kích hoạt `MUTATE_CANDIDATE`, nhánh nghiên cứu đang chuyển sang giai đoạn khai thác chuyên sâu (exploitation) một ứng viên cụ thể.
   - Hàng đợi `candidate_queue` chỉ được chứa các ứng viên đột biến thuộc cùng đợt sinh mới (`rest_candidates = refined_candidates[1:]`).
   - Tuyệt đối không kế thừa các ứng viên chưa mô phỏng từ các batch/hypothesis trước để triệt tiêu vĩnh viễn hiện tượng ô nhiễm hàng đợi (Queue Pollution).

2. **Dọn dẹp và Chuẩn hóa Router `_route_after_research_decision`:**
   - Loại bỏ hoàn toàn khối lệnh trùng lặp thừa trong `src/brain_research/graph/nodes/persistence_nodes.py`.
   - Giữ vững thứ tự ưu tiên rõ ràng:
     1. Trạng thái dừng/lỗi hệ thống (`terminal_statuses`) -> `persist_memory`.
     2. Đạt chuẩn đánh giá (`evaluation.passed == True`) -> `submit_preflight`.
     3. Tiếp tục giả thuyết (`CONTINUE_HYPOTHESIS`) -> `expression_agent`.
     4. Giả thuyết mới (`NEW_HYPOTHESIS`) -> `hypothesis_agent` (nếu còn queue) hoặc `research_agent`.
     5. Còn ứng viên đột biến trong hàng đợi (`next_candidate_queued == True`) -> `persist_memory` (để lưu checkpoint trước khi chuyển sang `static_validate`).
     6. Điểm Sharpe tiềm năng (Sharpe >= 0.65) -> `optimize_agent`.
     7. Mặc định -> `persist_memory`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Ưu điểm:**
  - Ngăn chặn hoàn toàn hiện tượng "zombie candidates" từ các giả thuyết cũ bị lôi ra thực thi sai thời điểm.
  - Luồng điều phối LangGraph trở nên tường minh, sạch sẽ và dễ suy luận.
  - Giảm thiểu số lượng mô phỏng lãng phí trên nền tảng WorldQuant Brain.
- **Rủi ro kiểm soát:**
  - Các ứng viên chưa kịp thử nghiệm trong batch cũ khi có mutation sẽ bị loại bỏ. Tuy nhiên, theo triết lý khai thác theo batch (Decision 87), khi một ứng viên trong batch đã đủ xuất sắc để kích hoạt mutation, việc tập trung tài nguyên vào các biến thể tối ưu của ứng viên đó là phương án tối ưu hơn việc tiếp tục chạy các ứng viên sơ khai còn lại.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **AC-1 (No Queue Pollution):** Khi `_research_decision` trả về `MUTATE_CANDIDATE`, `output["candidate_queue"]` chỉ chứa các ứng viên con của `refined_candidates`, không mang theo bất kỳ ứng viên tồn đọng nào từ `current.candidate_queue`.
2. **AC-2 (Clean Router Logic):** Router `_route_after_research_decision` không còn khối code lặp lại. Mọi kịch bản định tuyến (`submit_preflight`, `hypothesis_agent`, `research_agent`, `persist_memory`, `optimize_agent`) được định tuyến chính xác 1-1.
3. **AC-3 (Regression Testing):** Toàn bộ unit tests liên quan đến batch evaluation, accurate telemetry, eager promotion và decision routing tiếp tục pass 100%.
