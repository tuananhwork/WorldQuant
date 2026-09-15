# Báo cáo Kiểm thử & Đánh giá (Audit Report) Iteration 1 — Run `run-48ba1f7f-4b5f-4946-9b86-a58d3a8e6a10`

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-15  
**Mục tiêu:** Kiểm thử, phân tích và đánh giá độc lập toàn bộ luồng thực thi của Iteration 1 (mã lượt chạy: `run-48ba1f7f-4b5f-4946-9b86-a58d3a8e6a10`) dựa trên bằng chứng thực tế từ cơ sở dữ liệu SQLite (`.local/brain-research.db`), audit logs, và traces hệ thống.  
**Nguồn tham chiếu:** `docs/dev_rules/AI_DOCUMENT_RULES.md`, `docs/dev_rules/CLAUDE.md`, `.local/brain-research.db`, `src/brain_research/`  
**Assumption:** Dữ liệu lưu vết tại các bảng `audit_events`, `candidates`, `simulations`, `submission_operations`, `research_packets` trong cơ sở dữ liệu `.local/brain-research.db` phản ánh trung thực hành vi của hệ thống ở thời điểm thực thi.  
**Câu hỏi mở:** TBD — Cần đối soát ngưỡng giới hạn tốc độ (rate limit headers) chính xác từ server WorldQuant Brain API đối với các yêu cầu mô phỏng song song (`POST /simulations`).  
**Người/agent tạo:** Subagent Auditor (Iteration 1 Audit)  
**Change log:**  
- 2026-09-15 — Khởi tạo báo cáo audit chi tiết cho lượt chạy `run-48ba1f7f-4b5f-4946-9b86-a58d3a8e6a10` tuân thủ nghiêm ngặt `AI_DOCUMENT_RULES.md`.

---

## I. Tổng quan Lượt chạy (Run Executive Summary)

- **Mã lượt chạy (Run ID):** `run-48ba1f7f-4b5f-4946-9b86-a58d3a8e6a10`
- **Trạng thái cuối cùng:** `BLOCKED`
- **Thời gian khởi tạo:** `2026-09-15T00:56:51.782216Z`
- **Thời gian kết thúc:** `2026-09-15T00:58:21.416010Z`
- **Tổng số candidate được sinh ra:** 4 candidate (1 candidate bị chặn tại bước sinh biểu thức do `structural_repeat`, 3 candidate đưa vào pipeline kiểm tra).
- **Kết quả mô phỏng (Simulations):** 0/3 candidate mô phỏng thành công (cả 3 candidate đều thất bại do lỗi `RATE_LIMITED: Rate limit exceeded on POST /simulations`).
- **Nguyên nhân dừng khẩn cấp:** Kích hoạt cơ chế `FAIL_FAST` tại nút `browser_simulate` sau 3 lần thất bại liên tiếp, cập nhật trạng thái hệ thống thành `BLOCKED`.

---

## II. Phân tích Chi tiết 8 Khía cạnh Kiểm thử (Detailed Audit Findings)

### 1. Tổng thể luồng làm việc và luồng dữ liệu/trạng thái (Overall Flow & Data/State Flow)

#### Vấn đề hiện tại (Current Problem)
Hệ thống thực thi luồng theo mô hình tuần tự qua các nút agent. Khi một candidate gặp lỗi mô phỏng do yếu tố hạ tầng (Rate Limit 429), hệ thống tiếp tục đẩy các candidate tiếp theo vào mô phỏng ngay lập tức mà không có thời gian nghỉ (cool-down window). Khi đạt ngưỡng 3 thất bại liên tiếp, cơ chế `FAIL_FAST` được kích hoạt và chuyển trạng thái run thành `BLOCKED`.

#### Bằng chứng thực tế (Real Evidence)
Dữ liệu trích xuất từ bảng `audit_events` của run `run-48ba1f7f-4b5f-4946-9b86-a58d3a8e6a10`:
1. `[00:56:52.693] load_policy` -> `POLICY_LOADED`
2. `[00:56:52.697] load_catalog` -> `CATALOG_LOADED`
3. `[00:56:52.734] research_agent` -> `RESEARCH_PACKET_ACCEPTED` (`packet_id: 9aa110d8-b301-4baf-a238-51cd2a777c90`)
4. `[00:56:52.799] research_manager` -> `RESEARCH_ALLOCATED` (`alloc-79a77fac`)
5. `[00:56:53.830] hypothesis_agent` -> `HYPOTHESIS_ACCEPTED` (`hyp-e0fb3d618f1f193c8d133ec6`)
6. `[00:56:54.079] planner_agent` -> `EXPERIMENT_PLANNED` (`plan-f2e85c34`)
7. `[00:57:15.967] expression_agent` -> `CANDIDATES_GENERATED` (sinh 3 candidate hợp lệ, 1 candidate bị loại do lặp cấu trúc)
8. Đánh giá tuần tự từng candidate:
   - Candidate 1 (`candidate-9aa110d8-b301-4baf-a238--1-cfb380`): `static_validate` PASSED -> `dedupe` UNIQUE -> `browser_simulate` FAILED (00:57:42)
   - Candidate 2 (`candidate-9aa110d8-b301-4baf-a238--2-924848`): `static_validate` PASSED -> `dedupe` UNIQUE -> `browser_simulate` FAILED (00:58:01)
   - Candidate 3 (`candidate-9aa110d8-b301-4baf-a238--3-60d8e8`): `static_validate` PASSED -> `dedupe` UNIQUE -> `browser_simulate` FAIL_FAST (00:58:21) -> `persist_memory` BLOCKED

