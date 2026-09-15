# Báo cáo Audit Lượt chạy Autonomous Research (Iteration 3)

- **Trạng thái:** COMPLETED / AUDITED
- **Ngày cập nhật:** 2026-09-15
- **Mục tiêu:** Báo cáo audit toàn diện lượt chạy autonomous research mới nhất (Run ID: `run-7f64bde0-907f-486c-88ec-b3e0d8083b23`), đối chiếu với quy trình kỳ vọng tại `docs/specs/expected-autonomous-alpha-flow-after-remediation.md` và kiểm tra thực tế dữ liệu SQLite tại `.local/brain-research.db`.
- **Nguồn tham chiếu:** `.local/brain-research.db`; `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`; `src/brain_research/graph/autonomous.py`; `src/brain_research/graph/workflow.py`; `src/brain_research/application/service.py`; `src/brain_research/application/generation.py`; `src/brain_research/application/ast_validator.py`.
- **Assumption:** Auditor chỉ thực hiện truy vấn cơ sở dữ liệu, đọc log/codebase và lập tài liệu báo cáo; KHÔNG sửa đổi bất kỳ file code ứng dụng nào (`.py`, `.ts`, v.v.).
- **Người/agent thực hiện:** Auditor subagent
- **Lịch sử thay đổi:**
  - 2026-09-15: Khởi tạo báo cáo audit chi tiết cho lượt chạy `run-7f64bde0-907f-486c-88ec-b3e0d8083b23`.

---

## 1. Tổng quan lượt chạy Audit (Run Overview)

- **Run ID:** `run-7f64bde0-907f-486c-88ec-b3e0d8083b23`
- **Trạng thái ghi nhận trong DB (`runs` table):** `RUNNING` (Chưa kết thúc)
- **Policy Version:** `runtime-2026-09-15`
- **Catalog Version:** `live-rich-2026-09-10` (4,367 fields, 66 operators)
- **Prompt Model Version:** `alpha-generation-v2:gemini-3.8-flash-high`
- **Số lượng Research Packets:** 1 (`dd716250-c16e-41bc-8794-c0cd539ab420`)
- **Số lượng Hypotheses:** 1 (`hyp-bcc918ade3e4e99e83db8e2d`)
- **Số lượng Candidate Alphas sinh ra:** 2 (`candidate-...--1-589fc6` và `candidate-...--2-68bbcb`)
- **Số lượng Simulations:** 2 bản ghi (Candidate 1: `FAILED` trên WQ API; Candidate 2: `PENDING`)
- **Số lượng Evaluations:** 0
- **Số lượng Research Findings:** 0
- **Số lượng Audit Events:** 11 events (Event cuối: `MEMORY_PERSISTED` lúc 13:03:56.446)

---

## 2. Chi tiết các Finding Audit (Audit Findings)

---

### Finding 1: Đứt gãy luồng dữ liệu (Data Lineage & Persistence Asymmetry) — Candidate thực tế mô phỏng bị mất khỏi DB, Candidate chờ bị ghi nhận sai trạng thái

#### EVIDENCE (Bằng chứng SQLite thật)
- Trong bảng `candidates` của SQLite `.local/brain-research.db`, chỉ có duy nhất 1 dòng ghi nhận Candidate 2 (`candidate-dd716250-c16e-41bc-8794--2-68bbcb`). Candidate 1 (`candidate-dd716250-c16e-41bc-8794--1-589fc6`) — ứng viên **thực sự đã chạy mô phỏng trên WorldQuant API và bị báo lỗi** — **hoàn toàn không tồn tại** trong bảng `candidates`.
- Bảng `experiment_ledger` ghi nhận dòng entry cho Candidate 2 với `event_type: CANDIDATE_REJECTED_BEFORE_SIMULATION`, `hypothesis_id: default-hypothesis` và `status: STATIC_VALID`, mặc dù Candidate 2 hợp lệ và đang được xếp hàng chờ mô phỏng.
- Phép truy vấn join chuẩn lineage theo Spec 11.1:
  `run_id -> packet_id -> hypothesis_id -> candidate_id -> simulation`
  bị đứt gãy đối với Candidate 1 vì thiếu dữ liệu trong bảng `candidates`.

