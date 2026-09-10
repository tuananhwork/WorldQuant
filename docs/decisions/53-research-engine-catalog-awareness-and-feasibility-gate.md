# 53. Khắc Phục Kiến Trúc Research Engine: Nhận Biết Catalog Thực Tế, Lọc Bài Báo Cổ Phiếu Riêng Lẻ và Rào Chắn Khả Thi Dữ Liệu

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-09  
**Mục tiêu:** Khắc phục triệt để các khiếm khuyết trong luồng Research Engine và Hypothesis Formulation: (1) Loại bỏ việc lựa chọn các bài báo phân bổ tài sản vĩ mô (Macro Asset Allocation / Stock/Bond/Gold) cho bài toán single-stock cross-sectional alpha của WorldQuant Brain, (2) Nhận biết động danh mục dữ liệu thực tế (Catalog-Aware Hypothesis Prompting) để chấm dứt tình trạng LLM bịa đặt các danh mục và biến số không tồn tại (như MACROECONOMIC, T10Y2Y), (3) Thiết lập rào chắn khả thi dữ liệu (Data Feasibility Gate) bảo toàn tính liên tục nguồn gốc (Lineage Continuity) giữa Hypothesis và Alpha Expression, và (4) Khắc phục lỗi cắt cụt chuỗi (Text Truncation) trong prompt.  
**Nguồn tham chiếu:**
- Trace Langfuse `2900e53f1e36e240d7fe4db01e291578`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `src/brain_research/application/thematic_research.py`
- `src/brain_research/graph/autonomous.py`
**Assumption:**
- Nền tảng WorldQuant Brain USA TOP500/TOP3000 tập trung vào xếp hạng chéo cổ phiếu (cross-sectional equity ranking) dựa trên các danh mục dữ liệu doanh nghiệp (Fundamental, Analyst Estimates, Price/Volume, Ratios), không hỗ trợ các chuỗi thời gian vĩ mô đơn lẻ hoặc phân bổ tài sản đa lớp (Stock/Bond/Gold).
- Khi prompt được tiêm danh mục dữ liệu thực tế (dynamic catalog categories) và tuân thủ chuẩn 100% tiếng Anh không mẫu biểu thức (LLM_PROMPT_RULES), mô hình sẽ tự động sinh ra các giả thuyết khả thi và có thể thực thi thành biểu thức FASTEXPR hợp lệ.
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Codex (Research & Hypothesis Subagent)  
**Change log:** 2026-09-09 — Khởi tạo quyết định kiến trúc khắc phục Research Engine, Hypothesis Agent, Catalog Awareness và Feasibility Gate.

---

## 1. Bối cảnh & Vấn đề thực tế từ Trace 2900e53f1e36e240d7fe4db01e291578

Từ kết quả trace Langfuse thực tế `2900e53f1e36e240d7fe4db01e291578` trên universe WorldQuant Brain USA TOP500:
1. **Lựa chọn bài báo lệch hướng mục tiêu:**
   - Query arXiv từ điển tĩnh cho theme `ANALYST_SENTIMENT` chứa cụm từ quá rộng `OR forecast`.
   - Kết quả trả về bài báo #1: *"Simple Dynamic Stock/Bond/Gold Portfolios"* (Boyd et al., Stanford) - một bài báo về phân bổ tài sản vĩ mô đa lớp (cổ phiếu 60/40, trái phiếu, vàng, tiền mặt).
   - Hàm `extract_economic_hypothesis` lấy mù quáng `papers[0]` mà không có bất kỳ bộ lọc ngữ nghĩa nào để phân biệt giữa bài toán Macro Asset Allocation và Cross-Sectional Equity Selection.
   - Regex thô bắt nhầm động từ tiếng Anh *"yield"* (*"yield further substantial improvement"*) thành proxy `macro_yield_curve`.
2. **LLM bị ép sinh giả thuyết "Frankenstein":**
   - Node `_hypothesis_agent` đưa vào prompt bài báo vĩ mô Stock/Bond/Gold kết hợp chuỗi FRED T10Y2Y, nhưng lại gợi ý theme `ANALYST_CONSENSUS`.
   - LLM (`gemini-3.6-flash-high`) buộc phải gượng ép dung hòa 2 nguồn mâu thuẫn để tạo ra: *"Macro-Yield-Curve Filtered Analyst Target Revision Drift"*, đồng thời tự sinh ra category không tồn tại: `MACROECONOMIC`.
3. **Đứt gãy Lineage sang Expression Agent:**
   - `_hypothesis_agent` hoàn toàn không đọc `state.catalog`.
   - Không có Data Feasibility Gate giữa Hypothesis và Expression: Khi `expression_agent` tìm trong catalog của USA TOP500 và thấy 0 trường vĩ mô, LLM sinh code alpha buộc phải vứt bỏ giả thuyết Macro Yield Curve để tự tiện chuyển sang dùng các trường kế toán cơ bản (`cashflow_op`, `debt`, `est_eps`), làm đứt gãy tính liên tục của nghiên cứu.
4. **Cắt cụt Text (Truncation Bugs):**
   - Các dòng lệnh `[:500]` cho claims và `[:300]` cho prior hypotheses trong `autonomous.py` cắt đứt văn bản ngay giữa các từ (`"improvement o"`, `"20-day hor"`), gây mất ngữ nghĩa đối với LLM.