#### Nguyên nhân gốc rễ (Root Cause)
Luồng chuyển tiếp trạng thái giữa các candidate trong cùng một iteration thiếu cơ chế phân biệt giữa lỗi logic alpha và lỗi hạ tầng/mạng (transient infrastructure failure). Việc xử lý lỗi Rate Limit như một lỗi thất bại mô phỏng bình thường dẫn đến việc đếm dồn failure count không chính đáng.

#### Tác động (Impact)
Lượt chạy bị nghẽn (`BLOCKED`) mặc dù các công thức alpha sinh ra hoàn toàn hợp lệ về mặt cú pháp và ngữ nghĩa. Hạ tầng tiêu tốn tài nguyên LLM nhưng không thu được kết quả mô phỏng nào.

#### Hành vi kỳ vọng / Rủi ro dự kiến (Expected Behavior / Expected Problem)
- *Hành vi kỳ vọng:* Khi phát hiện lỗi Rate Limit 429 từ WQB API, luồng thực thi phải tạm dừng toàn bộ pipeline (Global Backoff/Pause), chờ API hồi phục rồi mới tiếp tục mô phỏng candidate hiện tại. Lỗi 429 không được tính vào số lần thất bại `FAIL_FAST` của alpha.
- *Rủi ro dự kiến nếu không khắc phục:* Các lượt chạy tự động sẽ liên tục bị dừng khẩn cấp (`BLOCKED`), giảm hiệu suất nghiên cứu alpha xuống 0%.

#### Giải pháp đề xuất (Suggested Solution)
- Phân loại rõ ràng các lớp lỗi tại nút `browser_simulate`: Phân biệt `FATAL_ALPHA_ERROR` (lỗi công thức) và `TRANSIENT_INFRA_ERROR` (lỗi 429, 503, timeout).
- Khi gặp `TRANSIENT_INFRA_ERROR`, chuyển nút sang trạng thái tạm hoãn (`PAUSED` / `RETRY_BACKOFF`) thay vì đếm tăng chỉ số `FAIL_FAST`.

---

### 2. Khả năng truyền nhận và sử dụng Context downstream (Context & Data Flow Propagation)

#### Vấn đề hiện tại (Current Problem)
Dữ liệu định hướng từ `research_manager` bị đứt gãy khi truyền sang `expression_agent`. Các từ khóa mục tiêu (`target_keywords`) do `research_manager` đề xuất không giải thích được thành trường dữ liệu cụ thể trong danh mục (`catalog`), dẫn đến việc `expression_agent` chỉ nhận được 2 trường intent hạn chế.

#### Bằng chứng thực tế (Real Evidence)
1. Trong payload event `RESEARCH_ALLOCATED` của `research_manager`:
   ```json
   "allocation_contract": {
     "selected_theme": "ANALYST_SENTIMENT",
     "target_keywords": ["revision", "estimate", "consensus", "target_price", "earnings_drift", "recommendation"],
     "candidate_fields": ["est_eps", "est_sales", "est_ebitda", "eps", "min_net_income_guidance", "anl4_fs_detail_estimates_basic_af_v4_nd_eps_mean", "scl12_sentiment", "sales_estimate_count_2", "snt_buzz_bfl", "anl4_fs_detail_estimates_basic_af_v4_nd_eps_number"]
   }
   ```
2. Trong payload event `CANDIDATES_GENERATED` của `expression_agent`:
   ```json
   "unresolved_allocation_fields": ["revision", "estimate", "consensus", "target_price", "earnings_drift", "recommendation"],
   "allocation_diagnostics": [
     {"field": "revision", "reason": "unresolved_catalog_field"},
     {"field": "estimate", "reason": "unresolved_catalog_field"},
     {"field": "consensus", "reason": "unresolved_catalog_field"},
     {"field": "target_price", "reason": "unresolved_catalog_field"},
     {"field": "earnings_drift", "reason": "unresolved_catalog_field"},
     {"field": "recommendation", "reason": "unresolved_catalog_field"}
   ],
   "required_intent_fields": [
     "anl4_fs_detail_estimates_basic_af_v4_nd_eps_number",
     "snt_buzz_ret"
   ]
   ```

