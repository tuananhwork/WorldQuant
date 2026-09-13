# Báo Báo Audit Tổng Thể 2 Execution Traces Alpha Research (64df2f5e & e814c24d)

- **Trạng thái**: COMPLETED
- **Ngày cập nhật**: 2026-09-13
- **Tác giả**: Prime Agent (Root) & 4 Subagents (`audit-research`, `audit-hypothesis-fields`, `audit-expression`, `audit-evaluate-analyze`)
- **Execution Traces Audited**:
  1. `64df2f5eb231ae928e62607b0ff427fa` (Run ID: `run-31cb748f-f610-4cb1-b62e-cb4bfbf4793b`) - 20 candidates
  2. `e814c24d36283bc2c17466e4c9abcbcc` (Run ID: `run-cac8ffaa-5f5b-4614-ae57-9ad00a906e8d`) - 19 candidates
- **Tổng số candidates kiểm tra**: 39 candidate experiments

---

## 1. Tóm Tắt Kết Quả Kiểm Toán (Executive Summary)

Kiểm toán toàn diện giai đoạn End-to-End trên 39 candidates của 2 execution traces cho thấy **0 / 39 candidates (0%) đạt tiêu chuẩn WorldQuant Brain** (Sharpe >= 1.25, Fitness >= 1.00, Turnover <= 0.70, Sub-Universe Sharpe Pass, Concentrated Weight Pass).

Nguyên nhân cốt lõi khiến hệ thống sinh alpha kém hiệu quả không nằm ở hạ tầng mô phỏng mà do **3 nút thắt nghẽn và đứt gãy luồng truyền dữ liệu (Data Forwarding Disconnects)** giữa các node trong LangGraph:

1. **Đứt gãy Phản hồi Chẩn đoán (Diagnostic Feedback Disconnect - Critical)**: Node `evaluate` & `analyze` tạo ra khuyến nghị chẩn đoán chính xác (khuyên dùng `group_rank`, `group_neutralize` cho lỗi `CONCENTRATED_WEIGHT`), nhưng khi chuyển tiếp sang node `expression_agent` để biến đổi (mutation/jump), thông tin này bị bỏ qua. Hệ thống áp dụng các toán tử mutation ngẫu nhiên (`add`, `divide`, `max`), phá hủy các alpha có Sharpe cao (ví dụ: Candidate 10 Trace 1 có Returns +67.77%, Sharpe 0.76, Fitness 0.96 bị hỏng về Sharpe -0.25 sau mutation).
2. **Nút Thắt Lựa Chọn Trường Dữ Liệu (Field Selection Bottleneck)**: Thuật toán `FieldIntentMapper` bị kẹt ở bộ khóa điểm ưu tiên cố định, khiến **> 90% biểu thức của cả 2 traces chỉ xoay quanh 6 seed fields cố định** (`snt_social_value_fast_d1`, `cashflow_efficiency_rank_derivative`, `actual_eps_value_quarterly`, `adv20`, `anl4_fs_detail_estimates_basic_af_v4_nd_eps_high`, `historical_volatility_10`), hoàn toàn bỏ qua hơn 15,000 trường dữ liệu khác trong catalog.
3. **Đứt Gãy Ý Tưởng Lý Thuyết (Academic Research Disconnect)**: Bài báo học thuật chứa các mô hình toán học liên tục phức tạp (như Heston stochastic volatility) không thể biểu diễn bằng toán tử rời rạc của WorldQuant FASTEXPR, dẫn đến việc LLM văng ra các giả thuyết bị hallucinated (sao chép nguyên văn abstract) và rơi tự do về các công thức cơ bản nghèo nàn.

---

## 2. Báo Cáo Chi Tiết Theo Phân Công Subagents

### 2.1 Audit Phần Research (Subagent: `audit-research`)
- **Kết quả**:
  - Trace 1 sinh ra packet `eeb05266` kết hợp hiệu quả vốn ROIC và tin tức LLM sentiment.
  - Trace 2 sinh ra packet `dd26391b` sao chép nguyên văn abstract bài báo arXiv về Heston stochastic volatility CRRA portfolio choice.
- **Lỗi Schema & Database**: Cột `topic`, `content_hash`, `findings` trong bảng `research_packets` trên SQLite bị `None` do schema lưu `topic` dạng runtime GraphState, hash nằm ở `packet_hash`, và kết quả thực nghiệm lưu tách biệt ở `research_findings`.
- **Lookahead Bias & Leakage**: Không phát hiện rò rỉ dữ liệu hay lookahead bias (nguồn tài liệu tháng 8-9/2026 trước ngày run 13/09/2026, các tham số backtest được sanitized, platform delay=1 được bảo đảm).

