# BÁO CÁO AUDIT NGỮ NGHĨA CONTEXT VÀ ĐỘ BỀN THÔNG TIN TRACE 140d9acfd8bea408a59c77096fa83d8f

**Trace ID**: `140d9acfd8bea408a59c77096fa83d8f`  
**Run ID**: `run-5e081ac8-0a86-41e9-adff-59a355b4a8a2`  
**Thời gian backtest**: `2026-10-14T15:22:58Z` - `2026-10-14T16:23:47Z` (~61 phút)  
**Quy mô Trace**: 186 observations (37 cuộc gọi LLM generation, 22 mô phỏng WQB, 3 vòng tối ưu hóa Optimizer, 2 bài kiểm tra Robustness)  
**Phạm vi mục tiêu**: Universe `TOP3000`, Region `USA`, Delay `1`.

---

## 1. TỔNG QUAN PHÁT HIỆN HỆ THỐNG

Cuộc kiểm toán chuyên sâu toàn bộ 186 quan sát trong trace `140d9acf` cho thấy hệ sinh alpha hoạt động **kém hiệu quả và bị lãng phí tài nguyên nghiêm trọng** do **6 điểm gãy logic mang tính cấu trúc**. 

Hệ thống đã trải qua một hành trình kỳ lạ:
- Ban đầu đặt mục tiêu nghiên cứu **Option Implied Volatility Skew kết hợp Fundamental Accruals**.
- Dữ liệu Option Skew bị thiếu hụt nghiêm trọng (data sparsity) trong universe `TOP3000`, khiến hàng loạt alpha thất bại và universe sụp đổ.
- Hệ thống phản tư, "cách ly" (quarantine) toàn bộ trường Option Skew và chuyển hướng 100% sang **Operating Cash Flow Yield kết hợp Khối lượng giao dịch (ADV20)**.
- Quá trình Optimizer tinh chỉnh thành công một Alpha đạt chuẩn sản xuất xuất sắc: **Sharpe 1.35, Fitness 1.10, Turnover 12.65%, PnL > $3.5M**, vượt qua 2 bài test Robustness (Sharpe 1.34 & 1.36).
- Nhưng ngay tại đích đến, alpha bị chặn nộp (`submit_preflight`: `POLICY_DISABLED`). Hệ thống không dừng lại mà tiếp tục mở Iteration 3.
- Tại Iteration 3, do **lỗi lập trình triệt tiêu ký ức (Memory Amnesia Bug)**, node khởi tạo ý tưởng hoàn toàn không biết gì về các thất bại và thành công trước đó, tiếp tục quay lại đề xuất... **Option Implied Volatility Skew**, rơi vào vòng lặp mất trí vô tận!

---

## 2. BẢN ĐỒ TIẾN HÓA & CÁC ĐIỂM GÃY LOGIC (THE FRACTURE TIMELINE)

