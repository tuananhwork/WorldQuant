# Quyết định Kiến trúc 93: Chuẩn Hóa Input Prompt LLM, Khắc Phục Cắt Cụt Câu và Sửa Chữa Bẫy Siêu Dữ Liệu Catalog

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-23  
**Tác giả / Agent:** Subagent 1 - Prompt Input Auditor & Core Quant Architect  
**Mục tiêu:** Khắc phục triệt để lỗi cắt cụt xé từ giữa câu trong Context Compiler, loại bỏ danh mục trường tĩnh 50 trường theo thứ tự bảng chữ cái trong Alpha Agent, làm sạch bẫy chữ ký toán tử FASTEXPR (loại bỏ dấu '=' gây lỗi syntax cho winsorize/truncate/bucket), và bảo đảm tính đồng bộ ngữ nghĩa giữa Research Hypothesis và Empirical Claims.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/decisions/81-llm-prompt-debiasing-and-catalog-metadata-enrichment.md`
- `docs/decisions/84-centralize-hardcoded-quantitative-thresholds-into-unified-config.md`
- `src/brain_research/application/context_compiler.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/domain/alpha.py`
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
**Phạm vi tác động:**
- `src/brain_research/application/context_compiler.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/domain/alpha.py`
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `docs/decisions/README.md`
- `tests/unit/test_context_compiler.py`
- `tests/unit/test_alpha_refiner_llm.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Dựa trên kết quả kiểm toán độc lập trace `43895e4c1747bcc9a301e5c7f91b25c1` và rà soát mã nguồn `src/brain_research/`, hệ thống phát hiện 4 điểm gãy kiến trúc nghiêm trọng trong tầng lắp ráp prompt đầu vào (Input Prompt Assembly) đưa vào LLM:

1. **Lỗi cắt cụt xé từ giữa câu (Mid-word String Truncation):**
   - Tại `src/brain_research/application/context_compiler.py:317`, hàm biên dịch bằng chứng thực nghiệm thực hiện cắt cứng chuỗi `s[:180]`. Thao tác này chém ngang từ ở ký tự thứ 180 (ví dụ `spot equity` thành `spot equit`, `options return` thành `options r`, `market participants` thành `market particip`).
   - Sau đó, chuỗi bị rách này được nối vào `empirical_text` và chuyển qua `truncate_at_sentence_boundary(empirical_text, max_chars=350)`. Vì độ dài chuỗi nhỏ hơn 350, hàm trả về nguyên vẹn chuỗi rách mà không có dấu chấm câu kết thúc, khiến LLM nhận câu chữ què quặt, giảm sút năng lực suy luận định lượng.

2. **Vi phạm quy tắc truy xuất danh mục động (Static Catalog Alphabetic Slice):**
   - Tại `src/brain_research/agents/alpha_agent.py` (các dòng 835, 1371, 1775), danh mục trường phục vụ tái cấu trúc (`thematic_fields`) được lấy cứng bằng lệnh:
     `thematic_fields = sorted(list(catalog.field_names))[:50]`
   - Thao tác này vi phạm trực tiếp Nguyên tắc 4 trong `docs/dev_rules/LLM_PROMPT_RULES.md`. Thay vì truy xuất ngữ nghĩa theo chủ đề nghiên cứu (Semantic Retrieval), hệ thống lấy 50 trường đầu tiên theo chữ cái Alphabet (bắt đầu bằng `a`), đồng thời tước bỏ toàn bộ siêu dữ liệu (`type`, `nature`, `handling_hint`).
   - Hậu quả: Trường dữ liệu kiểu `EVENT` như `after_hours_vwap_value` bị đưa vào danh sách mà không có cảnh báo kiểu dữ liệu. LLM đưa trường này vào các toán tử số học như `divide` hay `densify`, dẫn đến 8 cuộc gọi sửa lỗi cú pháp (`AlphaRefinementResponse`) liên tiếp bị fail do vi phạm quy tắc kiểu của compiler.

3. **Bẫy chữ ký toán tử FASTEXPR (Operator Signature Keyword Trap):**
   - Trong `src/brain_research/domain/alpha.py:1226`, định nghĩa và chữ ký của các toán tử trong `default_catalog()` chứa cú pháp tham số mặc định kiểu Python:
     - `winsorize`: `signature='winsorize(x, std_dev_limit=3)'`
     - `ts_regression`: `signature='ts_regression(y, x, d, lag = 0, rettype = 0)'`
     - `truncate`: `signature='truncate(x, max_percent=0.05)'`
     - `bucket`: `signature='bucket(x, buckets=5)'`
     - `hump`: `signature='hump(x, threshold=0.01)'`
   - Cú pháp FASTEXPR trên platform WorldQuant BRAIN **chỉ chấp nhận tham số vị trí (positional arguments)** và hoàn toàn cấm dấu bằng `=`. Chữ ký Pythonic đã lừa LLM sinh ra các biểu thức có keyword arguments như `winsorize(..., std=3)`, gây ra 8 lỗi crash compiler liên tiếp trong trace.

4. **Xung đột ngữ nghĩa giữa Giả thuyết và Bằng chứng Thực nghiệm:**
   - Tại `src/brain_research/graph/nodes/hypothesis_nodes.py`, khi lấy giả thuyết từ hàng đợi (`hypothesis_queue`), hệ thống cập nhật `statement` và `mechanism` của packet nhưng không cập nhật `claims`. Điều này dẫn đến tình trạng giả thuyết nói về `Price Momentum` (chỉ dùng Price/Volume) nhưng bằng chứng thực nghiệm lại nói về `Put Options Skew`, gây phân tâm và làm sai lệch định hướng mô hình hóa.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Cắt tỉa bằng chứng thực nghiệm sạch theo ranh giới câu (Clean Evidence Formatting)