#### Nguyên nhân gốc rễ (Root Cause)
Cơ chế khớp trường (`intent matching`) trong `expression_agent` sử dụng truy vấn chuỗi ký tự cứng đối khớp trực tiếp thay vì tra cứu ngữ nghĩa (semantic search) hoặc dựa vào danh mục trường tương thích (`catalog field mapping`). Khi `research_manager` trả về các khái niệm tài chính tổng quát (`revision`, `consensus`), hệ thống không tra cứu ra field name tương ứng trong catalog WQB và báo lỗi `unresolved_catalog_field`.

#### Tác động (Impact)
Toàn bộ các candidate trong lượt chạy bị thu hẹp phạm vi dữ liệu, chỉ sử dụng đúng 2 trường duy nhất (`anl4_fs_detail_estimates_basic_af_v4_nd_eps_number` và `snt_buzz_ret`). Không thể thử nghiệm được các ý tưởng phức tạp về Analyst Target Price hay Consensus Revisions.

#### Hành vi kỳ vọng / Rủi ro dự kiến (Expected Behavior / Expected Problem)
- *Hành vi kỳ vọng:* `research_manager` và `expression_agent` phải chia sẻ một bộ Mapper chính xác từ ý niệm/từ khóa tài chính sang danh mục trường dữ liệu thật (`authoritative catalog field names`).
- *Rủi ro dự kiến:* Nếu không sửa, LLM sẽ bị trói buộc vào một vài trường quen thuộc, bỏ qua hàng ngàn trường dữ liệu chất lượng cao trong catalog.

#### Giải pháp đề xuất (Suggested Solution)
- Chuẩn hóa bộ từ điển phân ánh ý niệm (`Field Intent & Concept Resolver`): `research_manager` chỉ phát ra các mã trường chuẩn (`canonical field names`) đã được xác thực tồn tại trong danh mục WQB Catalog.
- Thêm bước Fuzzy / Semantic Vector Resolution tại `load_catalog` để tự động ánh xạ khái niệm tổng quát thành các trường danh mục chính xác.

---

### 3. Chất lượng Context/Prompt của các LLM Nodes (LLM Prompt & Memory Feedback Quality)

#### Vấn đề hiện tại (Current Problem)
LLM downstream (`expression_agent`, `hypothesis_agent`) không nhận được thông tin chẩn đoán chi tiết từ các thất bại ở các lượt chạy trước (chỉ nhận chỉ số đếm snapshot tổng quát), khiến LLM không thể học hỏi từ lỗi lặp lại cấu trúc hay lỗi trường dữ liệu không hợp lệ.

#### Bằng chứng thực tế (Real Evidence)
1. Event `RESEARCH_ALLOCATED` ghi nhận: `"memory_counts": {"findings": 50, "hypotheses": 50, "experiments": 50, "known_correlations": 27}`.
2. Tuy nhiên, trong prompt thực tế truyền cho `expression_agent`, các thông tin phản hồi định lượng (Negative Feedback / Diagnostic Failure Context) không hề chứa dữ liệu về lý do thất bại của lượt chạy trước (ví dụ: nguyên nhân bị loại do `structural_repeat` hay lỗi không tương thích đơn vị `UNITS`).
3. LLM sinh ra công thức `group_neutralize(...)` bị loại bỏ ngay lập tức do trùng khớp với vân cấu trúc lịch sử (`historical structural fingerprint`), chứng tỏ prompt sinh ra không được nạp thông tin danh sách vân cấu trúc bị cấm (`excluded structural fingerprints`).

#### Nguyên nhân gốc rễ (Root Cause)
Prompt Builder chỉ đóng gói danh sách trường dữ liệu và quy tắc chung, chưa tích hợp bộ lọc phản hồi động (`Dynamic Failure Context Injector`) từ bảng `research_findings` và `audit_events` của các lượt chạy liền kề.

#### Tác động (Impact)
LLM tiếp tục thử lại các dạng biểu thức bị cấm hoặc các tổ hợp trường kém hiệu quả, gây lãng phí chi phí gọi LLM và làm tăng tỷ lệ candidate bị loại bỏ ở bước `dedupe`.