```
[Iteration 1]
LLMResearchIdea (de0711f9) ──> [Accruals vs Option Skew 30d] (Mù ký ức: không nhận được 7 falsified findings)
       │
ResearchHypothesisBatch (327e32bf) ──> Xung đột ngữ nghĩa: Bị ép làm Skew nhưng Memory cấm Skew
       │
DataCartographer (e7908c4e) ──> Map trường: implied_volatility_mean_skew_30, vwap, income, actual_cashflow...
       │
Simulations (4x failed) ──> Data Sparsity: Coverage tụt từ 3000 xuống ~680 cổ phiếu! Sharpe âm (-0.51).
       │                   Duy nhất 1 alpha cashflow_op / cap tình cờ sống sót (Sharpe 0.55).
       │
Strategist (6d80466d, ff94a20cf2) ──> QUARANTINE toàn bộ Option Skew! Bỏ rơi giả thuyết ban đầu.
                                      Roll back về anchor: cashflow_op / cap (candidate-pkt-d2037890).
       │
[Iteration 2]
LLMResearchIdea (ec411119) ──> LẶP LẠI SAI LẦM: Tiếp tục đề xuất Option Skew 90d (do vẫn Mù ký ức)!
       │
DataCartographer (b0f81f9f) ──> Lại map: implied_volatility_mean_skew_90, forward_price_90...
       │
Simulations (failed) ──> Sharpe 0.34, Fitness 0.07, Turnover 30.95% (Coverage lại tụt).
       │
Strategist (e7fdfecb, 7a1e38c4) ──> LẠI PHẢI QUARANTINE 90-day Skew! Lại Roll back về cashflow_op / cap!
       │
Refinement & Optimizer (Step 1 -> 3) ──> [ĐỨT GÃY NGỮ NGHĨA TOÀN PHẦN]
       │                                 Prompt: Giả thuyết về Option Skew 90d
       │                                 Biểu thức: cashflow_op / cap * adv20 (Không có skew!)
       │                                 Vướng 9 lần Syntax Repair (AST depth > 10, magic weights).
       │
Candidate s3v4 Thành công rực rỡ! ──> Sharpe 1.35, Fitness 1.10, Robustness PASSED (1.34 & 1.36)!
       │
Submit Preflight (64ab8f08) ──> [ĐIỂM GÃY TỬ HUYỆT]: POLICY_DISABLED (autonomous_submit_enabled: false)
       │                        Alpha bị hoãn nộp, hệ thống mở Iteration 3.
       │
[Iteration 3]
LLMResearchIdea (062a85a6) ──> VÒNG LẶP MẤT TRÍ: Lại đề xuất Option Implied Tail Skew lần thứ 3!
```

---

## 3. CHI TIẾT 6 ĐIỂM GÃY LOGIC & ĐỘ BỀN THÔNG TIN

### Điểm gãy 1: Lỗi lập trình triệt tiêu Ký ức Nghiên cứu (Complete Memory Amnesia Bug)
- **Vị trí mã nguồn**: `src/brain_research/application/research_synthesis.py:65-105` trong hàm `compact_research_memory_summary(memory)`.
- **Cơ chế lỗi kỹ thuật**:
  ```python
  def compact_research_memory_summary(memory: Any | None, ...):
      if memory is None: return {}
      hypotheses = getattr(memory, "hypotheses", []) or []
      findings = getattr(memory, "findings", []) or []
  ```
  Trong LangGraph workflow (`src/brain_research/graph/nodes/research_nodes.py:65`), biến `memory` truyền vào là một Python dictionary (`mem_dict` được load từ SQLite database).
  Trên đối tượng `dict`, `getattr(dict, "hypotheses", [])` **luôn luôn trả về giá trị mặc định `[]`** vì dictionary không lưu trữ thuộc tính mà lưu key-value!
  Đồng thời, điều kiện kiểm tra kiểu trong `src/brain_research/agents/research_agent.py:354`:
  ```python
  mem_obj = memory if isinstance(memory, ResearchMemory) else ...
  ```
  Khi `memory` là `dict`, `isinstance(dict, ResearchMemory)` trả về `False`, khiến `mem_obj = None`. Kéo theo `effective_exps = None`, làm cho toàn bộ phần `PRIOR RESEARCH EXECUTIVE SUMMARY` và `PRIOR PERFORMANCE SIGNALS` biến mất khỏi User Prompt của `LLMResearchIdea`!
- **Chứng cứ trong Trace**:
  Cả 3 lần gọi `LLMResearchIdea` (`de0711f9`, `ec411119`, `062a85a6`) đều có User Prompt dài đúng **906 ký tự**, hoàn toàn rỗng ký ức:
  - Iteration 1 (15:23): Đề xuất Option Skew 30d.
  - Iteration 2 (15:44): Đề xuất Option Skew 90d.
  - Iteration 3 (16:23): Lại tiếp tục đề xuất Option Implied Tail Skew.
  Mặc dù DB đã ghi nhận **7 thất bại kiểm chứng (`falsified_mechanisms`)** cảnh báo rõ ràng: *"Coupling implied volatility skew with EPS revision velocity in US TOP3000 universe fails due to sparse options metrics"*, nhưng `LLMResearchIdea` không hề nhận được thông tin này!

