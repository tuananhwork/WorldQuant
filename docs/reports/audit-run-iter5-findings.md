# Báo cáo Audit Iteration 5 - Lượt chạy `run-b96576fb-3269-41a9-a97c-99b94b969418`

- **Trạng thái:** COMPLETED
- **Ngày cập nhật:** 2026-09-14
- **Mục tiêu:** Thực hiện audit độc lập lượt chạy Iteration 5 (run_id: `run-b96576fb-3269-41a9-a97c-99b94b969418`) và so sánh toàn bộ hệ thống với hợp đồng luồng kỳ vọng tại `/home/anhcbt/extend/workspace/WorldQuant/docs/specs/expected-autonomous-alpha-flow-after-remediation.md`.
- **Nguồn tham chiếu:**
  - Cơ sở dữ liệu SQLite: `.local/brain-research.db` (các bảng `runs`, `audit_events`, `research_hypotheses`, `candidates`, `research_packets`)
  - Spec quy định luồng: `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`
  - Mã nguồn hệ thống: `src/brain_research/graph/autonomous.py`, `src/brain_research/agents/research_agent.py`, `src/brain_research/application/pipeline_contracts.py`, `src/brain_research/application/manager.py`, `src/brain_research/application/thematic_research.py`
- **Assumption:** Dữ liệu trong `.local/brain-research.db` phản ánh trung thực toàn bộ lịch sử sự kiện và trạng thái runtime của lượt chạy Iteration 5. Lượt chạy được thực hiện ở chế độ `direct_api`.
- **Câu hỏi mở:** Có nên bổ sung cơ chế tự động ràng buộc `supporting_claim_ids` khi khởi tạo `hypothesis_queue` từ template engine, hay nên nới lỏng cổng `ResearchSourceGate` đối với các giả thuyết nội bộ được chuyển tiếp?
- **Người/agent tạo:** Subagent Auditor (Iteration 5)
- **Lịch sử thay đổi:**
  - 2026-09-14: Khởi tạo và hoàn tất báo cáo audit Iteration 5 dựa trên bằng chứng dữ liệu DB và log phân tích mã nguồn.

---

## 1. Tổng quan Lượt chạy Iteration 5 (`run-b96576fb-3269-41a9-a97c-99b94b969418`)

Lượt chạy Iteration 5 khởi tạo lúc **2026-09-14T18:18:37Z** với cấu hình autonomous loop và simulation adapter `direct_api`. Trạng thái kết thúc của lượt chạy là **`BLOCKED`**.

### Diễn biến chính của luồng chạy (Execution Timeline):

1. **Khởi tạo Policy & Catalog (`load_policy`, `load_catalog`)**:
   - Nạp thành công Evaluation Policy `runtime-2026-09-14` và Catalog `live-rich-2026-09-10` chứa 4,367 fields và 66 operators.
2. **Nghiên cứu & Phân bổ (`research_agent`, `research_manager`)**:
   - `research_agent` tạo Research Packet `f59bf7de-203e-4fb0-9402-5f1ee0694b79` gồm 3 tài liệu/claims thuộc chủ đề `Analyst` & `News`.
   - `research_manager` phân bổ theme `ANALYST_SENTIMENT` với mục tiêu nghiên cứu *Earnings Surprise Drift & Long-Horizon Consensus Migration*.
3. **Thử nghiệm Giả thuyết 1 (`hyp-9d0dd19d1b01444845eff02e`)**:
   - `hypothesis_agent` chấp nhận Giả thuyết 1: *"Earnings Surprise Drift & Long-Horizon Consensus Migration: Capturing persistent equity price continuation..."*.
   - `expression_agent` sinh thành công Candidate 1 (`candidate-f59bf7de-203e-4fb0-9402--1-f25e97`) với biểu thức `zscore(subtract(ts_zscore(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number,20),zscore(snt_buzz)))`.
   - Candidate 1 vượt qua static validation và dedupe, đi vào `browser_simulate`.
   - Tại `browser_simulate`, API Direct API trả về kết quả mô phỏng không thành công (`status: FAILED` do nghẽn rate limit 429).