### 2.2 Audit Phần Hypothesis & Lựa Chọn Trường Dữ Liệu (Subagent: `audit-hypothesis-fields`)
- **Kết quả**:
  - Mỗi trace tạo 4 giả thuyết (tổng 8 giả thuyết). Có 2 giả thuyết (`hyp-78878cafe2dad9489c775985` và `hyp-38bc5a7d64c6a6a81d8fd2f0`) bị biến dạng hoàn toàn do LLM copy-paste trực tiếp abstract bài báo arXiv mà không quy đổi thành cấu trúc giả thuyết kiểm chứng được.
  - Cột `idea` và `target_data_fields` bị `None` trong DB SQL do định nghĩa schema bảng `research_hypotheses` chỉ chọn lưu `title`, `statement`, `status`, `rationale`, `tags`.
  - **Sự lặp lại trường dữ liệu nghiêm trọng**: Do `FieldIntentMapper` sử dụng deterministic sort key cố định, hơn 90% biểu thức của cả 2 traces bị kẹt trong nhóm 6 seed fields cố định, không tạo ra sự đa dạng yếu tố (factor diversity).

### 2.3 Audit Phần Expression & FASTEXPR Formulation (Subagent: `audit-expression`)
- **Kết quả**:
  - Đánh giá toàn bộ 39 biểu thức candidate.
  - **Hai bẫy cấu trúc toán học chính**:
    1. *Raw Multiplicative Stacking (Tích nhân thô không chuẩn hóa)*: Cand 10 Trace 1 nhân 8 trường thô `multiply(multiply(...))`. Đạt Returns **+67.77%**, Sharpe **0.76**, Fitness **0.96**, nhưng vi phạm nghiêm trọng `CONCENTRATED_WEIGHT` (tỷ trọng 1 cổ phiếu chiếm 49.73%, Drawdown 362.18%).
    2. *Additive Noise Accumulation (Cộng dồn nhiễu)*: Liên tục cộng dồn các thuật ngữ `add(add(add(rank(...), rank(...)), ...))` làm loãng tín hiệu, khiến Sharpe suy giảm dần từ +0.57 xuống -0.41.
  - **Lỗi Mutation lệch hướng**: Khi Cand 10 đạt Sharpe 0.76 nhưng bị lỗi tỷ trọng, thay vì bọc `group_rank` hay `group_neutralize`, node mutation lại thêm `add`, `divide`, `max`, làm Sharpe sụp đổ về -0.25.

### 2.4 Audit Phần Evaluate & Analyze (Subagent: `audit-evaluate-analyze`)
- **Kết quả**:
  - Tỷ lệ vượt qua gờ duyệt: **0 / 39 Candidates (0%)**.
  - **Tần suất lý do bị từ chối (Rejection Reasons)**:
    - `LOW_SHARPE` / `THRESHOLD_FAILED:sharpe`: 38/38 (100%) - Mean Sharpe = +0.0195 (Hurdle >= 1.25)
    - `LOW_FITNESS` / `THRESHOLD_FAILED:fitness`: 38/38 (100%) - Mean Fitness = +0.0447 (Hurdle >= 1.00)
    - `LOW_SUB_UNIVERSE_SHARPE`: 14/38 (36.8%)
    - `CONCENTRATED_WEIGHT`: 7/38 (18.4%)
  - **Bẫy Cực trị Địa phương**: Hệ thống bị kẹt trong vòng lặp biến đổi công thức không hiệu quả, không thể tự phát hiện bẫy tích nhân thô hoặc cộng dồn nhiễu để bọc chuẩn hóa đúng cách.

---

## 3. Báo Cáo Audit Luồng End-to-End & Forwarding Dữ Liệu (Root Agent)

Phân tích luồng truyền state giữa các node (`research` -> `hypothesis` -> `planner` -> `expression` -> `simulation` -> `evaluate` -> `analyze` -> `research_decision` -> `persist_memory` -> `expression`):

```
[research_agent] ──(ResearchPacket)──> [hypothesis_agent] ──(HypothesisCard)──> [planner_agent]
                                                                                      │
                                                                           (FieldIntentMap)
                                                                                      ▼
[analyze] <──(DiagnosticReport)── [evaluate] <──(SimResult)── [browser_simulate] <── [expression_agent]
   │                                                                                  ▲
   └───────────── (Diagnostic Feedback & Directives Dropped/Ignored) ─────────────────┘
```

