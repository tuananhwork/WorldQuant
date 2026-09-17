# Báo Cáo Kiểm Toán Prompt, Ngữ Cảnh & Dòng Dữ Liệu Các LLM Nodes (Run 1d21cef0)

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-18  
**Mục tiêu:** Kiểm toán toàn bộ LLM inputs, system prompts, user prompts, context propagation và outputs cho tất cả các LLM nodes trong research run `run-1d21cef0-de49-4fda-b027-196689334a4d`.
**Nguồn tham chiếu:**  
- `docs/dev_rules/LLM_PROMPT_RULES.md`  
- `docs/dev_rules/AI_DOCUMENT_RULES.md`  
- `docs/dev_rules/CLAUDE.md`  
- Cơ sở dữ liệu SQLite: `.local/brain-research.db` (Run ID: `run-1d21cef0-de49-4fda-b027-196689334a4d`)  
- Audited Artifacts: `.local/audit_run_1d21cef0_dump.json`, `.local/notifications.jsonl`, `.local/artifacts/`  
**Assumption:** Dữ liệu sự kiện trong SQLite DB `.local/brain-research.db` và các audit payloads phản ánh chính xác 100% dòng thực thi runtime của hệ thống.  
**Câu hỏi mở:** Không.  
**Người/agent tạo:** Dedicated LLM Node Prompt & Context Auditor Subagent  
**Change log:** 2026-09-18 — Khởi tạo báo cáo kiểm toán chi tiết cho run `run-1d21cef0-de49-4fda-b027-196689334a4d`.

---

## 1. Tổng Quan Kết Quả Kiểm Toán (Executive Summary)

Đã tiến hành kiểm toán chuyên sâu toàn bộ quá trình thực thi LLM cho lượt nghiên cứu **`run-1d21cef0-de49-4fda-b027-196689334a4d`** (thời gian chạy: 2026-09-17 20:54:36 đến 21:11:33, tổng cộng 86 sự kiện audit, 2 research packets, 8 giả thuyết, 8 ứng viên biểu thức alpha, 8 kết quả mô phỏng/đánh giá, và 17 bản ghi nhật ký thí nghiệm).

### Kết quả chính:
1. **Trạng thái kết thúc của Run:** Run kết thúc ở trạng thái `COMPLETED_WITHOUT_SUBMISSION` (0 alpha đạt chuẩn nộp bài).
2. **Sự sụp đổ ở Iteration 2 (100% Hypotheses bị chặn sinh biểu thức):**
   - Trong **Iteration 1**, hệ thống tạo 1 Research Packet (`b998f290...`), 1 Giả thuyết (`hyp-09d8e4a7...`), và 8 ứng viên alpha (1 ứng viên ban đầu và 7 biến thể mutation) tập trung duy nhất vào 2 trường `analyst_revision_rank_derivative` và `snt_buzz_bfl`. Mô phỏng đạt Sharpe đỉnh **0.63** (Fitness **0.29**), nhưng bị từ chối do tập trung tỷ trọng cổ phiếu (`CONCENTRATED_WEIGHT`, `longCount=4, shortCount=4`).
   - Trong **Iteration 2**, hệ thống nhận Research Packet 2 (`3c841e1f...`) và sinh ra **7 giả thuyết mới** (`hyp-a287d740...` đến `hyp-a22e1f0d...`). Tuy nhiên, **tất cả 7 giả thuyết này (100%) đều bị chặn đứng (blocked)** ở node `expression_agent` trước khi sinh ra bất kỳ biểu thức alpha hợp lệ nào.
3. **Nguyên nhân cốt lõi gây sụp đổ:**
   - **Xung đột phạm vi trường dữ liệu (Event-Only Field Scope Mismatch):** Cấu hình `FieldIntentMap` ánh xạ intent của giả thuyết sang các trường dạng sự kiện (`is_event: True` như `news_pe_ratio`, `news_main_vwap`, `total_tick_count_for_session`), trong khi `expression_agent` bắt buộc chế độ `regular_inputs_only: True`. Điều này gây ra lỗi cứng `GenerationScopeUnsupportedError` làm dừng ngay lập tức quá trình sinh biểu thức.
   - **Hồ sơ Intent vượt ngoài Catalog (Unrealistic Required Intents):** Các giả thuyết ở Iteration 2 yêu cầu những intent không tồn tại trong danh mục trường thông thường của WorldQuant Brain (như `iv_skew`, `option_volume`, `borrow_fee`).
   - **Lỗi cú pháp AST và Quy tắc Hygiene từ LLM:** LLM sinh ra các toán tử sai cú pháp WorldQuant FASTEXPR như `group_mean(returns, industry)` (thiếu tham số 3) và `add(cap, 1.0)` (cộng hằng số vào trường không dimensionless).

