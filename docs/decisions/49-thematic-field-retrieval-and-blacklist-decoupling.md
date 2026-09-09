# 49. Tách biệt Truy Vấn Ngữ Nghĩa khỏi Blacklist Khử Trùng, Ánh Xạ Phân Loại Danh Mục (Taxonomy Mapping) và Phân Bổ Hạn Ngạch Thích Ứng cho Bộ Chọn Trường Dữ Liệu Prompt

- **Trạng thái**: APPROVED
- **Ngày cập nhật**: 2026-09-09
- **Mục tiêu**: Loại bỏ triệt để hiện tượng Vòng lặp Phản hồi Tiêu cực Đảo ngược (Inverted Feedback Loop / Blacklist Contamination) khi các biểu thức bị cấm trùng lặp bị nhồi vào query tìm kiếm trường, thiết lập bảng ánh xạ đề tài nghiên cứu sang danh mục Catalog Brain thực tế, phân bổ hạn ngạch trường thích ứng theo chủ đề (Thematic-Adaptive Quotas), và làm sạch bộ lọc từ dừng (Stopwords) để đảm bảo `selected_prompt_fields` chất lượng cao, đúng trọng tâm kinh tế học.
- **Tác giả**: AI Engineering Agent
- **Khu vực tác động**: `src/brain_research/agents/alpha_agent.py`, `src/brain_research/application/generation.py`, `src/brain_research/application/context_compiler.py`, `src/brain_research/domain/catalog_data.py`.

---

## 1. Bối cảnh & Điểm nghẽn từ Trace Thực Tế

Trong phiên chạy tự động thực tế (`worldquant:autonomous_run: 01345665b4d97c711027ac53b2d4297d`, Run ID: `run-228dea20-217a-446a-a3a4-ca3b5b5b9d00`, span `expression_agent`), hệ thống gặp phải hiện tượng 5 lần liên tiếp sinh biểu thức bị `dedupe` từ chối vì trùng lặp (`CANDIDATE_DUPLICATE`, `dedup_consecutive_failures = 3`).

Kiểm toán sâu vào database và logic sinh biểu thức phát hiện 4 nguyên nhân gốc rễ:

1. **Lỗi Blacklist Contamination / Inverted Feedback Loop**:
   Khi xuất hiện công thức trùng lặp, `AlphaAgent.generate` đã nối danh sách công thức bị cấm (`STRICT NEGATIVE CONSTRAINTS (DUPLICATE REJECTION BLACKLIST)`) trực tiếp vào trường `packet.hypothesis`. Khi truyền sang `retrieve_semantic_fields`, hàm này bóc tách toàn bộ token trong `packet.hypothesis` làm search query. Hậu quả là các trường bị cấm (`shares_sold_short`, `news_short_interest`, `pv13_com_page_rank`) lại nhận điểm IDF cao nhất, khiến bộ chọn trường tiếp tục chọn lại chính xác các trường đó vào `selected_prompt_fields`, ép LLM tiếp tục sinh các biến thể trùng lặp.

2. **Lệch pha Danh mục Catalog (Category Taxonomy Mismatch)**:
   Hypothesis Agent sinh các danh mục trừu tượng như `SHORT_INTEREST`, `SENTIMENT`, trong khi Catalog thực tế chỉ có 7 danh mục: `['Fundamental', 'Analyst', 'News', 'Price Volume', 'Option', 'Model', 'Social Media']` (các trường Short Interest nằm trong danh mục `News`). Do không khớp tên, điểm thưởng danh mục (+5.0) bị bỏ lỡ, chỉ có `Price Volume` được nhận diện.

3. **Hạn ngạch Cố định Cưỡng bức (Rigid 25% Fundamental Quota)**:
   Stage 3 của `retrieve_semantic_fields` luôn cưỡng bức tối thiểu 25% (5 trường) là Fundamental bất kể đề tài nghiên cứu. Khi nghiên cứu đề tài Short Interest ngắn hạn, thuật toán vẫn bắt buộc chọn 5 trường Fundamental, dẫn đến việc các trường rác không liên quan như tiền thuê hoạt động sau 5 năm (`fn_op_lease_min_pay_due_after_5y_a`) hay chi phí kế hoạch hưu trí (`fnd2_a_dbplannpicbnfcst`) bị đưa vào prompt.

4. **Bộ Stopwords Quá Nghèo Nàn**:
   `COMMON_STOPWORDS` chỉ có 16 từ nối cơ bản, không loại bỏ các từ chỉ thị (`when`, `or`, `term`, `prior`, `must`, `not`, `non`), dẫn tới việc các trường mô tả chứa từ thông dụng bị đẩy điểm BM25 lên cao giả tạo.

---

## 2. Quyết định Kiến trúc