#### ROOT CAUSE (Nguyên nhân gốc rễ)
- Trong `src/brain_research/application/service.py` (hàm `_persist`), hệ thống chỉ lưu `state.candidate`.
- Khi Candidate 1 chạy xong mô phỏng và nhảy vào `persist_memory`, node `_persist_memory` trong `autonomous.py` tự động rút candidate tiếp theo từ `candidate_queue` (Candidate 2), cập nhật `output["candidate"] = next_cand` và ghi đè `state.candidate` trước khi callback `_persist` được gọi.
- Kết quả là `_persist` lưu Candidate 2 vào bảng `candidates` thay vì Candidate 1 vừa mới hoàn thành mô phỏng.

#### IMPACT (Tác động)
- Vi phạm nghiêm trọng Invariant kiểm chứng Lineage (Spec 11.1).
- Báo cáo lịch sử và audit không thể truy vết được công thức Alpha nào đã thực sự chạy mô phỏng, làm sai lệch kết quả phân tích chất lượng alpha và làm mất thông tin candidate khi cần điều tra lỗi.

#### RECOMMENDED FIX (Giải pháp khuyến nghị)
- Cập nhật hàm `_persist` trong `service.py` để lưu toàn bộ các candidate đã qua xử lý trong lượt chạy (bao gồm candidate vừa hoàn thành simulation) trước khi chuyển trạng thái sang candidate mới trong queue.

#### Cấu trúc nghiệp vụ:
- **Current problem:** Candidate đã gửi mô phỏng thực tế bị trôi mất khỏi cơ sở dữ liệu lưu trữ candidate, trong khi candidate chờ xử lý lại bị ghi nhận sai là bị loại trước mô phỏng.
- **Expected outcome (Expected problem):** Mọi ứng viên alpha khi tham gia vào luồng mô phỏng đều phải có bản ghi đầy đủ, chính xác trong cơ sở dữ liệu với đúng trạng thái và thông tin liên kết chuỗi (lineage).
- **Suggest solution:** Điều chỉnh cơ chế đồng bộ bộ nhớ để đảm bảo lưu trữ chính xác thông tin candidate ngay khi vừa kết thúc giai đoạn mô phỏng, trước khi chuyển giao context sang candidate tiếp theo trong hàng đợi.

---

### Finding 2: Bỏ qua giai đoạn Đánh giá (Evaluate) và Phân tích (Analyze) khi Simulation gặp lỗi API (Bỏ sót Diagnostic Feedback)

#### EVIDENCE (Bằng chứng SQLite thật)
- Audit event log cho lượt chạy `run-7f64bde0-907f-486c-88ec-b3e0d8083b23` ghi nhận chuỗi chuyển node:
  `browser_simulate` (Event: `EXTERNAL_RESULT_RECONCILED`, status: `FAILED`) -> `persist_memory` (Event: `MEMORY_PERSISTED`).
- Node `evaluate` và `analyze` bị BỎ QUA HOÀN TOÀN.
- Số lượng bản ghi trong bảng `evaluations`: 0.
- Số lượng bản ghi trong bảng `research_findings`: 0.
- Trường `reflection_directives` và `diagnostic_culprits` trong `GraphState` bằng `[]`.

#### ROOT CAUSE (Nguyên nhân gốc rễ)
- Trong `src/brain_research/graph/autonomous.py`, hàm `_route_after_simulation` định nghĩa:
  ```python
  if ((current.simulation and current.simulation.status == ExternalOperationStatus.SUCCEEDED)
      or any(r.status == ExternalOperationStatus.SUCCEEDED for r in current.simulation_batch)):
      return "evaluate"
  return "persist_memory"
  ```