---

## 2. Kiểm Tra Việc Khắc Phục Lỗi Cũ & Phát Hiện Vấn Đề Mới

| Vấn đề từ các đợt kiểm toán trước | Trạng thái trong Run 1d21cef0 | Bằng chứng thực tế |
|---|---|---|
| **Lỗi tiêu đề giả thuyết bị cắt xén (`Trading: In`)** | **ĐÃ KHẮC PHỤC (100% CLEAN)** | Cả 8 tiêu đề giả thuyết trong bảng `research_hypotheses` đều đầy đủ, rõ ràng (ví dụ: *"Sovereign Spread & Currency Regime Spillover Dynamics"*, *"Abnormal Turnover Shock & Institutional Accumulation"*). |
| **Loại bỏ toán tử điều kiện cứng (`if_else`, `greater`, `less`)** | **ĐÃ KHẮC PHỤC (100% CLEAN)** | 100% ứng viên sinh ra đều dùng toán tử liên tục (`rank`, `group_neutralize`, `ts_zscore`, `ts_decay_linear`). Không có hàm boolean. |
| **Tránh primed sample alpha formulas trong prompt** | **ĐÃ KHẮC PHỤC (100% CLEAN)** | Prompt tuân thủ `LLM_PROMPT_RULES.md`, không chứa công thức mẫu hardcode. |
| **Nhiễm từ khóa không hỗ trợ (`borrow_fee`)** | **VẪN CÒN TỒN TẠI (STILL PRESENT)** | Trong Research Packet 2 (`3c841e1f...`), mảng `conditioning` vẫn chứa `borrow_fee` và `short_interest`, gây ra lỗi `EXPRESSION_MISSING_INTENT:borrow_fee`. |
| **Giả thuyết mồ côi (`packet_id = None`)** | **XUẤT HIỆN LỖI MỚI (NEW ISSUE)** | Giả thuyết `hyp-a287d740540e3a673beaf48a` được tạo với `packet_id = None`, làm mất tính truy xuất nguồn gốc nghiên cứu. |
| **Bẫy lặp Mutation (Mutation Stagnation & Local Minima)** | **VẪN CÒN TỒN TẠI (STILL PRESENT)** | Cả 8 ứng viên ở Iteration 1 đều lặp đi lặp lại 2 trường `analyst_revision_rank_derivative` và `snt_buzz_bfl`. |

---

## 3. Chi Tiết Kiểm Toán Từng LLM Node

### 3.1 `research_agent`  
- **Chức năng:** Thu thập nguồn tài liệu (arXiv, FRED, Quantpedia), tính hash nguồn và tổng hợp Research Packet.  
- **Dữ liệu kiểm toán:** Bảng `research_packets`, Audit Events 3 và 69.  
- **Đánh giá:**  
  - Packet 1 (`b998f290...`): Ingest 3 nguồn, tổng hợp 1 bài báo arXiv công bố ngày 2026-08-12. Tuy nhiên, nội dung `claims` và `hypothesis` bị **chép nguyên văn abstract** bài báo khoa học (*"Large Language Model-Driven Small-Capitalization Trading..."*), mang theo các thuật ngữ không liên quan đến FASTEXPR (như GPT-4o mini, Student-t target, risk parity).  
  - Packet 2 (`3c841e1f...`): Ingest 2 nguồn (arXiv query & FRED PPIACO). Mảng `conditioning` bị **nhiễm từ khóa không hỗ trợ `borrow_fee`**, gây lỗi cho các bước sau.  