- Xóa bỏ lát cắt cứng thô bạo `s[:180]` tại `context_compiler.py`.
- Mỗi câu hoàn chỉnh từ `ResearchClaim` chỉ được nạp nếu tổng độ dài không vượt ngưỡng ngân sách.
- Nếu một câu đơn lẻ vượt quá chiều dài cho phép (200 ký tự), thực hiện cắt tỉa theo ranh giới từ sạch (word boundary) kết hợp dấu câu hợp lệ thông qua `truncate_at_sentence_boundary`.

### 2.2. Lọc trường Thematic theo Ngữ nghĩa và Loại bỏ Trường EVENT không tương thích
- Thay thế triệt để lệnh `thematic_fields = sorted(list(catalog.field_names))[:50]` trong `alpha_agent.py` bằng hàm phân giải ngữ nghĩa chuyên dụng `_resolve_thematic_fields()`.
- Hàm này ưu tiên các trường thuộc `target_categories` và `target_field_keywords` của hypothesis hiện tại, hoặc các trường Matrix/Group cơ bản, đồng thời **chủ động loại bỏ các trường kiểu `EVENT`** (như `after_hours_vwap_value`) để bảo vệ LLM khỏi việc áp dụng sai toán tử số học liên tục.

### 2.3. Chuẩn hóa chữ ký toán tử FASTEXPR thuần vị trí (Positional-only Operator Signatures)
- Trong `BrainCatalog` (`domain/alpha.py`), chuẩn hóa toàn bộ chữ ký toán tử về định dạng thuần vị trí, loại bỏ ký tự `=` và tên biến tham số mặc định:
  - `winsorize(x, std_dev_limit=3)` -> `winsorize(x, 3)`
  - `truncate(x, max_percent=0.05)` -> `truncate(x, 0.05)`
  - `bucket(x, buckets=5)` -> `bucket(x, 5)`
  - `hump(x, threshold=0.01)` -> `hump(x, 0.01)`
  - `ts_regression(y, x, d, lag = 0, rettype = 0)` -> `ts_regression(y, x, d, 0, 0)`
- Bổ sung chỉ thị tường minh trong System Prompt của Alpha Agent & Refinement:
  *"FASTEXPR syntax strictly requires positional arguments only. Keyword or named argument syntax (such as std=3, threshold=0.01, or lag=0) is illegal and causes validation failure."*

### 2.4. Đồng bộ hóa Claims khi tiêu thụ Giả thuyết từ Hàng đợi
- Tại `hypothesis_nodes.py`, khi một giả thuyết được pop từ `hypothesis_queue`, kiểm tra tính tương thích giữa `target_categories` của giả thuyết và nội dung `claims` trong packet cũ.
- Nếu có sự sai lệch chủ đề, tự động khởi tạo lại các claims tổng hợp phù hợp với `hyp.rationale` và `hyp.mechanism` của giả thuyết mới để đảm bảo tính thuần nhất ngữ cảnh.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

### Tác động Tích cực:
1. **Chấm dứt hoàn toàn 16 cuộc gọi sửa lỗi cú pháp vô ích:** Tiết kiệm hơn 50% số lượng cuộc gọi LLM trong trace, giảm chi phí token và độ trễ pipeline.
2. **Loại bỏ chuỗi rác cắt từ:** Prompt đưa vào LLM hoàn toàn chuẩn mực, mạch lạc, không còn hiện tượng xé từ mất nghĩa (`spot equit`, `options r`).
3. **Đa dạng hóa không gian trường dữ liệu:** Khắc phục tình trạng chỉ khám phá các trường bắt đầu bằng chữ cái `a`, mở rộng sang toàn bộ danh mục tài chính phù hợp với chủ đề nghiên cứu.

### Rủi ro & Biện pháp Giảm thiểu:
- *Rủi ro:* Một số bài kiểm thử cũ có thể kỳ vọng chữ ký cũ của `winsorize`.
- *Giảm thiểu:* `ExpressionCompiler` đã hỗ trợ phân tích arity linh hoạt (2..3 tham số), việc chuẩn hóa chữ ký chỉ làm sạch hiển thị và prompt cho LLM mà không làm thay đổi logic phân tích cú pháp AST.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **AC-1 (No Mid-word Cut):** Gọi `compile_structured_research_insight` hoặc các hàm biên dịch bằng chứng trong `context_compiler.py` không bao giờ sinh ra từ bị xé đuôi hoặc không kết thúc bằng dấu câu hợp lệ.
2. **AC-2 (No Event Fields in Thematic Fields):** `_resolve_thematic_fields` trong `alpha_agent.py` không chứa trường `after_hours_vwap_value` hoặc các trường `EVENT` không có handling hint.
3. **AC-3 (Positional Operator Signatures):** Chữ ký `winsorize`, `truncate`, `bucket`, `hump` trong catalog không chứa ký tự `=`.
4. **AC-4 (Test Suite Pass):** Toàn bộ test suite liên quan (`test_context_compiler.py`, `test_alpha_refiner_llm.py`) thực thi thành công 100%.