---

### Điểm gãy 2: Mâu thuẫn ngữ nghĩa & "Lách luật" tại Hypothesis Planner
- **Vị trí**: `src/brain_research/graph/nodes/hypothesis_nodes.py:593-660`.
- **Hiện tượng**:
  - Không giống như `research_synthesis.py`, `hypothesis_nodes.py` có hàm chuyển đổi `_research_memory_from_payload(memory_payload)` nên `ResearchHypothesisBatch` **được nhìn thấy** 7 mục `FALSIFIED MECHANISMS (Negative Falsifications to Strictly Avoid)`.
  - Tuy nhiên, User Prompt lại ép buộc: `Research Topic / Anomaly: Term Structure Volatility Skew and Delayed Fundamental Revision Drift` (do Idea phía trên chỉ định).
- **Sự bóp méo ngữ nghĩa**:
  LLM bị đẩy vào tình thế tiến thoái lưỡng nan: Đề tài của sếp bắt nghiên cứu Volatility Skew, nhưng Ký ức cấm Volatility Skew. Để giải quyết mâu thuẫn, LLM tự "lách luật" bằng cách đổi từ kỳ hạn 30 ngày (`implied_volatility_mean_skew_30`) sang kỳ hạn 90 ngày (`implied_volatility_mean_skew_90`), tự huyễn hoặc rằng kỳ hạn 90 ngày sẽ tránh được độ trễ thông tin.
- **Hậu quả**:
  Trên thị trường quyền chọn chứng khoán Mỹ, độ sâu thanh khoản hợp đồng 90 ngày của các cổ phiếu Mid/Small Cap trong TOP3000 thậm chí còn thưa thớt hơn hợp đồng 30 ngày!

---

### Điểm gãy 3: Sụp đổ vũ trụ cổ phiếu do Độ thưa thớt dữ liệu (Universe Coverage Collapse)
- **Vị trí**: `src/brain_research/graph/nodes/expression_nodes.py` & Backtest Simulation.
- **Dữ liệu thực nghiệm từ Trace**:
  - Khi biểu thức chứa `implied_volatility_mean_skew_30` hoặc `implied_volatility_mean_skew_90` được mô phỏng:
    - Candidate `candidate-pkt-d20378907988-4-30da0c`: Số cổ phiếu Long là 726, Short là 652 (Tổng 1,378 mã trên 3,000 mã). Bị phạt fail check `CONCENTRATED_WEIGHT` và `LOW_SUB_UNIVERSE_SHARPE` (-0.43).
    - Hơn 50% cổ phiếu trong TOP3000 không có dữ liệu Option Skew hợp lệ, dẫn đến việc ma trận alpha bị rỗng (`NaN`/zero weights).
- **Phát hiện tình cờ**:
  Duy nhất một candidate trong Batch 1 là `candidate-pkt-d20378907988-1-5fd46f` đạt kết quả dương (Sharpe 0.55, Long 1480, Short 1469, Turnover 5.07%). Lý do: Biểu thức này **không sử dụng bất kỳ trường Option Skew nào**, chỉ dùng:
  $$\text{rank}(\text{ts\_zscore}(\text{subtract}(\text{rank}(\text{cashflow\_op}), \text{rank}(\text{cap})), 126))$$

---

