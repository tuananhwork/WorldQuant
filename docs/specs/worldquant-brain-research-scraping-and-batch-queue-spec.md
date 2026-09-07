# Đặc Tả Kỹ Thuật: Làm Sạch Dữ Liệu Nghiên Cứu Web & Cơ Chế Quản Lý Hàng Đợi Ứng Viên Alpha (Research Scraping Sanitization & Candidate Batch Queue)

**Mã đặc tả:** `WQ-SPEC-RESEARCH-SCRAPING-BATCH-QUEUE-001`  
**Trạng thái:** APPROVED / PENDING_IMPLEMENTATION  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-09-06  
**Mục tiêu:** Đặc tả kỹ thuật toàn diện nhằm giải quyết triệt để 2 khiếm khuyết nghiêm trọng được phát hiện qua trace thực tế `0a73b40b958d8af165f8a12b26f8f7d1`:  
1. Loại bỏ hiện tượng ô nhiễm ngữ cảnh LLM do Web Scraper đưa văn bản rác, disclaimer bản quyền/bảo mật của arXiv và SEC.gov cùng các công thức toán học giả (False Formula Patterns như `Organizer(s)`) vào prompt của mô hình ngôn ngữ lớn.  
2. Khắc phục tình trạng lãng phí tài nguyên LLM khi sinh một batch gồm nhiều biểu thức alpha đa dạng (ví dụ: batch 4 biểu thức) nhưng hệ thống chỉ lấy 1 biểu thức thử nghiệm rồi vội vã bỏ rơi các biểu thức còn lại; thiết lập cơ chế hàng đợi `candidate_queue` thử nghiệm tuần tự tại `_research_decision` trước khi kích hoạt nhảy khám phá (Exploration Jump) hoặc bọc biến dị ép buộc (Forced Mutation).  

**Tài liệu tham chiếu:**  
- Trace ID sự cố: `0a73b40b958d8af165f8a12b26f8f7d1`  
- Mã nguồn trích xuất & làm sạch: `src/brain_research/application/research.py`, `src/brain_research/agents/research_agent.py`, `src/brain_research/application/context_compiler.py`, `src/brain_research/application/manager.py`  
- Mã nguồn đồ thị LangGraph & quản lý candidate: `src/brain_research/graph/autonomous.py`, `src/brain_research/graph/state.py`  
- Mã nguồn sinh biểu thức: `src/brain_research/application/generation.py`, `src/brain_research/agents/alpha_agent.py`  
- Đặc tả liên quan:  
  - `docs/specs/worldquant-brain-router-and-loop-resilience-spec.md` (Cơ chế router và loop resilience)  
  - `docs/specs/worldquant-brain-alpha-state-contract.md` (Hợp đồng State Contract LangGraph)  
  - `docs/specs/worldquant-brain-expression-neutral-generation.md` (Sinh biểu thức trung lập chất lượng)  
- Quy tắc dự án: `docs/dev_rules/AI_DOCUMENT_RULES.md`, `docs/dev_rules/CLAUDE.md`  

**Giả định (Assumptions):**  
- Hệ thống nghiên cứu alpha vận hành tự động theo đồ thị trạng thái LangGraph (`autonomous.py`).  
- Nguồn dữ liệu web được thu thập qua `SourceCollector` từ các tên miền trong allowlist (`arxiv.org`, `sec.gov`, `nber.org`, `ssrn.com`, v.v.).  
- Một lần gọi LLM sinh alpha (`AlphaGenerator.generate`) tiêu tốn chi phí token và thời gian đáng kể; một batch sinh ra N biểu thức (thường là 4 biểu thức) có độ đa dạng cấu trúc cao đã được lọc trùng lặp cú pháp sơ bộ.  
- Nền tảng WorldQuant Brain API áp dụng giới hạn mô phỏng (simulation concurrency / rate limit), do đó việc kiểm thử tuần tự từng biểu thức chất lượng cao trong queue là phương án tối ưu về chi phí và tính ổn định.  

**Câu hỏi mở (Open Questions):**  
- Có nên cho phép cấu hình kích thước tối đa của `candidate_queue` (ví dụ: `max_queue_size = 8`) qua policy của run hay giữ mặc định bằng số candidate được LLM sinh ra trong batch (N=4)? *(Đề xuất: Giữ N=4 làm mặc định, tối đa 8 để tránh bùng nổ state).*  
- Khi candidate đầu tiên đạt chuẩn (Sharpe >= 1.25, Fitness >= 1.0, Turnover <= 0.70) và được thăng hạng (`PROMOTE`), các candidate còn lại trong queue có nên được lưu vào `promising_alphas` trong bộ nhớ dài hạn (`ResearchMemory`) để tái sử dụng trong các vòng lặp sau hay không? *(Đề xuất: Lưu toàn bộ candidate hợp lệ chưa thử nghiệm vào bộ nhớ dài hạn).*  

