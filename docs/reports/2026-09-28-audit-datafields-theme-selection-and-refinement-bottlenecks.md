# BÁO CÁO KIỂM TOÁN: TÍNH HỢP LÝ CỦA CƠ CHẾ LỰA CHỌN THEME, TRUY XUẤT DATAFIELDS VÀ CÁC ĐIỂM NGHẼN TRONG VÒNG ĐỜI ALPHA TRÊN 3 TRACE LANGFUSE

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-28  
**Tác giả / Agent:** Principal Quantitative Architect & Research Auditor  
**Mục tiêu:** Kiểm toán thực nghiệm độc lập và toàn diện về tính hợp lý, đúng đắn của việc lựa chọn Theme, truy xuất Datafields đưa vào LLM Nodes (`GeneratedAlphaBatch`, `ResearchHypothesisBatch`, `AlphaRefinementResponse`), đối chiếu trực tiếp trên 3 trace Langfuse chạy thực tế (`7d562d684b79541c6b9d050948473904`, `1fd6771d38cbd738591d494f4cd6ed4b`, `c86bd61ac993d5f7b9198fbfc9fdaf2b`) và mã nguồn hệ thống (`src/brain_research/`).

**Tài liệu tham chiếu:**
- Langfuse Trace IDs: `7d562d684b79541c6b9d050948473904`, `1fd6771d38cbd738591d494f4cd6ed4b`, `c86bd61ac993d5f7b9198fbfc9fdaf2b`
- Mã nguồn:
  - `src/brain_research/application/generation.py`
  - `src/brain_research/application/context_compiler.py`
  - `src/brain_research/application/research_synthesis.py`
  - `src/brain_research/agents/alpha_agent.py`
  - `src/brain_research/agents/research_agent.py`
  - `src/brain_research/graph/nodes/decision_nodes.py`
  - `src/brain_research/graph/nodes/persistence_nodes.py`
- Quy chuẩn & ADR:
  - `docs/dev_rules/LLM_PROMPT_RULES.md`
  - `docs/dev_rules/AI_DOCUMENT_RULES.md`
  - `docs/decisions/81-llm-prompt-debiasing-and-catalog-metadata-enrichment.md`
  - `docs/decisions/96-trace-semantic-audit-remediation-and-momentum-preservation.md`

**Giả định (Assumptions):**
- Dữ liệu trace trong Langfuse ghi nhận trung thực 100% input/output, metadata, span và generation payload.
- Nền tảng đích là WorldQuant Brain Direct API (Universe `TOP3000`, Region `USA`, Delay `1`).

**Câu hỏi mở (Open Questions):**
- Cơ chế bổ sung Node LLM Datafield Selector có làm tăng đáng kể độ trễ toàn chu trình không? (Ước tính: tăng ~0.5 - 0.8s cho 1 lần chạy phân bổ, không đáng kể so với 15-30s của browser simulation).
- Khi nới lỏng `parent_fields.issubset` ở bước Refine, làm thế nào để đảm bảo LLM không tạo ra một alpha hoàn toàn xa lạ với công thức cha? (Giải pháp: Lineage context và Core Signal Anchor).

**Lịch sử thay đổi (Changelog):**
- 2026-09-28: Khởi tạo báo cáo kiểm toán thực nghiệm 3 trace Langfuse, phân loại 4 bất cập kỹ thuật và đề xuất giải pháp kiến trúc.

---

## I. TỔNG QUAN VÀ ĐÁNH GIÁ TÍNH HỢP LÝ CỦA THEME SELECTION

### 1. Cơ chế vận hành thực tế của Theme Selection
Thuật toán lựa chọn Theme vận hành theo mô hình **Hybrid (LLM-Driven kết hợp Rule/Vector Memory Guardrails)**:
- **Tầng sáng tạo (100% LLM)**: `PureLLMResearchGenerator` (`llm:LLMResearchIdea`) đóng vai trò *Lead Quantitative Researcher*, tự do sáng tạo tên bất thường thị trường (*Anomaly Name*), cơ chế kinh tế (*Economic Rationale*), ma sát vi cấu trúc (*Market Mechanism*) và phân loại dữ liệu (*Target Categories & Keywords*).
- **Tầng khử trùng lặp (Vector Guardrails)**: `SemanticResearchDeduplicator` tính toán embedding cosine similarity với kho `ResearchMemory`. Nếu độ tương đồng $\ge 0.78$, hệ thống rule-based từ chối và áp đặt *Orthogonal Negative Constraints*, ép LLM phải chuyển sang miền đề tài khác.

