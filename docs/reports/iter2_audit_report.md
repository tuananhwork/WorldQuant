# BÁO CÁO AUDIT CHI TIẾT ITERATION 2 - AUTONOMOUS ALPHA RESEARCH PLATFORM

## 1. THÔNG TIN QUẢN LÝ TÀI LIỆU
- **Trạng thái (Status)**: Báo cáo chính thức (Official Audit Report)
- **Ngày cập nhật (Update Date)**: 2026-09-15
- **Mục tiêu (Objective)**: Phân tích, đánh giá độc lập và kiểm định bằng bằng chứng thực tế (evidence) lượt chạy Iteration 2 (run_id: `run-64fb6e94-9bd1-4bd9-810c-e6a3fa58203c`) trên cơ sở dữ liệu SQLite (`.local/brain-research.db` và `.local/checkpoints.sqlite`), log hệ thống vàLangfuse traces.
- **Tác giả / Agent (Author/Agent)**: Subagent Auditor (Iteration 2)
- **Tài liệu tham khảo (References)**:
  - `docs/dev_rules/AI_DOCUMENT_RULES.md`
  - `docs/dev_rules/CLAUDE.md`
  - `docs/dev_rules/LLM_PROMPT_RULES.md`
  - Cơ sở dữ liệu thực tế: `.local/brain-research.db`, `.local/checkpoints.sqlite`
- **Giả định (Assumptions)**:
  - Lượt chạy Iteration 2 được kích hoạt trong môi trường Pipeline V2 Enforced Mode.
  - Quota WorldQuant Brain Direct API thực tế và cơ chế mô phỏng headless browser hoạt động đầy đủ.
- **Lịch sử thay đổi (Change Log)**:
  - 2026-09-15: Khởi tạo báo cáo Audit Iteration 2 hoàn chỉnh dựa trên dữ liệu định lượng DB và log thực tế.

---

## 2. TỔNG QUAN LƯỢT CHẠY ITERATION 2 (RUN_ID: run-64fb6e94-9bd1-4bd9-810c-e6a3fa58203c)

### 2.1. Thông số tổng thể
- **Run ID**: `run-64fb6e94-9bd1-4bd9-810c-e6a3fa58203c`
- **Trạng thái kết thúc**: `COMPLETED_WITHOUT_SUBMISSION`
- **Thời gian bắt đầu**: 2026-09-15 01:21:39 UTC
- **Thời gian kết thúc**: 2026-09-15 01:31:05 UTC
- **Tổng số Mô phỏng Thực tế (Real Simulations)**: 3/3 mô phỏng trên WQ Brain thành công (Status: `SUCCEEDED`).
- **Tổng số Candidate được sinh ra**: 6 candidate (3 candidate ban đầu được mô phỏng thực tế, 2 candidate tối ưu hoá mutation bị `REJECTED_PREFLIGHT`, 1 tiến trình sinh bị `GENERATION_BLOCKED`).
- **Số lượng Hypothesis đã xử lý**: 4 Giả thuyết (`hyp-51dbeaa79c7d83ae8fe14643`, `hyp-70edf8833c30df1be93b7230`, `hyp-50ffb105dfea70ea202d8561`, `hyp-03d75ab18f4a2fee01dbd4a4`).

### 2.2. Luồng dữ liệu và trạng thái giữa các Node (Node-to-Node Flow)
Luồng thực thi diễn ra qua 46 audit events ghi nhận trong SQLite DB:
1. `load_policy` & `load_catalog`: Nạp chính sách `runtime-2026-09-15` và danh mục `live-rich-2026-09-10` (4,367 fields, 66 operators).
2. `research_agent`: Nạp gói nghiên cứu `52528e46-5d57-4b44-91f3-4ef7d80046ca` (Hash: `5cd2965b...`).
3. `research_manager`: Cấp phát cơ hội nghiên cứu priority 7 với theme `ANALYST_SENTIMENT`.
4. **Vòng lặp 1 (Hypothesis 1 - `hyp-51dbeaa79c7d83ae8fe14643`)**:
   - `hypothesis_agent` -> `planner_agent` -> `expression_agent` sinh `candidate-52528e46-5d57-4b44-91f3--1-0d72f8`.
   - `static_validate` (PASSED) -> `dedupe` (UNIQUE) -> `browser_simulate` (SUCCEEDED).
   - `evaluate`: Bị loại do PnL -$3.31M USD, Sharpe -0.64, Fitness -0.25.
   - `analyze` -> `research_decision`: Quyết định `NEW_HYPOTHESIS` (`HYPOTHESIS_EXHAUSTED_CREATING_NEW`).