### 3.2 `hypothesis_agent`  
- **Chức năng:** Phát triển các giả thuyết đầu tư dựa trên Research Packet và gợi ý danh mục.  
- **Dữ liệu kiểm toán:** Bảng `research_hypotheses`, Audit Events 5 và 71.  
- **Đánh giá:**  
  - **Giả thuyết mồ côi:** Giả thuyết `hyp-a287d740540e3a673beaf48a` được sinh ra nhưng không gán `packet_id` (`packet_id = None`).  
  - **Sinh hàng loạt thiếu căn chỉnh catalog:** Ở Iteration 2, node sinh hàng loạt 7 giả thuyết. Do prompt của `hypothesis_agent` không được đưa vào danh mục intent khả thi của `BrainCatalog`, các giả thuyết sinh ra chứa hàng loạt intent không thể thỏa mãn (như `iv_skew`, `option_volume`, `news_pe_ratio`), dẫn đến việc **tất cả 7 giả thuyết bị loại bỏ ở node biểu thức**.  

### 3.3 `expression_agent`  
- **Chức năng:** Biên dịch giả thuyết và intent trường thành các biểu thức FASTEXPR hợp lệ.  
- **Dữ liệu kiểm toán:** Bảng `candidates`, Audit Events 7, 73, 75, 77, 79, 81, 83, 85.  
- **Đánh giá:**  
  - **Thất bại hoàn toàn ở Iteration 2:** 7/7 giả thuyết bị chặn. Trong đó:  
    - 2 giả thuyết (`hyp-a39d2081...` và `hyp-a22e1f0d...`) bị dừng cứng bởi lỗi `REGULAR_INPUT_SCOPE_UNSUPPORTED` do `FieldIntentMap` ánh xạ intent sang trường sự kiện (`news_pe_ratio`, `news_main_vwap`, `total_tick_count_for_session`).  
    - 3 giả thuyết (`hyp-a287d740...`, `hyp-06bc99f1...`, `hyp-d95a995d...`) bị chặn cổng `REQUIRED_INTENT_COVERAGE` do thiếu trường ánh xạ tương ứng.  
    - 2 giả thuyết (`hyp-9455b709...` và `hyp-1041f3fb...`) bị loại bỏ 12/12 lần sinh do LLM vi phạm cú pháp và hygiene.  
  - **Lỗi cú pháp do LLM sinh ra:**  
    - `group_mean(returns, industry)`: Sai số lượng tham số (WorldQuant FASTEXPR yêu cầu 3 tham số `group_mean(x, gross, sector)`).  
    - `add(cap, 1.0)`: Cộng số thực vào trường chưa chuẩn hóa đơn vị.  
    - `too many rank transforms`: Dùng lặp quá nhiều hàm `rank()`.  
  - **Lỗi tổng hợp Fallback kỳ dị:** Khi LLM sinh thất bại, bộ tổng hợp fallback tự động tạo ra biểu thức chuỗi 8 trường trừ/nhân liên tiếp:  
    `group_zscore(subtract(subtract(subtract(subtract(subtract(subtract(subtract(reverse(pcr_oi_10),reverse(tangible_book_value_per_share_max_guidance)),reverse(sales)),reverse(volume)),reverse(vwap)),reverse(adv20)),reverse(fnd6_newa2v1300_sale)),reverse(sharesout)),industry)`  
    Biểu thức này lập tức bị từ chối do không có ý nghĩa kinh tế (`SOURCE_TRANSFERABILITY:NOT_TRANSFERABLE`).  

### 3.4 `planner_agent`  
- **Chức năng:** Lập kế hoạch thí nghiệm cho giả thuyết.  
- **Dữ liệu kiểm toán:** Audit Events 6 và 72.  
- **Đánh giá:** Lập kế hoạch mang tính khuôn mẫu, lặp lại câu văn *"Test initial baseline expression for hypothesis..."* mà không phản ánh các yêu cầu điều chỉnh tham số (như decay, neutralization, scaling) từ các đợt mô phỏng thất bại trước đó.  