- Khi mô phỏng thất bại do lỗi WorldQuant API (`SIMULATION_ERROR: Invalid number of inputs : 2, should be exactly 1 input(s)`), `simulation.status` là `FAILED`. Hàm rẽ nhánh ngay lập tức trả về `"persist_memory"`, bỏ qua `evaluate` và `analyze`.

#### IMPACT (Tác động)
- Các LLM nodes ở lượt chạy tiếp theo (Planner Agent, Expression Agent) hoàn toàn KHÔNG nhận được phản hồi chẩn đoán lỗi (failure context / diagnostic feedback).
- Không có bất kỳ `research_finding` nào được tạo ra để ghi nhận thất bại của công thức.
- Candidate 2 trong hàng đợi bị đẩy đi mô phỏng mà không biết Candidate 1 vừa gặp lỗi cú pháp gì trên hệ thống WorldQuant.

#### RECOMMENDED FIX (Giải pháp khuyến nghị)
- Cập nhật rẽ nhánh `_route_after_simulation` để khi simulation có kết quả (dù `SUCCEEDED` hay `FAILED`), luồng vẫn đi qua `evaluate` (hoặc node xử lý chẩn đoán lỗi) để đóng gói `failure_context`, trích xuất `diagnostic_culprits` và tạo `research_finding` trước khi rẽ nhánh tiếp.

#### Cấu trúc nghiệp vụ:
- **Current problem:** Khi mô phỏng công thức gặp lỗi từ phía nền tảng WorldQuant, hệ thống lập tức bỏ qua khâu phân tích nguyên nhân lỗi, dẫn đến việc không ghi nhận được bài học kinh nghiệm cho các bước tiếp theo.
- **Expected outcome (Expected problem):** Bất kể mô phỏng thành công hay thất bại, hệ thống đều phải thực hiện phân tích chẩn đoán lỗi để rút ra chỉ thị cải tiến cho lượt sinh Alpha sau.
- **Suggest solution:** Mở rộng luồng xử lý sau mô phỏng để mọi thất bại kỹ thuật hoặc chỉ số đều được phân tích, đóng gói thành bài học chẩn đoán và cập nhật vào bộ nhớ nghiên cứu.

---

### Finding 3: Trạng thái Run bị kẹt ở `RUNNING` và Hàng đợi Candidate (Queue) bị bỏ dở

#### EVIDENCE (Bằng chứng SQLite thật)
- Bảng `runs` trong DB ghi nhận lượt chạy `run-7f64bde0-907f-486c-88ec-b3e0d8083b23` có `status: RUNNING` và `current_node: persist_memory`.
- Bảng `iterations` ghi nhận `completed_at: None`.
- Bảng `simulations` xuất hiện 1 bản ghi thứ hai cho Candidate 2 ở trạng thái `status: PENDING` lúc 13:03:57.388.
- Không có bản ghi `terminal_summary` nào được tạo ra cho run này.

#### ROOT CAUSE (Nguyên nhân gốc rễ)
- Khi Candidate 1 thất bại và vào `persist_memory`, `_route_after_persist` thấy `next_candidate_queued = True` nên rẽ nhánh sang `static_validate` -> `dedupe` -> `browser_simulate` cho Candidate 2.
- Tại `browser_simulate`, Candidate 2 tạo bản ghi đặt chỗ `PENDING` và gọi API WorldQuant. Tuy nhiên, tiến trình bị ngắt/kẹt trong lúc chờ kết quả (hoặc không checkpoint), trong khi bảng `runs` chỉ được cập nhật checkpoint tại node `persist_memory`.
- Do không có cơ chế timeout/reconciliation tự động kết thúc lượt chạy khi bị ngắt ngang, trạng thái DB bị treo ở `RUNNING`.