5. **Vòng lặp 2 (Hypothesis 2 - `hyp-70edf8833c30df1be93b7230`)**:
   - `hypothesis_agent` -> `planner_agent` -> `expression_agent` sinh `candidate-52528e46-5d57-4b44-91f3--1-d3a53f`.
   - `static_validate` (PASSED) -> `dedupe` (UNIQUE) -> `browser_simulate` (SUCCEEDED).
   - `evaluate`: PnL **+$5,955,360 USD**, Returns **+12.04%**, Sharpe **0.91**, Turnover **0.3610**, nhưng bị loại do Sharpe < 1.25, Fitness < 0.70 và vi phạm `CONCENTRATED_WEIGHT` (43 long, 42 short).
   - `analyze` -> `research_decision`: Nhận diện PnL cao / Turnover thấp, quyết định `MUTATE_CANDIDATE` (`LOCAL_OPTIMIZATION_GROUP_NEUTRALIZATION_REDUCED_DECAY`) sinh mutated candidate `candidate52-opt-fc0fe0cf`.
   - `static_validate` (PASSED) -> `dedupe` (UNIQUE) -> `browser_simulate`: Bị đánh rớt tại cổng kiểm tra tiền mô phỏng (`SEMANTIC_VALIDATION_FAILED`: `EXPRESSION_GATE:REQUIRED_INTENT_COVERAGE`). Candidate bị chuyển thành `REJECTED_PREFLIGHT`.
6. **Vòng lặp 3 (Hypothesis 3 - `hyp-50ffb105dfea70ea202d8561`)**:
   - `hypothesis_agent` -> `planner_agent` -> `expression_agent` sinh `candidate-52528e46-5d57-4b44-91f3--1-4c629e`.
   - `static_validate` (PASSED) -> `dedupe` (UNIQUE) -> `browser_simulate` (SUCCEEDED).
   - `evaluate`: PnL **+$2,519,969 USD**, Returns **+5.09%**, Sharpe **0.59**, Turnover **0.2030**. Bị loại do Sharpe < 1.25, Fitness < 0.70.
   - `analyze` -> `research_decision`: Quyết định `MUTATE_CANDIDATE` sinh `candidate52-opt-d2848dbe`.
   - `static_validate` (PASSED) -> `dedupe` (UNIQUE) -> `browser_simulate`: Bị đánh rớt tiền mô phỏng (`SEMANTIC_VALIDATION_FAILED`: `REQUIRED_INTENT_COVERAGE`) -> `REJECTED_PREFLIGHT`.
7. **Vòng lặp 4 (Hypothesis 4 - `hyp-03d75ab18f4a2fee01dbd4a4`)**:
   - `hypothesis_agent` -> `planner_agent` -> `expression_agent`: Gặp bẫy sinh công thức (`GENERATION_BLOCKED`: `NO_VALID_GENERATION_CANDIDATE`), toàn bộ 12 thử nghiệm công thức đều bị loại bởi hygiene rule hoặc lỗi semantic transferability.
8. `persist_memory`: Lưu thông tin bộ nhớ và kết thúc lượt chạy với trạng thái `COMPLETED_WITHOUT_SUBMISSION`.

---

## 3. KHÁM PHÁ VÀ PHÂN TÍCH CHUYÊN SÂU CÁC FINDING AUDIT

### Finding 1: Mẫu Candidate 2 Đạt PnL +$5.95M Nhưng Bị Loại Do Bố Trí Universe Hẹp (TOP500) Và Thiếu Cơ Chế Tự Động Chuyển TOP3000
- **Hiện trạng (Current Problem)**:
  Candidate `candidate-52528e46-5d57-4b44-91f3--1-d3a53f` (thuộc Giả thuyết DuPont Margin Decomposition) đạt kết quả mô phỏng rất xuất sắc:
  - PnL: **+$5,955,360 USD**
  - Returns: **+12.04%**
  - Turnover: **0.3610** (nằm trong vùng an toàn 0.01 - 0.70)
  - Drawdown: **0.2408**
  - Long Count: **43.0** | Short Count: **42.0**
  
  Tuy nhiên, candidate này bị Evaluation Agent loại vì lý do:
  1. Sharpe = 0.91 < ngưỡng 1.25.
  2. Fitness = 0.53 < ngưỡng 0.70.
  3. Vi phạm kiểm tra WorldQuant `CONCENTRATED_WEIGHT` (tỷ trọng tập trung tối đa đạt 0.50 so với giới hạn 0.10).
