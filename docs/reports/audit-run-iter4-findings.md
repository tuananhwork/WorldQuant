# Báo cáo Audit Lượt chạy Iteration 4 & Đối chiếu Spec Kiến trúc

- **Trạng thái:** COMPLETED
- **Ngày cập nhật:** 2026-09-14
- **Mục tiêu:** Đánh giá và audit chi tiết lượt chạy Iteration 4 (Run ID: `run-e12a3f94-bebd-45f3-bac9-85c2b6fd9109`), đối chiếu toàn bộ dữ liệu thực thi và state flow với đặc tả tại `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`.
- **Nguồn tham chiếu:** 
  - Spec: `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`
  - Cơ sở dữ liệu: `.local/brain-research.db` (các bảng `runs`, `iterations`, `candidates`, `simulations`, `audit_events`, `research_packets`, `research_hypotheses`)
  - Codebase: `src/brain_research/adapters/direct_api.py`, `src/brain_research/graph/autonomous.py`, `src/brain_research/application/service.py`, `src/brain_research/application/thematic_research.py`
- **Assumption:** Mô hình mô phỏng mặc định sử dụng `direct_api` adapter kết nối trực tiếp WorldQuant BRAIN API; SQLite là cơ sở dữ liệu lưu giữ trạng thái chạy địa phương.
- **Câu hỏi mở:** Cần điều chỉnh cơ chế khóa/đặt chỗ (reservation lock) của simulation store như thế nào để vừa đảm bảo tính duy nhất (idempotency) vừa cho phép retry an toàn trong cùng tiến trình khi gặp phản hồi HTTP 429 Rate Limit.
- **Người/agent tạo:** Auditor (Subagent Iteration 4)
- **Lịch sử thay đổi:**
  - 2026-09-14: Lập báo cáo audit toàn diện cho Iteration 4 với đầy đủ bằng chứng thực tế từ DB, log audit và mã nguồn.

---

## 1. Tổng quan lượt chạy Iteration 4

Lượt chạy Iteration 4 (`run-e12a3f94-bebd-45f3-bac9-85c2b6fd9109`) được khởi tạo lúc `2026-09-14 17:54:54` và kết thúc chuyển trạng thái `NEEDS_REVIEW` lúc `2026-09-14 17:55:22`.

### 1.1 Điểm sáng & Ghi nhận Remediation thành công từ Iteration 3
Các cải tiến remediation từ Iteration 3 đã hoạt động rất hiệu quả:
1. **Kết hợp đa ý niệm (Multi-Intent Combination):** Candidate 1 (`candidate-44a04fb1-63e3-4f7b-a959--1-db3160`) với biểu thức:
   `rank(multiply(ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_currency,5),ts_rank(snt_buzz_ret,10)))`
   đã kết hợp đầy đủ cả 2 intents bắt buộc theo kế hoạch nghiên cứu (`analyst_estimates` và `sentiment_score`).
2. **Vượt qua Gate Local CPU & Deduplication:** Candidate 1 đã vượt qua thành công static validation (`STATIC_VALID`) và kiểm tra trùng lặp ngữ nghĩa (`CANDIDATE_UNIQUE`), không bị loại bỏ sớm ở tầng kiểm tra tĩnh.
3. **Quản lý lịch sử loại trừ (Historical Exclusion):** Hệ thống đã nạp thành công 239 biểu thức lịch sử (`historical_exclusion_count: 239`) để chống lặp motif cũ, và loại bỏ 1 candidate vi phạm lặp cấu trúc (`structural_repeat`).

### 1.2 Sự cố chính khiến lượt chạy dừng ở `NEEDS_REVIEW`
Tại node `browser_simulate`, kết quả trả về là `UNKNOWN_EXTERNAL_RESULT` với mã lỗi `SIMULATION_RESERVATION_REQUIRES_RECONCILIATION`. Việc này kích hoạt luồng điều hướng sang `reconcile` -> `persist_memory`, khiến lượt chạy bị tạm dừng ở trạng thái `NEEDS_REVIEW` trong khi `candidate_queue` vẫn còn 2 candidate hợp lệ chưa được xử lý.

---

## 2. Báo cáo Chi tiết Các Findings (Có Bằng chứng Thực tế)