### Các Điểm Đứt Gãy Forwarding Chính:

1. **Forwarding đứt gãy giữa `analyze` -> `expression_agent` (Feedback Loop Failure)**:
   - Node `evaluate` & `analyze` xuất `diagnostic_feedback` có chứa khuyến nghị rõ ràng:
     - Với `CONCENTRATED_WEIGHT`: Khuyên dùng `group_rank`, `group_neutralize`, `quantile`, `winsorize`.
     - Với `LOW_FITNESS`: Khuyên dùng `ts_decay_linear`, `trade_when`.
   - Tuy nhiên, khi thông tin này được đính kèm vào state (`reflection_directives` & `diagnostic_culprits`) và gửi lại cho `_expression_agent` cho bước Mutation / Jump:
     - Prompt của `alpha_agent` / `AlphaGenerator` không ép buộc áp dụng các họ toán tử khuyến nghị này.
     - Kết quả: `_expression_agent` thực hiện mutation bằng cách lắp ghép ngẫu nhiên `add`, `divide`, `max`, bỏ qua hoàn toàn khuyến nghị bọc chuẩn hóa (`group_rank`).
     - **Bằng chứng cụ thể**: Trace 1 Candidate 10 (`multiply` 8 trường) đạt Returns +67.77%, Sharpe 0.76, Fitness 0.96. Chỉ cần bọc `group_rank` hoặc `group_neutralize` là đạt Alpha chuẩn. Nhưng mutation đã biến nó thành Cand 11 (`add`), Cand 12 (`divide`), Cand 13 (`max`), khiến Sharpe sụp đổ về -0.25.

2. **Forwarding đứt gãy giữa `hypothesis_agent` -> `field_intent_map`**:
   - Dữ liệu ý tưởng độc đáo từ giả thuyết không được quy đổi hiệu quả sang bộ Intent của catalog.
   - Algorithmic fallback trong `FieldIntentMapper` luôn trả về 6 seed fields giống hệt nhau cho mọi giả thuyết, làm mất khả năng khai phá 15,000+ trường trong catalog.

3. **Từ bỏ Candidate có Sharpe tiềm năng cao quá sớm**:
   - Trace 1 Candidate 8 (`cand-jump-261569ef-mut-1-2`) đạt Sharpe **+0.50**, Fitness **0.29**, Margin **10.9 bps**, Turnover **7.55%**.
   - Đây là biểu thức tiềm năng nhất trong toàn bộ 39 candidates. Nhưng hệ thống chỉ thử nghiệm 1 bước mutation với `max(...)` rồi lập tức từ bỏ candidate này để chuyển sang giả thuyết mới, thay vì tiếp tục tối ưu hóa tham số time-series decay (`ts_decay_linear`) trên Candidate 8 để đẩy Sharpe lên >= 1.25.

---

## 4. Khuyến Nghị Đề Xuất Sửa Lỗi Kiến Trúc (Remediation Plan)

1. **Sửa đứt gãy Diagnostic Feedback Loop trong `_expression_agent`**:
   - Ép buộc mutation/jump generator phải ưu tiên bọc toán tử theo khuyến nghị từ `diagnostic_feedback` (ví dụ: khi gặp `CONCENTRATED_WEIGHT`, bắt buộc bọc `group_rank` hoặc `group_neutralize` ở lớp ngoài cùng của AST).
2. **Khôi phục tính đa dạng trường dữ liệu (Field Selection Diversity)**:
   - Thêm cơ chế Field Rotation & Negative Filtering vào `FieldIntentMapper` để cấm tái sử dụng liên tục 6 seed fields trên các giả thuyết khác nhau.
3. **Cơ chế giữ chân Candidate Tiềm Năng (Promising Candidate Exploitation)**:
   - Khi một candidate đạt Sharpe >= 0.50 và Margin > 5 bps (như Cand 8 Trace 1), hệ thống cần ưu tiên giữ lại candidate này và thực hiện thêm 3-5 vòng micro-mutation (decay tuning, truncation tuning) trước khi chuyển sang giả thuyết mới.
4. **Chuẩn hóa AST Formatter (Operator Hygiene Enforcement)**:
   - Bắt buộc kiểm tra AST pre-flight: Ngăn chặn tuyệt đối việc nhân thô > 3 trường liên tiếp mà không qua toán tử rank/zscore (`multiply` stacking guard).