### Điểm gãy 4: Sự phân ly toàn phần giữa Context Giả thuyết và Biểu thức thực tế (Semantic Provenance Rupture)
- **Vị trí**: Node `AlphaRefinementResponse` và `Optimizer`.
- **Diễn biến đứt gãy**:
  1. Strategist ở cả Iteration 1 (`6d80466d`) và Iteration 2 (`e7fdfecb`) đều ra quyết định đúng đắn: **Quarantine toàn bộ trường Option Skew** và **Roll back về candidate thuần fundamental** (`candidate-pkt-d20378907988-1-5fd46f`).
  2. Tuy nhiên, khi chuyển sang bước Refinement và Optimizer:
     - Biểu thức thực tế được tinh chỉnh: `cashflow_op / cap` kết hợp với `adv20`.
     - Nhưng trường `hypothesis_statement` trong Prompt truyền vào LLM Refinement vẫn mang nguyên vẹn nội dung cũ của Iteration 2:
       *"In the US TOP3000 equity universe, firms exhibiting steepening 90-day term structure implied volatility skew alongside positive standardized unexpected earnings surprises..."*
- **Tác hại nghiêm trọng**:
  - **Context bị phân mảnh (Semantic Schizophrenia)**: LLM nhận được một giả thuyết về Phái sinh & Dự báo Analyst, nhưng đối tượng tối ưu lại là một công thức Dòng tiền hoạt động & Thanh khoản cổ phiếu.
  - LLM Refinement bị bối rối và cố gắng "hợp thức hóa" bằng cách nhét các trường analyst vào công thức: `analyst_revision_rank_derivative` và `cashflow_efficiency_rank_derivative`.
  - Kết quả: Các trường phái sinh rời rạc này lập tức bị Linter chặn đứng với lỗi: `DISCRETE_DERIVATIVE_TIMESERIES_UNSTABLE`.

---

### Điểm gãy 5: Sự mỏng manh về cú pháp & Lãng phí 9 lần Syntax Repair
- **Thống kê**: Có tới **9 cuộc gọi `llm:SyntaxRepairResponse`** trong trace, tiêu tốn hàng chục ngàn output tokens và làm tăng latency của run thêm hơn 10 phút.
- **Bóc tách nguyên nhân vi phạm AST**:
  1. **Lỗi Rank Nesting Count**:
     `rank nesting count 6 exceeds limit 5; EXCESSIVE_PARALLEL_RANK`. LLM Refinement lồng tới 6 tầng `rank()` song song trong các phép toán trừ và nhân.
  2. **Lỗi AST Depth Limit (Độ sâu cây cú pháp)**:
     `expression depth 11 exceeds limit 10`. Optimizer sinh ra các biểu thức phức hợp:
     `group_neutralize(signed_power(ts_decay_linear(multiply(subtract(rank(ts_zscore(...)))))))`.
  3. **Lỗi Arbitrary Magic Weights**:
     `ARBITRARY_MAGIC_WEIGHTS: constant scaling multiplier '0.4' in multiply(0.4, rank(adv20))`. LLM tự ý thêm các hệ số thập phân tùy tiện không có căn cứ toán học/kinh tế.
- **Nguyên nhân gốc rễ**:
  Các System Prompt và User Prompt của `AlphaRefinementResponse` và `GeneratedAlphaBatch` **không cung cấp các ràng buộc cứng (Hard Constraints) về mặt AST** (ví dụ: Depth <= 10, Nesting rank <= 5, Cấm dùng float literal trong `multiply`). Thay vì phòng ngừa từ prompt, hệ thống để LLM sinh sai rồi dùng `SyntaxRepairResponse` đi sửa chắp vá từng lần một.

---

