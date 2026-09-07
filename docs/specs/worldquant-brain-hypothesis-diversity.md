# Đặc tả kỹ thuật: Đa dạng hóa nguồn nghiên cứu và sinh giả thuyết đầu tư (Hypothesis Diversity & Paper Rotation)

**Trạng thái:** DRAFT
**Ngày cập nhật:** 2026-09-08
**Mục tiêu:** Loại bỏ sự thiên lệch và trùng lặp tất định trong bước trích xuất bài báo arXiv và sinh giả thuyết đầu tư (Hypothesis Generation) của Brain Research Platform.
**Nguồn tham chiếu:** Điều tra sự cố lặp hypothesis trên Langfuse traces (`llm:HypothesisFormulation`), `src/brain_research/application/thematic_research.py`, `src/brain_research/graph/autonomous.py`, `src/brain_research/application/service.py`.
**Assumption:** arXiv API trả về danh sách các bài báo phân trang theo `start` và `max_results`; `ResearchMemory` lưu trữ lịch sử nghiên cứu các vòng lặp; LLM hỗ trợ sinh giả thuyết qua prompt hướng dẫn.
**Câu hỏi mở:** Có nên mở rộng thêm các nguồn tài liệu học thuật khác ngoài arXiv không (đã có backlog cho SSRN/NBER).
**Người/agent tạo:** Architect Subagent
**Change log:** 2026-09-08 — Khởi tạo đặc tả kỹ thuật cho việc xoay vòng bài báo arXiv, đa dạng hóa theme selection và debiasing hypothesis generation.

---

## 1. Phạm vi & Mục tiêu (Scope & Objectives)

### 1.1 Vấn đề hiện tại
- **Vòng lặp tất định:** Khi chạy `run_once` hoặc single-loop test, `iter_num` mặc định là 1 dẫn đến `ThemeSelector` luôn chọn `QUALITY_PROFITABILITY`.
- **Cố định vị trí truy vấn:** `ThematicResearchIngestor` luôn gọi arXiv với `start=0` và `extract_economic_hypothesis` luôn chỉ lấy `papers[0]`.
- **Dữ liệu đầu vào LLM bị đóng băng:** Do bài báo #0 luôn giống nhau (bài báo AI/Profitability), prompt của `_hypothesis_agent` nhận input bất biến, khiến LLM liên tục sinh ra cùng 1 hypothesis về *"operating profitability vs AI sentiment"*.

### 1.2 Mục tiêu cải tiến
1. **Xoay vòng và phân trang bài báo arXiv (Paper Pagination & Selection Rotation):**
   - Hỗ trợ tham số phân trang `start_index` linh hoạt dựa trên seed, iteration hoặc hash của run_id / timestamp.
   - Cơ chế chọn bài báo ngẫu nhiên có trọng số hoặc xoay vòng trong danh sách trả về thay vì chỉ lấy `papers[0]`.
2. **Khử trùng lặp qua Research Memory (Paper & Anomaly Deduplication):**
   - Kiểm tra tiêu đề hoặc ID bài báo với lịch sử bài báo đã nạp trong `ResearchMemory`, tránh nạp lại cùng 1 bài báo cho các run liên tiếp.
3. **Đa dạng hóa Theme Selector cho Single Run:**
   - Khi chạy `run_once` không chỉ định sẵn theme, lựa chọn theme dựa trên cartography ít được khai thác nhất hoặc xoay vòng ngẫu nhiên.
4. **Tăng tính trực giao và sáng tạo trong Prompt sinh Hypothesis:**
   - Cung cấp danh sách các giả thuyết gần đây trong prompt để LLM né tránh sự trùng lặp ý tưởng (orthogonal hypothesis constraint).

---

## 2. Thiết kế chi tiết & Contracts

### 2.1 Cải tiến `ThematicResearchIngestor` (`src/brain_research/application/thematic_research.py`)
- Mở rộng hàm `fetch_arxiv_papers(theme, start=0, max_results=5, paper_index=None)`:
  - Cho phép truyền `start` linh hoạt hoặc tính toán `start = (iteration_index * 3) % 30` (hoặc random offset an toàn).
  - Thêm logic duyệt qua danh sách `papers`: chọn bài báo chưa từng xuất hiện trong `seen_titles` / `seen_ids` nếu được truyền vào.
- Cải tiến `extract_economic_hypothesis(papers, selected_index=None)`:
  - Hỗ trợ chọn bài báo theo `selected_index` hoặc tự động chọn bài báo chưa trùng lặp.
  - Đa dạng hóa proxy mapping và horizon estimation logic (không mặc định cứng 20d nếu văn bản có các khoảng thời gian khác).

### 2.2 Cải tiến `_hypothesis_agent` trong Autonomous Graph (`src/brain_research/graph/autonomous.py`)
- Truyền danh sách `recent_hypotheses` từ `state.memory` vào User Prompt của `_hypothesis_agent`.
- Thêm ràng buộc trong prompt: *"Formulate an investment hypothesis that is distinct and orthogonal to prior hypotheses in memory."*

### 2.3 Cải tiến `ThemeSelector` & `Service` (`src/brain_research/application/service.py` & `manager.py`)
- Hỗ trợ chọn theme linh hoạt khi `iteration_id` là chuỗi bất kỳ, tích hợp với `memory.cartography` nếu có sẵn.

---

## 3. Tiêu chí nghiệm thu (Acceptance Criteria)

1. **AC-1 (Dynamic Paper Ingestion):** Gọi `thematic_research.fetch_arxiv_papers` với các `start` hoặc `iteration_index` khác nhau trả về các bài báo khác nhau.
2. **AC-2 (Paper Rotation & Deduplication):** Khi truyền danh sách bài báo đã đọc (`seen_titles`), hàm chọn bài báo tự động bỏ qua các bài đã có và chọn bài mới.
3. **AC-3 (Hypothesis Diversity in Prompt):** Prompt sinh hypothesis chứa thông tin previous hypotheses và chỉ dẫn tránh lặp ý tưởng.
4. **AC-4 (Unit Tests):** Toàn bộ unit tests mới trong `tests/unit/test_thematic_research_diversity.py` và các unit tests hiện hành đều PASS 100%.
5. **AC-5 (Type & Lint):** `ruff check` và `mypy` đạt tiêu chuẩn không có lỗi.

---

## 4. Kế hoạch rủi ro & Rollback

- **Rủi ro:** arXiv API có thể trả về ít kết quả hơn nếu `start` quá lớn.
- **Biện pháp:** Giới hạn `start` trong khoảng an toàn (`0 <= start <= 30`) và fallback về `start=0` nếu không có kết quả.
- **Rollback:** Khôi phục lại trạng thái commit trước đó nếu có sự cố tương thích ngược.