4. **ĐỐI CHIẾU THÀNH CÔNG REMEDIATION ITERATION 4**:
   - Ở các iteration trước, khi Candidate 1 gặp lỗi rate limit (429) hoặc simulation fail, toàn bộ lượt chạy sẽ bị crash hoặc ngưng trệ ngay lập tức (`BLOCKED`).
   - Ở Iteration 5, hệ thống **ĐÃ THỰC HIỆN THÀNH CÔNG REMEDIATION**: Candidate 1 bị đánh dấu `FAILED`, thông tin được persist qua `persist_memory`, sau đó graph tự động chuyển sang `research_decision` (`decision: NEW_HYPOTHESIS`, reason: `HYPOTHESIS_EXHAUSTED_CREATING_NEW`).
   - Hệ thống tự động kích hoạt `hypothesis_agent` để rút **Giả thuyết 2** (`High-Quality Capital Efficiency & Profitability Spread`, ID: `hyp-c81acb126e94ea5d082b0284`) từ `hypothesis_queue` mà **KHÔNG BỊ BOCK RUN**!
5. **Nghẽn tại Giả thuyết 2 & Kết thúc không kỳ vọng**:
   - Tại Giả thuyết 2, `expression_agent` phát sinh sự kiện `GENERATION_BLOCKED` với lý do `NO_VALID_GENERATION_CANDIDATE` (13 biểu thức ứng viên bị loại ở cổng CPU/Semantic local).
   - Ngay khi gặp `GENERATION_BLOCKED`, hệ thống lập tức dán nhãn trạng thái lượt chạy thành **`BLOCKED`** và dừng đồ thị (`END`), mặc dù trong `hypothesis_queue` vẫn còn **6 giả thuyết chưa được xử lý**.

---

## 2. Kết quả Audit Chi tiết các Finding

### Finding 1: Giả thuyết trong `hypothesis_queue` thiếu `supporting_claim_ids`, dẫn đến `ResearchSourceGate` đánh dấu `BLOCKED` và vô hiệu hóa 100% candidate downstream.

- **Vấn đề hiện tại (Current Problem)**:
  - *Bằng chứng từ DB/Logs*: Trong `audit_events` và `state_json` của lượt chạy `run-b96576fb-3269-41a9-a97c-99b94b969418`, dữ liệu `hypothesis_card` của Giả thuyết 2 (`hyp-c81acb126e94ea5d082b0284`) ghi nhận:
    ```json
    "supporting_claim_ids": [],
    "transferability_status": "BLOCKED",
    "transferability_reason": "one or more supporting claim IDs do not resolve in the research packet"
    ```
  - *Nguyên nhân chi tiết*: Giả thuyết 2 được khởi tạo từ engine tạo cơ hội (`ResearchOpportunityEngine`). Logic tạo giả thuyết từ template không gán danh sách `supporting_claim_ids` từ `ResearchPacket` vào đối tượng giả thuyết. Khi `hypothesis_agent` pop Giả thuyết 2 ra khỏi `hypothesis_queue`, node gọi `ResearchSourceGate().evaluate(card, packet)`. Do `supporting_claim_ids` rỗng, cổng kiểm tra kết luận `unresolved = ["<missing-supporting-claim-id>"]` và đặt `transferability_status = BLOCKED`.
  - Khi `expression_agent` tiến hành sinh biểu thức cho Giả thuyết 2, bộ lọc ngữ nghĩa `pipeline_contracts.py` đối chiếu trạng thái chuyển giao của card. Do `transferability_status` bằng `BLOCKED`, tất cả 13 biểu thức do LLM và fallback engine sinh ra đều bị reject với lý do `SOURCE_TRANSFERABILITY:BLOCKED`. Dẫn đến sự kiện `GENERATION_BLOCKED` (`NO_VALID_GENERATION_CANDIDATE`).