#### IMPACT (Tác động)
- Vi phạm yêu cầu quy trình tại Spec 6 & Spec 11.2 (Queue/Terminal Sequence). Run bị treo vô hạn ở `RUNNING`, làm sai lệch báo cáo trạng thái hệ thống và không thể thu dọn hàng đợi.

#### RECOMMENDED FIX (Giải pháp khuyến nghị)
- Bổ sung cơ chế quét và giải phóng các run bị ngắt giữa chừng (stale run recovery / auto-reconciliation), tự động chuyển run sang `COMPLETED_WITHOUT_SUBMISSION` hoặc `NEEDS_REVIEW` kèm `terminal_summary` nếu hàng đợi bị bỏ dở quá thời gian cho phép.

#### Cấu trúc nghiệp vụ:
- **Current problem:** Tiến trình chạy bị bỏ dở giữa chừng khi đang mô phỏng ứng viên trong hàng đợi, khiến trạng thái lượt chạy bị kẹt vĩnh viễn ở trạng thái đang hoạt động.
- **Expected outcome (Expected problem):** Lượt chạy phải luôn kết thúc bằng một trạng thái rõ ràng (hoàn thành, hoàn thành không nộp, hoặc cần rà soát) kèm theo báo cáo tổng kết lượt chạy.
- **Suggest solution:** Lập lịch tự động rà soát và thu hồi các lượt chạy bị ngắt kết nối, đảm bảo đưa lượt chạy về trạng thái kết thúc an toàn và giải phóng hàng đợi.

---

### Finding 4: `research_agent` bị bẫy lặp thông tin (Research Replay Trap) — Truy vấn trùng lặp và không truyền tải được tri thức học thuật downstream

#### EVIDENCE (Bằng chứng SQLite thật)
- Trích xuất 108 `research_packets` trong csdl `.local/brain-research.db` cho thấy:
  - Tất cả các packet thuộc chủ đề `fundamental_quality` hoặc `analyst_sentiment` đều gọi **đúng 1 URL API arXiv duy nhất**:
    `https://export.arxiv.org/api/query?max_results=3&search_query=cat%3Aq-fin.PM+AND+%28sentiment+OR...%29&start=0`
  - Bắt được **cùng 1 bài báo top 1** hơn 50 lần:
    `"Paper 1: 'Large Language Model-Driven Small-Capitalization Trading: Integrating Financial News Sentiment, Macroeconomic Indicators, and Technical Signals'"`
- Khi chuyển giao xuống downstream:
  - `hypothesis_agent` lấy đoạn tóm tắt abstract của bài báo ép thành `hypothesis.statement`.
  - `expression_agent` chỉ map 2 trường ý định từ catalog (`sales_estimate_count_2`, `snt_buzz_ret`) và sinh ra biểu thức cơ bản `zscore(add(...))`.
  - Các tri thức chuyên sâu trong bài báo (Topological Data Analysis, Heston stochastic volatility, Risk parity allocation) **hoàn toàn bị loại bỏ/discard**, không hề xuất hiện hay tác động gì đến công thức Alpha.

#### ROOT CAUSE (Nguyên nhân gốc rễ)
- `research_agent` sử dụng câu truy vấn tĩnh với `start=0` và danh mục cố định, không có cơ chế xoay trang (pagination offset) hoặc xoay từ khóa tìm kiếm dựa trên lịch sử đã cào.
- Cơ chế khử trùng bài báo (article deduplication) chỉ kiểm tra tiêu đề bài báo trong session hiện tại thay vì dùng hashed cross-run memory.
- Ngôn ngữ ngữ nghĩa của bài báo học thuật không được biên dịch (compile) thành các toán tử/trường có sẵn trong WorldQuant Catalog, dẫn đến khâu sinh biểu thức rơi về các mẫu công thức chuẩn mặc định.