### 2.1 Finding 1: Xung đột giữa HTTP 429 Retry và Mechanics Đặt chỗ Simulation Store (Critical Bug)

- **Current Problem (Hiện trạng sự cố):**
  Khi tiến trình mô phỏng Candidate 1 gửi request POST `/simulations` tới WorldQuant BRAIN API, API trả về phản hồi HTTP 429 (Rate limit exceeded).
  Mã xử lý `_api_post()` trong `DirectAPIAdapter` ném ngoại lệ `QuotaExceededError`.
  Vòng lặp retry trong `_worker_simulate()` (tại `direct_api.py`, dòng 1862) bắt lỗi `QuotaExceededError`. Do số lần thử lại chưa vượt quá tối đa (`attempt 0 < 3`), worker tạm dừng ngủ theo tỷ lệ backoff và thực hiện thử lại (`attempt = 1`).
  Ở lần thử lại thứ 2 (`attempt = 1`), `_worker_simulate()` gọi lại `self.simulate(req)`. Khi vào `simulate()`, dòng 1400 thực hiện:
  `existing = self.simulation_store.get_simulation(request.operation_key)`
  Hàm này tìm thấy bản ghi `SimulationRecord` đã được chèn vào SQLite DB với trạng thái `PENDING` ở lần thử 1 (`attempt 0`).
  Do `existing.status` là `PENDING` (chưa phải `SUCCEEDED` cũng không phải `FAILED`), các dòng 1426-1435 lập tức suy đoán đây là bản ghi mồ côi cần hòa giải, ghi đè trạng thái thành `UNKNOWN_EXTERNAL_RESULT` với lỗi `SIMULATION_RESERVATION_REQUIRES_RECONCILIATION` và trả về bản ghi lỗi này!
  Worker nhận bản ghi trả về mà không biết có ngoại lệ ném ra, dẫn tới việc trả kết quả `UNKNOWN_EXTERNAL_RESULT` về cho graph. Node `browser_simulate` chuyển hướng sang `reconcile`, đưa toàn bộ run về `NEEDS_REVIEW` và bỏ rơi 2 candidate còn lại trong queue.

- **Bằng chứng từ Database & Logs (Evidence):**
  - Bản ghi bảng `simulations` cho candidate `candidate-44a04fb1-63e3-4f7b-a959--1-db3160`:
    - `operation_key`: `run-e12a3f94-bebd-45f3-bac9-85c2b6fd9109:iteration-1:simulation:candidate-44a04fb1-63e3-4f7b-a959--1-db3160`
    - `status`: `UNKNOWN_EXTERNAL_RESULT`
    - `error_code`: `SIMULATION_RESERVATION_REQUIRES_RECONCILIATION`
    - `observed_at`: `2026-09-14 17:55:19.019683` (chỉ 0.66 giây sau khi static validation pass lúc `17:55:18.356944`).
  - Kiểm chứng độc lập bằng script gọi `BrainDirectApiAdapter.simulate()`: Khi WorldQuant API trả HTTP 429, ngoại lệ `QuotaExceededError` lập tức được kích hoạt.
  - Vòng lặp retry trong `direct_api.py` dòng 1858-1875 không xóa hoặc cập nhật lại trạng thái reservation `PENDING` trước khi gọi lại `simulate()`.

- **Expected Outcome (Kỳ vọng theo Spec):**
  Theo đặc tả Section 5.2 & Section 6, khi gặp phản hồi Rate Limit (HTTP 429), adapter phải thực hiện tạm dừng (backoff) và retry gửi lại request HTTP tới WorldQuant API mà không được tự coi bản ghi `PENDING` của chính lượt retry đó là bản ghi lỗi không xác định. Sau khi gỡ rate limit hoặc hoàn tất simulation, graph phải tiếp tục đánh giá (`evaluate`) và tiêu thụ toàn bộ candidate queue còn lại.