- **Kỳ vọng (Expected Behavior)**:
  - Theo Spec mục 4.2 và mục 11.1 (`Handoff contract`), mọi giả thuyết được rút từ `hypothesis_queue` phải giữ nguyên liên kết bằng chứng (`supporting_claim_ids`) với `ResearchPacket` hiện hành, đảm bảo thẻ giả thuyết (`CanonicalHypothesisCard`) duy trì trạng thái `DIRECT` hoặc `TRANSFERABLE_WITH_JUSTIFICATION` để các bước downstream có thể sinh ứng viên alpha.

- **Giải pháp đề xuất (Suggested Solution)**:
  - Về mặt nghiệp vụ, hệ thống quản lý phễu giả thuyết cần đảm bảo tính kế thừa liên kết bằng chứng (evidence claim lineage). Khi các giả thuyết phụ được tạo ra và đưa vào `hypothesis_queue`, hệ thống phải tự động gán danh sách `claim_id` từ `ResearchPacket` của lượt chạy đó, tránh việc tạo ra các giả thuyết mồ côi không có căn cứ tài liệu khiến cổng kiểm tra tính chuyển giao (`ResearchSourceGate`) tự động khóa toàn bộ các bước phía sau.

---

### Finding 2: Hệ thống lập tức chuyển Run status thành `BLOCKED` và kết thúc Run khi gặp `GENERATION_BLOCKED`, bỏ qua các giả thuyết còn lại trong `hypothesis_queue`.

- **Vấn đề hiện tại (Current Problem)**:
  - *Bằng chứng từ DB/Logs*: Sự kiện `HYPOTHESIS_ACCEPTED` khi pop Giả thuyết 2 ghi nhận `queue_remaining: 6`. Tuy nhiên, khi `expression_agent` gặp lỗi `GENERATION_BLOCKED`, mã nguồn tại `src/brain_research/graph/autonomous.py` (dòng 3830) thực hiện:
    ```python
    output["status"] = RunStatus.BLOCKED.value
    ```
    Sau đó, node `_route_after_expression` chuyển trạng thái sang `persist_memory`. Tại `_route_after_persist` (dòng 7808), hệ thống kiểm tra `current.status in terminal_statuses`. Do trạng thái đã bị đổi thành `BLOCKED`, đồ thị lập tức trả về `END` và kết thúc lượt chạy.
  - 6 giả thuyết còn lại trong `hypothesis_queue` (Giả thuyết 3, 4, 5...) bị bỏ qua hoàn toàn, lượt chạy bị kết thúc đột ngột dù tài nguyên và cơ hội nghiên cứu vẫn còn.

- **Kỳ vọng (Expected Behavior)**:
  - Theo Spec mục 5.3, mục 6 (Table Routing) và mục 11.2 (`Expected queue/terminal sequence`):
    *Quality failure hoặc lặp biểu thức của một giả thuyết đơn lẻ là kết quả nghiên cứu bình thường. Trạng thái lượt chạy phải được giữ ở RUNNING khi vẫn còn hypothesis_queue hoặc recovery path.*
    Khi một giả thuyết không thể sinh ra candidate hợp lệ, hệ thống chỉ dừng xử lý giả thuyết đó, giữ trạng thái lượt chạy là `RUNNING`, và chuyển hướng về `hypothesis_agent` để rút giả thuyết tiếp theo từ `hypothesis_queue`.

- **Giải pháp đề xuất (Suggested Solution)**:
  - Về mặt nghiệp vụ, lỗi không sinh được biểu thức cho một giả thuyết (generation blockage) phải được xử lý như một thất bại cấp giả thuyết (hypothesis-level failure), không phải thất bại cấp hệ thống (system-level/run-level blockage). Hệ thống cần cập nhật trạng thái của giả thuyết hiện tại thành `ABANDONED` hoặc `EXHAUSTED`, giữ trạng thái lượt chạy tiếp tục vận hành (`RUNNING`), và chuyển luồng công việc quay lại bước rút giả thuyết tiếp theo từ hàng chờ (`hypothesis_queue`) cho đến khi cạn kiệt hàng chờ hoặc hết ngân sách lượt chạy.