**Tác giả / Agent:** Subagent (DeepSeek Harness / Codex Architecture Team)  
**Lịch sử thay đổi (Change Log):**  
- 2026-09-06: Khởi tạo đặc tả kỹ thuật chi tiết dựa trên phân tích trace `0a73b40b958d8af165f8a12b26f8f7d1` và kiểm tra toàn diện codebase.  

---

## 1. Bối Cảnh & Phân Tích Nguyên Nhân Gốc Rễ (Trace 0a73b40b958d8af165f8a12b26f8f7d1)

Trong phiên chạy nghiên cứu tự động thực tế (trace ID: `0a73b40b958d8af165f8a12b26f8f7d1`), hệ thống gặp phải hai vấn đề nghiêm trọng làm suy giảm chất lượng sinh alpha và hiệu quả sử dụng tài nguyên:

### 1.1. Vấn Đề 1: Ô Nhiễm Ngữ Cảnh LLM Do Web Scraper Đưa Rác & Công Thức Giả Vào Prompt

#### 1.1.1. Hiện tượng trong trace
Khi tác vụ nghiên cứu thu thập các bài báo khoa học từ arXiv hoặc báo cáo tài chính từ SEC.gov:
1. **Disclaimer và thông điệp bảo mật web tràn ngập prompt:**  
   Prompt của LLM chứa đầy các câu chữ rác giao diện web:  
   ```text
   arXiv.org e-Print archive Materials on this site are not peer-reviewed by arXiv...
   SEC.gov | Home Skip to search field Secure .gov websites use HTTPS A lock (A locked padlock) or https:// means you've safely connected to the .gov website. Official website of the United States government...
   ```
2. **Công thức toán học giả (False Formula Pattern):**  
   Prompt xuất hiện phần chỉ dẫn:  
   ```text
   Formula patterns extracted from cited sources: Organizer(s)
   ```
   LLM bị dẫn dụ rằng `Organizer(s)` là một công thức định lượng hoặc toán tử cần đưa vào biểu thức alpha, gây nhiễu loạn quá trình sinh mã toán học.

#### 1.1.2. Phân tích nguyên nhân mã nguồn
- **Tại `src/brain_research/application/research.py` (hàm `_research_excerpt`):**  
  Mã nguồn hiện tại xử lý trích đoạn văn bản như sau:  
  ```python
  def _research_excerpt(text: str) -> tuple[str, set[str]]:
      without_scripts = re.sub(
          r"<(script|style)\b[^>]*>.*?</\1>", " ", text, flags=re.I | re.S
      )
      plain = html.unescape(re.sub(r"<[^>]+>", " ", without_scripts))
      plain = re.sub(r"\s+", " ", plain).strip()
      patterns = _extract_formula_patterns(plain)
      formula_context = (
          " Formula patterns: " + "; ".join(sorted(patterns)) if patterns else ""
      )
      return (plain[:6_000] + formula_context)[:8_192], patterns
  ```
  Hàm này chỉ bóc tách thẻ HTML bằng regex thô sơ (`<[^>]+>`), không có bất kỳ bộ lọc ngữ nghĩa (sanitizer) nào đối với các header, navigation bar, footer, hay disclaimer pháp lý/bảo mật của arXiv và SEC.gov. Các đoạn văn bản giao diện này nằm ở ngay đầu trang HTML, do đó chiếm trọn 2.000 đến 4.000 ký tự đầu tiên trong giới hạn cắt `plain[:6_000]`.
- **Tại `src/brain_research/application/research.py` (hàm `_extract_formula_patterns`):**  
  ```python
  def _extract_formula_patterns(text: str) -> set[str]:
      patterns = set()
      func_re = re.compile(r"[-+]?[A-Za-z_][A-Za-z0-9_]*\(", re.I)
      for match in func_re.finditer(text):
          ...
          for i in range(open_paren_idx, min(len(text), open_paren_idx + 240)):
              if char == "(": depth += 1
              elif char == ")":
                  depth -= 1
                  if depth == 0:
                      end = i + 1
                      break
  ```
  Regex `func_re` khớp với bất kỳ từ tiếng Anh nào theo sau bởi dấu ngoặc đơn mở, ví dụ: `Organizer(`. Khi gặp dạng từ số nhiều trong tiếng Anh như `Organizer(s)`, `author(s)`, `model(s)`, `variable(s)`, thuật toán đếm ngoặc tìm thấy `)` ngay lập tức và coi đó là một hàm toán học hợp lệ!
- **Tại `src/brain_research/application/generation.py` (dòng 1604-1607):**  
  ```python
  if packet.formula_patterns:
      prompt_parts.append(
          f"Formula patterns extracted from cited sources: {', '.join(packet.formula_patterns)}"
      )
  ```
  Các chuỗi rác như `Organizer(s)` được format thẳng vào prompt gửi cho LLM.

