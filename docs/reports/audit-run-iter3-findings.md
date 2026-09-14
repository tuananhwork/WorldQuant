# Báo cáo Audit Iteration 3: Lượt chạy run-5d90fb1e-c3e6-4800-945b-a5bfe74a62a2

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-14  
**Mục tiêu:** Phân tích audit toàn bộ lượt chạy `run-5d90fb1e-c3e6-4800-945b-a5bfe74a62a2`, so sánh hệ thống thực tế với tài liệu tả luồng kỳ vọng tại `/home/anhcbt/extend/workspace/WorldQuant/docs/specs/expected-autonomous-alpha-flow-after-remediation.md`, xác định nguyên nhân gốc rễ (root cause), đánh giá tác động (impact) và đề xuất phương án khắc phục nghiệp vụ (suggested solution).  
**Nguồn tham chiếu:**
- Spec: `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`
- Database: `.local/brain-research.db` (bảng `runs`, `audit_events`, `candidates`, `research_hypotheses`, `research_packets`)
- Runtime Code: `src/brain_research/graph/autonomous.py`, `src/brain_research/application/pipeline_contracts.py`, `src/brain_research/application/generation.py`, `src/brain_research/agents/alpha_agent.py`, `src/brain_research/application/service.py`, `src/brain_research/application/thematic_research.py`.
**Assumption:** Tất cả dữ liệu đối chiếu được truy vấn trực tiếp từ Cơ sở dữ liệu SQLite và Audit Trail thực tế của lượt chạy `run-5d90fb1e-c3e6-4800-945b-a5bfe74a62a2`.  
**Câu hỏi mở:** Không.  
**Người/agent tạo:** Auditor Subagent (Iteration 3)  
**Lịch sử thay đổi:**
- 2026-09-14: Khởi tạo báo cáo audit kết quả Iteration 3.

---

## 1. Tổng quan lượt chạy và Tóm tắt Phát hiện (Executive Summary)

Lượt chạy `run-5d90fb1e-c3e6-4800-945b-a5bfe74a62a2` được kích hoạt lúc `2026-09-14 17:29:40 UTC` và kết thúc chuyển sang trạng thái `BLOCKED` chỉ sau 20 giây (tại `17:30:00 UTC`).

### Tóm tắt chuỗi sự kiện chính trong lượt chạy:
1. `load_policy` & `load_catalog`: Đã tải policy snapshot `runtime-2026-09-14` và catalog `live-rich-2026-09-10` (4,367 trường, 66 toán tử).
2. `research_agent`: Tạo Research Packet `a830ff00-29ea-4973-8940-498e45f1677c`.
3. `research_manager`: Phân bổ chủ đề `ANALYST_SENTIMENT` với cơ hội `opp-analyst_-e73f4f`.
4. `hypothesis_agent`: Tạo Active Hypothesis `hyp-7bcd324fe947e395e756c9d8` ("Sell-Side Disagreement & Target Price Revision Velocity") và đóng gói `hypothesis_card` yêu cầu 2 intent: `["analyst_estimates", "sentiment_score"]`. Đồng thời đưa 7 giả thuyết rảnh rỗi vào `hypothesis_queue`.
5. `planner_agent`: Thực hiện intent mapping (`field_intent_map`) gán `analyst_estimates` -> `anl4_fs_detail_estimates_basic_af_v4_nd_currency` và `sentiment_score` -> `snt_buzz_ret`. Kết quả status: `SUPPORTED`.
6. `expression_agent`: Gọi LLM sinh công thức. LLM trả về công thức parsimonious: `zscore(ts_delta(snt_buzz_ret,5))`.
7. **Lỗi chặn Gate (Gate Block)**: Node `expression_agent` đưa công thức duy nhất này qua `ExpressionFeasibilityGate.check()`. Gate kiểm tra công thức và phát hiện thiếu intent `analyst_estimates`. Hệ thống phát sự kiện `EXPRESSION_GATE_BLOCKED` với lý do `EXPRESSION_MISSING_INTENT:analyst_estimates`.
8. **Dừng luồng thất bại (Early Terminal Termination)**: Ngay lập tức, `expression_agent` gán status của run = `BLOCKED`. Node `_route_after_expression` chuyển luồng sang `persist_memory`. Tại `_route_after_persist`, nhận thấy status là `BLOCKED` (thuộc tập `terminal_statuses`), luồng lập tức kết thúc (`END`), **bỏ rơi toàn bộ 7 giả thuyết còn nguyên trong `hypothesis_queue`**.

---

## 2. Chi tiết các phát hiện Audit (Audit Findings)

---