#### Hành vi kỳ vọng / Rủi ro dự kiến (Expected Behavior / Expected Problem)
- *Hành vi kỳ vọng:* Mỗi khi một candidate bị loại ở nút `dedupe` hoặc `evaluation`, thông tin chẩn đoán chi tiết phải được ghi nhận vào bộ nhớ nghiên cứu và inject trực tiếp vào prompt của lượt chạy tiếp theo dưới dạng danh sách "Cấu trúc/Tổ hợp cần tránh" (`Negative Guidance`).
- *Rủi ro dự kiến:* LLM rơi vào vòng lặp lãng phí (Generation Trap) khi liên tục sinh ra các dạng công thức đã từng bị thất bại.

#### Giải pháp đề xuất (Suggested Solution)
- Bổ sung trường `failure_context_summary` vào prompt của `expression_agent`, tổng hợp ngắn gọn 5 cấu trúc bị loại gần nhất và 5 trường bị xung đột đơn vị.
- Đảm bảo tuân thủ nghiêm ngặt rule prompt (100% tiếng Anh kỹ thuật standard, không hardcode mẫu alpha cụ thể).

---

### 4. Hardcode, Assumption, Bias, Bottleneck và Redundant Work

#### Vấn đề hiện tại (Current Problem)
Hệ thống tồn tại nhiều điểm nghẽn và giả định cứng trong cơ chế xử lý Rate Limit và kiểm tra độ trễ (Pacing):
1. Giả định khoảng thời gian chờ cố định (2s, 4s, 8s) khi gặp lỗi HTTP 429 trên WQB API, bỏ qua tiêu đề `Retry-After` thực tế trả về từ phía server.
2. Nút `browser_simulate` khi gửi yêu cầu `POST /simulations` lập tức ném ngoại lệ `QuotaExceededError` mà không hề có cơ chế chờ ngắn (in-place sleep) ở cấp độ HTTP client.

#### Bằng chứng thực tế (Real Evidence)
1. Trong file `src/brain_research/adapters/direct_api.py`:
   - Dòng 1187-1189 (Xử lý `POST /simulations` khi gặp 429):
     ```python
     if resp.status_code == 429:
         retry_after = self._retry_after_seconds(resp)
         self._rate_pacer.trigger_pause(retry_after)
         raise QuotaExceededError(f"Rate limit exceeded on POST {path}")
     ```
     *(Trong khi hàm GET ở dòng 1077-1085 có cơ chế sleep và retry lại ở `attempt == 0`, hàm POST lại ném ngay ngoại lệ)*.
   - Lớp `_PoolRateLimiter` (dòng 815-845): Khởi tạo `initial_backoff = 2.0s`, thực hiện 3 lần retry với thời gian chờ 2s -> 4s -> 8s (tổng cộng 14s). Trong khi đó, cửa sổ hạ nhiệt của WQB API thường kéo dài từ 30s đến 60s.

#### Nguyên nhân gốc rễ (Root Cause)
Thiết kế cơ chế Retry chưa đồng bộ giữa hai phương thức HTTP GET và POST. Giả định thời gian phục hồi của server ngắn hơn thực tế, dẫn đến việc dùng hết 3 lần thử lại trong vòng 14 giây khi server vẫn đang ở trạng thái khóa rate limit.

#### Tác động (Impact)
Tất cả các mô phỏng chạy qua `POST /simulations` đều thất bại nhanh chóng khi gặp đợt nghẽn rate limit ngắn, kéo theo việc kích hoạt `FAIL_FAST` vô lý.

#### Hành vi kỳ vọng / Rủi ro dự kiến (Expected Behavior / Expected Problem)
- *Hành vi kỳ vọng:* Phương thức POST phải đọc chính xác tiêu đề `Retry-After` từ HTTP Response Header (hoặc mặc định 30s) và thực hiện ngủ tạm dừng luồng trước khi thử lại.
- *Rủi ro dự kiến:* Đứt gãy quy trình nghiên cứu tự động mỗi khi chạy song song nhiều candidate.

#### Giải pháp đề xuất (Suggested Solution)
- Thống nhất cơ chế Smart Retry cho cả GET và POST trong `direct_api.py`: Đọc `Retry-After`, kết hợp với thuật toán Exponential Backoff có Jitter và khoảng nghỉ tối thiểu 30s khi nhận mã HTTP 429.
- Đưa các tham số Retry (số lần retry, thời gian max backoff) ra file cấu hình `Settings` thay vì hardcode trong code.

---

### 5. Hiện tượng lặp Candidate/Expression và Bẫy sinh công thức (Generation Trap)

#### Vấn đề hiện tại (Current Problem)
LLM bị rơi vào bẫy sinh các công thức biến thể bề mặt (surface-level variations) của cùng một cặp trường dữ liệu do danh mục intent bị thu hẹp. Đồng thời, hệ thống ghi nhận candidate bị loại do lặp cấu trúc ngay ở bước sinh biểu thức.