#### IMPACT (Tác động)
- Nghiên cứu giữa các lượt chạy hoàn toàn bị trùng lặp, không tìm ra được ý tưởng alpha mới.
- Khâu cào bài báo học thuật trở thành công đoạn hình thức (redundant work), lãng phí tài nguyên gọi LLM mà không mang lại giá trị cho Alpha cuối cùng.

#### RECOMMENDED FIX (Giải pháp khuyến nghị)
- Xây dựng cơ chế xoay vòng truy vấn tĩnh/động (dynamic query rotation & random offset) cho `research_agent`, kết hợp lưu vết băm (content hash) các bài báo đã cào vào bộ nhớ dài hạn cross-run để bắt buộc cào bài báo mới.
- Bổ sung khâu ánh xạ từ vựng học thuật sang danh mục toán tử/trường khả thi của WorldQuant trước khi chuyển giao cho Expression Agent.

#### Cấu trúc nghiệp vụ:
- **Current problem:** Thu thập tin tức và bài báo nghiên cứu bị lặp đi lặp lại cùng một nội dung cũ qua nhiều lượt chạy, đồng thời các tri thức học thuật cào được không được chuyển hóa thành công thức giao dịch thực tế.
- **Expected outcome (Expected problem):** Mỗi lượt nghiên cứu phải tìm kiếm nguồn thông tin mới, độc lập và tri thức thu thập được phải trực tiếp định hướng cấu trúc công thức Alpha.
- **Suggest solution:** Cải tiến cơ chế tìm kiếm tri thức với danh mục từ khóa linh hoạt và lọc trùng lặp toàn diện, đồng thời xây dựng bộ biên dịch tri thức để biến lý thuyết học thuật thành các thành phần công thức khả thi trên hệ thống.

---

### Finding 5: Vi phạm quy tắc LLM Prompt (Hardcoded Static Field List & Co-occurrence Collapse)

#### EVIDENCE (Bằng chứng SQLite thật & Code)
- File `src/brain_research/application/generation.py` tại dòng L409 chứa khai báo cứng:
  ```python
  CORE_PROMPT_FIELDS: tuple[str, ...] = (
      "subindustry", "sector", "industry", "est_eps", "est_sales", "est_ebitda", ...
  )
  ```
- Ngay tại L1592 của file `generation.py`, hàm `lint_prompt_compliance` tự đánh dấu:
  `if "CORE_PROMPT_FIELDS" in prompt: violations.append("static prompt field list")`
- Trong lượt chạy `run-7f64bde0-907f-486c-88ec-b3e0d8083b23`, audit event `CANDIDATES_GENERATED` cho thấy khi `required_intent_fields` bị thu hẹp còn `['sales_estimate_count_2', 'snt_buzz_ret']`, toàn bộ 5 candidate do LLM sinh ra đều bị ép trùng duy nhất motif kết hợp 2 trường này.

#### ROOT CAUSE (Nguyên nhân gốc rễ)
- Prompt generation vẫn duy trì danh sách trường tĩnh fallback (`CORE_PROMPT_FIELDS`) thay vì 100% động theo metadata catalog được truy vấn tại thời điểm chạy.
- Khâu ép buộc trường ý định (required intent enforcement) quá cứng nhắc làm cho LLM bị bẫy vào việc lặp lại cùng một công thức tổ hợp.

#### IMPACT (Tác động)
- Vi phạm nguyên tắc Prompt Architecture trong `docs/dev_rules/LLM_PROMPT_RULES.md` (nghiêm cấm hardcode static field list / sample alpha recipes).
- Làm giảm đáng kể tính sáng tạo và sự đa dạng của tập ứng viên Alpha sinh ra.

#### RECOMMENDED FIX (Giải pháp khuyến nghị)
- Loại bỏ hoàn toàn `CORE_PROMPT_FIELDS` tĩnh, chuyển sang nạp trường động từ `BrainCatalog` dựa trên phân bổ ý định (intent mapping) của giả thuyết.
- Nới lỏng cơ chế bù đắp trường ý định để LLM có không gian kết hợp các trường ngạch (niche fields) khác trong catalog.