### 3.5 `analyze` / `evaluation_agent`  
- **Chức năng:** Đánh giá chỉ số mô phỏng (Sharpe, Fitness, Turnover, Concentration) và đề xuất hướng đột biến/chuyển hướng.  
- **Dữ liệu kiểm toán:** Bảng `evaluations`, `experiments`, Audit Events 12, 19, 26, 33, 40, 47, 55, 62.  
- **Đánh giá:**  
  - Node `analyze` phát hiện chính xác lỗi tập trung tỷ trọng (`CONCENTRATED_WEIGHT`).  
  - Tuy nhiên, bộ quy tắc đột biến (mutation logic) phản ứng kém hiệu quả: Khi thấy `CONCENTRATED_WEIGHT` ở Candidate 2 (`Sharpe 0.63`, `longCount=4, shortCount=4`), thay vì đề xuất thêm trường phân tán hoặc mở rộng neutralization, bộ đột biến chỉ bọc thêm hàm `rank(...)` hoặc thay đổi decay từ 4 sang 5, làm cho `longCount/shortCount` vẫn giậm chân tại chỗ (4-7 cổ phiếu) và đẩy Sharpe sụt giảm về 0.01 và -0.29.  

---

## 4. Đánh Giá Tính Tươi Mới & Tác Động Của Research Packet

1. **Tính tươi mới (Freshness):** Các bài báo arXiv thu thập trong Packet 1 có ngày xuất bản **2026-08-12**, đảm bảo tính mới về thời gian.  
2. **Tính độc lập & Liên quan (Independence & Relevance):** Thu thập đúng các chủ đề mô hình ngôn ngữ lớn (LLM), tin tức tài chính và phân tích đồng thuận.  
3. **Tác động tới Alpha Generation (Driving Downstream Alpha):**  
   - Packet 1 thúc đẩy thành công biểu thức ban đầu ở Iteration 1 (`analyst_revision_rank_derivative` & `snt_buzz_bfl`).  
   - Tuy nhiên, Packet 2 gặp thất bại hoàn toàn do chứa từ khóa không phù hợp (`borrow_fee`) và kích hoạt các giả thuyết chứa intent ngoài catalog, làm đứng yên dòng sinh alpha ở Iteration 2.  

---

## 5. Đánh Giá Tính Sáng Tạo, Preserved Hypotheses & De-Biasing

1. **Bảo tồn Giả thuyết (Preserved Hypotheses):** Hệ thống lưu trữ đúng 8 giả thuyết vào DB SQLite `.local/brain-research.db`.  
2. **Formula Priming De-Biasing:** 100% các prompt tuân thủ `LLM_PROMPT_RULES.md`. Không có biểu thức mẫu hardcode nào bị đưa vào prompt.  
3. **Tính sáng tạo (Creative Exploration):** LLM đã cố gắng kết hợp các trường độ lệch xếp hạng phân tích với chỉ số tin tức (`snt_buzz_bfl`). Tuy nhiên, sự sáng tạo bị hạn chế bởi:  
   - Thiếu hướng dẫn cú pháp chính xác cho toán tử 3 tham số (`group_mean`).  
   - Bẫy lặp mutation trên 2 trường ban đầu mà không thể tự mở rộng sang các nhóm trường tài chính/khối lượng khác khi gặp lỗi tập trung tỷ trọng.  

---

## 6. Bảng Tổng Hợp Các Phát Hiện Kiểm Toán (Findings Matrix)

### Phát hiện 1: Scope Mismatch - Trường Event bị gán vào Expression Regular
- **Node / Span Name:** `expression_agent` / `context_compiler`  
- **Evidence:** `src/brain_research/application/context_compiler.py` (dòng 953), Audit Event 81 (`incompatible_required_intent_fields: news_pe_ratio`) & Event 85 (`news_main_vwap, total_tick_count_for_session`).  
- **Issue / Problem:** Quá trình ánh xạ intent chọn các trường dạng sự kiện (`is_event: True`), nhưng `expression_agent` yêu cầu `regular_inputs_only: True`, gây lỗi `REGULAR_INPUT_SCOPE_UNSUPPORTED`.  
- **Root Cause:** `FieldIntentMap` không lọc bỏ các trường `is_event: True` khi xây dựng ngữ cảnh cho biểu thức REGULAR.  
- **Impact:** Dừng đột ngột quá trình sinh biểu thức của 2 giả thuyết ở Iteration 2.  
- **Recommended Fix Direction:** Thêm bộ lọc loại bỏ các trường event khỏi `FieldIntentMap` khi cấu hình chạy ở chế độ regular expressions.  