---

### Finding 3: `research_agent` thiếu tính mới (novelty) giữa các iteration, bị lặp đi lặp lại cùng một tập nguồn dữ liệu và bài báo nghiên cứu.

- **Vấn đề hiện tại (Current Problem)**:
  - *Bằng chứng từ DB*: Phân tích 95 bản ghi trong bảng `research_packets` trên SQLite DB (`.local/brain-research.db`) cho thấy hơn 90% số packet được sinh ra qua tất cả các lượt chạy lịch sử đều chứa chính xác cùng 3 nguồn bằng chứng:
    1. Bài báo arXiv: `'Large Language Model-Driven Small-Capitalization Trading: Integrating Financial News Sentiment, Macroeconomic Indicators, and Technical Signals'`
    2. Dữ liệu vĩ mô FRED: `T10Y2Y` hoặc `UMCSENT`
    3. RSS Feed Quantpedia: `'Quantpedia in August 2026'`
  - *Nguyên nhân chi tiết*: Trong `src/brain_research/agents/research_agent.py`, đối tượng `ResearchAgent` quản lý danh sách các tiêu đề bài báo đã xem (`self._seen_titles`) bằng một tập hợp trong bộ nhớ RAM (`set()`). Tập hợp này không được đồng bộ hay đọc từ bộ nhớ nghiên cứu dài hạn (`research_memory` / DB) khi khởi tạo lượt chạy mới. Do đó, mỗi khi worker khởi tạo lại hoặc chạy một run mới, `ResearchAgent` luôn quét từ đầu luồng tin RSS/Atom và liên tục rút lại bài báo đầu tiên.

- **Kỳ vọng (Expected Behavior)**:
  - Theo Spec mục 4.1 và mục 6, `research_agent` phải tạo ra các packet nghiên cứu độc lập, có tính mới (novelty) và đa dạng chủ đề giữa các iteration để liên tục khai phá các không gian alpha mới.

- **Giải pháp đề xuất (Suggested Solution)**:
  - Về mặt nghiệp vụ, `research_agent` cần được kết nối với bộ nhớ nghiên cứu dài hạn (`research_memory` / DB) ngay ở bước khởi tạo. Danh sách các bài báo, công trình nghiên cứu và chủ đề đã từng thu thập trong quá khứ phải được nạp vào bộ lọc loại trừ (exclusion filter), buộc agent thu thập tài liệu phải quét sâu hơn hoặc chuyển hướng sang các nguồn tài liệu khoa học/tài chính khác để đảm bảo tính mới cho mỗi chu kỳ nghiên cứu.

---

### Finding 4: Sự gián đoạn truyền tải failure context và feedback từ các lượt chạy trước về cho Planner và Expression Agent.

- **Vấn đề hiện tại (Current Problem)**:
  - *Bằng chứng từ DB/Logs*: Khi Candidate 1 bị FAILED ở bước mô phỏng (`browser_simulate`), `failure_context` được ghi nhận. Tuy nhiên, khi chuyển sang Giả thuyết 2, prompt của `expression_agent` chỉ nhận được danh sách tên trường bị loại trừ (`excluded_field_names`) chung chung, thiếu đi các phân tích chẩn đoán chuyên sâu (diagnostic culprits, structural reflection directives) từ kinh nghiệm thất bại trước đó.

- **Kỳ vọng (Expected Behavior)**:
  - Theo Spec mục 5.4 và mục 11 (`Handoff contract`), kết quả phân tích thất bại (`analyze`) phải sinh ra feedback có cấu trúc bao gồm `failure_code`, `diagnostic_culprits` và `required_changes`. Feedback này phải được truyền nguyên vẹn trong GraphState đến `planner_agent` và `expression_agent` ở bước tiếp theo.