- **Suggest Solution (Giải pháp Nghiệp vụ):**
  Về mặt nghiệp vụ vận hành, bộ thích ứng `BrainDirectApiAdapter` cần phân biệt rõ ràng giữa:
  1. *Lượt thử lại trong cùng tiến trình (In-process Retry):* Khi một request đang trong chu kỳ retry do gặp HTTP 429 hoặc gián đoạn mạng thời gian ngắn, bản ghi `PENDING` nội bộ phải được cho phép ghi đè/gửi tiếp request HTTP thay vì kích hoạt cơ chế hòa giải cưỡng chế.
  2. *Bản ghi tồn đọng từ tiến trình cũ (Cross-session Orphaned Reservation):* Chỉ khi một bản ghi `PENDING` tồn tại từ một run/session đã chết trước đó mới cần chuyển sang bước hòa giải `reconcile`.

---

### 2.2 Finding 2: `research_agent` Bị Lặp lại Nguồn tin và Bài báo arXiv Giữa các Iterations (Research Novelty Deficit)

- **Current Problem (Hiện trạng sự cố):**
  Kiểm tra toàn bộ bảng `research_packets` trong cơ sở dữ liệu SQLite qua hàng chục lượt chạy gần đây (`run-e12a3f94`, `run-5d90fb1e`, `run-c50c0d91`, `run-52654b48`, `run-analyst-sentiment-...`) cho thấy `research_agent` liên tục trả về đúng **3 bài báo arXiv giống hệt nhau**:
  1. *'Large Language Model-Driven Small-Capitalization Trading: Integrating Financial News Sentiment, Macroeconomic Indicators, and Technical Signals'*
  2. *'Portfolio Optimization under Dynamic Rebalancing via Topological Data Analysis and News Sentiments'*
  3. *'Asymmetric Nonlinear Return Extrapolation and Optimal Portfolio Choice under Stochastic Volatility'*
  Đi kèm là đúng 1 chỉ số vĩ mô FRED (`UMCSENT` - Consumer Sentiment = 55.2) và cùng 3 bài viết RSS từ Quantpedia (*Quantpedia in August 2026*, *Do LLM Crowds Produce Investment Signals?*, *Why Average Strategy Performance Can Mislead*).

- **Bằng chứng từ Database (Evidence):**
  - Truy vấn 15 `research_packets` mới nhất trong SQLite: 100% các packet đều có `claim_previews` trích dẫn 3 bài báo và các nguồn tin tĩnh trên.
  - Phân tích mã nguồn `src/brain_research/agents/research_agent.py` và `src/brain_research/application/thematic_research.py`:
    - Hàm `resolve_packet()` trong `research_agent.py` kiểm tra `if existing is not None: return existing`. Nếu state đã có packet hoặc seed packet được truyền vào, nó tái sử dụng nguyên vẹn packet cũ.
    - Truy vấn arXiv (`THEME_ARXIV_QUERIES`) sử dụng các chuỗi tìm kiếm cố định mà không xoay vòng từ khóa hoặc không dịch chuyển vị trí trang (`start_index` offset) qua từng lượt chạy.

- **Expected Outcome (Kỳ vọng theo Spec):**
  Theo đặc tả Section 4.1 & Section 11, `research_agent` phải tạo ra các Research Packet mới mẻ, mang tri thức và bằng chứng độc lập qua từng vòng lặp nghiên cứu. Không được lặp lại cùng một tập bài báo tĩnh cho các giả thuyết khác nhau.

- **Suggest Solution (Giải pháp Nghiệp vụ):**
  - **Xoay vòng truy vấn tri thức (Query & Topic Rotation):** Bổ sung cơ chế tự động xoay vòng từ khóa tìm kiếm trên arXiv/FRED dựa trên chủ đề nghiên cứu (`FactorTheme`) và số thứ tự vòng lặp.
  - **Phân trang động & Khử trùng lặp tri thức (Dynamic Offset & Cross-run Deduplication):** Lưu vết các ID bài báo arXiv/FRED đã thu thập (`seen_paper_ids`) trong `ResearchMemory` để dịch chuyển offset phân trang (`start_index`), đảm bảo mỗi lượt chạy ingest các công trình nghiên cứu mới.

---

### 2.3 Finding 3: Mâu thuẫn Tên trường giữa `research_manager` Allocation và Catalog Thật (Catalog Resolution Gap)