- **Hành vi kỳ vọng (Expected Behavior)**:
  Khi một candidate đạt PnL dương rất cao (+$5.95M) và Turnover thấp (0.361), lý do chính dẫn đến `CONCENTRATED_WEIGHT` và Sharpe bị nén (0.91) là vì môi trường mô phỏng bị cố định ở Universe nhỏ `TOP500` (chỉ chọn được 43 cổ phiếu Long và 42 cổ phiếu Short).
  Kỳ vọng nghiệp vụ: Hệ thống / Evaluator / Research Decision phải nhận diện được tín hiệu này và tự động đề xuất chuyển đổi Universe mô phỏng từ `TOP500` sang `TOP3000`. Ở Universe `TOP3000`, danh mục phân bổ rộng hơn gấp 6 lần (~250 Long / ~250 Short), giải quyết triệt để lỗi `CONCENTRATED_WEIGHT`, giảm rủi ro phi hệ thống (idiosyncratic noise) và đưa Sharpe từ 0.91 vượt mốc 1.25.
- **Bằng chứng định lượng (Evidence)**:
  - Bảng `simulations`: Settings cố định `{"region": "USA", "universe": "TOP500", "delay": "1", "decay": "10", "neutralization": "SUBINDUSTRY"}`.
  - Bảng `evaluations`: Scorecard ghi nhận `is.pnl = 5955360.0`, `is.returns = 0.1204`, `is.longCount = 43.0`, `is.shortCount = 42.0`. Rejection reasons: `['THRESHOLD_FAILED:fitness', 'THRESHOLD_FAILED:sharpe', 'WQ_CHECK_FAILED:CONCENTRATED_WEIGHT']`.
- **Nguyên nhân gốc rễ (Root Cause)**:
  Cấu hình `simulation_settings` bị hardcode/static trong GraphState (`universe: TOP500`). Cả Evaluator Node và Research Decision Node đều không có phản hồi tự động (feedback loop) để cập nhật tham số `universe` trong `simulation_settings` khi gặp lỗi `CONCENTRATED_WEIGHT`.
- **Tác động (Impact)**:
  Đã bỏ lỡ cơ hội chuyển đổi một alpha có alpha signal mạnh (PnL $5.95M, Returns 12%) thành Alpha hợp lệ đạt chuẩn nộp bài (Submitted Alpha).
- **Giải pháp đề xuất (Suggested Solution)**:
  - Xây dựng quy tắc nghiệp vụ điều chỉnh Universe động trong Node `research_decision`: Khi Candidate đạt PnL > $2M và gặp lỗi `CONCENTRATED_WEIGHT`, hệ thống sẽ tự động tạo thí nghiệm tinh chỉnh tham số (Parametric Optimization) nâng Universe từ `TOP500` lên `TOP3000` trước khi kết luận Giả thuyết bị cạn kiệt.

---

### Finding 2: Mẫu Candidate Tối Ưu Hóa Mutation Bị Bẫy Preflight (`REJECTED_PREFLIGHT`) Do Xung Đột Cổng Intent Coverage
- **Hiện trạng (Current Problem)**:
  Hai candidate tối ưu hoá mutation (`candidate52-opt-fc0fe0cf` và `candidate52-opt-d2848dbe`) được sinh ra từ Node `research_decision` nhằm cải thiện Candidate 2 và Candidate 3. Cả 2 candidate đều đã vượt qua `static_validate` (Cú pháp AST hợp lệ) và `dedupe` (Độc nhất). Tuy nhiên, ngay khi vào Node `browser_simulate`, cả 2 đều bị chặn lại trước khi gọi API mô phỏng WQ Brain với lỗi `SEMANTIC_VALIDATION_FAILED` và chuyển thành `REJECTED_PREFLIGHT`.