### 2. Bằng chứng thực nghiệm từ 3 Trace
Qua audit toàn bộ các batch sinh giả thuyết trên 3 trace, hệ thống đã luân chuyển đề tài một cách phong phú và khoa học:
- **Trace `7d56...`**: Luân chuyển giữa *Debt-Loaded Operating Margin Fragility vs Beta Reversal*, *Volume-Exhausted VWAP Dislocation*, *Fundamental Operating Efficiency Anchor*, *Analyst Revision Velocity*.
- **Trace `1fd6...`**: Đào sâu *Operating Cash Flow Yield Asymmetry*, *Intraday VWAP Range Extension* (đạt **Sharpe 1.39, PnL $2.89M**), *Analyst Consensus Migration & Volatility Skew Momentum*.
- **Trace `c86b...`**: Khai phá *Implied Skew Compression vs Earnings Revision*, *Multi-Day Price-Volume Decoupling* (đạt **Sharpe 1.37, Drawdown 5.63%, PnL $4.06M**), *Idiosyncratic Price Velocity Drift*.

**Đánh giá:** Lựa chọn Theme **HOÀN TOÀN HỢP LÝ, ĐÚNG ĐẮN VỀ KINH TẾ LƯỢNG VÀ KHÔNG BỊ BIAS**.

---

## II. BỐN BẤT CẬP KỸ THUẬT PHÁT HIỆN QUA AUDIT

---

### BẤT CẬP 1: CƠ CHẾ `FieldIntentMapper` ÁP ĐẶT CỨNG NHẮC `required_intent_fields`

* **Mô tả hiện tượng**:
  Tại `generation.py` (dòng 2790-2820), khi `FieldIntentMapper` phân tích câu giả thuyết, nó cố gắng trích xuất các "Required Intents". Trong nhiều trường hợp, thuật toán mapping gán một trường cụ thể (ví dụ: `earnings_per_share_maximum` hoặc `earnings_per_share_minimum`) vào danh sách `required_intent_fields` và coi đây là hợp đồng ngữ nghĩa bắt buộc (*authoritative contract*).
* **Bằng chứng từ Trace**:
  - Tại **Trace `7d56...` Batch 1 (Observation `d3eaa5705877aa35`)**: Giả thuyết nghiên cứu về *"Đòn bẩy nợ (`debt/assets`) và Biên lợi nhuận hoạt động (`operating_income/sales`) kết hợp Beta"*. Tuy nhiên, metadata ghi nhận `Required Intent Fields: ['earnings_per_share_maximum']`.
  - Hậu quả: Prompt ép LLM phải dùng `earnings_per_share_maximum`. Biểu thức sinh ra bị loãng:
    ```python
    # Biểu thức 1 bị ép thêm EPS Max không liên quan:
    group_neutralize(ts_decay_linear(subtract(add(group_rank(divide(operating_income, sales), subindustry), group_rank(earnings_per_share_maximum, subindustry)), ...), 5), subindustry)
    ```
* **Tác động**: Làm suy giảm Information Coefficient, loãng tín hiệu kinh tế chính và giảm Sharpe ratio.

---

### BẤT CẬP 2: TRẦN CỐ ĐỊNH 20 PROMPT FIELDS (`max_fields=20`) GÂY HIỆN TƯỢNG "ĐÓI TRƯỜNG DỮ LIỆU" (FIELD STARVATION)

* **Mô tả hiện tượng**:
  Hàm `_select_prompt_fields` tại `generation.py:2734` áp đặt trần cứng tối đa 20 fields nhằm tiết kiệm token. Khi giả thuyết yêu cầu kết hợp đa nhân tố (ví dụ: Fundamental + Market Risk Beta + Options Skew), thuật toán retrieval tuần tự bị lấp đầy bởi nhóm Fundamental (`assets, sales, debt, ebitda, cashflow_op, working_capital, equity...`) và nhóm Beta/Correlation (`beta_30, beta_60, beta_90, corr_30, corr_60...`).
