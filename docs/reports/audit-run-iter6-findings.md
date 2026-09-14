# Báo cáo Audit lượt chạy Iteration 6 (run-eb18a386-7398-484c-87f6-f3d7ee24b246)

- **Trạng thái:** ACTIVE — Audit Completed
- **Ngày cập nhật:** 2026-09-14
- **Mục tiêu:** Đánh giá toàn diện kết quả thực thi của lượt chạy Iteration 6 (`run-eb18a386-7398-484c-87f6-f3d7ee24b246`) và so sánh toàn bộ hệ thống với Specification tại `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`.
- **Nguồn tham chiếu:** Database `.local/brain-research.db` (các bảng `runs`, `candidates`, `simulations`, `evaluations`, `experiment_ledger`, `audit_events`, `research_packets`, `research_hypotheses`), log hệ thống, mã nguồn `src/brain_research/graph/autonomous.py`.
- **Assumption:** Mọi dữ liệu mô phỏng được ghi nhận với `execution_mode = REAL` đều phản hồi trực tiếp từ WorldQuant BRAIN API; adapter `direct_api` hoạt động chính xác.
- **Câu hỏi mở:** Cần cập nhật `allocation_contract` theo từng Giả thuyết trong `hypothesis_queue` hay cho phép `hypothesis_agent` tự động đồng bộ lại contract khi chuyển nhóm danh mục (category/theme)?
- **Người/agent tạo:** Subagent Auditor (Iteration 6)
- **Lịch sử thay đổi:**
  - 2026-09-14: Tạo báo cáo audit chính thức cho Iteration 6.

---

## I. TỔNG QUAN LƯỢT CHẠY (RUN OVERVIEW)

Lượt chạy **Iteration 6** (`run_id: run-eb18a386-7398-484c-87f6-f3d7ee24b246`) được khởi tạo ngày 2026-09-14T19:22:39Z với cấu hình `policy_version: runtime-2026-09-14`. Lượt chạy trải qua **28 audit events** và thực hiện mô phỏng **2 Alpha Candidates THẬT** trên WorldQuant BRAIN API Direct API trước khi bị chặn ở trạng thái `BLOCKED` tại Candidate 3.

### Bảng tóm tắt kết quả các Candidates:

| Candidate ID | Công thức Alpha | Mode | External Alpha ID | PnL ($) | Sharpe | Turnover | Returns | Fitness | Trạng thái Evaluation |
|---|---|---|---|---|---|---|---|---|---|
| **Candidate 1** (`...--1-281db7`) | `subtract(rank(ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_currency,5)),rank(ts_zscore(snt_buzz_bfl,20)))` | `REAL` | `1Yx8X75Q` | -$1,502,217 | -1.02 | 0.4699 | -3.04% | -0.26 | **REJECTED** (Low Sharpe & Fitness) |
| **Candidate 2** (`...-mut-1-1`) | `subtract(rank(ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number,5)),rank(ts_zscore(scl12_sentiment,20)))` | `REAL` | `rK5qO5lE` | **+$596,012** | **+0.45** | 0.7276 | **+1.20%** | +0.06 | **REJECTED** (High Turnover 0.7276 > 0.70) |
| **Candidate 3** (`...--1-73f32b`) | `ts_decay_linear(zscore(add(divide(operating_income,add(sales,abs(working_capital))),divide(min_net_income_guidance,ebitda))),20)` | `N/A` | N/A | N/A | N/A | N/A | N/A | N/A | **BLOCKED** (`ALLOCATION_CONTRACT_BLOCKED`) |

---

## II. ĐIỂM SÁNG VÀ REMEDIATION THÀNH CÔNG

### 1. Thực trạng phát hiện (Current Problem / Achievement)
- **Mô phỏng THẬT thành công trên WorldQuant BRAIN API:** Cả Candidate 1 và Candidate 2 đều được gửi và mô phỏng trực tiếp thông qua WorldQuant BRAIN Direct API (`execution_mode: REAL`), trả về kết quả định lượng authoritative có Alpha ID chính thức trên hệ thống WQ Brain:
  - Candidate 1 tạo Alpha ID `1Yx8X75Q` (External ID: `1onlV9aDR56U8PccDkPfMWE`).
  - Candidate 2 tạo Alpha ID `rK5qO5lE` (External ID: `3trKEq6GA4VU91VydAcMQ0I`).