---

### 1.2. Vấn Đề 2: Bỏ Phí Candidate Batch Đa Dạng & Thiếu Hàng Đợi Thử Nghiệm Tuần Tự

#### 1.2.1. Hiện tượng trong trace
1. Tại node `expression_agent`, mô hình ngôn ngữ sinh ra một batch gồm 4 biểu thức độc lập có cấu trúc toán tử và trường dữ liệu đa dạng (ví dụ: một biểu thức dùng `ts_decay_linear(returns, 10)`, một biểu thức dùng `group_rank(pe, sector)`, một biểu thức dùng `ts_delta(volume, 5)`, một biểu thức dùng `correlation(close, vwap, 20)`).
2. Tuy nhiên, hệ thống chỉ gán biểu thức đầu tiên vào `candidate`. 3 biểu thức còn lại hoàn toàn biến mất khỏi chu trình kiểm thử.
3. Khi biểu thức đầu tiên chạy qua mô phỏng và không đạt chỉ số Sharpe mục tiêu (ví dụ: Sharpe = 0.85 < 1.25), node `research_decision` lập tức:
   - Kích hoạt phát hiện trì trệ: `detect_stagnation(...) -> True`.
   - Vội vã nhảy sang `EXPLORATION_JUMP` hoặc ép buộc bọc toán tử biến dị (`MUTATE_CANDIDATE`) trên biểu thức thất bại.
   - Bỏ phí hoàn toàn 3 ý tưởng biểu thức hoàn toàn mới mà LLM đã dày công sinh ra.

#### 1.2.2. Phân tích nguyên nhân mã nguồn
Kiểm tra `src/brain_research/graph/autonomous.py`:
1. **Dòng 654-664 (`_expression_agent`):**  
   ```python
   queue_payload = (
       [c.model_dump(mode="json") for c in candidates[1:]]
       if (alpha_agent is not None or generator is not None) and current.research_packet is not None
       else [c.model_dump(mode="json") for c in current.candidate_queue]
   )
   output.update({
       "candidate": candidates[0].model_dump(mode="json"),
       "candidate_id": candidates[0].candidate_id,
       "candidate_queue": queue_payload,
       "candidate_batch": [c.model_dump(mode="json") for c in candidates],
       ...
   })
   ```
   `_expression_agent` có cố gắng lưu `candidates[1:]` vào `candidate_queue` và toàn bộ `candidates` vào `candidate_batch`.
2. **Tuy nhiên, tại dòng 1497-1498 (`_evaluate`):**  
   ```python
   output["candidate_batch"] = []
   output["candidate_queue"] = []  # <--- XÓA SẠCH HÀNG ĐỢI!
   ```
   Khi việc đánh giá kết thúc, node `_evaluate` đã cưỡng chế xóa sạch `candidate_queue = []`!
3. **Tại dòng 1500-1503 và 1596-1598 (`_evaluate`):**  
   ```python
   output["status"] = (
       RunStatus.RUNNING.value
       if best_dec.passed and not current.static_validation_failed
       else RunStatus.BLOCKED.value  # <--- GÁN TRẠNG THÁI BLOCKED
   )
   ```
   Khi candidate trượt Sharpe, `status` bị gán `BLOCKED`. Điều này làm tê liệt cơ chế pop queue tại `_persist_memory` (dòng 3112: `status.value not in terminal_statuses` bị sai vì `BLOCKED` là terminal status).
4. **Tại dòng 1761-1786 (`_research_decision`):**  
   Mặc dù có đoạn kiểm tra:
   ```python
   if current.candidate_queue:
       next_candidate = current.candidate_queue[0]
       # CONTINUE_HYPOTHESIS with NEXT_CANDIDATE_FROM_QUEUE
   ```
   Nhưng do `candidate_queue` đã bị `_evaluate` xóa về rỗng (`[]`), khối điều kiện này KHÔNG BAO GIỜ ĐƯỢC KÍCH HOẠT!
5. **Hậu quả:** Hệ thống lập tức rơi xuống dòng 1790 (`detect_stagnation`), phát hiện 3 thế hệ không tăng Sharpe và chuyển sang `EXPLORATION_JUMP` hoặc biến dị cục bộ, hoàn toàn đánh mất 3 ứng viên còn lại trong batch.

---

## 2. Khảo Sát Hiện Trạng Codebase