---

## 2. Quyết định Kiến trúc

### Quyết định 1: Tinh Chỉnh Query arXiv và Thêm Bộ Lọc Phù Hợp Cổ Phiếu Riêng Lẻ (Equity Relevance Filter)
- Trong `thematic_research.py`:
  * Loại bỏ các từ khóa quá rộng như `OR forecast` trong `THEME_ARXIV_QUERIES`. Tập trung vào các từ khóa liên quan đến cổ phiếu riêng lẻ: `sentiment`, `"analyst recommendation"`, `"target price"`, `"earnings surprise"`.
  * Trong `extract_economic_hypothesis`: Thêm logic kiểm tra độ phù hợp của bài báo với bài toán cổ phiếu riêng lẻ (`is_equity_relevant`). Loại bỏ các bài báo có nội dung thuần túy về phân bổ tài sản vĩ mô (`"asset allocation"`, `"stock/bond/gold"`, `"60/40"`, `"bond portfolio"`, `"sovereign bond"`). Nếu bài đầu tiên bị loại, tự động duyệt sang bài tiếp theo trong kết quả tìm kiếm.
  * Sửa regex trích xuất proxy: Chỉ gán `macro_yield_curve` hoặc yield proxy khi văn bản đề cập thực sự đến lợi suất tài chính (ví dụ: *"dividend yield"*, *"earnings yield"*, *"bond yield"*, *"treasury yield"*), tuyệt đối không bắt động từ *"yield"* trong câu thông thường.

### Quyết định 2: Nhận Biết Động Danh Mục Dữ Liệu Tại Hypothesis Agent (Catalog-Aware Prompting)
- Trong `src/brain_research/graph/autonomous.py` (`_hypothesis_agent`):
  * Đọc `state.catalog` (hoặc `current.catalog`).
  * Trích xuất danh sách các **Data Categories thực tế khả dụng** (ví dụ: `ANALYST_ESTIMATES`, `FINANCIAL_RATIOS`, `FUNDAMENTAL_BASIC`, `PRICE_VOLUME`, `CLASSIFICATION`) và thông tin universe mục tiêu (`USA TOP500`).
  * Tiêm danh mục hợp lệ vào System Prompt và User Prompt bằng 100% tiếng Anh kỹ thuật theo chuẩn `LLM_PROMPT_RULES.md`.
  * Yêu cầu rõ ràng: LLM CHỈ được chọn `target_categories` nằm trong danh mục catalog của nền tảng, nghiêm cấm bịa đặt các category như `MACROECONOMIC`.

### Quyết định 3: Thiết Lập Rào Chắn Khả Thi Dữ Liệu (Data Feasibility Gate)
- Kiểm tra tính tương thích giữa `HypothesisFormulation` và `state.catalog`:
  * Lọc `target_categories` của giả thuyết theo tập hợp category hợp lệ trong catalog.
  * Kiểm tra sự hiện diện của ít nhất một số từ khóa hoặc proxy trong catalog.
  * Nếu phát hiện giả thuyết hoàn toàn không khả thi về dữ liệu (0% khớp với danh mục cổ phiếu thực tế), kích hoạt cơ chế fallback điều chỉnh ngay tại `_hypothesis_agent` để hướng giả thuyết về các trường hợp khả thi trước khi bàn giao cho `planner_agent` và `expression_agent`.

### Quyết định 4: Khắc Phục Lỗi Cắt Cụt Chuỗi Văn Bản (Clean Sentence Boundary Truncation)
- Thay thế các phép cắt thô `c.text[:500]` và `h[:300]` bằng hàm cắt chuỗi tôn trọng ranh giới câu hoặc từ (`clean_boundary_truncate`), mở rộng giới hạn cho abstract bài báo (ít nhất 1,200 ký tự) để bảo toàn trọn vẹn ngữ nghĩa khoa học gửi tới LLM.

---

## 3. Kế Hoạch Triển Khai & Nghiệm Thu

1. **Mô-đun ảnh hưởng:**
   - `src/brain_research/application/thematic_research.py`
   - `src/brain_research/graph/autonomous.py`
   - `tests/unit/test_thematic_research.py`
   - `tests/unit/test_hypothesis_catalog_awareness.py`
2. **Tiêu chí nghiệm thu (Acceptance Criteria):**
   - [AC-1]: `extract_economic_hypothesis` không bao giờ chọn bài báo phân bổ tài sản vĩ mô đa lớp (Stock/Bond/Gold) cho theme `ANALYST_SENTIMENT`.
   - [AC-2]: Động từ tiếng Anh *"yield"* trong câu thông thường không bị ánh xạ thành `macro_yield_curve`.
   - [AC-3]: Prompt của `_hypothesis_agent` chứa danh mục `AVAILABLE DATASET CATEGORIES` thực tế được trích xuất từ `catalog`, 100% tiếng Anh, không chứa sample alpha.
   - [AC-4]: Giả thuyết xuất ra từ `_hypothesis_agent` không chứa các danh mục rác như `MACROECONOMIC`.
   - [AC-5]: Không còn hiện tượng cắt cụt chữ giữa chừng (`"improvement o"`) trong prompt gửi LLM.
   - [AC-6]: Toàn bộ test suite liên quan chạy pass 100%, `ruff check` và `mypy` sạch.