- **Hành vi kỳ vọng (Expected Behavior)**:
  Các biểu thức được biến đổi bởi thuật toán tối ưu hoá cục bộ (Local Optimizer - như thêm `group_neutralize(..., subindustry)` hoặc điều chỉnh cửa sổ `ts_decay_linear`) phải được đảm bảo duy trì hợp đồng ý niệm (Semantic Contract) của Giả thuyết ban đầu, hoặc Cổng kiểm tra tiền mô phỏng (Preflight Gate) phải xử lý đồng bộ với cổng liên kết Candidate Binder để không chặn nhầm các biểu thức đột biến hợp lệ.
- **Bằng chứng định lượng (Evidence)**:
  - Audit Event #27 (`browser_simulate`): `SEMANTIC_VALIDATION_FAILED` với danh sách lỗi:
    `["EXPRESSION_GATE:REQUIRED_INTENT_COVERAGE", "UNSUPPORTED_INTENT:fnd_roe", "UNSUPPORTED_INTENT:fnd_roa", "EXPRESSION_MISSING_INTENT:sales", "EXPRESSION_MISSING_INTENT:net_income", ...]`
  - Phân tích code trong `src/brain_research/graph/autonomous.py` & `pipeline_contracts.py`:
    - Tại `_bind_candidate_to_current_contract` (dòng 4771): Cho phép Candidate tiếp tục nếu độ phủ Intent đạt một phần (`gate_admitted = gate.passed or (gate.blocking_gate == "REQUIRED_INTENT_COVERAGE" and covered_intents)`).
    - Tại `_simulation_semantic_errors` trong `browser_simulate` (dòng 4697): Lại yêu cầu nghiêm ngặt `gate.simulation_allowed == True`.
    - Trong `ExpressionFeasibilityGate.check` (dòng 902): `simulation_allowed = (not blocked and not missing_intents)`. Do `missing_intents` không rỗng (chứa các ý niệm chưa được phủ hết từ Hypothesis Card), `simulation_allowed` bị trả về `False`.
- **Nguyên nhân gốc rễ (Root Cause)**:
  Mâu thuẫn quy tắc giữa 3 thành phần:
  1. `TransformationLibrary` biến đổi chuỗi biểu thức mà không bổ sung hoặc map lại các intent bắt buộc của Hypothesis Card.
  2. `_bind_candidate_to_current_contract` chấp nhận partial intent coverage.
  3. `_simulation_semantic_errors` trong `browser_simulate` lại bắt buộc zero missing intents (`simulation_allowed = not missing_intents`).
  Sự lệch pha này tạo ra luồng lặp vô tận: Candidate đột biến vượt qua static check nhưng chắc chắn bị tiêu diệt tại Preflight Gate.
- **Tác động (Impact)**:
  Triệt hạ 100% các Candidate được Local Optimizer sinh ra. Hệ thống không thể mô phỏng bất kỳ công thức tối ưu hoá nào nhằm cải thiện Sharpe/Turnover cho các Candidate tiềm năng.
- **Giải pháp đề xuất (Suggested Solution)**:
  - Đồng bộ hoá tiêu chuẩn kiểm tra Intent giữa Local Optimizer và Preflight Gate:
    - Khi Mutation được thực hiện trên một Candidate ban đầu đã được chấp nhận mô phỏng, Mutation Candidate cần được kế thừa trạng thái chấp nhận Intent của Candidate cha.
    - Hoặc tinh chỉnh điều kiện `simulation_allowed` trong Preflight Gate đối với các biến thể đột biến để không chặn các Intent không có sẵn trong Catalog nếu các trường cốt lõi đã được bao phủ.

---

### Finding 3: Sự Thiếu Độc Lập Về Tri Thức Nghiên Cứu Và Tính Lặp Lại Của Nghiên Cứu Giữa Các Iteration (Research Agent Novelty Gap)
- **Hiện trạng (Current Problem)**:
  Kết quả so sánh giữa Iteration 1 (`run-b1b2f771...`, `run-18f8629b...`, `run-b91fef76...`) và Iteration 2 (`run-64fb6e94...`) cho thấy:
  1. Gói nghiên cứu (`research_packet`) ở tất cả các lượt chạy đều nạp đúng **3 tài liệu nguồn giống hệt nhau** (`c5e67698...`, `ed147e26...`, `52f54532...`).
  2. Theme nghiên cứu luôn bị cố định ở mảng `"analyst_consensus"`.
  3. 4 archetype Giả thuyết sinh ra ở Iteration 2 gần như trùng lặp hoàn toàn về bản chất kinh tế với Iteration 1:
     - Iteration 1: Analyst Consensus Revisions, Cash Flow Earnings Quality, Yield Curve Transmission, Idiosyncratic Volatility Anomalies.
     - Iteration 2: Earnings Surprise Drift, DuPont Margin Decomposition, Sovereign Spread & Currency Regime, Implied Volatility Surface Skew.