### Finding 1: Lỗi luồng và Gate Block tại `expression_agent` (`EXPRESSION_MISSING_INTENT:analyst_estimates`)

#### Current Problem (Thực trạng hiện tại)
- Lượt chạy `run-5d90fb1e-c3e6-4800-945b-a5bfe74a62a2` bị dừng đột ngột tại node `expression_agent` với status `BLOCKED` và lỗi `EXPRESSION_MISSING_INTENT:analyst_estimates`.
- Bằng chứng từ DB:
  - Bảng `runs`: `status = 'BLOCKED'`, `errors = ["EXPRESSION_MISSING_INTENT:analyst_estimates"]`.
  - Bảng `candidates`: Chỉ có 1 candidate duy nhất `candidate-a830ff00-29ea-4973-8940--1-6272f5` có biểu thức `zscore(ts_delta(snt_buzz_ret,5))` và status = `BLOCKED`.
  - Bảng `audit_events`: Event `EXPRESSION_GATE_BLOCKED` xuất hiện với lý do `EXPRESSION_MISSING_INTENT:analyst_estimates`.
  - `hypothesis_card` yêu cầu 2 intent kinh tế: `required_intents: ["analyst_estimates", "sentiment_score"]`.

#### Root Cause (Nguyên nhân gốc rễ)
1. **Sự mâu thuẫn giữa Prompt Instruction và Rule Kiểm thử Gate (Prompt-Gate Contradiction)**:
   - Trong `generation.py`, prompt gửi tới LLM có chỉ thị:  
     *"Across the batch of generated expressions, ensure all required economic intents below are represented using their mapped fields. Individual expressions should be focused and parsimonious. Do not force every single intent into a single expression."*  
     (Dịch: *Hãy đảm bảo tất cả các intent kinh tế yêu cầu được đại diện trong batch các biểu thức sinh ra. Mỗi biểu thức cá nhân cần tập trung và gọn gàng. KHÔNG ép buộc mọi intent phải nằm chung trong một biểu thức duy nhất.*)
   - Tuy nhiên, tại `pipeline_contracts.py`, `ExpressionFeasibilityGate.check()` lại kiểm tra công thức cá nhân (chỉ kiểm tra candidate đầu tiên `candidates[0]`) và bắt buộc công thức đó phải chứa **100% tất cả các `required_intents`** của `hypothesis_card`:  
     `missing_intents = [v for v in intent_map.required_intents if v not in covered_intents]`
   - Do LLM nghe theo prompt directive để tạo biểu thức gọn gàng (parsimonious) chứa 1 intent (`snt_buzz_ret`), khi đi qua gate lập tức bị đánh rớt vì thiếu intent thứ 2 (`analyst_estimates`).
2. **Xử lý Thất bại Gate sai định hướng dừng Luồng (Queue Discard & Incorrect Terminal Routing)**:
   - Khi gate báo `EXPRESSION_GATE_BLOCKED`, `_expression_agent` cài đặt trạng thái toàn run là `BLOCKED`.
   - Node chuyển tiếp `_route_after_persist` đưa `BLOCKED` vào tập `terminal_statuses` và kết thúc ngay luồng (`END`).
   - Mặc dù `hypothesis_queue` đang giữ 7 giả thuyết hợp lệ chưa từng được thử nghiệm (`hyp-quality_-0e2219`, `hyp-macro_cr-230639`, v.v.), hệ thống đã hủy bỏ toàn bộ queue này thay vì rút giả thuyết kế tiếp ra chạy (pop next hypothesis).

#### Expect Problem (Kỳ vọng theo Spec remediation)
- **Kỳ vọng về Prompt/Gate Alignment**: Prompt và Gate phải nhất quán. Nếu `hypothesis_card` yêu cầu multi-intent, prompt phải chỉ đạo LLM xây dựng công thức kết hợp đủ các intent đó, hoặc Gate phải chấp nhận đánh giá coverage trên toàn bộ batch / cho phép candidate đơn intent đi tiếp nếu phù hợp với hypothesis.
- **Kỳ vọng về Fallback Queue (Section 6 của Spec)**: Spec quy định rõ: *"Candidate bị contract block: Dừng candidate, chuyển sang recovery/hypothesis path; không biến thành run terminal nếu còn đường an toàn"*. Khi 1 candidate/hypothesis bị block ở generation/gate phase, hệ thống phải lưu lý do thất bại cho hypothesis đó, rồi tự động rút giả thuyết tiếp theo trong `hypothesis_queue` để tiếp tục nghiên cứu cho đến khi hết queue hoặc hết budget.

