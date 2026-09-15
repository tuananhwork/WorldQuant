# Báo cáo Audit Lượt chạy Autonomous Research (Iteration 15 - Run ID: run-e4ac4747-004c-4672-912d-1b86103366b1)

- **Trạng thái:** COMPLETED / AUDITED
- **Ngày cập nhật:** 2026-09-15
- **Mục tiêu:** Đánh giá toàn diện lượt chạy nghiên cứu tự động (Autonomous Alpha Research Loop) hoàn thành 100% tự nhiên (Run ID: `run-e4ac4747-004c-4672-912d-1b86103366b1`, exit code 0, 43 audit events), phân tích dữ liệu thực tế từ cơ sở dữ liệu SQLite `.local/brain-research.db`, kiểm tra chất lượng context/prompt của LLM nodes, phân tích bẫy lặp công thức (generation trap/duplicate loop), lý do `research_agent` re-trigger 5 lần liên tiếp nhưng không sinh công thức mới và so sánh với contract kỳ vọng tại `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`.
- **Quy tắc tuân thủ (Strict Compliance):** Auditor chỉ thực hiện truy vấn audit dữ liệu, đọc log/codebase và viết tài liệu báo cáo tại `docs/reports/`. Tuyệt đối KHÔNG sửa đổi bất kỳ tệp mã nguồn nào (.py, .ts, v.v.).
- **Nguồn tham chiếu:**
  - Cơ sở dữ liệu SQLite: `.local/brain-research.db` (bảng `audit_events`, `candidates`, `simulations`, `evaluations`, `experiments`, `runs`, `research_packets`, `research_hypotheses`)
  - Mã nguồn pipeline: `src/brain_research/graph/autonomous.py`, `src/brain_research/graph/nodes/persistence_nodes.py`, `src/brain_research/graph/nodes/simulation_nodes.py`, `src/brain_research/application/generation.py`
  - Tài liệu spec contract: `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`
- **Assumptions:** Runtime chạy môi trường local với SQLite và Direct API adapter kết nối thật tới WorldQuant Brain API.
- **Tác giả / Agent:** Auditor Subagent

---

## 1. Phân tích Tổng thể Luồng Chạy & Data/State Flow giữa các Node trong GraphState

### 1.1 Phân tích Chi tiết 43 Audit Events của Run `run-e4ac4747-004c-4672-912d-1b86103366b1`

Lượt chạy bao gồm **43 audit events** được lưu trữ tại bảng `audit_events` trong cơ sở dữ liệu SQLite `.local/brain-research.db`:

1. **Event 1-2 (`load_policy`, `load_catalog`)**: Nạp cấu hình policy runtime `runtime-2026-09-15` (chế độ `pipeline_v2_mode=enforced`) và catalog dữ liệu `live-rich-2026-09-10` (4,367 fields, 66 operators).
2. **Event 3 (`research_agent`)**: Ingest Research Packet `a7fe463d-6f9c-4208-8c63-a678a06a4749` từ 3 nguồn tri thức (arXiv paper về LLM trading, FRED macro score UMCSENT, Quantpedia RSS feed 0-DTE pricing).
3. **Event 4 (`research_manager`)**: Phân bổ chủ đề nghiên cứu `ANALYST_SENTIMENT` (Opportunity ID: `opp-analyst_-87fdf8`, Allocation ID: `alloc-6775f198`).
4. **Event 5-6 (`hypothesis_agent`, `planner_agent`)**: Khởi tạo giả thuyết `hyp-6da4f7be22d1eaed2f1ae5cf` (*Analyst Consensus Revisions & Estimate Drift*) và tạo kế hoạch thử nghiệm `plan-21184ef5` (Trạng thái field gate: `SUPPORTED`).
5. **Event 7 (`expression_agent`)**: Sinh batch 3 công thức alpha (`CANDIDATES_GENERATED`). 1 công thức bị loại sớm do `structural_repeat`. Chọn Candidate 1: `candidate-a7fe463d-6f9c-4208-8c63--1-787578`.
6. **Event 8-9 (`static_validate`, `dedupe`)**: Candidate 1 vượt qua kiểm tra tĩnh và xác nhận độc nhất (Fingerprint: `0cc78e1db025c130...`).
7. **Event 10-11 (`browser_simulate`, `evaluate`)**: Thực thi mô phỏng thật qua WorldQuant Brain API. Kết quả: Candidate 1 đạt **PnL -$1,730,435.0**, Sharpe **-0.32**, Fitness **-0.09**, Turnover **41.26%**, Returns **-3.5%**, số lượng vị thế 34 Long / 33 Short (~67 cổ phiếu). Đánh giá: **FAILED** do vi phạm các ngưỡng Sharpe, Fitness và lỗi tập trung danh mục (`CONCENTRATED_WEIGHT`).
8. **Event 12-14 (`analyze`, `research_decision`, `persist_memory`)**: Node `analyze` xác định nguyên nhân gốc rễ: tín hiệu sentiment cao tần `snt_buzz` bị nhiễu do thiếu làm mượt theo thời gian. Node `research_decision` kích hoạt quyết định `MUTATE_CANDIDATE` với lý do `CONCENTRATED_WEIGHT_HIGH_PNL_NEUTRALIZATION`, áp dụng cơ chế bọc thiết lập `group_neutralize(group_rank(expr, subindustry), subindustry)` tạo Candidate 2 (`candidatea7-smut-3cc04007`).
9. **Event 15-16 (`static_validate`, `dedupe`)**: Candidate 2 trôi qua `static_validate` và `dedupe` (Fingerprint: `3a923c6fc430199e...`).
10. **Event 17 (`browser_simulate`)**: Khi gửi tới `browser_simulate`, bộ kiểm tra ngữ nghĩa trước mô phỏng (`_simulation_semantic_errors`) phát hiện Candidate 2 bị lỗi `SEMANTIC_DUPLICATE` và `REQUIRED_INTENT_COVERAGE` -> Chặn mô phỏng, phát sự kiện `SEMANTIC_VALIDATION_FAILED`.
11. **Event 18 (`persist_memory`)**: Lưu trạng thái candidate thất bại. Hàng đợi candidate rỗng (`candidate_queue = []`).
12. **Event 19-23 (Vòng lặp Re-trigger 1)**: `_route_after_persist` chuyển hướng về `research_agent` (Event 19). Node `research_manager` (Event 20) nạp lại allocation nhưng **bị nhảy tắt (short-circuit)** trực tiếp sang `static_validate` (Event 21), bỏ qua hoàn toàn `hypothesis_agent`, `planner_agent` và `expression_agent`. `static_validate` lấy lại Candidate 2 cũ, `dedupe` phát hiện trùng lặp `CANDIDATE_DUPLICATE` (Event 22), đẩy tới `persist_memory` (Event 23).
13. **Event 24-28 (Vòng lặp Re-trigger 2)**: Tiếp tục bị nhảy tắt `research_agent` -> `research_manager` -> `static_validate` -> `dedupe` (`CANDIDATE_DUPLICATE`) -> `persist_memory`.
14. **Event 29-33 (Vòng lặp Re-trigger 3)**: Lặp lại cùng chu kỳ ngắn.
15. **Event 34-38 (Vòng lặp Re-trigger 4)**: Lặp lại cùng chu kỳ ngắn.
16. **Event 39-43 (Vòng lặp Re-trigger 5 & Kết thúc)**: Lặp lại lần 5. Tại Event 43, bộ ngắt mạch trùng lặp liên tiếp (`consecutive_duplicates >= 5`) được kích hoạt trong `_route_after_persist`, dừng lượt chạy an toàn với trạng thái `COMPLETED_WITHOUT_SUBMISSION`.

---

### 1.2 Phân tích Chi tiết Lỗi Nhảy Tắt Luồng (Short-Circuit Routing Loop) tại `research_manager`