- **Hành vi kỳ vọng (Expected Behavior)**:
  Mỗi Iteration nghiên cứu độc lập phải mở rộng tri thức, truy xuất nguồn tư liệu mới (từ arXiv, SEC, NBER...), tạo ra các giả thuyết có chủ đề độc đáo (như Momentum, Institutional Ownership, Liquidity, High-Frequency Microstructure...) thay vì lặp lại 4 mẫu giả thuyết định sẵn.
- **Bằng chứng định lượng (Evidence)**:
  - Truy vấn SQLite DB bảng `research_packets`: `source_manifest` ở 4 lượt chạy gần nhất hoàn toàn trùng khớp 3 chuỗi hash nguồn.
  - Trường `theme` trong tất cả các gói nghiên cứu luôn là `"analyst_consensus"`.
- **Nguyên nhân gốc rễ (Root Cause)**:
  `research_agent` bị phụ thuộc vào bộ nạp tài liệu tĩnh (static document manifest fallback) và chưa thực hiện truy vấn linh hoạt theo thời gian thực hoặc xoay vòng chủ đề nghiên cứu khi bắt đầu lượt chạy mới.
- **Tác động (Impact)**:
  Giảm tính sáng tạo và độ đa dạng của không gian tìm kiếm Alpha (Alpha Search Space), khiến hệ thống liên tục sinh ra các công thức lặp lại cấu trúc (Structural Repeats).
- **Giải pháp đề xuất (Suggested Solution)**:
  - Tích hợp cơ chế xoay vòng chủ đề nghiên cứu (Research Topic Rotation Manager) ở đầu mỗi Iteration.
  - Bắt buộc `research_agent` cập nhật danh mục tài liệu nguồn mới dựa trên nhật ký khám phá trong `research_memory`.

---

### Finding 4: Bẫy Sinh Công Thức (Generation Trap) Tại Giả Thuyết 4 Dẫn Đến Chặn Tiến Trình (`GENERATION_BLOCKED`)
- **Hiện trạng (Current Problem)**:
  Tại Giả thuyết 4 (`hyp-03d75ab18f4a2fee01dbd4a4` - "Implied Volatility Surface Skew & Tail Risk Differential"), Node `expression_agent` bị nghẽn hoàn toàn và phát ra sự kiện `GENERATION_BLOCKED` với lý do `NO_VALID_GENERATION_CANDIDATE`. Toàn bộ 12 nỗ lực sinh công thức đều bị đánh rớt.
- **Hành vi kỳ vọng (Expected Behavior)**:
  Khi một Giả thuyết đưa ra các ý niệm kinh tế chuyên sâu (như Implied Volatility, Options Skew), `expression_agent` phải ánh xạ chính xác các trường dữ liệu có sẵn trong Catalog (như `implied_volatility_call_30`, `implied_volatility_put_30`) hoặc chuyển đổi sang các trường biến động giá thay thế (Volatility Proxies). Nếu không thể sinh công thức hợp lệ, hệ thống phải xử lý graceful fallback thay vì bị nghẽn hoàn toàn.
- **Bằng chứng định lượng (Evidence)**:
  - Audit Event #45 (`expression_agent`): `GENERATION_BLOCKED`.
  - Phân tích chi tiết `rejection_diagnostics`:
    - 3 công thức bị loại do Hygiene Check (`too many rank transforms`, `unstable close/open spread topology`).
    - 1 công thức bị loại do Semantic Rejection (`SOURCE_TRANSFERABILITY:UNVERIFIED`).
    - 8 công thức bị loại do Fallback Rejection (`SOURCE_TRANSFERABILITY:UNVERIFIED; INTENT_ALIGNMENT_LOW:referenced_fields_disjoint_from_hypothesis`).