#### Suggest Solution (Đề xuất giải pháp nghiệp vụ)
1. **Đồng bộ Nghiệp vụ giữa Prompt và Gate**:
   - Điều chỉnh logic định hướng prompt: Khi một giả thuyết yêu cầu nhiều intent kinh tế (ví dụ cả Sentiment và Analyst Estimates), chỉ thị prompt phải yêu cầu LLM tạo ra các candidate kết hợp đa thành phần (multi-intent combinations) để thỏa mãn contract của giả thuyết.
   - Bổ sung logic kiểm duyệt batch (Batch Coverage & Alternative Candidate Fallback): `expression_agent` không được chỉ lấy duy nhất Candidate 0 để check gate. Nếu Candidate 0 rớt gate, phải duỗi toàn bộ candidate batch để kiểm tra xem có candidate nào khác trong batch đạt gate hay không.
2. **Sửa đổi Luồng Chuyển tiếp khi gặp Gate Block (Hypothesis Queue Popping Recovery)**:
   - Khi một giả thuyết không sinh được candidate đạt gate, đánh dấu giả thuyết hiện tại là `CONTRACT_GATE_BLOCKED`.
   - Thay vì set status run = `BLOCKED`, hệ thống phải kích hoạt cơ chế `pop` giả thuyết rảnh rỗi kế tiếp từ `hypothesis_queue` lên làm `current_hypothesis` và tiếp tục luồng sinh alpha (`expression_agent`).
   - Chỉ chuyển run sang `COMPLETED_WITHOUT_SUBMISSION` hoặc `BLOCKED` khi `hypothesis_queue` đã hoàn toàn rỗng VÀ không còn cơ hội nghiên cứu nào khác.

---

### Finding 2: Sự đứt gãy truyền tải Context/Output Downstream (Context Propagation Interruption)

#### Current Problem (Thực trạng hiện tại)
- Khi `expression_agent` bị dừng bởi lỗi gate, toàn bộ các node downstream (`static_validate`, `dedupe`, `browser_simulate`, `evaluate`, `analyze`, `research_decision`) đều bị bỏ qua.
- Các dữ liệu telemetry quan trọng như `rejection_reasons`, `diagnostic_culprits`, `failure_context`, `reflection_feedback` không được tổng hợp hay cập nhật vào `research_memory`.

#### Root Cause (Nguyên nhân gốc rễ)
- Luồng graph thiết kế dạng ngắt cứng (hard stop): Hệ thống coi lỗi gate công thức giống như một sự cố hạ tầng cứng (infrastructure failure) hơn là một kết quả thử nghiệm thất bại (experimental failure).
- Không có bước đóng gói bài học thất bại ở cấp độ Giả thuyết (Hypothesis-level failure memory persistence).

#### Expect Problem (Kỳ vọng theo Spec)
- Mọi thất bại tại bất kỳ node nào (kể cả static gate hay intent coverage gate) đều phải ghi nhận đầy đủ audit log, trích xuất nguyên nhân thất bại và cập nhật vào bộ nhớ bài học (`ResearchMemory`) để các lượt chạy sau không lặp lại sai lầm.

#### Suggest Solution (Đề xuất giải pháp nghiệp vụ)
- Bổ sung luồng xử lý phản hồi bài học thất bại (Failure Feedback Persistence): Khi candidate bị chặn tại `expression_agent`, ghi nhận `failure_pattern = EXPRESSION_MISSING_INTENT` vào bài học của chủ đề nghiên cứu đó trước khi chuyển sang giả thuyết tiếp theo.

---

### Finding 3: Chất lượng Context/Prompt của các Node LLM và Bẫy Sinh lặp (Generation Trap)

#### Current Problem (Thực trạng hiện tại)
- LLM bị rơi vào "Bẫy sinh lặp" (Generation Trap) do thông tin đầu vào bị mù mờ về ngữ nghĩa.
- Bằng chứng: Khi truyền danh sách công thức cũ cần tránh (`excluded_expressions`), hệ thống đã mã hóa các công thức cũ thành chuỗi SHA-256 opaque fingerprint (ví dụ: `structural fingerprint 87f3...; token_count=12`).
- LLM không thể hiểu được cấu trúc toán học hay ý nghĩa của fingerprint này, dẫn đến việc LLM tiếp tục sinh ra các cấu trúc lặp đi lặp lại dạng `zscore(ts_delta(field, window))`.

#### Root Cause (Nguyên nhân gốc rễ)
- Cách thiết kế prompt che giấu hoàn toàn biểu thức cũ (Over-sanitization of negative constraints): Việc chỉ truyền fingerprint băm làm LLM mất hoàn toàn định hướng ngữ nghĩa về những motif toán học đã thử nghiệm không thành công.