### Quyết định 1: Tách Biệt Hoàn Toàn Raw Hypothesis với Negative Constraints
- `packet.hypothesis` gốc phải được giữ nguyên vẹn và sạch sẽ làm semantic search query.
- Các ràng buộc tiêu cực (`negative_constraints` / blacklist) và chỉ thị forcing (`subspace_forcing`) được truyền riêng biệt vào prompt context của LLM ở tầng assembling prompt (`AlphaGenerator`), tuyệt đối không được nhồi vào `packet.hypothesis` trước khi gọi `_select_prompt_fields`.
- Đồng thời, trích xuất danh sách field names từ `excluded_expressions` và truyền vào tham số `excluded_field_names` của `retrieve_semantic_fields` để triệt tiêu việc tái chọn các trường vừa gây trùng lặp.

### Quyết định 2: Bổ Sung Thematic Taxonomy Mapping
Xây dựng từ điển ánh xạ chuẩn (`THEME_CATEGORY_MAPPING`) trong `catalog_data.py` / `context_compiler.py`:
- `SHORT_INTEREST` $\rightarrow$ Danh mục Catalog: `['NEWS', 'PRICE_VOLUME']`, từ khóa: `['short_interest', 'shares_sold_short', 'borrow_fee', 'short_position']`.
- `SENTIMENT` $\rightarrow$ Danh mục Catalog: `['NEWS', 'SOCIAL_MEDIA']`.
- `ESG_SUSTAINABILITY` $\rightarrow$ Danh mục Catalog: `['NEWS', 'FUNDAMENTAL']`.
- `MARKET_MICROSTRUCTURE` $\rightarrow$ Danh mục Catalog: `['PRICE_VOLUME', 'OPTION']`.
- `ANALYST_CONSENSUS` / `ANALYST_ESTIMATES` $\rightarrow$ Danh mục Catalog: `['ANALYST']`.
- `PRICE_VOLUME` / `MOMENTUM` / `REVERSAL` $\rightarrow$ Danh mục Catalog: `['PRICE_VOLUME']`.
- `FUNDAMENTAL_VALUATION` / `QUALITY` $\rightarrow$ Danh mục Catalog: `['FUNDAMENTAL']`.

### Quyết định 3: Hạn Ngạch Thích Ứng Theo Chủ Đề (Thematic-Adaptive Quota)
Thay thế tỷ lệ 25% Fundamental cố định bằng cơ chế phân bổ hạn ngạch linh hoạt dựa trên Category mục tiêu:
- **Nếu Theme có yếu tố Fundamental**: Fundamental $40\%$, Target $35\%$, Price/Volume $15\%$, Group $10\%$.
- **Nếu Theme là Alternative / Sentiment / Short Interest**: Target Alternative $55\%$, Price/Volume $25\%$, Group $15\%$, Fundamental $5\%$ (hoặc $0\%$ nếu không liên quan).
- **Nếu Theme là Pure Price/Volume**: Price/Volume $70\%$, Group $20\%$, Alternative $10\%$.

### Quyết định 4: Mở Rộng Stopwords & Làm Sạch Tokenizer
Mở rộng `COMMON_STOPWORDS` từ 16 từ lên danh sách đầy đủ hơn (> 60 từ) bao gồm các liên từ, đại từ, trợ động từ và các thuật ngữ metadata thông dụng (`or, when, where, which, can, could, would, should, will, must, not, non, term, prior, daily, date, symbol, total, number, amount, value, change, pct, ratio, than, then, these, those, this, each, all, has, have, had, been, are, were, was, be, but, into, about`).

---

## 3. Tiêu chí Chấp thuận (Acceptance Criteria)

- **AC-01 (Blacklist Decoupling)**: Khi có `excluded_expressions`, các biểu thức bị cấm không xuất hiện trong query tokens của `retrieve_semantic_fields`; các trường tạo nên biểu thức bị loại được đưa vào `excluded_field_names` để tránh vòng lặp lặp lại.
- **AC-02 (Taxonomy Mapping)**: Khi giả thuyết có `target_categories = ['SHORT_INTEREST']` hoặc `['SENTIMENT']`, bộ chọn trường ánh xạ thành công sang danh mục `News` / `Price Volume` và nhận trọn vẹn điểm thưởng Category (+5.0).
- **AC-03 (Thematic Quotas)**: Với giả thuyết `SHORT_INTEREST`, các trường chọn được tập trung vào Short Interest / News / Price Volume; các trường Fundamental không liên quan (như `fn_op_lease_*`, `fnd2_a_dbplannpicbnfcst`) bị triệt tiêu khỏi top 20 prompt fields.
- **AC-04 (Stopwords Filtering)**: Các từ ngữ chỉ dẫn hoặc liên từ (`when`, `or`, `must`, `term`, `prior`) không còn tạo điểm IDF cho các trường rác.
- **AC-05 (Regression & Coverage)**: 100% unit test hiện tại và unit test mới viết theo quy trình TDD đều PASS, test coverage duy trì $\ge 80\%$.