- **Đột phá vượt bậc về PnL và Sharpe tại Candidate 2 (Mutation):**
  - Công thức đột biến (Mutation 1): `subtract(rank(ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number,5)),rank(ts_zscore(scl12_sentiment,20)))`.
  - **PnL lật từ âm sang DƯƠNG mạnh mẽ:** Từ -$1,502,217 (Candidate 1) lên **+$596,012** (Candidate 2).
  - **Sharpe Ratio bứt phá +1.47 điểm:** Từ -1.02 nâng lên **+0.45**.
  - **Returns đạt dương:** +1.2% (tương đương +0.012), Drawdown giảm xuống chỉ còn 3.03% (0.0303).
  - **Minh chứng cho cơ chế Reflection & Diagnostic Attribution:** Hệ thống phản hồi chính xác diagnostic culprits (`anl4_fs_detail_estimates_basic_af_v4_nd_currency` và `snt_buzz_bfl`), thay thế thành công sang trường dữ liệu EPS chuyên sâu (`anl4_fs_detail_estimates_basic_af_v4_nd_eps_number`) và tín hiệu Sentiment chất lượng hơn (`scl12_sentiment`), chứng minh năng lực cải tiến tự động của hệ thống.

### 2. Kỳ vọng hệ thống (Expected Behavior)
- Hệ thống nghiên cứu tự động phải ghi nhận thông tin phản hồi định lượng từ các lượt mô phỏng trước, phân tích điểm yếu và sinh công thức tiến hóa (Mutation) có khả năng đảo chiều PnL và nâng cao chỉ số Sharpe vượt bậc.

### 3. Đánh giá và Đề xuất (Suggested Solution)
- **Đánh giá:** Đây là minh chứng rõ ràng cho thấy luồng feedback loop (Analyze -> Directives -> Mutation) của hệ thống đã hoạt động cực kỳ hiệu quả về mặt tư duy kinh doanh và chọn lọc chỉ số.
- **Đề xuất:** Tiếp tục phát huy cơ chế thay thế proxy intent và truy vết lineage để bảo toàn các đột phá PnL trong các dòng họ Alpha tiềm năng.

---

## III. ROOT CAUSE CHÍNH KHIẾN RUN BỊ BLOCKED TẠI CANDIDATE 3

### 1. Thực trạng phát hiện (Current Problem)
- Tại Candidate 3, lượt chạy bị chặn đứng ở trạng thái `BLOCKED` ngay trước khi thực thi mô phỏng tại node `browser_simulate`. Event log ghi nhận `ALLOCATION_CONTRACT_BLOCKED` với các lý do:
  - `ALLOCATION_CONTRACT_CARD_CATEGORIES_MISSING:analyst,news`
  - `ALLOCATION_CONTRACT_HYPOTHESIS_KEYWORDS_MISSING:consensus,earnings_drift,estimate,recommendation,revision,target_price`
  - `ALLOCATION_CONTRACT_PACKET_KEYWORDS_MISSING:consensus,earnings_drift,estimate,recommendation,revision,target_price`