### Điểm gãy 6: Điểm gãy tử huyệt tại Preflight Gate & Vòng lặp vô tận (Infinite Amnesia Loop)
- **Vị trí**: `src/brain_research/graph/nodes/decision_promotion.py:863` (`submit_preflight`).
- **Thành tựu bị phong tỏa**:
  Sau 3 bước Optimizer, biến thể `candidatepk-refine-10ae995d-opt-s3v4` đã giải quyết toàn bộ các bài toán về Sharpe, Turnover, Fitness và Drawdown:
  - **Biểu thức**:
    $$\text{group\_neutralize}(\text{signed\_power}(\text{ts\_decay\_linear}(\text{multiply}(\text{subtract}(\text{rank}(\text{ts\_zscore}(\text{divide}(\text{ts\_backfill}(\text{cashflow\_op}, 252), \max(\text{abs}(\text{cap}), 0.01)), 90)), 0.5), \text{rank}(\text{adv20})), 4), 1.6), \text{subindustry})$$
  - **Hiệu năng backtest**:
    - **Sharpe**: **1.35** (Chuẩn WQB >= 1.25)
    - **Fitness**: **1.10** (Chuẩn WQB >= 1.00)
    - **Turnover**: **12.65%** (Nằm trong vùng tối ưu 10% - 15%)
    - **PnL**: **$3,500,000+**
    - **Long/Short count**: 1477 Long / 1473 Short (Phủ trọn vẹn 2,950 / 3,000 cổ phiếu).
  - **Kiểm định Robustness**:
    - Test 1 (Lookback 202 ngày): Sharpe **1.34**, Fitness **1.09**, PASSED.
    - Test 2 (Lookback 302 ngày): Sharpe **1.36**, Fitness **1.11**, PASSED.
    - Agent Robustness xác nhận: **STATUS: ROBUST, PASSED**.
- **Cơ chế chặn nộp**:
  Tại `submit_preflight`, cờ `autonomous_submit_enabled: false` khiến status trở thành `COMPLETED_WITHOUT_SUBMISSION`, block reason: `POLICY_DISABLED`.
  Theo thiết kế của `ADR-134` (Autonomous Harvester Mode), alpha được lưu trữ an toàn vào database ở trạng thái `PENDING_APPROVAL` để phê duyệt thủ công sau, và engine tự động kích hoạt Iteration tiếp theo để tiếp tục tìm kiếm.
- **Hậu quả của việc kết hợp với Điểm gãy 1**:
  Khi chuyển sang Iteration 3, hệ thống **không bàn giao bất kỳ ngữ nghĩa nào về chiến thắng của Alpha vừa tìm được**, cũng **không bàn giao các bài học thất bại của Option Skew**.
  Hậu quả là Iteration 3 bắt đầu lúc 16:23:29 với `LLMResearchIdea` (`062a85a6acd05693`), và LLM lại tiếp tục đề xuất... *"Consensus Revision Drift Conditioned on Option Implied Tail Skew Asymmetry"*. Một vòng lặp tốn kém và vô nghĩa lại bắt đầu lại từ vạch xuất phát!

---

## 4. BẢNG TỔNG HỢP SO SÁNH CÁC BIỂU THỨC CHÍNH TRONG TRACE

| Candidate ID | Loại Node | Biểu thức tóm tắt | Sharpe | Fitness | Turnover | Holdings (L/S) | Trạng thái / Lỗi |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| `d2037890-1-64f4` | Generated Batch 1 | `cashflow_op` + `cap` + `implied_volatility_mean_skew_30` | -0.15 | -0.02 | 28.8% | 726 / 652 | FAIL (Concentrated Weight & Sparsity) |
| `d2037890-2-3849` | Generated Batch 1 | `income` - `cash` + put/call IV ratio | -0.51 | -0.20 | 9.4% | 685 / 676 | FAIL (Sparsity, Units warning) |
| `d2037890-1-5fd4` | Generated Batch 1 | `rank(ts_zscore(subtract(rank(cashflow_op), rank(cap)), 126))` | **0.55** | **0.36** | **5.07%** | **1480 / 1469** | **SURVIVED (Anchor của toàn hệ thống)** |
| `479d457e-1-7df9` | Generated Batch 2 | `rank(implied_volatility_mean_skew_90) + rank(actual_eps)` | 0.34 | 0.07 | 30.95% | 1118 / 1132 | FAIL (Horizon Mismatch, Churn) |
| `10ae995d` | Refinement 3 | `rank(cashflow_op - cap) * rank(adv20)` | 0.91 | 0.65 | 8.11% | 1476 / 1473 | REJECTED (Return Deficit) |
| `10ae995d-opt-s2v2` | Optimizer Step 2 | `signed_power(cashflow_op / cap * adv20, 1.4)` | 1.24 | 0.93 | 7.23% | 1476 / 1473 | IMPROVED (Gần đạt chuẩn) |
| `10ae995d-opt-s3v0` | Optimizer Step 3 | `signed_power(cashflow_op / cap * adv20, 1.5)` | **1.31** | **1.02** | 9.59% | 1477 / 1473 | **PASSED (Vượt chuẩn WQB)** |
| `10ae995d-opt-s3v4` | Optimizer Step 3 | `signed_power(cashflow_op / cap * adv20, 1.6)` | **1.35** | **1.10** | **12.65%** | **1477 / 1473** | **PRODUCTION READY (Robustness 1.34 & 1.36)** |