### Phát hiện 2: Intent nằm ngoài phạm vi Catalog của WorldQuant Brain
- **Node / Span Name:** `hypothesis_agent` / `expression_agent`  
- **Evidence:** Bảng `research_hypotheses`, Audit Events 73, 77, 79 (`EXPRESSION_MISSING_INTENT: iv_skew, option_volume, gross_margin, beta`).  
- **Issue / Problem:** 7 giả thuyết ở Iteration 2 yêu cầu các intent không có trường tương ứng trong `BrainCatalog`.  
- **Root Cause:** Prompt của `hypothesis_agent` không được truyền danh mục intent trường khả thi, dẫn đến việc LLM sinh giả thuyết tự do ngoài khả năng dữ liệu.  
- **Impact:** 100% giả thuyết ở Iteration 2 bị đánh dấu `CONTRACT_GATE_BLOCKED` và không sinh được alpha.  
- **Recommended Fix Direction:** Truyền danh sách intent/hạng mục trường khả thi từ `BrainCatalog` vào prompt ngữ cảnh của `hypothesis_agent`.  

### Phát hiện 3: Lỗi cú pháp AST & Quy tắc Hygiene do LLM sinh ra
- **Node / Span Name:** `expression_agent`  
- **Evidence:** Audit Events 7, 75, 83 (`Operator 'group_mean' expects 3..3 arguments, but received 2`, `add(cap, 1.0)`, `too many rank transforms`).  
- **Issue / Problem:** LLM sinh biểu thức vi phạm cú pháp FASTEXPR và quy tắc hygiene.  
- **Root Cause:** System prompt của `expression_agent` thiếu mô tả chữ ký toán tử 3 tham số (`group_mean(x, gross, sector)`) và hướng dẫn chuẩn hóa đơn vị trước khi cộng số thực.  
- **Impact:** 12/12 lần sinh biểu thức cho các giả thuyết `hyp-9455b709...` và `hyp-1041f3fb...` bị từ chối hoàn toàn.  
- **Recommended Fix Direction:** Bổ sung chữ ký chuẩn cho toán tử `group_mean` và hướng dẫn hygiene rõ ràng trong system prompt của `expression_agent`.  

### Phát hiện 4: Nhiễm từ khóa conditioning không hỗ trợ (`borrow_fee`)
- **Node / Span Name:** `research_agent`  
- **Evidence:** Bảng `research_packets`, `packet_json.conditioning` của Packet 2 (`3c841e1f...`), `src/brain_research/application/hypothesis_planning.py` dòng 32 (`_UNSUPPORTED_INTENT_MARKERS`).  
- **Issue / Problem:** Research Packet chứa từ khóa `borrow_fee` trong mảng `conditioning`.  
- **Root Cause:** `research_agent` không lọc danh sách `conditioning` qua bộ lọc `_UNSUPPORTED_INTENT_MARKERS` trước khi đóng gói packet.  
- **Impact:** Gây ra lỗi thiếu intent `EXPRESSION_MISSING_INTENT:borrow_fee` ở bước sinh biểu thức.  
- **Recommended Fix Direction:** Áp dụng bộ lọc `_UNSUPPORTED_INTENT_MARKERS` trực tiếp trong `research_agent` khi tạo mảng `conditioning`.  

### Phát hiện 5: Giả thuyết mồ côi không gán Packet ID (`packet_id = None`)
- **Node / Span Name:** `hypothesis_agent` / `hypothesis_nodes.py`  
- **Evidence:** Bảng `research_hypotheses`, bản ghi `hyp-a287d740540e3a673beaf48a` (`packet_id: None`).  
- **Issue / Problem:** Giả thuyết 2 được tạo ra mà không có liên kết với Research Packet nào.  
- **Root Cause:** Thiếu bước kiểm tra bắt buộc `packet_id` khi `hypothesis_nodes.py` khởi tạo giả thuyết tự do.  
- **Impact:** Mất tính truy xuất nguồn gốc nghiên cứu (provenance lineage).  
- **Recommended Fix Direction:** Thêm ràng buộc xác thực bắt buộc mọi giả thuyết phải gắn với một `packet_id` hợp lệ.  