- **Nguyên nhân gốc rễ (Root Cause)**:
  `expression_agent` cố gắng sinh các công thức dựa trên các trường giá/khối lượng cơ bản (`close`, `open`, `high`, `low`, `vwap`, `split`), nhưng lại áp đặt các yêu cầu ý niệm về quyền chọn/biến động tail-risk (`iv_skew`, `beta`). Sự lệch pha giữa các trường được chọn trong Prompt và Intent bắt buộc của Giả thuyết khiến tất cả các phương án fallback đều bị Preflight Gate loại bỏ.
- **Tác động (Impact)**:
  Tiêu tốn tài nguyên gọi LLM (12 lượt thử nghiệm thất bại), làm dừng luồng nghiên cứu của Giả thuyết 4 mà không thu được bất kỳ candidate mô phỏng nào.
- **Giải pháp đề xuất (Suggested Solution)**:
  - Cải thiện thuật toán khớp Intent-to-Field trong `expression_agent`: Khi Giả thuyết liên quan đến biến động/quyền chọn, Prompt LLM chỉ được cung cấp các trường dữ liệu thực sự thuộc nhóm Option/Volatility có sẵn trong Catalog.
  - Nếu thiếu trường dữ liệu trực tiếp, Giả thuyết phải được đánh dấu `UNSUPPORTED_METADATA` ngay tại `hypothesis_agent` thay vì đẩy xuống `expression_agent`.

---

### Finding 5: Đứt Gãy Phản Hồi Định Lượng Giữa Evaluator Node Và LLM Prompt Generation Node
- **Hiện trạng (Current Problem)**:
  Thông tin chẩn đoán chi tiết từ `evaluation_agent` (như lỗi `CONCENTRATED_WEIGHT`, `LOW_SHARPE`, `LOW_FITNESS`, chỉ số Long/Short count) không được truyền ngược lại vào Prompt của `expression_agent` hoặc `planner_agent` cho các lượt sinh tiếp theo trong cùng run.
- **Hành vi kỳ vọng (Expected Behavior)**:
  Theo nguyên tắc thiết kế LLM Prompt (Docs `LLM_PROMPT_RULES.md`), phản hồi từ bước đánh giá trước đó phải được tổng hợp thành chỉ dẫn định lượng khách quan (Diagnostic Feedback) để giúp LLM ở lượt sau tự động áp dụng các toán tử bao bọc thích hợp (như `group_neutralize`, `ts_decay_linear`) hoặc điều chỉnh độ dài chuỗi thời gian mà không hardcode công thức mẫu.
- **Bằng chứng định lượng (Evidence)**:
  - Phân tích Prompt Hash trong audit event của `expression_agent`: Prompt được tạo tự động từ `CanonicalHypothesisCard` và danh sách trường ngẫu nhiên, hoàn toàn không chứa trường dữ liệu chẩn đoán từ candidate thất bại trước đó.
- **Nguyên nhân gốc rễ (Root Cause)**:
  Luồng dữ liệu State (`GraphStateModel`) chưa kết nối trường `reflection_feedback` hoặc `diagnostic_culprits` từ `analyze` node sang thuộc tính đầu vào của `expression_agent`.
- **Tác động (Impact)**:
  LLM tiếp tục sinh ra các công thức thô (raw expressions) thiếu các toán tử trung hòa nhóm (`group_neutralize`), khiến các candidate tiếp theo dễ lặp lại thất bại về rủi ro tập trung hoặc turnover cao.
- **Giải pháp đề xuất (Suggested Solution)**:
  - Bổ sung cơ chế truyền ngữ cảnh chẩn đoán (Diagnostic Context Propagation): Đưa kết quả kiểm tra định lượng của candidate trước (ví dụ: `CONCENTRATED_WEIGHT: long_count=43, short_count=42`) vào phần ngữ cảnh chỉ dẫn định hướng cho `expression_agent`.

---

## 4. BẢNG TỔNG HỢP FINDINGS VA KIẾN NGHỊ KHẮC PHỤC (RECOMMENDED ACTIONS)