| File | Thành phần | Trạng thái hiện tại | Vấn đề phát hiện |
|---|---|---|---|
| `src/brain_research/application/research.py` | `_research_excerpt` | Trích xuất text từ HTML bằng regex tag removal thô sơ (`<[^>]+>`), cắt lấy 6000 ký tự. | Không lọc disclaimer của arXiv, banner của SEC.gov, thanh menu điều hướng. |
| `src/brain_research/application/research.py` | `_extract_formula_patterns` | Dùng regex `[-+]?[A-Za-z_][A-Za-z0-9_]*\(` khớp mọi từ có mở ngoặc đơn. | Nhận diện sai từ tiếng Anh số nhiều `Organizer(s)`, `author(s)` thành công thức toán học. |
| `src/brain_research/application/context_compiler.py` | `clean_evidence_text` | Có danh sách 11 regex lọc rác cơ bản. | Chưa bao phủ arXiv disclaimers, SEC padlock/boilerplate, và chỉ được gọi ở tầng compiler chứ không lọc ở tầng lưu trữ `ResearchPacket`. |
| `src/brain_research/application/manager.py` | `ResearchOpportunityEngine` | Quản lý hạn mức thí nghiệm per-hypothesis, đề xuất hành động. | Cần nhận biết khi hypothesis còn candidate trong queue để tránh vội vàng kết luận cạn kiệt tiềm năng. |
| `src/brain_research/graph/autonomous.py` | `_expression_agent` (dòng 474-675) | Đặt `candidates[0]` vào `candidate`, `candidates[1:]` vào `candidate_queue`, toàn bộ vào `candidate_batch`. | Xung đột giữa mô hình batch simulation và sequential queue evaluation. |
| `src/brain_research/graph/autonomous.py` | `_static_validate` & `_dedupe` | Xử lý mảng `candidate_batch` nhưng không đồng bộ lại `candidate_queue`. | Nếu một candidate trong batch không hợp lệ hoặc bị trùng, queue không được cập nhật tương ứng. |
| `src/brain_research/graph/autonomous.py` | `_evaluate` (dòng 1497-1498) | Gán `output["candidate_queue"] = []`. | **Xóa sổ hoàn toàn hàng đợi ứng viên** ngay sau lần đánh giá đầu tiên. |
| `src/brain_research/graph/autonomous.py` | `_research_decision` (dòng 1761-1845) | Kiểm tra `current.candidate_queue` nhưng queue luôn rỗng do bị xóa ở `_evaluate`. | Rơi ngay vào bẫy Stagnation hoặc Forced Mutation khi candidate đầu tiên trượt. |

---

## 3. Thiết Kế Giải Pháp Chi Tiết: Bộ Lọc Làm Sạch Văn Bản & Công Thức Giả

### 3.1. Kiến Trúc Bộ Làm Sạch Văn Bản Nghiên Cứu (`ResearchTextSanitizer`)

Xây dựng module làm sạch văn bản chuẩn mực đặt tại `src/brain_research/application/research.py` (và tái sử dụng trong `context_compiler.py`) với 3 tầng xử lý nghiêm ngặt:

```text
[Raw HTML từ arXiv / SEC / NBER]
               │
               ▼
   [Tầng 1: HTML DOM & Structure Strip]
   - Loại bỏ triệt để: <script>, <style>, <nav>, <header>, <footer>, <aside>, <form>, <svg>
   - Unescape HTML entities (&amp;, &lt;, &gt;, &quot;)
               │
               ▼
   [Tầng 2: Targeted Boilerplate & Disclaimer Stripper]
   - arXiv disclaimer regex: "Materials on this site are not peer-reviewed...", "arXivLabs...", etc.
   - SEC.gov boilerplate regex: "Secure .gov websites use HTTPS", "A lock (A locked padlock)...", etc.
   - Navigation & Cookie headers: "Skip to search field", "Cookie policy", "All rights reserved", etc.
               │
               ▼
   [Tầng 3: Semantic Paragraph Extraction & Density Bounding]
   - Lọc bỏ dòng trống, dòng ngắn (< 25 ký tự) không chứa nội dung định lượng
   - Ưu tiên các đoạn chứa từ khóa tài chính/toán học (alpha, returns, factor, model, Sharpe, etc.)
   - Cắt tỉa chuẩn xác trong ngân sách 6.000 ký tự
```