### 2. Phân tích nguyên nhân gốc rễ (Root Cause Analysis with Evidence)
- **Chuỗi sự kiện thực tế trong DB (`audit_events` & `experiment_ledger`):**
  1. Đầu lượt chạy (Event 3 - `research_manager`), hệ thống cấp phát một `allocation_contract` ban đầu gắn liền với chủ đề `selected_theme: ANALYST_SENTIMENT`, quy định `target_categories: ["Analyst", "News"]` và `target_keywords: ["consensus", "earnings_drift", "estimate", "recommendation", "revision", "target_price"]`.
  2. Sau khi Candidate 2 bị từ chối do Turnover (0.7276 > 0.70) và các đột biến mutation thất bại, node `research_decision` đưa ra quyết định `NEW_HYPOTHESIS` (Event 20: `HYPOTHESIS_EXHAUSTED_CREATING_NEW`).
  3. Node `hypothesis_agent` (Event 21) rút Giả thuyết tiếp theo từ `hypothesis_queue`: *"DuPont Margin Decomposition & Operating Efficiency Vector"* (`hypothesis_id: hyp-ad3952ec883130100169cc7d`).
  4. Giả thuyết mới này thuộc nhóm chủ đề Fundamental/Quality, nên Giả thuyết Card (`hypothesis_card`) sinh ra chứa `target_categories: ["Fundamental", "Financial"]` và từ khóa về hiệu quả vận hành (`roic`, `margin`, `turnover`).
  5. Tuy nhiên, đối tượng `allocation_contract` nằm trong `GraphStateModel` vẫn giữ nguyên bản hợp đồng thô ban đầu của chủ đề `ANALYST_SENTIMENT` (không được cập nhật hay tái cấp phát theo Giả thuyết mới).
  6. Khi Candidate 3 chuyển qua node `browser_simulate`, hàm `_allocation_contract_mismatches(current)` thực hiện đối chiếu `allocation_contract` cũ (yêu cầu danh mục `analyst, news`) với `hypothesis_card` mới (chứa `fundamental, financial`).
  7. Do có sự lệch pha giữa Hợp đồng phân bổ cũ và Giả thuyết mới, hệ thống phát hiện thiếu danh mục `analyst, news` và từ khóa `consensus,...`, dẫn đến phát hành sự kiện `ALLOCATION_CONTRACT_BLOCKED` và đổi trạng thái run thành `BLOCKED`!

### 3. Kỳ vọng hệ thống (Expected Behavior theo Spec)
- Theo Mục 4.2 và Mục 6 của Spec (`expected-autonomous-alpha-flow-after-remediation.md`): Khi `hypothesis_agent` rút một Giả thuyết rảnh rỗi từ `hypothesis_queue` thuộc một phân vùng/chủ đề kinh tế khác, `allocation_contract` trong state phải được tự động cập nhật hoặc làm mới tương ứng với chủ đề/danh mục của Giả thuyết mới. Một sự thất bại về mặt chất lượng candidate không được làm dừng toàn bộ run ở trạng thái `BLOCKED` nếu hệ thống vẫn còn đường phục hồi an toàn trong `hypothesis_queue`.

### 4. Đề xuất giải pháp (Suggested Solution - Logic Nghiệp vụ)
- **Nghiệp vụ:** Bổ sung cơ chế tự động tái đồng bộ (Re-alignment / Materialization) cho `allocation_contract` trong State mỗi khi hệ thống chuyển đổi Giả thuyết mới từ `hypothesis_queue`. Khi một Giả thuyết thuộc nhóm chủ đề mới được kích hoạt, hợp đồng phân bổ của lượt chạy phải được cập nhật các danh mục (`target_categories`) và từ khóa (`target_keywords`) tương ứng với Giả thuyết đó trước khi chuyển sang các node lập kế hoạch và mô phỏng.

---

## IV. HẠN CHẾ VỀ TURNOVER MUTATION

### 1. Thực trạng phát hiện (Current Problem)
- Candidate 2 đạt PnL **+$596,012** và Sharpe **+0.45**, tuy nhiên chỉ số Turnover đạt **0.7276**, vượt nhẹ ngưỡng giới hạn Policy là **0.70**.
- Đánh giá Evaluation ghi nhận lỗi `HIGH_TURNOVER` và đưa ra khuyến nghị rõ ràng: *"Applying temporal decay smoothing (ts_decay_linear) or ts_mean over rolling lookback windows reduces high-frequency rebalancing and transaction drag."*
- Tuy nhiên, tại node `research_decision` (Event 19 - `MUTATION_EMPTY`), hệ thống kết luận `MUTATION_PRODUCED_NO_CANDIDATE` sau khi 3 đột biến sinh ra bị từ chối/rỗng, khiến Candidate 2 bị bỏ dở mà không áp dụng được toán tử làm mượt turnover chuyên dụng.