- **Giải pháp đề xuất (Suggested Solution)**:
  - Về mặt nghiệp vụ, các bài học chẩn đoán thất bại (diagnostic feedback) cần được chuyển giao nhất quán xuyên suốt các bước trong chu trình nghiên cứu. Khi một giả thuyết hoặc ứng viên bị thất bại, các thông số chẩn đoán cụ thể (như nhiễu tín hiệu, quay vòng vốn quá cao, hoặc chọn sai trường dữ liệu) phải được tổng hợp thành chỉ dẫn định hướng (reflection directives) để các bước lập kế hoạch và sinh công thức sau đó không lặp lại cùng một dạng sai lầm.

---

### Finding 5: Các quy tắc kiểm tra cứng (Hardcoded rules) tại bộ lọc CPU local làm hạn chế không gian sinh công thức của LLM.

- **Vấn đề hiện tại (Current Problem)**:
  - *Bằng chứng từ Logs*: Trong log sự kiện `GENERATION_BLOCKED` của Giả thuyết 2, 13 ứng viên bị loại có 1 biểu thức syntax hợp lệ bị loại do lý do: `rank nesting count 4 exceeds limit 3; deep rank stacking dilutes signal` và 2 biểu thức bị loại do lỗi `hygiene` (quá nhiều toán tử rank).
  - Ngưỡng giới hạn lồng ghép toán tử `rank` cố định ở mức 3 (`limit 3`) tại `StrictAstPreflightValidator` làm cho các biểu thức do LLM sinh ra bị từ chối sớm. Điều này khiến LLM phải quay sang sinh các biểu thức fallback đơn giản nhưng bị lệch intent ngữ nghĩa (`INTENT_ALIGNMENT_LOW: referenced_fields_disjoint_from_hypothesis`).

- **Kỳ vọng (Expected Behavior)**:
  - Theo Spec mục 5.1, bộ lọc CPU local (`StrictAstPreflightValidator`) cần đảm bảo tính hợp lệ về mặt cú pháp AST và tính tương thích catalog, đồng thời linh hoạt cho phép LLM thử nghiệm các cấu trúc kết hợp đa dạng mà không chặn sớm các công thức hợp lệ bằng các quy tắc cứng nhắc.

- **Giải pháp đề xuất (Suggested Solution)**:
  - Về mặt nghiệp vụ, các quy tắc kiểm tra tính hợp lệ của biểu thức ở cấp độ CPU local nên được thiết kế theo hướng linh hoạt và điều khiển bởi chính sách (policy-driven) thay vì cố định các ngưỡng số học cứng. Việc này giúp cân bằng giữa mục tiêu loại bỏ sớm các biểu thức lỗi cú pháp nghiêm trọng và mục tiêu tạo không gian thử nghiệm đủ rộng cho LLM phát sinh các ý tưởng alpha sáng tạo.

---

## 3. Bảng So sánh Đối chiếu với Spec (`expected-autonomous-alpha-flow-after-remediation.md`)

| Hạng mục kiểm tra Spec | Trạng thái Iteration 5 | Phân tích thực tế từ DB & Logs |
|---|---|---|
| **1. 429 Rate Limit Remediation** | **ĐẠT (PASSED)** | Khi Candidate 1 fail do 429 Rate Limit, run không bị BLOCKED ngay lập tức; graph tự động chuyển sang `research_decision` -> `hypothesis_agent` và pop Giả thuyết 2. |
| **2. Hypothesis Queue Provenance** | **CHƯA ĐẠT (FAILED)** | Giả thuyết 2 trong queue bị thiếu `supporting_claim_ids` (`[]`), khiến `ResearchSourceGate` đánh dấu `BLOCKED` và vô hiệu hóa 100% candidate sinh ra. |
| **3. Queue Recovery on Generation Block** | **CHƯA ĐẠT (FAILED)** | Khi `expression_agent` gặp `GENERATION_BLOCKED`, hệ thống dán nhãn Run status = `BLOCKED` và kết thúc run, bỏ qua 6 giả thuyết còn lại trong `hypothesis_queue`. |
| **4. Research Agent Novelty** | **CHƯA ĐẠT (FAILED)** | Hơn 90% các `research_packet` trong DB lặp lại chính xác cùng 3 nguồn bài báo/dữ liệu do `_seen_titles` chỉ lưu ở bộ nhớ RAM tạm thời. |
| **5. Diagnostic Feedback Forwarding** | **ĐẠT MỘT PHẦN (PARTIAL)** | Trạng thái `failure_context` và `excluded_field_names` có được truyền vào state, nhưng chưa được tổng hợp thành các chỉ dẫn định hướng AST rõ ràng khi pivot giả thuyết. |
| **6. Terminal Routing Summary** | **CHƯA ĐẠT (FAILED)** | Lượt chạy kết thúc với trạng thái `BLOCKED` nhưng thiếu một terminal summary đầy đủ giải thích lý do tại sao hàng chờ giả thuyết (queue = 6) bị ngưng trệ. |