#### Các mẫu biểu thức chính quy (Regex Patterns) cần loại bỏ:
```python
ARXIV_BOILERPLATE_PATTERNS = [
    r"arXiv\.org\s+e-Print\s+archive",
    r"Materials\s+on\s+this\s+site\s+are\s+not\s+peer-reviewed\s+by\s+arXiv",
    r"arXiv\s+Operational\s+Status[^.\n]*?(?:\.\s|\n|\Z)",
    r"arXivLabs:\s+experimental\s+projects\s+with\s+community\s+collaborators[^.\n]*?(?:\.\s|\n|\Z)",
    r"Cornell\s+University\s+We\s+gratefully\s+acknowledge\s+support[^.\n]*?(?:\.\s|\n|\Z)",
    r"Contact\s+arXiv[^.\n]*?(?:\.\s|\n|\Z)",
    r"Submission\s+history[^.\n]*?(?:\.\s|\n|\Z)",
]

SEC_BOILERPLATE_PATTERNS = [
    r"SEC\.gov\s*\|\s*Home",
    r"Skip\s+to\s+(?:search\s+field|main\s+content)",
    r"Secure\s+\.gov\s+websites\s+use\s+HTTPS",
    r"A\s+lock\s+\(A\s+locked\s+padlock\)\s+or\s+https://\s+means\s+you've\s+safely\s+connected[^.\n]*?(?:\.\s|\n|\Z)",
    r"(?:An\s+)?Official\s+website\s+of\s+the\s+United\s+States\s+government",
    r"Here's\s+how\s+you\s+know[^.\n]*?(?:\.\s|\n|\Z)",
]

GENERAL_WEB_NOISE_PATTERNS = [
    r"Source\s+available:\s*https?://\S+",
    r"Cookie(?:s)?\s+(?:policy|settings|notice)[^.\n]*?(?:\.\s|\n|\Z)",
    r"All\s+rights\s+reserved[^.\n]*?(?:\.\s|\n|\Z)",
    r"Terms\s+of\s+(?:use|service)[^.\n]*?(?:\.\s|\n|\Z)",
    r"Privacy\s+policy[^.\n]*?(?:\.\s|\n|\Z)",
    r"Sign\s+(?:in|up|out)[^.\n]*?(?:\.\s|\n|\Z)",
    r"Subscribe\s+to[^.\n]*?(?:\.\s|\n|\Z)",
    r"Share\s+this\s+article[^.\n]*?(?:\.\s|\n|\Z)",
    r"Download\s+PDF[^.\n]*?(?:\.\s|\n|\Z)",
]
```

---

### 3.2. Bộ Lọc Công Thức Toán Học Hợp Lệ & Khử Công Thức Giả (`FormulaPatternFilter`)

Nâng cấp triệt để hàm `_extract_formula_patterns(text: str)` nhằm chặn đứng các từ đơn tiếng Anh dạng số nhiều như `Organizer(s)`:

#### Quy tắc nhận diện & xác thực công thức:
1. **Khử biến thể số nhiều ngữ pháp (Plural Grammatical Exclusion):**  
   Bất kỳ chuỗi nào khớp mẫu:  
   ```python
   r"^[A-Za-z_]+\((?:s|es|d|ed|t)\)$"
   ```  
   sẽ bị **LOẠI BỎ NGAY LẬP TỨC** (ví dụ: `Organizer(s)`, `author(s)`, `model(s)`, `factor(s)`, `variable(s)`, `stock(s)`, `investor(s)`, `asset(s)`, `equation(s)`, `firm(s)`).
2. **Danh sách đen danh từ phổ biến (English Noun Blacklist):**  
   Tạo tập hợp các danh từ thường xuất hiện trong ngoặc trong văn bản học thuật:  
   ```python
   FALSE_FORMULA_NOUNS = frozenset({
       "organizer", "author", "researcher", "editor", "contributor",
       "participant", "investor", "company", "firm", "stock", "asset",
       "model", "factor", "variable", "section", "figure", "table",
       "equation", "reference", "note", "item", "index", "column", "row"
   })
   ```
   Nếu tên tiền tố (trước dấu ngoặc) thuộc danh sách đen này và đối số bên trong chỉ là các ký tự đại diện đơn lẻ, loại bỏ.
3. **Xác nhận cấu trúc biểu thức định lượng hợp lệ (Quant Structural Heuristics):**  
   Một chuỗi được coi là formula pattern hợp lệ khi và chỉ khi:  
   - Bắt đầu bằng một toán tử toán học / định lượng chuẩn (hoặc có trong BrainCatalog):  
     `rank`, `ts_`, `group_`, `corr`, `mean`, `sum`, `stddev`, `min`, `max`, `abs`, `log`, `sign`, `decay`, `delta`, `delay`, `product`, `quantile`, `zscore`, `neutralize`, `trade_when`, v.v.  
   - HOẶC bên trong cặp ngoặc chứa toán tử tính toán đại số: `+`, `-`, `*`, `/`, `^`, `%`, `<`, `>`, `<=`, `>=`, `==`.  
   - HOẶC chứa từ 2 đối số trở lên ngăn cách bởi dấu phẩy `,` (ví dụ: `f(x, y)`).  
4. **Giới hạn độ dài:** Biểu thức phải có độ dài từ 4 đến 120 ký tự, không chứa ký tự xuống dòng (`\n`) hoặc dấu ngoặc nhọn HTML (`<>`).

---

## 4. Thiết Kế Giải Pháp Chi Tiết: Quản Lý Hàng Đợi Batch Candidate & Chu Trình Thử Nghiệm Tuần Tự