---

## 5. ĐỀ XUẤT HÀNH ĐỘNG KHẮC PHỤC TRIỆT ĐỂ (REMEDIATION PLAN)

### 1. Vá lỗi Ký ức trong `compact_research_memory_summary` (Ưu tiên P0)
- **Sửa file**: `src/brain_research/application/research_synthesis.py`.
- **Hành động**: Cho phép hàm nhận cả `dict` lẫn `ResearchMemory` object. Truy cập an toàn thông qua helper:
  ```python
  def _get_field(obj: Any, key: str, default: Any = None) -> Any:
      if isinstance(obj, dict):
          return obj.get(key, default)
      return getattr(obj, key, default)
  ```
  Trích xuất đầy đủ `falsified_hypotheses` và `key_findings` từ `dict` hoặc model domain để bơm trực tiếp vào `user_prompt` của `LLMResearchIdea`.

### 2. Thiết lập cơ chế Semantic Synchronization giữa Hypothesis và Candidate (Ưu tiên P1)
- Khi Strategist ra lệnh `ORTHOGONAL_PIVOT` hoặc `REMAP_FIELDS` và roll back về một candidate thuộc họ nhân tố khác (ví dụ từ Volatility Skew sang Cash Flow Yield):
  - Hệ thống phải **tự động cập nhật `current_hypothesis`** tương ứng với biểu thức của candidate mục tiêu.
  - Tuyệt đối không để xảy ra tình trạng biểu thức là Cash Flow nhưng Prompt gửi LLM Refinement lại là Option Volatility Skew.

### 3. Đưa ràng buộc AST vào Prompt của Refinement & Optimizer (Ưu tiên P1)
- Bổ sung rõ ràng vào System Prompt của `AlphaRefinementResponse` và `GeneratedAlphaBatch`:
  - `HARD CONSTRAINT: Maximum AST Depth <= 10. Flatten nested wrappers.`
  - `HARD CONSTRAINT: Maximum rank nesting <= 4. Do not stack rank(rank(...)) or parallel ranks in arithmetic.`
  - `HARD CONSTRAINT: NEVER multiply by arbitrary decimal constants (e.g. 0.4, 1.5). Combine factors additively or use signed_power exponents between 1.0 and 2.0.`
  Điều này sẽ loại bỏ hoàn toàn nhu cầu gọi 9 lần `SyntaxRepairResponse`.

### 4. Bổ sung cơ chế kế thừa Alpha đã Harvest qua các Iteration (Ưu tiên P2)
- Khi một alpha được đưa vào trạng thái `PENDING_APPROVAL` do `POLICY_DISABLED`:
  - Iteration tiếp theo phải nhận được thông tin: *"Alpha harvesting successful for factor family X (Cash Flow Yield). Next research cycle must prioritize orthogonal unexplored factor families (e.g. Supply Chain, Short Interest, Management Guidance)."*
  - Ngăn chặn triệt để việc LLM quay lại mò mẫm các nhánh nghiên cứu đã bị falsified.