#### Expect Problem (Kỳ vọng theo Spec)
- LLM phải nhận được định hướng không gian tìm kiếm (Search space guidance) rõ ràng: Biết rõ nhóm toán tử nào hoặc motif nào đã bị khai thác quá mức (satiated) để chủ động chuyển sang kiến trúc alpha mới (ví dụ: Chuyển từ Time-series momentum sang Cross-sectional rank ratio).

#### Suggest Solution (Đề xuất giải pháp nghiệp vụ)
- Cải tiến định dạng phản hồi tiêu cực trong Prompt: Thay vì chỉ gửi mã băm opaque fingerprint, hãy gửi tóm tắt ngữ nghĩa motif toán học (ví dụ: *"Avoid single-variable time-series momentum on sentiment fields; explore multi-field ratios combining Analyst Estimates and Sentiment"*).

---

### Finding 4: Các điểm Thắt cổ chai, Hardcode và Công việc Dư thừa (Hardcode, Bottlenecks & Redundant Work)

#### Current Problem (Thực trạng hiện tại)
1. **Hardcode Routing Terminal Statuses**: `_route_after_persist` liệt kê cố định `BLOCKED` trong tập terminal, biến bất kỳ lỗi gate nhẹ nào thành điểm chết của cả lượt chạy.
2. **Khởi tạo lại Catalog Mapper nhiều lần (Redundant Object Instantiation)**: `FieldIntentMapper` được tạo mới và thực hiện quét lại 4,367 field nhiều lần trong cùng một lượt sinh công thức.
3. **Nút thắt cổ chai kiểm tra Candidate đơn (Single Candidate Evaluation Bottleneck)**: Hệ thống sinh ra một batch candidate nhưng lại chỉ mang candidate đầu tiên đi kiểm tra Gate feasibility.

#### Root Cause (Nguyên nhân gốc rễ)
- Thiếu cơ chế duyệt candidate linh hoạt trong batch (batch-level fallback) và logic routing bị khóa cứng bởi enum trạng thái chạy.

#### Expect Problem (Kỳ vọng theo Spec)
- Hệ thống phải tận dụng tối đa dữ liệu đã sinh trong batch, giảm chi phí tính toán lặp lại catalog, và routing phải linh hoạt dựa trên khả năng phục hồi của queue.

#### Suggest Solution (Đề xuất giải pháp nghiệp vụ)
- Loại bỏ `BLOCKED` khỏi tập ngắt luồng bắt buộc nếu `hypothesis_queue` vẫn còn giả thuyết chưa duyệt.
- Thực hiện kiểm duyệt gate trên toàn bộ các candidate được sinh ra trong batch trước khi quyết định chặn luồng.

---

### Finding 5: Tính Độc lập và Độ Mới trong Nghiệp vụ Nghiên cứu của `research_agent`

#### Current Problem (Thực trạng hiện tại)
- Khả năng sáng tạo và độ mới (novelty) của `research_agent` giữa các iteration và giữa các run rất kém.
- Bằng chứng từ SQLite DB:
  - Lượt chạy `run-52654b48-021e-44b4-a644-0f9c84121c2f` (lúc 13:28) và `run-5d90fb1e-c3e6-4800-945b-a5bfe74a62a2` (lúc 17:30) sinh ra **chính xác 100% từng từ của phát biểu giả thuyết**:  
    `"Sell-Side Disagreement & Target Price Revision Velocity: Exploiting rate-of-change in broker target prices and estimate dispersion ahead of scheduled quarterly updates."`
  - Nguồn trích dẫn (source manifest) lặp lại liên tục các đường dẫn cố định (`arxiv.org`, `sec.gov`, `fred.stlouisfed.org`).

#### Root Cause (Nguyên nhân gốc rễ)
- `research_agent` chưa thực hiện cào báo mới hay tìm kiếm thông tin động (dynamic crawling/LLM hypothesis extraction) cho mỗi run. Thay vào đó, nó sử dụng bộ trích xuất tĩnh (`parse_arxiv_atom`, `parse_sec_atom`) và luôn chọn tiêu đề đầu tiên (`pool[0]`) từ danh sách RSS đã lưu từ trước.
- Không có cơ chế kiểm tra trùng lặp giả thuyết giữa các lượt chạy (Cross-run Hypothesis Deduplication) ở cấp độ `research_agent`.