### 4.1. Quy Trình Phân Phối Candidate Tại `_expression_agent`

Khi LLM hoàn tất sinh batch gồm N biểu thức (ví dụ: N=4 gồm $[C_0, C_1, C_2, C_3]$):
1. Tiến hành static validation và deduplication sơ bộ trên toàn bộ N biểu thức.
2. Lọc ra danh sách các ứng viên hợp lệ: `valid_candidates = [C_0, C_1, C_2, C_3]`.
3. Phân bổ vào trạng thái của LangGraph:
   - **Ứng viên kích hoạt ngay:** `state["candidate"] = valid_candidates[0]`.
   - **Hàng đợi chờ thử nghiệm:** `state["candidate_queue"] = valid_candidates[1:]` (chứa $C_1, C_2, C_3$).
   - **Dọn dẹp batch song song:** Đặt `state["candidate_batch"] = []` để tránh kích hoạt cơ chế mô phỏng hàng loạt gây xóa sổ queue.
   - **Cờ báo hiệu:** `state["next_candidate_queued"] = False` (chờ candidate hiện tại hoàn thành đánh giá).

```text
   [LLM sinh Batch 4 Biểu Thức: C0, C1, C2, C3]
                         │
                         ▼
   [_expression_agent: Phân phối trạng thái]
   ├── state["candidate"] = C0 (Thử nghiệm ngay)
   └── state["candidate_queue"] = [C1, C2, C3] (Xếp hàng chờ)
```

---

### 4.2. Bảo Lưu Hàng Đợi Tại Các Node Trung Gian (`_static_validate`, `_dedupe`, `_browser_simulate`, `_evaluate`)

1. **Tuyệt đối không xóa `candidate_queue`:**  
   - Xóa bỏ hoàn toàn câu lệnh `output["candidate_queue"] = []` tại dòng 1498 của `autonomous.py`.
   - Khi `_evaluate` hoàn tất: giữ nguyên `current.candidate_queue` trong state:
     ```python
     output["candidate_queue"] = [c.model_dump(mode="json") for c in current.candidate_queue]
     ```
2. **Khôi phục ngữ nghĩa `status` trong `_evaluate`:**  
   - Nếu candidate không đạt Sharpe / Fitness: gán `status = RunStatus.RUNNING.value` nếu `current.candidate_queue` vẫn còn ứng viên. Chỉ khi không còn ứng viên nào trong queue và không có hành động tiếp theo mới xem xét chuyển trạng thái.

---

### 4.3. Cơ Chế Lấy Ứng Viên Tuần Tự Tại `_research_decision`

Thứ tự ưu tiên ra quyết định tại `_research_decision` khi candidate hiện tại thất bại trong đánh giá:

```text
[Candidate hiện tại trượt Evaluation]
                 │
                 ▼
  [Kiểm tra: candidate_queue có rỗng không?]
  ├── CÒN ỨNG VIÊN (len > 0):
  │     │
  │     ▼
  │   [POP Ứng Viên Tiếp Theo từ Queue]
  │   - next_candidate = candidate_queue[0]
  │   - new_queue = candidate_queue[1:]
  │   - decision = CONTINUE_HYPOTHESIS
  │   - reason = "NEXT_CANDIDATE_FROM_QUEUE"
  │   - candidate = next_candidate
  │   - candidate_queue = new_queue
  │   - next_candidate_queued = True
  │   - status = RUNNING
  │     │
  │     ▼
  │   [Định tuyến sang: static_validate -> dedupe -> simulate -> evaluate]
  │
  └── ĐÃ HẾT ỨNG VIÊN (len == 0):
        │
        ▼
      [Kích hoạt các thuật toán phái sinh:]
      1. detect_stagnation(...) -> EXPLORATION_JUMP (nếu bế tắc 3 gen)
      2. is_promising -> MUTATE_CANDIDATE / CROSSOVER (nếu gần đạt)
      3. active_planner -> MODIFY_HYPOTHESIS / NEW_HYPOTHESIS
```

#### Chi tiết cập nhật state tại `_research_decision`:
```python
if current.candidate_queue:
    next_candidate = current.candidate_queue[0]
    remaining_queue = current.candidate_queue[1:]
    
    output = _with_event(
        current,
        "research_decision",
        "DECISION_MADE",
        decision=ExperimentDecision.CONTINUE_HYPOTHESIS.value,
        reason="NEXT_CANDIDATE_FROM_QUEUE",
        candidate_id=next_candidate.candidate_id,
        remaining_queue_count=len(remaining_queue),
    )
    output.update({
        "research_decision": ExperimentDecision.CONTINUE_HYPOTHESIS.value,
        "candidate": next_candidate.model_dump(mode="json"),
        "candidate_id": next_candidate.candidate_id,
        "candidate_batch": [],
        "candidate_queue": [c.model_dump(mode="json") for c in remaining_queue],
        "simulation": cast(Any, None),
        "evaluation": cast(Any, None),
        "submission_request": cast(Any, None),
        "next_candidate_queued": True,
        "status": RunStatus.RUNNING.value,
    })
    return output
```