- **Current Problem (Hiện trạng sự cố):**
  Trong lượt chạy Iteration 4, `research_manager` tạo ra Hợp đồng Phân bổ (`allocation_contract`) đề xuất 20 trường dữ liệu mục tiêu (như `est_net_income`, `target_price`, `eps_revisions`, `rating_upgrade_ratio`, `sent_buzz`, `sentiment_score`).
  Tuy nhiên, khi chuyển tới `expression_agent`, có tới **18/20 trường bị báo lỗi `unresolved_catalog_field`** trong `allocation_diagnostics`. Nguyên nhân là do `research_manager` gợi ý các tên trường viết tắt/alias dạng người đọc, trong khi tên trường chính thức trong Catalog WorldQuant lại là `anl4_fs_detail_estimates_basic_af_v4_nd_currency`, `anl4_fs_detail_estimate_1qf_v4_nd_epsr_high`, v.v.

- **Bằng chứng từ Database & Event Payload (Evidence):**
  - Payload audit event `CANDIDATES_GENERATED` của `expression_agent`:
    - `unresolved_allocation_fields`: `['est_net_income', 'est_recommendation', 'target_price', 'target_price_mean', 'eps_estimate', 'recommendation_mean', 'eps_revisions', 'rating_upgrade_ratio', 'eps_est_revision', 'esg_score', ...]`
    - `allocation_diagnostics`: 18 mục ghi nhận lí do `unresolved_catalog_field`.
    - `required_intent_fields` chỉ chắt lọc được 2 trường chuẩn khớp catalog: `anl4_fs_detail_estimates_basic_af_v4_nd_currency` và `snt_buzz_ret`.

- **Expected Outcome (Kỳ vọng theo Spec):**
  Theo đặc tả Section 4.3, các trường dữ liệu được gán trong `field_intent_map` và allocation contract phải là các trường có thật và đã được giải mã (resolved) thành công từ Data Catalog.

- **Suggest Solution (Giải pháp Nghiệp vụ):**
  - `research_manager` khi tạo allocation contract cần tra cứu trực tiếp từ danh mục Catalog đã nạp (`load_catalog`) thay vì sử dụng danh sách tên trường alias tĩnh, đảm bảo 100% trường được gợi ý đều khớp chính xác với mã trường chính thức của WorldQuant BRAIN.

---

### 2.4 Finding 4: Gián đoạn Tiêu thụ Candidate Queue khi Gặp Sự cố Mô phỏng (Queue Fault Isolation Issue)

- **Current Problem (Hiện trạng sự cố):**
  Sau khi Candidate 1 gặp sự cố `UNKNOWN_EXTERNAL_RESULT` tại bước mô phỏng, toàn bộ lượt chạy dừng ngay lập tức.
  Trong `candidate_queue` vẫn còn 2 candidate hợp lệ khác đã qua bước static validation:
  - Candidate 2 (`candidate-44a04fb1-63e3-4f7b-a959--2-373e02`): `zscore(ts_corr(anl4_fs_detail_estimates_basic_af_v4_nd_currency,snt_buzz_ret,20))`
  - Candidate 3 (`candidate-44a04fb1-63e3-4f7b-a959--3-d9fcd8`): `rank(subtract(ts_zscore(anl4_fs_detail_estimates_basic_af_v4_nd_currency,10),ts_zscore(snt_buzz_ret,10)))`
  Hai candidate này hoàn toàn bị bỏ rơi mà không được gửi đi mô phỏng hay đánh giá.

- **Bằng chứng từ Database & State (Evidence):**
  - Record trong bảng `runs`: `status = NEEDS_REVIEW`, `queue_remaining = 2`.
  - Record trong bảng `iterations`: `completed_at` được ghi nhận cùng thời điểm dừng, không có bước tiêu thụ tiếp theo.
  - Event log: Sau `STATE_RECONCILED` và `MEMORY_PERSISTED`, graph kết thúc mà không quay lại `static_validate` hay `browser_simulate` cho Candidate 2.

- **Expected Outcome (Kỳ vọng theo Spec):**
  Theo đặc tả Section 5.1, Section 6 & Section 11.2 (Expected Queue Sequence):
  Khi một candidate gặp lỗi chất lượng hoặc sự cố kết quả ngoại vi không xác định, hệ thống phải ghi nhận lỗi của candidate đó, cô lập sự cố (fault isolation), và **tiếp tục tiêu thụ candidate tiếp theo trong `candidate_queue`** cho đến khi queue rỗng hoặc đạt ngưỡng giới hạn ngân sách.