### 2. Phân tích nguyên nhân gốc rễ (Root Cause Analysis)
- Cơ chế sinh Mutation hiện tại tập trung chủ yếu vào việc thay thế các trường dữ liệu bị chỉ định lỗi (Field Replacement: `anl4... -> sales_estimate_count_2`), nhưng thiếu quy trình chủ động bọc (wrap) các toán tử làm mượt chuỗi thời gian như `ts_decay_linear(..., 5)`, `group_rank` hoặc `ts_mean` xung quanh toàn bộ biểu thức khi vi phạm duy nhất là `HIGH_TURNOVER`.
- Do đó, một Alpha có hiệu năng PnL rất tốt (+$596k) đã bị loại bỏ đáng tiếc thay vì được đưa qua bước tối ưu hóa Turnover (Turnover Reduction Pass).

### 3. Kỳ vọng hệ thống (Expected Behavior theo Spec)
- Theo Mục 5.1 của Spec: Khi một Candidate tiệm cận điểm đạt (Near-pass) hoặc có PnL/Sharpe cải thiện rõ rệt nhưng vi phạm Turnover, hệ thống Tiến hóa (Mutation) phải kích hoạt các mẫu tối ưu hóa chuyên biệt (`NEUTRALIZATION` & `SMOOTHING`) nhằm giảm tần suất giao dịch mà vẫn giữ được tính tín hiệu của Alpha.

### 4. Đề xuất giải pháp (Suggested Solution - Logic Nghiệp vụ)
- **Nghiệp vụ:** Xây dựng quy trình Mutation chuyên biệt cho lỗi `HIGH_TURNOVER`:
  - Khi Candidate có Sharpe/PnL dương nhưng vi phạm Turnover < 15%, ưu tiên tự động áp dụng các toán tử giảm Turnover (`ts_decay_linear` với cửa sổ 5-10 ngày, hoặc `ts_mean`) bọc lấy biểu thức hiện tại thay vì thay thế trường dữ liệu.
  - Cho phép Candidate được tối ưu hóa chỉ số Turnover tiếp tục đi vào mô phỏng trước khi kết luận Giả thuyết bị cạn kiệt (`HYPOTHESIS_EXHAUSTED`).

---

## V. ĐÁNH GIÁ ĐẶC BIỆT VỀ RESEARCH AGENT

### 1. Đánh giá tính mới, nguồn tin và từ khóa trích xuất (Novelty & Sources)
- **Nguồn tin nạp vào (Source Manifest):** Nạp thành công 3 nguồn thông tin uy tín và cập nhật:
  1. *Academic Quantitative Research (arXiv):* Nạp 3 bài báo nghiên cứu mới nhất tháng 6, 7, 8/2026 về giao dịch cổ phiếu vốn hóa nhỏ dựa trên tin tức LLM, phân tích dữ liệu lượng tử TDA kết hợp FinBERT sentiment, và mô hình suy diễn lợi nhuận phi tuyến tính.
  2. *Official Macro Data (FRED):* Chỉ số niềm tin tiêu dùng Michigan (UMCSENT = 55.2 tính đến 2026-07-01).
  3. *Quantpedia RSS Feed:* Bài viết tháng 9/2026 về tín hiệu từ LLM crowd và phân tán hiệu năng chiến lược.
- **Tính mới (Novelty):** Đạt chuẩn cao, trích xuất được các phát biểu kinh tế và thông tin thời sự mới nhất.

### 2. Vấn đề lệch pha Từ khóa và Danh mục (Keyword & Category Disconnect)
- **Thực trạng:**
  - `research_agent` tạo Research Packet (`packet_id: b14733de-4d0c-4989-91b6-6810ea895c3f`) với `target_categories = ["Price Volume", "Technical"]` và `target_field_keywords = ["volume", "volatility", "risk", "earnings", "sentiment", "microstructure"]`.
  - `research_manager` sau đó cấp phát `selected_theme: ANALYST_SENTIMENT` với danh mục `["Analyst", "News"]` và từ khóa `["revision", "estimate", "consensus", ...]`.
  - `hypothesis_agent` sinh ra tổng cộng 7 Giả thuyết (1 Active + 6 trong `hypothesis_queue`). Các giả thuyết này bao phủ rộng từ Analyst Consensus đến DuPont Margin Decomposition (Quality).