---

## 4. Tóm tắt các Root Causes chính và Đề xuất Ưu tiên cho Iteration 6

### 3 Nguyên nhân Gốc rễ (Root Causes) Hàng đầu:

1. **Root Cause 1 (Thiếu liên kết bằng chứng trong hàng chờ giả thuyết)**:
   Engine khởi tạo cơ hội nghiên cứu (`ResearchOpportunityEngine`) không gán `supporting_claim_ids` từ `ResearchPacket` vào đối tượng giả thuyết khi đưa vào `hypothesis_queue`. Khi giả thuyết được pop ra, `ResearchSourceGate` tự động khóa trạng thái chuyển giao (`BLOCKED`), khiến 100% biểu thức sinh ra bị loại ở cổng ngữ nghĩa local.

2. **Root Cause 2 (Chuyển trạng thái Terminal Run quá sớm khi sinh ứng viên thất bại)**:
   Node `_expression_agent` tự động dán nhãn trạng thái lượt chạy là `RunStatus.BLOCKED` khi không sinh được candidate hợp lệ cho một giả thuyết đơn lẻ. Việc này khiến bộ điều hướng `_route_after_persist` coi lượt chạy đã kết thúc (`END`), làm hủy bỏ toàn bộ 6 giả thuyết tiềm năng còn lại trong `hypothesis_queue`.

3. **Root Cause 3 (Thiếu đồng bộ bộ nhớ loại trừ bài báo giữa các lượt chạy)**:
   `ResearchAgent` lưu danh sách các tiêu đề bài báo đã đọc (`_seen_titles`) trong tập hợp RAM nội tại của instance thay vì truy vấn từ cơ sở dữ liệu/bộ nhớ dài hạn (`research_memory`). Điều này khiến agent luôn nạp lại các bài báo mặc định ban đầu ở mỗi lượt chạy mới.

### Đề xuất Kế hoạch Khắc phục cho Iteration 6:

1. **Ưu tiên 1 (Nghiệp vụ Phễu Giả thuyết)**: Đảm bảo mọi giả thuyết khi đóng gói vào `hypothesis_queue` đều được kế thừa danh sách `supporting_claim_ids` hợp lệ từ `ResearchPacket` hiện hành.
2. **Ưu tiên 2 (Nghiệp vụ Điều hướng Hàng chờ)**: Sửa đổi cơ chế điều hướng sau `expression_agent`: khi một giả thuyết không thể sinh biểu thức, chỉ đánh dấu thất bại cho riêng giả thuyết đó và giữ lượt chạy ở trạng thái `RUNNING` để tiếp tục rút các giả thuyết còn lại trong `hypothesis_queue`.
3. **Ưu tiên 3 (Nghiệp vụ Đa dạng hóa Nghiên cứu)**: Nạp lịch sử bài báo/nguồn tài liệu đã xem từ DB vào `ResearchAgent` ngay khi khởi tạo để đảm bảo tính mới và tránh trùng lặp nội dung giữa các lượt chạy.