### Phát hiện 6: Bộ tổng hợp Fallback tạo biểu thức chuỗi không có ý nghĩa kinh tế
- **Node / Span Name:** `expression_agent` / `expression_nodes.py`  
- **Evidence:** Audit Event 75 (`semantic_fallback_rejection` payloads chứa chuỗi 8 phép trừ/nhân liên tiếp).  
- **Issue / Problem:** Khi LLM sinh thất bại, bộ fallback tự động nối 8 trường không liên quan bằng phép trừ/nhân.  
- **Root Cause:** Logic fallback ghép chuỗi ngẫu nhiên tất cả các trường trong ngữ cảnh mà không tuân theo cấu trúc nhân tố hợp lý.  
- **Impact:** 100% biểu thức fallback bị từ chối về mặt ngữ nghĩa (`SOURCE_TRANSFERABILITY:NOT_TRANSFERABLE`), gây lãng phí tài nguyên.  
- **Recommended Fix Direction:** Sửa bộ fallback chỉ kết hợp 1 trường tín hiệu cốt lõi với 1 toán tử làm mượt/trung hòa (như `group_neutralize(ts_zscore(field, 10), sector)`).  

### Phát hiện 7: Bẫy lặp đột biến khi gặp lỗi tập trung tỷ trọng (`CONCENTRATED_WEIGHT`)
- **Node / Span Name:** `analyze` / `evaluation_agent` / `alpha_agent.py`  
- **Evidence:** Bảng `experiments`, Candidate 2 đến 8 (đều lặp lại 2 trường `analyst_revision_rank_derivative` và `snt_buzz_bfl`, `longCount=4..7`).  
- **Issue / Problem:** Khi chỉ số mô phỏng báo lỗi tập trung tỷ trọng (`longCount=4, shortCount=4`), bộ đột biến lặp lại việc bọc hàm `rank()` hoặc đổi decay mà không phân tán cổ phiếu.  
- **Root Cause:** Prompt đột biến trong `alpha_agent.py` tập trung vào biến đổi toán tử thay vì yêu cầu bổ sung trường dữ liệu mới hoặc điều chỉnh neutralization khi `longCount/shortCount` quá nhỏ.  
- **Impact:** Lãng phí 7 lượt lặp đột biến mà không cải thiện được chỉ số tập trung tỷ trọng.  
- **Recommended Fix Direction:** Bổ sung quy tắc đột biến: Khi gặp `CONCENTRATED_WEIGHT` kèm `longCount < 20`, bắt buộc prompt đột biến phải thêm 1 trường nền tảng/thanh khoản mới hoặc thay đổi nhóm neutralization.  

---

## 7. Kết Luận & Khuyến Nghị

Lượt chạy **`run-1d21cef0-de49-4fda-b027-196689334a4d`** thể hiện sự cải thiện rõ rệt về mặt làm sạch tiêu đề giả thuyết và loại bỏ hoàn toàn các toán tử điều kiện cứng (`if_else`). Tuy nhiên, lượt chạy này bộc lộ **sự sụp đổ dây chuyền ở Iteration 2** do xung đột phạm vi trường dữ liệu giữa Event/Regular và sự thiếu căn chỉnh intent giữa Giả thuyết và Catalog.

### Các hành động đề xuất khắc phục (dành cho giai đoạn phát triển tiếp theo):
1. **Lọc trường Event trong Intent Mapper:** Cập nhật `FieldIntentMap` để không đưa trường `is_event: True` vào danh sách yêu cầu của biểu thức REGULAR.
2. **Ràng buộc Intent theo Catalog cho Hypothesis Agent:** Đưa danh sách các intent trường hiện có trong `BrainCatalog` vào prompt của `hypothesis_agent`.
3. **Chuẩn hóa Chữ ký Toán tử trong Prompt:** Bổ sung chữ ký toán tử 3 tham số cho `group_mean` trong system prompt của `expression_agent`.
4. **Lọc từ khóa tại Research Agent:** Đưa `borrow_fee` và các từ khóa không hỗ trợ qua bộ lọc ngay khi tạo Research Packet.
5. **Cải tiến Logic Đột biến Concentrated Weight:** Đẩy mạnh việc thêm trường dữ liệu phân tán khi chỉ số cổ phiếu `longCount/shortCount` dưới ngưỡng an toàn.