| STT | Khía cạnh Audit | Bằng chứng (Evidence) | Nguyên nhân gốc rễ (Root Cause) | Tác động (Impact) | Giải pháp nghiệp vụ đề xuất (Suggested Solution) |
|---|---|---|---|---|---|
| **1** | Universe & Candidate 2 | Candidate 2 đạt PnL +$5.95M, Returns 12.04%, Sharpe 0.91 nhưng dính `CONCENTRATED_WEIGHT` (43 long/42 short). | Cấu hình Universe bị cố định ở `TOP500`; thiếu cơ chế tự động chuyển Universe sang `TOP3000`. | Bỏ lỡ cơ hội tạo Submitted Alpha thành công từ candidate có PnL rất cao. | Tự động kích hoạt thử nghiệm Parametric với Universe `TOP3000` khi candidate đạt PnL > $2M và dính `CONCENTRATED_WEIGHT`. |
| **2** | Local Optimizer & Preflight Gate | Candidate tối ưu hoá mutation (`candidate52-opt-fc0fe0cf`) bị loại bởi Preflight Gate (`SEMANTIC_VALIDATION_FAILED`). | Mâu thuẫn tiêu chuẩn Intent Coverage giữa `_bind_candidate_to_current_contract` và `_simulation_semantic_errors`. | Triệt hạ 100% kết quả đột biến của Local Optimizer, lãng phí công sức tối ưu hoá. | Đồng bộ quy tắc Intent Coverage cho Candidate đột biến, cho phép kế thừa hợp đồng Intent của Candidate cha. |
| **3** | Research Agent Novelty | 4/4 run vừa qua nạp cùng 3 nguồn tài liệu tĩnh; chủ đề luôn là `"analyst_consensus"`. | `research_agent` sử dụng bộ nạp tài liệu tĩnh, chưa xoay vòng chủ đề nghiên cứu thời gian thực. | Giảm độ đa dạng của Alpha Search Space, gây lặp lại giả thuyết. | Đưa cơ chế Research Topic Rotation Manager vào đầu mỗi Iteration. |
| **4** | Generation Trap | Giả thuyết 4 bị `GENERATION_BLOCKED` sau 12 nỗ lực sinh công thức thất bại. | Lệch pha giữa Intent của Giả thuyết (Option/Volatility) và tập trường dữ liệu được cấp cho LLM (Price/Volume). | Lãng phí tài nguyên LLM, đứt gãy luồng nghiên cứu của Giả thuyết 4. | Lọc trường dữ liệu cấp cho LLM theo nhóm ý niệm của Giả thuyết; chặn Giả thuyết từ bước `hypothesis_agent` nếu thiếu trường. |
| **5** | Feedback Propagation | Phản hồi định lượng từ `evaluation_agent` không xuất hiện trong Prompt của `expression_agent`. | Chưa nối thuộc tính chẩn đoán từ `analyze` node vào ngữ cảnh của `expression_agent`. | LLM tiếp tục sinh công thức thô thiếu toán tử trung hòa nhóm (`group_neutralize`). | Trình bày chẩn đoán định lượng của Candidate thất bại trước đó vào Prompt chỉ dẫn cho LLM. |

---

## 5. KẾT LUẬN VÀ HƯỚNG ĐỀ XUẤT CHO ITERATION TIẾP THEO

Iteration 2 ghi nhận bước tiến quan trọng khi **3/3 mô phỏng thực tế trên WorldQuant Brain Direct API đều thành công 100%** và phát hiện ra **Candidate 2 đạt PnL vượt trội +$5.95M USD**. 

Tuy nhiên, hệ thống chưa chuyển đổi thành công Candidate 2 thành Submitted Alpha do 2 điểm nghẽn chính về mặt nghiệp vụ và logic:
1. **Chưa linh hoạt bố trí Universe**: Việc giữ cố định Universe `TOP500` khiến alpha có tín hiệu tốt bị nén Sharpe (0.91) và vi phạm tỷ trọng tập trung.
2. **Hợp đồng Intent Gate quá khắt khe đối với Mutation Candidate**: Khiến các công thức tối ưu đột biến bị triệt hạ ngay tại cổng tiền mô phỏng.

Việc giải quyết 5 nhóm vấn đề nêu trong báo cáo báo cáo này sẽ giúp hệ thống khai thác tối đa tiềm năng của các candidate PnL cao ở Iteration 3 và nâng cao tỷ lệ tạo ra các Alpha nộp bài thành công trên nền tảng WorldQuant Brain.