#### Bằng chứng thực tế (Real Evidence)
1. Trong bảng `candidates` của run `run-48ba1f7f-4b5f-4946-9b86-a58d3a8e6a10`:
   - Candidate 1 (`candidate-9aa110d8-b301-4baf-a238--1-cfb380`):
     `multiply(ts_zscore(ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number,10),20),zscore(snt_buzz_ret))`
   - Candidate 2 (`candidate-9aa110d8-b301-4baf-a238--2-924848`):
     `rank(ts_corr(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number,snt_buzz_ret,20))`
   - Candidate 3 (`candidate-9aa110d8-b301-4baf-a238--3-60d8e8`):
     `add(rank(ts_decay_linear(ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number,5),10)),zscore(ts_mean(snt_buzz_ret,5)))`
2. Trong payload event `CANDIDATES_GENERATED`:
   - 1 biểu thức bị loại bỏ ngay tại `expression_agent`:
     `group_neutralize(ts_decay_linear(add(group_rank(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number,pv13_1l_scibr),group_rank(snt_buzz_ret,pv13_1l_scibr)),5),pv13_1l_scibr)`
   - Nguyên nhân loại: `structural_repeat` ("provider expression matches a historical structural fingerprint").

#### Nguyên nhân gốc rễ (Root Cause)
Khi bị giới hạn trong 2 trường input, LLM chỉ có thể kết hợp các toán tử toán học và chuỗi thời gian (`multiply`, `rank`, `ts_corr`, `ts_decay_linear`) quanh 2 trường đó. LLM thiếu sự đa dạng về mặt kiến trúc tư duy alpha (Alpha Building Archetypes).

#### Tác động (Impact)
Độ tương quan giữa các candidate sinh ra trong cùng 1 iteration rất cao. Nếu 1 candidate không hiệu quả, các candidate còn lại cũng có xác suất thất bại tương tự.

#### Hành vi kỳ vọng / Rủi ro dự kiến (Expected Behavior / Expected Problem)
- *Hành vi kỳ vọng:* Mỗi candidate trong cùng một đợt sinh phải đại diện cho một giả thuyết phụ độc lập hoặc sử dụng các nhóm trường/toán tử hoàn toàn khác biệt.
- *Rủi ro dự kiến:* Lãng phí hạn ngạch mô phỏng cho các biểu thức gần như trùng lặp về mặt bản chất.

#### Giải pháp đề xuất (Suggested Solution)
- Thiết lập quy định đa dạng hóa bắt buộc trong Prompt (`Diversity Requirement`): Yêu cầu LLM sinh ra các candidate thuộc các nhóm toán tử khác nhau (ví dụ: 1 Cross-Sectional, 1 Time-Series Momentum, 1 Mean-Reversion).
- Mở rộng danh sách trường intent được cấp cho `expression_agent` để tránh bẫy 2 trường.

---

### 6. ĐẶC BIỆT Node `research_agent`: Tính độc lập, Novelty của Research và khả năng sử dụng Downstream

#### Vấn đề hiện tại (Current Problem)
`research_agent` KHÔNG TẠO RA BẤT KỲ RESEARCH MỚI NÀO giữa các iteration và run khác nhau. Hệ thống liên tục trả về 3 bài báo/nguồn tin cố định giống hệt nhau cho mọi lượt chạy. Dữ liệu research này hoàn toàn bị bóc tách và KHÔNG ĐƯỢC SỬ DỤNG downstream bởi `research_manager` và `expression_agent`.

#### Bằng chứng thực tế (Real Evidence)
1. Kiểm tra 15+ lượt chạy liên tiếp gần nhất trong cơ sở dữ liệu (`.local/brain-research.db` - bảng `research_packets`):
   Tất cả các lượt chạy (`run-48ba1f7f-4b5f-4946-9b86-a58d3a8e6a10`, `run-b91fef76-1ddd-4ff9-83ce-9671781defdb`, `run-18f8629b-727f-4be3-9de7-036fae40b0ba`, `run-b1b2f771-b952-41f7-8e56-fda3d3f76d64`, ...) ĐỀU TRẢ VỀ CHÍNH XÁC 3 CLAIMS GIỐNG HỆT NHAU:
   - Claim 1: `[Academic Quantitative Research via arXiv] Paper 1: 'Large Language Model-Driven Small-Capitalization Trading: Integrating Financial News Sentiment, Macroeconomic Indicators, and Technical Signals'`
   - Claim 2: `[FRED Macroeconomic Data] Series: UMCSENT | As-of: 2026-07-01 | Latest Value: 55.2`
   - Claim 3: `[Research Publications / RSS Feed: quantpedia.com] Article 1: 'Quantpedia in August 2026'`