#### Expect Problem (Kỳ vọng theo Spec Section 4.1 & 4.2)
- Mỗi lượt chạy nghiên cứu phải tạo ra một `ResearchPacket` độc lập, có nguồn gốc trích dẫn thực sự mới hoặc khai thác góc nhìn kinh tế khác biệt (Value, Quality, Microstructure, Alternative Data), không được tái chế nguyên văn giả thuyết cũ của lượt chạy trước.

#### Suggest Solution (Đề xuất giải pháp nghiệp vụ)
1. **Cơ chế Khám phá Tài liệu Động (Dynamic Evidence Discovery)**: Kích hoạt LLM trích xuất cơ hội nghiên cứu kinh tế từ các tài liệu khác nhau trong tập thu thập, không cố định chọn bài báo đầu tiên.
2. **Bộ lọc Trùng lặp Giả thuyết Cross-Run (Cross-Run Hypothesis Novelty Filter)**: Trước khi chấp nhận một `ResearchPacket` hoặc `Hypothesis`, `research_agent` phải đối chiếu với lịch sử các giả thuyết đã từng chạy trong DB. Nếu độ tương đồng ngữ nghĩa > 85%, bắt buộc phải chọn góc nhìn kinh tế khác hoặc yêu cầu làm mới nguồn nghiên cứu.

---

## 3. Tổng hợp Bảng Phản ánh Phát hiện và Giải pháp (Summary Table)

| STT | Vấn đề hiện tại (Current Problem) | Kỳ vọng (Expect Problem) | Giải pháp nghiệp vụ đề xuất (Suggest Solution) |
|---|---|---|---|
| 1 | `expression_agent` bị `EXPRESSION_GATE_BLOCKED` do candidate thiếu intent `analyst_estimates`. | Prompt và Gate nhất quán; candidate thỏa mãn đủ intent yêu cầu hoặc gate duyệt theo batch. | Bổ sung chỉ thị prompt yêu cầu LLM kết hợp đủ các intent của giả thuyết; duyệt gate trên toàn batch candidate. |
| 2 | Khi gặp lỗi gate, run bị set `BLOCKED` và kết thúc ngay, bỏ rơi 7 giả thuyết trong `hypothesis_queue`. | Tự động rút giả thuyết tiếp theo trong queue để tiếp tục nghiên cứu khi candidate bị block. | Sửa logic routing: Ngắt candidate lỗi, pop giả thuyết kế tiếp trong `hypothesis_queue` lên làm active hypothesis. |
| 3 | Mất truyền tải context/telemetry khi run bị ngắt sớm tại `expression_agent`. | Mọi thất bại đều được ghi nhận vào `ResearchMemory` để học hỏi. | Ghi nhận failure pattern của candidate bị block vào bài học bộ nhớ trước khi chuyển giả thuyết. |
| 4 | LLM bị rơi vào bẫy sinh lặp do chỉ nhận fingerprint SHA-256 mã hóa của biểu thức cũ. | LLM nhận được hướng dẫn ngữ nghĩa về motif toán học cần tránh. | Gửi tóm tắt ngữ nghĩa motif toán học thay vì chỉ gửi chuỗi băm opaque fingerprint trong negative constraints. |
| 5 | `research_agent` sinh trùng lặp 100% câu phát biểu giả thuyết qua nhiều lượt chạy khác nhau. | Mỗi lượt nghiên cứu sinh ra giả thuyết độc lập, mới mẻ về mặt kinh tế. | Thêm bộ lọc kiểm tra trùng lặp giả thuyết cross-run và cơ chế xoay vòng tài liệu trích xuất động. |

---

## 4. Kết luận

Báo cáo audit này đã xác định được nguyên nhân gốc rễ dẫn đến việc lượt chạy Iteration 3 (`run-5d90fb1e-c3e6-4800-945b-a5bfe74a62a2`) bị dừng ở trạng thái `BLOCKED`:

1. **Mâu thuẫn chỉ thị Prompt - Gate**: Prompt bảo LLM sinh công thức gọn gàng (parsimonious 1 intent), nhưng Gate lại đòi 100% required intents (2 intents) làm candidate 0 rớt gate.
2. **Khóa cứng Routing ngắt Queue (Queue Discard Trap)**: Logic routing coi `BLOCKED` là terminal, vứt bỏ toàn bộ 7 giả thuyết rảnh rỗi còn lại trong `hypothesis_queue`.
3. **Lặp lại Nghiên cứu (Research Stagnation)**: `research_agent` bị kẹt ở bộ dữ liệu tĩnh, liên tục tái chế 1 phát biểu giả thuyết qua nhiều run.

Báo cáo đã đề xuất các giải pháp góc độ nghiệp vụ và luồng hệ thống để sẵn sàng cho đợt khắc phục tiếp theo.