#### Cấu trúc nghiệp vụ:
- **Current problem:** Prompt gửi cho mô hình ngôn ngữ vẫn chứa danh sách trường dữ liệu cố định và bị ép buộc sử dụng một vài trường hẹp, làm mất tính đa dạng của giải pháp.
- **Expected outcome (Expected problem):** Danh sách trường dữ liệu gợi ý cho mô hình phải được truy xuất hoàn toàn động từ thư viện dữ liệu thực tế và khuyến khích sự kết hợp phong phú.
- **Suggest solution:** Chuyển đổi toàn bộ việc gợi ý trường dữ liệu sang cơ chế động dựa trên ngữ cảnh nghiên cứu và thiết lập cơ chế định hướng đa dạng hóa các biến số đầu vào.

---

### Finding 6: Mismatch giữa Cú pháp Catalog Cục bộ (Local Static Gate) và Live WorldQuant Brain API

#### EVIDENCE (Bằng chứng SQLite thật)
- Candidate 1 (`normalize(add(rank(ts_decay_linear(ts_delta(sales_estimate_count_2,10),5)),rank(winsorize(snt_buzz_ret,3))))`) vượt qua toàn bộ các cổng kiểm tra cục bộ `StrictAstPreflightValidator` và `ExpressionCompiler` với trạng thái `STATIC_VALID`.
- Tuy nhiên, khi gửi lên WorldQuant Brain API thực tế, API trả về lỗi:
  `SIMULATION_ERROR: Invalid number of inputs : 2, should be exactly 1 input(s).`

#### ROOT CAUSE (Nguyên nhân gốc rễ)
- Trong `default_catalog`, toán tử `normalize` được định nghĩa có `min_args: 1, max_args: 1`.
- Trình kiểm tra AST cục bộ (`StrictAstPreflightValidator`) chỉ đếm số lượng đối số cấp 1 mà không phân tích được cú pháp phân giải thực tế của hệ thống WorldQuant Brain đối với toán tử `normalize` khi bọc một biểu thức phức hợp như `add(...)`.

#### IMPACT (Tác động)
- Công thức bị lãng phí một lượt gọi mô phỏng thực tế (tiêu tốn quota mô phỏng hàng ngày), đồng thời làm gián đoạn luồng xử lý do lỗi cú pháp không báo trước.

#### RECOMMENDED FIX (Giải pháp khuyến nghị)
- Cập nhật quy tắc kiểm tra AST cục bộ trong `StrictAstPreflightValidator` để nhận diện chính xác các ràng buộc toán tử đặc thù của WorldQuant Brain (như cách xử lý `normalize`, `group_backfill`, v.v.).

#### Cấu trúc nghiệp vụ:
- **Current problem:** Bộ kiểm tra công thức nội bộ đánh giá công thức đạt chuẩn nhưng khi gửi lên nền tảng WorldQuant thực tế lại bị từ chối do không tương thích cú pháp.
- **Expected outcome (Expected problem):** Cổng kiểm tra nội bộ phải phản ánh chính xác 100% quy tắc cú pháp của nền tảng mục tiêu để chặn sớm mọi công thức lỗi trước khi gửi đi.
- **Suggest solution:** Cập nhật và bổ sung các quy tắc kiểm soát cú pháp nội bộ tương thích hoàn toàn với các ràng buộc thực tế của nền tảng WorldQuant Brain.

---

## 3. So sánh thực tế lượt chạy với Contract Kỳ vọng (`docs/specs/expected-autonomous-alpha-flow-after-remediation.md`)