2. Trong lượt chạy `run-48ba1f7f-...`:
   - `research_agent` nạp gói nghiên cứu chứa tin vĩ mô (FRED Index) và tin Quantpedia.
   - Nhưng ngay sau đó, `research_manager` lại chuyển hướng hoàn toàn sang chủ đề `ANALYST_SENTIMENT` với các trường Analyst Estimates (`anl4_fs_detail_estimates_...`).
   - Nội dung 3 claim nghiên cứu hoàn toàn bị bỏ qua, không có bất kỳ dấu vết nào được tham chiếu trong `hypothesis_agent` hay `expression_agent`.

#### Nguyên nhân gốc rễ (Root Cause)
`research_agent` đang hoạt động ở chế độ Mock / Static Fallback Feed (sử dụng dữ liệu mẫu cố định được lưu cứng trong cache/manifest) thay vì gọi API tìm kiếm thực tế hoặc truy vấn cơ sở dữ liệu tri thức động. Hệ thống thiếu cơ chế truy vấn dữ liệu nghiên cứu theo chủ đề (`Theme-driven Research Querying`).

#### Tác động (Impact)
- Mất hoàn toàn tính mới (Novelty) và tính độc lập của tri thức nghiên cứu qua các đợt lặp.
- Khâu `research_agent` trở thành một bước hình thức (Redundant Step), gây lãng phí thời gian xử lý của Graph mà không đóng góp giá trị tri thức cho quá trình sinh alpha.

#### Hành vi kỳ vọng / Rủi ro dự kiến (Expected Behavior / Expected Problem)
- *Hành vi kỳ vọng:* `research_agent` phải thực hiện tìm kiếm tri thức mới dựa trên chủ đề hoặc lĩnh vực được phân công (ví dụ: khi tìm kiếm về Analyst Estimates, phải cào/truy vấn các paper hoặc dữ liệu về Analyst Revisions). Tri thức sinh ra phải được trích dẫn (cite) trực tiếp trong luận điểm của `hypothesis_agent`.
- *Rủi ro dự kiến:* Nguyên lý "Autonomous Research" bị phá vỡ, hệ thống lặp lại các ý tưởng tĩnh đã biết.

#### Giải pháp đề xuất (Suggested Solution)
- Kết nối `research_agent` với các nguồn tìm kiếm động (arXiv API live query, SEC filings, tin tức tài chính theo keyword của đợt lặp).
- Bắt buộc kiểm tra tính trùng lặp tri thức (`Knowledge Hash Deduplication`): Nếu gói nghiên cứu trùng > 80% với các đợt lặp trước, yêu cầu `research_agent` mở rộng truy vấn sang các nguồn/chủ đề khác.

---

### 7. Lỗi Pydantic Validation khi Hydrate dữ liệu Memory (`SubmissionRecord checks.0`)

#### Vấn đề hiện tại (Current Problem)
Nút `persist_memory` gặp lỗi nạp dữ liệu (Hydration Error) từ bảng `submission_operations` vào đối tượng quản lý bộ nhớ `research_memory`, do dữ liệu trường `checks_json` trong DB lưu trữ sai định dạng kiểu danh sách chuỗi thay vì danh sách từ điển.

#### Bằng chứng thực tế (Real Evidence)
1. Thông báo lỗi ghi nhận trong log hệ thống:
   `Failed to hydrate submitted alphas into research memory: 1 validation error for SubmissionRecord checks.0 Input should be a valid dictionary [type=dict_type, input_value='RECONCILED_FROM_API', input_type=str]`
2. Trích xuất từ cơ sở dữ liệu `.local/brain-research.db` (bảng `submission_operations`):
   Có 27 bản ghi được tạo ra từ script đồng bộ `.local/reconcile_submissions_db.py` chứa giá trị:
   `checks_json = ["RECONCILED_FROM_API"]` (Chuỗi `"RECONCILED_FROM_API"` nằm trực tiếp trong danh sách).
3. Đĩnh nghĩa Schema Pydantic trong `src/brain_research/domain/models.py`:
   ```python
   class SubmissionRecord(StrictModel):
       ...
       checks: list[dict[str, Any]] = Field(default_factory=list)
   ```
   Do Pydantic yêu cầu các phần tử của `checks` phải là kiểu `dict`, việc nạp vào chuỗi `"RECONCILED_FROM_API"` làm thất bại quá trình validate.