---

## 5. Hợp Đồng Dữ Liệu & Chuyển Đổi Trạng Thái (Data Contracts & State Transitions)

### 5.1. Cập Nhật Hợp Đồng Dữ Liệu (`GraphStateModel`)

Không cần thêm trường mới vào `GraphStateModel` vì `candidate_queue: list[AlphaCandidate]` và `next_candidate_queued: bool` đã có sẵn trong contract (`src/brain_research/graph/state.py`). Cần chuẩn hóa hành vi và kiểu dữ liệu:
- `candidate_queue`: luôn là một mảng rỗng hoặc chứa các đối tượng `AlphaCandidate` hợp lệ.
- `candidate_id` của mỗi ứng viên trong batch: có tiền tố đồng nhất và gắn kèm số thứ tự:
  `candidate-{packet_id[:8]}-batch-{idx+1}-{uuid[:6]}` (đảm bảo độ dài luôn <= 48 ký tự, tuân thủ giới hạn 128 ký tự).

### 5.2. Luồng Chuyển Đổi Trạng Thái Đồ Thị (Graph Transition Flow)

```text
[expression_agent] ──(sinh 4 cands: c0, c1, c2, c3)──► 
    candidate = c0, candidate_queue = [c1, c2, c3]
         │
         ▼
[static_validate] ──(validate c0)──► [dedupe] ──(c0 unique)──► [browser_simulate] (mô phỏng c0)
         │
         ▼
[evaluate] ──(c0 không đạt Sharpe: 0.85)──► [analyze]
         │
         ▼
[research_decision] ──(thấy candidate_queue có [c1, c2, c3])──►
    decision = CONTINUE_HYPOTHESIS, reason = "NEXT_CANDIDATE_FROM_QUEUE"
    candidate = c1, candidate_queue = [c2, c3], next_candidate_queued = True
         │
         ▼
[_route_after_research_decision] ──(next_candidate_queued == True)──► [static_validate]
         │
         ▼ (Vòng lặp tiếp tục tuần tự cho c1, sau đó c2, sau đó c3)
         ...
[research_decision] ──(sau khi c3 cũng trượt, candidate_queue == [])──►
    Kiểm tra Stagnation hoặc Mutation!
```

---

## 6. Tiêu Chí Nghiệm Thu (Acceptance Criteria) & Kịch Bản Kiểm Thử

### 6.1. Tiêu Chí Nghiệm Thu Bộ Lọc Làm Sạch Web (Sanitization Acceptance Criteria)
- [ ] **AC-SAN-01 (arXiv Disclaimer Stripping):** Khi trích xuất văn bản từ trang HTML của arXiv có chứa các đoạn văn bản:
  `arXiv.org e-Print archive Materials on this site are not peer-reviewed by arXiv...`
  văn bản sau khi làm sạch hoàn toàn không còn chứa các câu chữ này.
- [ ] **AC-SAN-02 (SEC.gov Boilerplate Stripping):** Khi trích xuất văn bản từ trang HTML của SEC.gov có chứa:
  `SEC.gov | Home Skip to search field Secure .gov websites use HTTPS A lock (A locked padlock) or https:// means you've safely connected...`
  văn bản sau khi làm sạch hoàn toàn không còn chứa các câu chữ này.
- [ ] **AC-SAN-03 (False Formula Elimination):** Các từ ngữ tiếng Anh số nhiều hoặc chú thích ngữ pháp như `Organizer(s)`, `author(s)`, `model(s)`, `factor(s)`, `variable(s)`, `stock(s)` **TUYỆT ĐỐI KHÔNG** được nhận diện là formula patterns trong `_extract_formula_patterns`.
- [ ] **AC-SAN-04 (Valid Formula Preservation):** Các công thức toán học thực sự như `ts_decay_linear(returns, 10)`, `rank(close - open)`, `group_neutralize(pe, sector)` vẫn được trích xuất chính xác 100%.

### 6.2. Tiêu Chí Nghiệm Thu Quản Lý Hàng Đợi Candidate (Candidate Queue Acceptance Criteria)
- [ ] **AC-QUEUE-01 (Queue Initialization):** Khi `_expression_agent` nhận về 4 candidates từ LLM:
  - `state["candidate"]` chứa candidate thứ 1.
  - `state["candidate_queue"]` chứa 3 candidates còn lại.