| Mục kiểm tra theo Contract | Quy định tại Spec | Thực tếQuan sát trong Run `run-7f64bde0...` | Đánh giá |
|---|---|---|---|
| **Multi-Hypothesis Funnel (Spec 4.2)** | Sinh N (3-6) giả thuyết, 1 active + N-1 lưu queue | Chỉ sinh 1 giả thuyết duy nhất, `hypothesis_queue = []` | **CHƯA ĐẠT** |
| **Candidate Batch Size (Spec 5.1)** | Sinh M (4-6) ứng viên cho mỗi giả thuyết | Chỉ sinh 2 ứng viên (3 bị lọc sớm do lặp cấu trúc) | **CHƯA ĐẠT** |
| **Data Lineage Invariant (Spec 11.1)** | Mọi candidate mô phỏng phải join được 1 dòng lineage đầy đủ trong DB | Candidate 1 mô phỏng bị mất khỏi bảng `candidates`; Candidate 2 bị ghi sai ledger | **CHƯA ĐẠT** |
| **Failure Feedback Loop (Spec 5.4)** | Lỗi mô phỏng phải tạo `failure_context` và phản hồi qua `evaluate` -> `analyze` | Bỏ qua `evaluate` và `analyze` khi lỗi API; `research_findings` = 0 | **CHƯA ĐẠT** |
| **Queue Consumption (Spec 6)** | Candidate fail nhưng queue còn thì consume tiếp candidate 2 | Pop candidate 2 nhưng bị kẹt ở node `persist_memory` / `browser_simulate` (status `PENDING`) | **CHƯA ĐẠT** |
| **Terminal Summary (Spec 6)** | Run kết thúc phải có `terminal_summary` nhất quán | Không có `terminal_summary`, trạng thái run kẹt ở `RUNNING` | **CHƯA ĐẠT** |
| **Novel Research Ingestion (Spec 4.1)** | Cào bài báo và nguồn tin mới độc lập giữa các lượt | Lặp lại 1 URL arXiv (`start=0`) và cào trùng 1 bài báo >50 lần | **CHƯA ĐẠT** |
| **LLM Prompt Standards (Prompt Rules)** | Prompt động 100%, không hardcode static field lists | Tồn tại `CORE_PROMPT_FIELDS` tĩnh bị linter cảnh báo | **CHƯA ĐẠT** |

---

## 4. Kết luận và Khuyến nghị tổng thể (Executive Summary & Recommendations)

Lượt chạy autonomous research `run-7f64bde0-907f-486c-88ec-b3e0d8083b23` cho thấy **hệ thống hiện tại CHƯA ĐẠT các tiêu chuẩn hợp đồng (contract) kỳ vọng tại `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`**.

### Các khuyến nghị ưu tiên hàng đầu theo góc nhìn nghiệp vụ:
1. **Khôi phục tính toàn vẹn dữ liệu chuỗi (Data Lineage & Persistence):** Sửa cơ chế đồng bộ DB để lưu trữ tức thì mọi Candidate ngay khi hoàn thành bước mô phỏng, bảo đảm không làm mất thông tin ứng viên đã thực chạy.
2. **Khép kín luồng Phản hồi Chẩn đoán lỗi (Failure Feedback Closed-Loop):** Đảm bảo mọi mô phỏng thất bại đều phải qua bước Phân tích lỗi để tạo tri thức chẩn đoán cho các đợt sinh Alpha sau.
3. **Đổi mới khâu Thu thập Tri thức Nghiên cứu (Dynamic Research Ingestion):** Áp dụng phân trang và xoay vòng từ khóa cào báo tự động, bắt buộc lọc trùng bài báo cấp hệ thống để mang lại ý tưởng nghiên cứu thực sự mới.
4. **Chuẩn hóa Prompt và Cổng kiểm tra Cú pháp Cục bộ:** Loại bỏ danh sách trường dữ liệu tĩnh trong prompt, nâng cấp bộ kiểm tra cú pháp nội bộ sát với thực tế API WorldQuant Brain.