* **Bằng chứng từ Trace**:
  - Tại **Trace `7d56...` Batch 1 & Trace `1fd6...` Batch 7**: Giả thuyết định hướng sử dụng *Options Implied Volatility Skew*, nhưng danh sách 20 fields đưa vào prompt của `llm:GeneratedAlphaBatch` hoàn toàn không có bất kỳ trường Options Skew nào (như `implied_volatility_mean_skew_20` hay `parkinson_volatility_20`).
* **Tác động**: LLM ở vòng khởi tạo ban đầu không đủ nguyên liệu để biểu diễn đầy đủ giả thuyết kinh tế đa tài sản.

---

### BẤT CẬP 3: ĐIỀU KIỆN HẬU KIỂM `parent_fields.issubset` TRONG REFINEMENT LÀM GÃY CHUỖI TỐI ƯU HÓA CỦA STRATEGIST

* **Mô tả hiện tượng**:
  Tại `alpha_agent.py` (dòng 1621 & 2580), hệ thống kiểm tra:
  ```python
  parent_fields = set(compiler.validate(cand_expr).referenced_fields)
  if parent_fields and not parent_fields.issubset(set(val.referenced_fields)):
      continue # Loại bỏ candidate nếu không chứa đủ 100% trường của công thức cha
  ```
* **Bằng chứng thực nghiệm (Trace `1fd6...` Observation `edfde749543f7aad`)**:
  - Candidate cha `candidate-pkt-cd764ff55df3-1-29281c` đạt **Sharpe 1.39, PnL $2.89M, Turnover 34.08%** nhưng dùng nhóm phân loại cũ `pv13_h_min10_top3000_sector`.
  - Strategist LLM chẩn đoán xuất sắc: *"Thay `pv13_h_min10_top3000_sector` bằng `subindustry` để triệt tiêu intra-sector factor leakage và decay 4 ngày để hạ turnover"*.
  - Modeler LLM sinh ra 4 công thức tinh chỉnh hoàn hảo.
  - Tuy nhiên, vì công thức con đã thay trường sector cũ bằng `subindustry`, điều kiện `issubset` trả về `False` $ightarrow$ **Toàn bộ 4 candidate tinh chỉnh bị hủy bỏ (`refined_candidates = []`)**, ép hệ thống phải chuyển sang `NEW_HYPOTHESIS` vô cớ.
* **Tác động**: Phá hủy chuỗi tự cải tiến (*self-improving loop*), ngăn cản các Alpha tiềm năng (Sharpe > 1.39) được hoàn thiện để nộp lên WQ Brain.

---

### BẤT CẬP 4: SỰ MẤT CÂN ĐỐI GIỮA TRƯỜNG CƠ BẢN (RAW FIELDS) VÀ TRƯỜNG PHÁI SINH (DERIVATIVE FIELDS)

* **Phân định khái niệm**:
  - **Trường cơ bản (Raw Fields)**: Dữ liệu thô nguyên bản từ sổ lệnh giao dịch hoặc báo cáo tài chính (`open, high, low, close, volume, vwap, sales, debt, assets, cashflow_op`). Đây là "nguyên liệu thô" để xây dựng alpha độc bản.
  - **Trường phái sinh (Derivative / Computed Fields)**: Điểm số mô hình hóa hoặc giá trị thống kê tính sẵn từ vendor/WorldQuant (`composite_factor_score_derivative`, `fscore_bfl_momentum`, `multi_factor_acceleration_score_derivative`, `beta_last_30_days_spy`).
* **Vấn đề phát hiện**:
  Do chứa các từ khóa trùng lặp cao với prompt (*"momentum", "score", "derivative"*), thuật toán BM25/Semantic Retrieval ưu tiên điểm số cho các trường derivative, khiến chúng chiếm tỷ trọng lớn trong 20 prompt fields, lấn át các trường thị trường cơ bản như `high, low, vwap, turnover`.
* **Tác động**: Lạm dụng trường derivative tính sẵn khiến Alpha dễ bị trùng lặp tương quan (*high correlation failure*) với hàng nghìn Alpha khác trên nền tảng WorldQuant Brain.

---

## III. KẾT LUẬN VÀ KIẾN NGHỊ

1. **Khẳng định**: Cơ chế định hướng Theme của hệ thống rất tốt, thông minh và không bị định kiến.
2. **Khắc phục**: Cần triển khai kế hoạch giải phóng 4 điểm nghẽn kỹ thuật nêu trên nhằm tối đa hóa năng lực biểu đạt của LLM và bảo vệ tính toàn vẹn của chu trình Refinement.