- **Suggest Solution (Giải pháp Nghiệp vụ):**
  - **Cơ chế Cô lập Lỗi Candidate (Candidate Fault Isolation):** Khi một candidate gặp lỗi ngoại vi không xác định hoặc lỗi mạng, hệ thống cần đánh dấu trạng thái lỗi riêng cho candidate đó (ví dụ: `RECONCILIATION_PENDING` hoặc `SKIPPED`), lưu vào nhật ký vết lỗi, sau đó lấy candidate tiếp theo từ queue ra xử lý thay vì cho dừng toàn bộ workflow của cả lượt chạy.

---

## 3. Tổng hợp Bảng Kiểm tra Đối chiếu Spec Kiến trúc (Spec Invariants Compliance)

| Tiêu chí Spec (Invariant) | Trạng thái | Bằng chứng / Ghi chú |
|---|---|---|
| **1. Lineage & Handoff Contract** | **ĐẠT (PASS)** | Dữ liệu `packet_id` -> `hypothesis_id` -> `card_hash` -> `plan_id` -> `candidate_id` truyền nhất quán qua tất cả các node. |
| **2. Multi-Intent Field Coverage** | **ĐẠT (PASS)** | Candidate 1 kết hợp thành công cả 2 intents bắt buộc (`analyst_estimates` + `sentiment_score`). |
| **3. Static CPU Validation Gate** | **ĐẠT (PASS)** | Đã lọc thành công cú pháp AST, loại bỏ 1 candidate vi phạm structural repeat. |
| **4. Historic Exclusion Dedupe** | **ĐẠT (PASS)** | Nạp thành công 239 biểu thức lịch sử từ DB để phòng ngừa lặp motif. |
| **5. Direct API Simulation Resilience** | **KHÔNG ĐẠT (FAIL)** | Xung đột giữa HTTP 429 retry và PENDING reservation check gây lỗi `SIMULATION_RESERVATION_REQUIRES_RECONCILIATION`. |
| **6. Candidate Queue Resilience** | **KHÔNG ĐẠT (FAIL)** | Lượt chạy dừng sớm khi Candidate 1 gặp lỗi, bỏ rơi 2 candidate còn lại trong queue. |
| **7. Research Novelty & Source Diversity** | **KHÔNG ĐẠT (FAIL)** | `research_agent` liên tục nạp lại 3 bài báo arXiv và 1 chỉ số FRED trùng lặp giữa nhiều runs. |
| **8. Catalog Field Resolution** | **CẦN CẢI THIỆN** | 18/20 trường gợi ý từ `research_manager` bị lỗi `unresolved_catalog_field` do lệch tên alias với catalog chính thức. |

---

## 4. Khuyến nghị và Kế hoạch Remediation Tiếp theo

1. **Remediation 1 (Ưu tiên cao nhất - Critical):** Sửa bộ thích ứng `BrainDirectApiAdapter` trong `direct_api.py`. Khi tiến trình worker đang trong vòng lặp retry (do HTTP 429 / Rate Limit), cho phép request HTTP gửi tiếp tới WorldQuant API mà không ghi đè bản ghi `PENDING` thành `UNKNOWN_EXTERNAL_RESULT`.
2. **Remediation 2 (Ưu tiên cao - Fault Isolation):** Cập nhật bộ điều hướng graph trong `autonomous.py` để khi một candidate gặp lỗi simulation, hệ thống lưu vết lỗi của candidate đó và tiếp tục tiêu thụ candidate tiếp theo từ `candidate_queue`.
3. **Remediation 3 (Ưu tiên trung bình - Research Novelty):** Bổ sung cơ chế xoay vòng truy vấn arXiv/FRED và lọc trùng lặp bài báo theo `seen_paper_ids` trong `research_agent.py` và `thematic_research.py`.
4. **Remediation 4 (Ưu tiên trung bình - Catalog Resolution):** Chuẩn hóa `research_manager` để chỉ sử dụng tên trường đã giải mã trực tiếp từ Data Catalog.

---
*Báo cáo được khởi tạo và xác nhận bởi Auditor Subagent.*