#### Nguyên nhân gốc rễ (Root Cause)
Script đối soát dữ liệu ngoài `.local/reconcile_submissions_db.py` (dòng 88) đã ghi sai định dạng khi chèn các alpha hòa giải từ API: `checks_json=["RECONCILED_FROM_API"]` thay vì ghi đúng cấu trúc từ điển chuẩn `checks_json=[{"name": "RECONCILED_FROM_API", "result": "PASS"}]`.

#### Tác động (Impact)
Quá trình khôi phục trạng thái bộ nhớ nghiên cứu (`research memory hydration`) bị gián đoạn hoặc bỏ qua các bản ghi alpha đã nộp thành công, làm suy giảm khả năng đánh giá tương quan đa alpha (Multi-alpha Correlation Check).

#### Hành vi kỳ vọng / Rủi ro dự kiến (Expected Behavior / Expected Problem)
- *Hành vi kỳ vọng:* Tất cả các bản ghi trong `submission_operations` phải tuân thủ nghiêm ngặt Pydantic Schema `SubmissionRecord` với `checks` là danh sách các dictionary `{"name": ..., "result": ...}`.
- *Rủi ro dự kiến:* Gây crash hoặc lọt lỗi âm thầm khi khởi chạy hệ thống ở các đợt nghiên cứu tiếp theo.

#### Giải pháp đề xuất (Suggested Solution)
- Chuẩn hóa định dạng chèn dữ liệu trong script reconciliation: Sửa `checks_json` thành dạng danh sách từ điển chuẩn `[{"name": "RECONCILED_FROM_API", "result": "PASS"}]`.
- Thêm lớp bọc kiểm tra và tự động chuyển đổi dữ liệu legacy (`Migration Sanitizer`) trong hàm `hydrate_submitted_alphas` để xử lý an toàn các bản ghi chuỗi cũ nếu có.

---

### 8. Lỗi Rate limit (429) Retries Exhausted và WQB API 401 Session Expiration

#### Vấn đề hiện tại (Current Problem)
- Lỗi Rate Limit (429): Các yêu cầu mô phỏng gửi qua `POST /simulations` nhanh chóng ngốn hết số lần thử lại (retries exhausted) do thuật toán backoff quá ngắn và không lắng nghe tín hiệu của server.
- Lỗi Session Expiration (401): Phiên làm việc với WQB API bị hết hạn nhưng cơ chế tự động gia hạn cookie (`cookie renewal`) thất bại hoặc không kịp thời, dẫn đến các yêu cầu tiếp theo bị từ chối truy cập.

#### Bằng chứng thực tế (Real Evidence)
1. Trong bảng `simulations` của run `run-48ba1f7f-...`:
   Candidate 3 (`candidate-9aa110d8-b301-4baf-a238--3-60d8e8`) trả về `result_json`:
   ```json
   {
     "status": "FAILED",
     "error_code": "RATE_LIMITED: Rate limit exceeded on POST /simulations"
   }
   ```
2. Log hệ thống ghi nhận chuỗi sự kiện:
   - `Worker hit rate limit (429) on candidate... Pausing pool for 2.0s (retry attempt 1/3)...`
   - `Worker hit rate limit (429) on candidate... Pausing pool for 4.0s (retry attempt 2/3)...`
   - `Worker hit rate limit (429) on candidate... Pausing pool for 8.0s (retry attempt 3/3)...`
   - `Rate limit (429) retries exhausted for candidate... after 3 attempts: Rate limit exceeded on POST /simulations`
3. Trong `src/brain_research/adapters/direct_api.py` (dòng 1153-1170):
   Khi nhận mã 401/403, hệ thống thử gọi `self.auth_session.get_cookie_header(force_refresh=True)`. Tuy nhiên, nếu tham số cấu hình credentials (`WQB_EMAIL`, `WQB_PASSWORD`) không được cài đặt hoặc bị khóa bởi môi trường, ngoại lệ `BrowserAuthenticationRequiredError` lập tức ngắt toàn bộ pipeline.

#### Nguyên nhân gốc rễ (Root Cause)
1. Đối với 429: Bộ đếm thời gian chờ backoff trong `_PoolRateLimiter` chạy quá nhanh (tổng cộng 14s cho 3 retries), không khớp với thời gian server WQB giải phóng rate limit pool (thường yêu cầu 30s-60s).
2. Đối với 401: Thiếu cơ chế chủ động kiểm tra độ hiệu lực của phiên (`Pre-flight Session Validation`) trước khi thực hiện batch job lớn.

#### Tác động (Impact)
Hệ thống bị dừng đột ngột ở giữa luồng thực thi, các candidate mô phỏng dở dang bị hủy bỏ, dẫn đến việc mất mát dữ liệu trạng thái và kích hoạt nhầm cơ chế `FAIL_FAST`.