#### Evidence từ SQLite DB và Log:
- Tại Event 18 (`persist_memory`): Candidate 2 (`candidatea7-smut-3cc04007`) bị chặn mô phỏng. Hàng đợi `candidate_queue` rỗng. Hàm `_route_after_persist` trả về `"research_agent"`.
- Tại Event 19 (`research_agent`): Phát sự kiện `RESEARCH_PACKET_ACCEPTED`.
- Tại Event 20 (`research_manager`): Phát sự kiện `RESEARCH_ALLOCATED` với `action: CONTINUE`.
- Tại Event 21 (`static_validate`): Đồ thị nhảy thẳng từ `research_manager` tới `static_validate`, bỏ qua `hypothesis_agent`, `planner_agent` và `expression_agent`.
- Hiện tượng này lặp lại chính xác 5 lần tại các Event pairs (#19/#21, #24/#26, #29/#31, #34/#36, #39/#41).

#### Root Cause (Nguyên nhân Gốc rễ):
Trong tệp `src/brain_research/graph/nodes/persistence_nodes.py`, hàm chuyển hướng `_route_after_manager` kiểm tra điều kiện khôi phục candidate:
```python
has_concrete_candidate = (
    current.candidate is not None
    and current.candidate.expression.strip() not in {"", "PENDING_GENERATION"}
    and current.candidate.candidate_id != "candidate-fixture"
)
has_restored_candidate = (
    bool(current.candidate_queue)
    or current.next_candidate_queued
    or (has_concrete_candidate and current.research_decision is None)
)
if has_restored_candidate:
    return "static_validate"
```
Khi `research_agent` và `research_manager` được gọi lại ở Event 19 & 20, cả hai node này **KHÔNG thực hiện xóa hoặc reset `state.candidate`**. `current.candidate` vẫn đang giữ thông tin công thức của Candidate 2 cũ (`candidatea7-smut-3cc04007`). Do đó:
1. `has_concrete_candidate` trả về `True`.
2. `current.research_decision` đã bị reset về `None`.
3. Biểu thức `(has_concrete_candidate and current.research_decision is None)` thỏa mãn -> `has_restored_candidate` đánh giá thành `True`.
4. Hàm `_route_after_manager` lập tức trả về `"static_validate"`, ép luồng chạy nhảy qua giai đoạn sinh công thức LLM và đưa candidate cũ vào kiểm tra lại.

---

## 2. Phân tích Chất lượng Context / Prompt của các LLM Nodes

### 2.1 Đánh giá Luồng Phản hồi Chẩn đoán (Diagnostic Feedback Flow)

- **Tại Node `analyze` (Event 12):** Hệ thống tạo báo cáo chẩn đoán định lượng rất chính xác:
  - *Root Cause Attribution:* Tín hiệu sentiment cao tần `snt_buzz` được sử dụng nhưng thiếu làm mượt theo thời gian, tạo ra turnover cao (41.26%) và nhiễu tín hiệu.
  - *Actionable Prescription:* Áp dụng trung bình động theo thời gian (ví dụ: `ts_mean(snt_buzz, 5)`) hoặc bộ lọc decay (`ts_decay_linear`) để giảm nhiễu turnover hàng ngày.
- **Thực tế truyền Context:** 
  - Phản hồi chẩn đoán chi tiết này được ghi nhận vào `GraphStateModel`.
  - Tuy nhiên, do luồng đồ thị bị **nhảy tắt (short-circuit)** từ `research_manager` sang `static_validate`, các node LLM (`planner_agent` và `expression_agent`) **HOÀN TOÀN KHÔNG ĐƯỢC KÍCH HOẠT LẠI** sau lượt thử nghiệm đầu tiên.
  - LLM không bao giờ nhận được prompt chứa thông tin chẩn đoán lỗi của Candidate 1 để tiến hành sửa đổi công thức.

---

## 3. Hardcode, Assumption, Bias, Bottleneck & Redundant Work trong Luồng

### 3.1 Cơ chế Đột biến Cơ học (Mechanical Settings Mutation Trap) tại `research_decision`

- **Hiện tượng:** Khi Candidate 1 bị đánh giá thất bại do lỗi co hẹp danh mục (`CONCENTRATED_WEIGHT`), node `research_decision` thực hiện cơ chế đột biến tự động `MUTATE_CANDIDATE` bằng cách bọc hàm `group_neutralize(group_rank(expr, subindustry), subindustry)` quanh toàn bộ biểu thức cũ.
- **Hạn chế nghiệp vụ:** 
  - Việc bọc toán tử cross-sectional ranking và neutralization quanh cùng một cây AST không làm thay đổi thứ tự xếp hạng tương đối của các vị thế cổ phiếu trong cùng ngành.
  - `ExpressionFeasibilityGate` xác định biểu thức biến đổi này đồng dạng ngữ nghĩa (`SEMANTIC_DUPLICATE`) với biểu thức ban đầu.
  - Kết quả: Candidate 2 bị chặn ngay trước khi gửi API mô phỏng (`browser_simulate`), gây lãng phí vòng lặp mà không cải thiện được chất lượng alpha.

### 3.2 Công việc Thừa (Redundant Work) tại `research_agent`

- **Hiện tượng:** `research_agent` được kích hoạt 5 lần liên tiếp (Events #3, #19, #24, #29, #34, #39) trong khoảng thời gian chưa đầy 3 giây.
- **Lãng phí tài nguyên:** Trong cả 5 lần re-trigger, `research_agent` ingest chính xác cùng 3 tệp dữ liệu đầu vào (arXiv LLM trading paper, FRED UMCSENT, Quantpedia RSS feed) và trả về Research Packet `a7fe463d-6f9c-4208-8c63-a678a06a4749` hoàn toàn trùng lặp. Việc nạp lại packet khi state chưa được dọn dẹp tạo ra công việc dư thừa trên hệ thống.

---

## 4. Candidate / Expression Repetition và Generation Trap

### 4.1 Phân tích Bẫy lặp Công thức (Generation & Mutation Trap)

- **Nguyên nhân sinh công thức lặp:**
  1. Khi một candidate bị nới lỏng hoặc đột biến theo thiết lập (`settings_mutation`), hệ thống không thực hiện kiểm tra sơ bộ tính trùng lặp ngữ nghĩa (`semantic_signature`) trước khi lưu candidate vào state.
  2. `ExpressionFeasibilityGate` tại node `browser_simulate` đánh giá chữ ký ngữ nghĩa dựa trên ma trận tương quan vị thế dự kiến. Vì việc bọc `group_rank` và `group_neutralize` không thay đổi bản chất tín hiệu cơ sở, chữ ký ngữ nghĩa trùng khớp 100% với candidate lịch sử trong cùng run.
  3. Khi candidate bị chặn tại `browser_simulate`, state không ghi nhận đây là một thử nghiệm hoàn chỉnh (`EVALUATED`), dẫn đến việc node điều hướng không thể chọn hướng đột biến tiếp theo mà quay về nạp lại research packet.

---

## 5. Đánh giá Riêng cho Node `research_agent`

### 5.1 Tính Độc lập, Sáng tạo (Novelty) & Khả năng Sử dụng Context Downstream

1. **Tính Sáng tạo & Độc lập giữa các Iteration:**
   - Cả 5 lần chạy của `research_agent` (Events #3, #19, #24, #29, #34, #39) thu thập 100% cùng nội dung nghiên cứu.
   - Không có sự thay đổi từ khóa tìm kiếm (`target_field_keywords`), không xoay vòng nguồn tài liệu và không tạo ra thông tin nghiên cứu mới nào cho pipeline.
2. **Khả năng Sử dụng Context Downstream:**
   - Thông tin tri thức từ Research Packet (các từ khóa `revision`, `estimate`, `consensus`, `target_price`, `earnings_drift`) chỉ được node `hypothesis_agent` và `expression_agent` tiêu thụ một lần duy nhất tại Event 5-7.
   - Trong các lần re-trigger sau đó, do luồng đồ thị bị nhảy tắt sang `static_validate`, toàn bộ thông tin context của `research_agent` hoàn toàn bị bỏ qua, không đóng góp bất kỳ giá trị nào cho quá trình phát triển alpha.

---

## 6. So sánh Thực tế Lượt chạy với Contract Kỳ vọng (`docs/specs/expected-autonomous-alpha-flow-after-remediation.md`)

| Tiêu chí Contract | Kỳ vọng theo Spec Remediation | Thực tế Lượt chạy Iteration 15 | Đánh giá |
|---|---|---|---|
| **Data Lineage Integrity** | Phép join `packet_id -> hypothesis_id -> card_hash -> candidate_id -> simulation -> evaluation -> analysis` phải liền mạch. | Candidate 1 giữ nguyên lineage đầy đủ. Candidate 2 bị ngắt tại `browser_simulate` do vi phạm semantic coverage. | **ĐẠT (Partially)** |
| **Intent Coverage Gate** | Biểu thức thiếu intent bắt buộc hoặc không khớp catalog phải bị loại từ static gate, không gửi mô phỏng. | `browser_simulate` chặn thành công Candidate 2 (`SEMANTIC_DUPLICATE` & `REQUIRED_INTENT_COVERAGE`). | **ĐẠT** |
| **Diagnostic Feedback Forwarding** | Phản hồi chẩn đoán định lượng từ `analyze` phải được forward tới `planner` và `expression` agent. | Node `analyze` sinh báo cáo chẩn đoán chi tiết (`snt_buzz` noise), nhưng luồng bị nhảy tắt nên LLM agents không bao giờ nhận được feedback. | **KHÔNG ĐẠT** |
| **Queue & Routing Sequence** | Khi candidate fail và queue rỗng, hệ thống phải chuyển sang `research_decision` hoặc sinh giả thuyết mới để tạo candidate mới. | Luồng bị mắc kẹt vào bẫy lặp `research_agent -> research_manager -> static_validate` 5 lần liên tiếp do không reset candidate trong state. | **KHÔNG ĐẠT** |
| **Terminal Summary & Status** | Run kết thúc với trạng thái `COMPLETED_WITHOUT_SUBMISSION` cùng lý do stop rõ ràng. | Lượt chạy kết thúc đúng trạng thái `COMPLETED_WITHOUT_SUBMISSION` khi kích hoạt bộ ngắt mạch trùng lặp 5 lần (`consecutive_duplicates >= 5`). | **ĐẠT** |

---

## 7. Tổng hợp các Findings & Khuyến nghị Giải pháp (Structured Findings)

### Finding 1: Lỗi Nhảy Tắt Luồng (Short-Circuit Routing Loop) tại `research_manager` khiến Đồ thị Lặp Trùng lặp Công thức

- **Current problem:** Khi hàng đợi candidate rỗng sau khi một candidate bị chặn mô phỏng, đồ thị quay lại `research_agent` và `research_manager`. Tuy nhiên, `research_manager` không xóa thông tin candidate cũ trong state. Hàm `_route_after_manager` kiểm tra thấy candidate cũ vẫn tồn tại liền nhảy thẳng sang `static_validate`, bỏ qua các bước sinh giả thuyết và sinh công thức mới (`hypothesis_agent` -> `planner_agent` -> `expression_agent`). Điều này khiến candidate cũ bị kiểm tra trùng lặp (`CANDIDATE_DUPLICATE`) 5 lần liên tiếp cho đến khi chạm ngưỡng ngắt mạch.
- **Expected outcome (Expected problem):** Khi `research_manager` được kích hoạt để tiếp nhận một đợt nghiên cứu mới hoặc tiếp tục giả thuyết, candidate đã xử lý xong trong state phải được làm sạch (reset về `None`). Luồng đồ thị phải bắt buộc đi qua `hypothesis_agent` hoặc `expression_agent` để tạo ra công thức alpha mới thay vì đẩy candidate cũ quay lại kiểm tra tĩnh.
- **Suggest solution (Ngôn ngữ nghiệp vụ / Domain business):**
  1. Cập nhật quy trình nạp phân bổ nghiên cứu tại quản lý nghiên cứu (`research_manager`): Khi tiếp nhận một lượt nghiên cứu mới, hệ thống phải tự động dọn dẹp các ứng viên alpha cũ đã hoàn thành hoặc bị loại khỏi trạng thái làm việc hiện tại.
  2. Bổ sung điều kiện kiểm tra trong bộ điều hướng (`_route_after_manager`): Chỉ cho phép nhảy thẳng tới bước kiểm tra tĩnh (`static_validate`) nếu ứng viên trong trạng thái là ứng viên mới được khôi phục từ hàng đợi chờ xử lý (`candidate_queue`), tuyệt đối không dùng ứng viên cũ đã có kết quả kiểm tra trước đó.

---

### Finding 2: LLM Nodes bị Bỏ qua làm Đứt gãy Luồng Phản hồi Chẩn đoán (Diagnostic Feedback Interruption)

- **Current problem:** Mặc dù node phân tích (`analyze`) đã tạo ra báo cáo chẩn đoán định lượng rất chất lượng (xác định chính xác tín hiệu nhiễu `snt_buzz` và đề xuất áp dụng bộ lọc mượt `ts_mean(snt_buzz, 5)`), nhưng do lỗi nhảy tắt luồng ở Finding 1, các node trí tuệ nhân tạo (`planner_agent` và `expression_agent`) hoàn toàn bị bỏ qua. Phản hồi chẩn đoán không bao giờ được đưa vào prompt của LLM để cải thiện công thức.
- **Expected outcome (Expected problem):** Mọi phản hồi chẩn đoán lỗi từ các lượt mô phỏng trước đó phải được truyền nguyên vẹn vào ngữ cảnh prompt của các bộ sinh kế hoạch và bộ phát sinh công thức alpha, giúp LLM học hỏi từ thất bại và điều chỉnh cấu trúc công thức một cách thông minh.
- **Suggest solution (Ngôn ngữ nghiệp vụ / Domain business):**
  1. Đảm bảo luồng điều hướng sau khi phân tích kết quả mô phỏng luôn ưu tiên chuyển giao phản hồi chẩn đoán cho các tác giả sinh công thức (`expression_agent`) để tiến hành tinh chỉnh biểu thức theo đúng khuyến nghị chuyên môn.
  2. Đóng gói nhật ký chẩn đoán thất bại vào hồ sơ lịch sử thử nghiệm của giả thuyết hiện tại, bắt buộc LLM phải tham chiếu lịch sử này trước khi phát sinh các phương án alpha tiếp theo.

---

### Finding 3: Đột biến Thiết lập Cơ học (Mechanical Settings Mutation) Tạo ra Alpha Đồng dạng Ngữ nghĩa

- **Current problem:** Khi alpha bị loại do tập trung vị thế (`CONCENTRATED_WEIGHT`), bộ ra quyết định (`research_decision`) tự động áp dụng quy tắc đột biến cơ học bằng cách bọc các toán tử trung hòa ngành (`group_neutralize`, `group_rank`) quanh biểu thức gốc. Tuy nhiên, việc bọc các toán tử này không thay đổi thứ tự tín hiệu cơ bản, dẫn đến việc bộ lọc ngữ nghĩa (`ExpressionFeasibilityGate`) đánh giá đây là công thức trùng lặp (`SEMANTIC_DUPLICATE`) và chặn lại ngay trước khi mô phỏng.
- **Expected outcome (Expected problem):** Các phương án đột biến alpha phải tạo ra sự thay đổi thực sự về mặt cấu trúc toán học hoặc trường dữ liệu (ví dụ: thay đổi cửa sổ thời gian, áp dụng bộ lọc làm mượt tín hiệu nhiễu, tích hợp thêm yếu tố bổ trợ), tránh việc chỉ bọc ngoài bằng các toán tử xếp hạng thuần túy gây trùng lặp ngữ nghĩa.
- **Suggest solution (Ngôn ngữ nghiệp vụ / Domain business):**
  1. Nâng cấp logic đột biến alpha: Thay vì bọc toán tử trung hòa một cách thụ động, cơ chế đột biến phải kết hợp điều chỉnh các tham số thời gian (lookback window) hoặc kết hợp tín hiệu với một trường dữ liệu bổ trợ độc lập.
  2. Tích hợp bộ kiểm tra đồng dạng ngữ nghĩa sớm ngay tại bước đề xuất đột biến, nếu phương án đột biến bị xác định là đồng dạng với công thức gốc thì phải tự động chuyển sang hướng đột biến khác hoặc yêu cầu LLM sinh biểu thức mới.

---

### Finding 4: `research_agent` Nạp trùng Dữ liệu Liên tục không Đem lại Tri thức Mới (Redundant Research Ingestion)

- **Current problem:** Tác giả nghiên cứu (`research_agent`) được kích hoạt 5 lần liên tiếp trong vài giây nhưng nạp lại 100% cùng 3 bài báo và nguồn tài liệu ban đầu, không thay đổi từ khóa truy vấn và không đóng góp thêm tri thức mới cho chu trình nghiên cứu.
- **Expected outcome (Expected problem):** Mỗi khi tác giả nghiên cứu được gọi lại trong cùng một lượt chạy, hệ thống phải tự động xoay vòng từ khóa tìm kiếm, mở rộng danh mục nguồn thông tin hoặc trích xuất các khía cạnh tri thức mới chưa được khám phá trong các lượt trước.
- **Suggest solution (Ngôn ngữ nghiệp vụ / Domain business):**
  1. Cấu hình cơ chế xoay vòng từ khóa và nguồn tài liệu cho tác giả nghiên cứu (`research_agent`) dựa trên lịch sử các gói nghiên cứu đã nạp trong cùng lượt chạy.
  2. Trường hợp nguồn thông tin chưa có cập nhật mới, tác giả nghiên cứu nên khai thác sâu các giả thuyết phụ trong hàng đợi giả thuyết (`hypothesis_queue`) thay vì nạp lại gói nghiên cứu trùng khớp.

---

## 8. Kết luận Audit & Đánh giá Tổng thể

Lượt chạy Iteration 15 (`run-e4ac4747-004c-4672-912d-1b86103366b1`) đã hoàn thành **100% tự nhiên** và dừng an toàn tại trạng thái `COMPLETED_WITHOUT_SUBMISSION` nhờ bộ ngắt mạch trùng lặp liên tiếp (`consecutive_duplicates >= 5`). 

**Các điểm sáng ghi nhận:**
1. Hệ thống thực thi mô phỏng thật (Real WQ Brain API Simulation) cho Candidate 1 một cách an toàn, thu thập đầy đủ bộ chỉ số hiệu năng và chẩn đoán lỗi chính xác.
2. Bộ kiểm tra ngữ nghĩa sơ bộ (`ExpressionFeasibilityGate`) tại node `browser_simulate` hoạt động hiệu quả, ngăn chặn thành công Candidate 2 trùng lặp ngữ nghĩa gửi tới API WorldQuant.
3. Cơ chế ngắt mạch an toàn (`Circuit Breaker`) hoạt động chuẩn xác, ngăn chặn vòng lặp vô hạn khi phát hiện 5 lần trùng lặp liên tiếp và kết thúc lượt chạy đúng quy chuẩn contract.

**Vấn đề cốt lõi cần Remediation ở các phiên bản tiếp theo:**
Cần khắc phục triệt để lỗi nhảy tắt luồng điều hướng tại `research_manager` (Finding 1) bằng cách xóa thông tin candidate cũ trong state khi nạp đợt nghiên cứu mới, đảm bảo luồng chạy luôn đi qua các node LLM (`hypothesis_agent` -> `planner_agent` -> `expression_agent`) để tiếp nhận phản hồi chẩn đoán và phát sinh các công thức alpha thực sự mới mẻ và chất lượng.