- [ ] **AC-QUEUE-02 (Queue Preservation in Evaluate):** Sau khi hoàn thành node `_evaluate` cho candidate thứ 1, `state["candidate_queue"]` vẫn nguyên vẹn chứa 3 candidates còn lại (không bị gán về `[]`).
- [ ] **AC-QUEUE-03 (Sequential Queue Consumption):** Khi candidate thứ 1 thất bại đánh giá, node `_research_decision` lấy candidate thứ 2 từ `candidate_queue`, cập nhật queue còn 2 candidates, đặt `decision = CONTINUE_HYPOTHESIS` và `next_candidate_queued = True`.
- [ ] **AC-QUEUE-04 (Route Back to Validation):** Router điều hướng candidate thứ 2 quay trở lại `static_validate` để tiến hành mô phỏng độc lập.
- [ ] **AC-QUEUE-05 (Stagnation Deferred):** `detect_stagnation` và `EXPLORATION_JUMP` **KHÔNG ĐƯỢC PHÉP** kích hoạt khi `candidate_queue` vẫn còn ứng viên chưa được thử nghiệm.

---

## 7. Phân Tích Rủi Ro & Kế Hoạch Rollback

### 7.1. Bảng Phân Tích Rủi Ro

| Rủi ro | Mức độ | Khả năng | Biện pháp giảm thiểu |
|---|---|---|---|
| Regex làm sạch văn bản vô tình xóa nhầm nội dung nghiên cứu quan trọng (Over-clearing). | Trung bình | Thấp | Thiết lập kiểm thử đơn vị đối sánh (regression test cases) trên các đoạn văn mẫu từ arXiv/SEC; chỉ dùng các regex có ranh giới từ (`\b`) và cụm từ đặc thù. |
| Bộ lọc formula pattern bỏ sót một số toán tử tự chế hiếm gặp trong bài báo khoa học. | Thấp | Thấp | Heuristic cho phép bất kỳ hàm nào chứa toán tử đại số (`+`, `-`, `*`, `/`) hoặc có từ 2 đối số (`,`) được công nhận là công thức. |
| Hàng đợi `candidate_queue` quá dài làm vượt quá ngân sách thí nghiệm (`max_iterations` hoặc `max_experiments_per_hypothesis`). | Trung bình | Trung bình | Node `_research_decision` luôn kiểm tra `len(current.experiments) >= max_experiments` trước khi pop candidate mới; nếu chạm trần ngân sách, kết thúc hypothesis có trật tự. |
| Candidate trong queue bị trùng lặp với candidate vừa thử trước đó. | Thấp | Thấp | Candidate khi được lấy ra từ queue tiếp tục đi qua node `_dedupe` để đảm bảo tính duy nhất tuyệt đối. |

### 7.2. Kế Hoạch Rollback

- **Điều kiện Rollback:**  
  1. Nếu các test case hiện tại trong `tests/unit/test_research.py` hoặc `tests/acceptance/test_autonomous_research_scenarios.py` bị gãy do regex quá chặt làm mất các trích dẫn hợp lệ.  
  2. Nếu số lượng vòng lặp trong đồ thị bị treo hoặc không thể thoát khỏi queue.  
- **Phương án Rollback:**  
  1. Độc lập hoàn nguyên (revert) thay đổi tại `src/brain_research/application/research.py` về phiên bản regex cũ nếu phát sinh lỗi trích xuất text.  
  2. Tại `autonomous.py`, nếu cần vô hiệu hóa hàng đợi, chỉ cần đặt cờ cấu hình môi trường `WQB_AUTONOMOUS_CANDIDATE_QUEUE_ENABLED=false` để quay về hành vi đơn candidate truyền thống mà không làm ảnh hưởng cấu trúc đồ thị.  

---

## 8. Kế Hoạch Triển Khai (Implementation Roadmap)

1. **Giai đoạn 1 (TDD Red):** Viết unit test tái hiện lỗi trong `tests/unit/test_research_sanitizer.py` và `tests/unit/test_candidate_queue_flow.py`:  
   - Test text scraping với nội dung mẫu từ arXiv và SEC chứa disclaimer.  
   - Test trích xuất formula pattern với `Organizer(s)` và `ts_decay_linear(returns, 10)`.  
   - Test đồ thị LangGraph với batch 4 candidates chạy tuần tự qua queue.  
2. **Giai đoạn 2 (Green):**  
   - Triển khai `clean_research_text` và nâng cấp `_extract_formula_patterns` trong `src/brain_research/application/research.py`.  
   - Cập nhật `_expression_agent`, xóa bỏ `output["candidate_queue"] = []` tại `_evaluate`, và hoàn thiện logic pop queue tại `_research_decision` trong `src/brain_research/graph/autonomous.py`.  
3. **Giai đoạn 3 (Refactor & Audit):**  
   - Chạy toàn bộ test suite (`pytest tests/unit tests/acceptance`).  
   - Kiểm tra định dạng lint (`ruff check`) và type check (`mypy`).  
   - Bàn giao kết quả và tài liệu cho parent agent.  