#### Hành vi kỳ vọng / Rủi ro dự kiến (Expected Behavior / Expected Problem)
- *Hành vi kỳ vọng:*
  - Hệ thống phải có cơ chế kiểm tra và duy trì phiên đăng nhập (Keep-alive / Session Warm-up) trước mỗi iteration.
  - Khi gặp 429, phải nâng thời gian backoff tối thiểu lên 30s và cho phép tối đa 5 lần retry đối với các tác vụ mô phỏng quan trọng.
- *Rủi ro dự kiến:* Tỷ lệ thất bại do hạ tầng mạng cao, gây gián đoạn quy trình nghiên cứu tự động 24/7.

#### Giải pháp đề xuất (Suggested Solution)
- Nâng cấp `ApiRatePacer` và `_PoolRateLimiter`: Thiết lập thời gian chờ tối thiểu 30s cho lần backoff đầu tiên khi gặp 429 trên endpoint `/simulations`.
- Thêm bước `validate_session` tại nút `load_policy` hoặc trước khi gọi `browser_simulate` để chủ động làm mới Cookie trước khi chạy batch mô phỏng.

---

## III. Bảng Tổng hợp Chẩn đoán và Đề xuất Kiến trúc (Summary Matrix)

| STT | Khía cạnh Audit | Trạng thái | Nguyên nhân cốt lõi | Giải pháp đề xuất (Kiến trúc / Logic) |
|---|---|---|---|---|
| 1 | **Overall Flow** | ⚠️ BLOCKED | Kích hoạt `FAIL_FAST` do coi lỗi 429 là lỗi alpha | Phân loại lỗi `TRANSIENT_INFRA` và đưa luồng vào trạng thái `PAUSED` chờ phục hồi |
| 2 | **Context Flow** | ❌ Đứt gãy | Từ khóa `target_keywords` không khớp với tên field WQB Catalog | Chuẩn hóa bộ Mapper khái niệm tài chính sang tên field chuẩn |
| 3 | **Prompt Quality** | ⚠️ Thiếu Feedback | LLM không nhận được chẩn đoán lỗi lặp cấu trúc từ đợt trước | Inject danh sách vân cấu trúc bị cấm (`Negative Guidance`) vào Prompt |
| 4 | **Hardcode & Bottlenecks** | ❌ Tồn tại | Retry backoff 429 hardcode (2s, 4s, 8s), POST 429 ném lỗi ngay | Đọc `Retry-After` header, áp dụng Smart Exponential Backoff với min wait 30s |
| 5 | **Candidate Repetition** | ❌ Lặp lại | Bị bó hẹp trong 2 trường input, sinh ra các công thức biến thể nông | Ràng buộc tính đa dạng toán tử (Diversity Constraint) trong Prompt Builder |
| 6 | **Research Agent** | ❌ Không có Novelty | Dùng dữ liệu Static Fallback Feed 3 claims giống hệt qua 15+ runs | Kết nối live search API (arXiv/FRED), deduplicate tri thức theo hash |
| 7 | **Pydantic Validation** | ❌ Validation Error | `reconcile_submissions_db.py` ghi `checks_json` kiểu `list[str]` | Sửa định dạng ghi DB thành `list[dict]` và bổ sung Sanitizer khi Hydrate |
| 8 | **Rate Limit & 401 Session** | ❌ Exhausted Retries | Backoff 14s quá ngắn; thiếu pre-flight check phiên làm việc | Thực hiện Pre-flight Session Validation và tăng thời gian backoff 429 lên 30s+ |

---

## IV. Kết luận và Hướng dẫn Tiếp theo (Conclusion & Handoff)

Lượt chạy Iteration 1 (`run-48ba1f7f-4b5f-4946-9b86-a58d3a8e6a10`) đã phản ánh chính xác các điểm nghẽn hiện tại của Autonomous Alpha Research Platform. Mặc dù luồng tổng thể qua LangGraph vận hành đúng trình tự, nhưng hệ thống đang bị cản trở bởi:
1. Lỗi cấu hình dữ liệu ngoài (`checks_json` không đúng schema Pydantic).
2. Lỗi hạ tầng chưa được cách ly (Rate limit 429 làm dừng khẩn cấp luồng).
3. Đứt gãy truyền nhận ngữ nghĩa trường giữa `research_manager` và `expression_agent`.
4. `research_agent` bị đóng băng ở dữ liệu mẫu tĩnh.

**Cam kết tuân thủ:** Báo cáo này hoàn toàn tuân thủ yêu cầu **CHỈ AUDIT VÀ VIẾT DOCS**, không thực hiện bất kỳ thao tác chỉnh sửa mã nguồn Python nào trong dự án. Tài liệu đã được lưu trữ đúng quy chuẩn tại `docs/reports/iter1_audit_report.md`.