- **Nguyên nhân & Tác động:**
  - Danh mục và từ khóa được cố định ở mức Packet thô, trong khi Phễu Đa Giả Thuyết (`hypothesis_queue`) mở rộng ra nhiều góc nhìn kinh tế khác nhau (Fundamental, Momentum, Quality).
  - Sự thiếu linh hoạt trong việc ánh xạ từ khóa giữa Packet -> Manager -> Hypothesis Queue là nguồn gốc gián tiếp gây ra lỗi lệch pha Hợp đồng phân bổ (`allocation_contract`) nêu tại Mục III.

### 3. Đề xuất giải pháp (Suggested Solution - Logic Nghiệp vụ)
- **Nghiệp vụ:** `research_agent` cần trích xuất tập danh mục và từ khóa đa dạng hơn bao phủ toàn bộ các góc nhìn tài chính (Sentiment, Quality, Valuation, Macro), đồng thời cho phép từng Giả thuyết trong `hypothesis_queue` mang theo tập danh mục/từ khóa mục tiêu riêng biệt của nó.

---

## VI. BẢNG TỔNG HỢP FINDINGS VÀ ĐỀ XUẤT HÀNH ĐỘNG

| Mã Finding | Nhóm vấn đề | Tóm tắt sự cố | Tác động (Impact) | Đề xuất khắc phục (Business Logic) |
|---|---|---|---|---|
| **FINDING-01** | Allocation Contract / Hypothesis Queue | `allocation_contract` không cập nhật khi rút Giả thuyết DuPont từ `hypothesis_queue`. | Lượt chạy bị `BLOCKED` vô lý tại Candidate 3 do vi phạm danh mục/từ khóa hợp đồng cũ. | Tự động đồng bộ/cập nhật `allocation_contract` theo Giả thuyết mới mỗi khi pop item từ `hypothesis_queue`. |
| **FINDING-02** | Mutation / Turnover Smoothing | Candidate 2 có PnL +$596k, Sharpe 0.45 nhưng bị hủy do Turnover 0.7276 vượt ngưỡng 0.70. | Bỏ lỡ cơ hội biến Candidate PnL dương thành Alpha đạt chuẩn (Passed Alpha). | Thêm chiến lược Mutation ưu tiên bọc toán tử làm mượt (`ts_decay_linear`, `ts_mean`) khi lỗi duy nhất là `HIGH_TURNOVER`. |
| **FINDING-03** | Research Alignment | Lệch pha danh mục/từ khóa giữa Research Packet thô và các Giả thuyết đa dạng trong `hypothesis_queue`. | Tạo ra các ràng buộc từ khóa không tương thích giữa các bước trong Graph. | Cho phép Giả thuyết Card lưu trữ danh mục/từ khóa độc lập và cập nhật hợp đồng phân bổ tương ứng. |

---

## VII. KẾT LUẬN AUDIT

Lượt chạy **Iteration 6** đã đạt được **thành tựu quan trọng nhất**: Mô phỏng thành công các Alpha THẬT trên sàn WorldQuant BRAIN API và chứng minh được năng lực tự nâng cao PnL từ **-$1.5M lên +$596k** (Sharpe nhảy +1.47 điểm) thông qua cơ chế phản hồi định lượng (Diagnostic Feedback & Mutation).

tuy nhiên, lượt chạy chưa thể hoàn tất trọn vẹn do **nguyên nhân kỹ thuật về quản lý hợp đồng phân bổ (`allocation_contract`) khi chuyển giao Giả thuyết trong `hypothesis_queue`**, dẫn đến việc run bị `BLOCKED` tại Candidate 3. Việc khắc phục 2 điểm nghẽn nghiệp vụ chính (tự động re-align `allocation_contract` và bổ sung bọc toán tử làm mượt Turnover) sẽ giúp hệ thống vận hành tự chủ hoàn hảo trong các Iteration tiếp theo.
