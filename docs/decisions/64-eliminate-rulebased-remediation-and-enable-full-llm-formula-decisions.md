# Quyết định Kiến trúc 64: Bãi Bỏ Cơ Chế Sửa Công Thức Rule-Based và Trao Toàn Quyền Quyết Định Công Thức Alpha Cho LLM (Full LLM Alpha Refinement Engine)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-21  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Xóa bỏ hoàn toàn cơ chế sửa đổi, bọc mẫu (template wrappers) và chắp vá AST công thức alpha bằng quy tắc tĩnh (Rule-based / Heuristic Remediation). Thiết lập động cơ Tinh chỉnh & Tối ưu Alpha thuần LLM (Pure-LLM Alpha Refinement Engine) — nơi LLM nắm 100% quyền quyết định cấu trúc toán học và trực giác kinh tế của công thức Alpha dựa trên phản hồi định lượng từ WorldQuant Brain.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/decisions/63-pure-llm-semantic-dedup-research-engine.md`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/domain/transformations.py`
- `src/brain_research/agents/alpha_agent.py`
- Trace thực tế: `worldquant:autonomous_run: 93162377177c222b30fef48a259b429d` (`run-autonomous-purellm-05`)
**Phạm vi tác động:**
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/graph/nodes/expression_nodes.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/domain/transformations.py`
- `src/brain_research/application/dynamic_diagnostic.py`
- `src/brain_research/graph/workflow.py`
- `tests/unit/`

---

## 1. Bối cảnh & Bằng chứng Thực nghiệm Thất bại của Rule-Based (Context & Empirical Problem Statement)

### 1.1 Bằng chứng từ Trace thực tế `93162377177c222b30fef48a259b429d`
Trong lượt chạy tự hành `run-autonomous-purellm-05`, hệ thống đã đạt được một alpha có năng lực sinh lời rất mạnh:
* **Ứng viên**: `candidate-fb-4` (`group_rank(multiply(zscore(adv20), zscore(returns)), country)`)
* **Chỉ số ban đầu**: Sharpe = **2.06**, Fitness = **0.83**, PnL = **+$4,659,424**, Drawdown = **5.4%**.
* **Lỗi kiểm duyệt từ sàn WQ**: Trượt `LOW_SUB_UNIVERSE_SHARPE` (Sub-universe Sharpe = `-0.65`) và `LOW_FITNESS` (< 1.00).

### 1.2 Sự sụp đổ của Luồng Rule-Based Mutation hiện tại
Sau khi nhận kết quả từ `candidate-fb-4`, luồng logic đưa alpha vào chuỗi xử lý bằng code Python cứng (Heuristic Rules) và gây ra chuỗi thất bại:
1. **Cái bẫy Sweep Tham số Vô nghĩa (Heuristic Template Trap)**:
   - Code tự động bọc công thức vào template: `ts_decay_linear(group_neutralize(group_rank(<CÔNG THỨC GỐC>, subindustry), subindustry), <decay>)`.
   - Hệ thống thực hiện 5 lần quét decay ($d=4, 6, 8, 10, 15$) tốn 5 lượt gọi API mô phỏng thật.
   - **Hậu quả**: Toàn bộ 5 biến thể đều giữ nguyên 100% biểu thức lõi `multiply(zscore(adv20), zscore(returns))`. Vì `zscore(adv20)` tạo thiên lệch tuyệt đối cho cổ phiếu Mega-cap thanh khoản lớn, cả 5 biến thể đều tiếp tục trượt `LOW_SUB_UNIVERSE_SHARPE` (Sub-universe Sharpe dao động từ `-0.49` đến `-0.80`). Rule-based hoàn toàn bất lực trong việc tái cấu trúc toán học bên trong lõi công thức.
2. **Cơ chế "Exploration Jump" phá nát tín hiệu (Blind AST Addition)**:
   - Khi sweep decay thất bại, hệ thống kích hoạt hàm chắp vá AST: `add(ts_decay_linear(...), rank(historical_volatility_10))`.
   - Phép cộng thô bạo một trường biến động ngẫu nhiên vào tín hiệu volume-momentum làm Sharpe lập tức sụp đổ từ **2.47** xuống **0.27**, vi phạm tiếp lỗi tập trung trọng số `CONCENTRATED_WEIGHT`.
3. **Sự cô lập của LLM**:
   - Trong 21 phút chạy qua 20 lượt mô phỏng, LLM chỉ được gọi **đúng 1 lần lúc khởi tạo** (~19k tokens).
   - Toàn bộ 19 lượt mô phỏng tối ưu sau đó là các phép ghép chuỗi và tra bảng tĩnh do code Python thực hiện, hoàn toàn thiếu vắng trí tuệ định lượng và khả năng suy luận phản xạ.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1 Bãi bỏ Hoàn Toàn Cơ Chế Sửa Công Thức Bằng Rule-Based
1. **Loại bỏ vĩnh viễn** các hàm sinh template tĩnh và sửa đổi chuỗi cơ học:
   - `apply_metric_remediation(...)`
   - `transform_high_pnl_expression(...)`
   - `remediate_near_pass_candidate(...)`
   - `generate_near_miss_parameter_variants(...)`
   - `convert_subtractions_to_financial_ratios(...)`
   - Khối bọc chuỗi thủ công trong `decision_nodes.py` (`remediation_candidates.append(...)`).
2. **Loại bỏ cơ chế AST Exploration Jump chắp vá** (`add(expression, rank(unexplored_field))`).

### 2.2 Trao Toàn Quyền Quyết Định Công Thức Cho LLM (Pure-LLM Alpha Refiner)
Toàn bộ các quyết định sửa đổi công thức (Alpha Mutation, Optimization, Remediation, Crossover, Exploration Jump) được giao cho **LLM Alpha Refiner** thông qua Prompt chẩn đoán khách quan đa chiều:

```
┌─────────────────────────────────────────────────────────────────────────┐
│                    DỮ LIỆU ĐẦU VÀO CHO LLM ALPHA REFINER                │
├─────────────────────────────────────────────────────────────────────────┤
│ 1. Current Alpha Expression & Settings                                  │
│ 2. Simulation Results (In-Sample & Out-of-Sample metrics: Sharpe,       │
│    Fitness, Turnover, Returns, Drawdown, Margin, Long/Short Counts)    │
│ 3. Granular Failed Checks & Detailed Metric Values                      │
│    (e.g., LOW_SUB_UNIVERSE_SHARPE = -0.65 vs required limit +0.89)     │
│ 4. Quantitative Diagnostic Cues & Economic Breakdown                     │
│    (Why it failed: e.g., raw dollar ADV skewing large-cap weights)      │
│ 5. Valid Catalog Operators & Dynamically Retrieved Theme Fields         │
│ 6. History of Prior Failed Mutations on this Lineage (Negative Memory)  │
└─────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                     NHIỆM VỤ SUY LUẬN CỦA LLM                           │
├─────────────────────────────────────────────────────────────────────────┤
│ - Phân tích cơ chế kinh tế và điểm nghẽn toán học của công thức hiện tại│
│ - Tái cấu trúc trực tiếp vào LÕI biểu thức (Core Logic Modification)    │
│   (Vd: thay zscore(adv20) bằng ts_zscore(volume, 20) hoặc volume/adv20) │
│ - Đề xuất 2-3 biến thể Alpha mới có cấu trúc độc lập kèm Economic Rationale│
└─────────────────────────────────────────────────────────────────────────┘
```

### 2.3 Mô Hình Phân Lớp Rõ Ràng (Separation of Concerns)
* **LLM (Trí Tuệ Quyết Định - The Brain)**:
  - 100% chịu trách nhiệm về biểu thức Alpha, toán tử, trường dữ liệu, cấu trúc lồng nhau và trực giác kinh tế.
  - Tuyệt đối không bị can thiệp hay ghi đè bởi bất kỳ template bọc chuỗi Python nào.
* **Compiler & Validator (Rào Chắn Kỹ Thuật - The Guard)**:
  - Kiểm tra tính hợp lệ cú pháp FASTEXPR (`ExpressionCompiler.validate`).
  - Kiểm tra tính duy nhất ngữ nghĩa (`AST Fingerprint Deduplication`).
  - Kiểm tra độ sâu và số lượng toán tử (`AST Depth Limit <= 10`, `Operator Count <= 15`).
  - Nếu LLM sinh biểu thức lỗi cú pháp, Compiler trả về phản hồi lỗi cú pháp chính xác để LLM sinh lại (Syntax Auto-repair Loop), không dùng template fallback.

---

## 3. Thiết Kế Luồng Tối Ưu Mới Trong LangGraph (Graph Workflow Design)

```
[browser_simulate] Mô phỏng API thực tế
        │
        ▼
[evaluate] Đánh giá ngưỡng & Thu thập Diagnostic Feedback
        │
        ├── ĐẠT TOÀN BỘ TIÊU CHÍ ───────────────► [promote / submit_preflight]
        │
        └── KHÔNG ĐẠT (Near-pass / Failed Checks)
                │
                ▼
        [alpha_refiner_agent] (100% LLM Call)
                │  - Prompt chứa Expression + Metrics + Failed Checks + History
                │  - LLM sinh 2-3 biểu thức tái cấu trúc lõi
                │
                ▼
        [static_validate] (Compiler AST Validation & Type Inference)
                │  - Hợp lệ: Chuyển sang hàng đợi
                │  - Lỗi cú pháp: Yêu cầu LLM sửa nhanh cú pháp (tối đa 2 lần)
                │
                ▼
        [dedupe] (Semantic AST Fingerprint Gate)
                │
                ▼
        [browser_simulate] Vòng lặp mô phỏng mới với công thức thông minh từ LLM
```

---

## 4. Tác Động Hệ Thống & Rủi Ro (Impact & Risks)

### 4.1 Tác Động Tích Cực
* **Chấm dứt lãng phí API Simulations**: Không còn tình trạng tốn 5–10 lượt mô phỏng vào cùng một biểu thức chỉ để đổi số decay.
* **Giải quyết dứt điểm các lỗi kinh tế phức tạp**: LLM có thể thay thế các trường dữ liệu gây thiên lệch vốn hóa (như `adv20` $ightarrow$ `volume / adv20` hoặc `ts_zscore(volume, 20)`), vượt qua các bài kiểm tra gắt gao như `SUB_UNIVERSE_SHARPE` và `CONCENTRATED_WEIGHT`.
* **Tiết kiệm mã nguồn**: Loại bỏ hơn 3,000 dòng code template heuristics phức tạp trong `transformations.py` và `decision_nodes.py`, giúp codebase tinh gọn, dễ bảo trì.

### 4.2 Rủi Ro & Cơ Chế Giảm Thiểu (Risks & Mitigations)
| Rủi ro | Mức độ | Cơ chế Kiểm soát & Giảm thiểu |
| :--- | :---: | :--- |
| **Tăng tiêu thụ Token LLM** | Thấp | Mỗi lần Refine tiêu tốn ~2,000 tokens ($0.003), hoàn toàn nằm trong ngân sách $50.00 cho mỗi Run. |
| **LLM sinh sai cú pháp FASTEXPR** | Trung bình | `ExpressionCompiler` đóng vai trò chốt chặn tĩnh; tự động gửi lại thông báo lỗi chi tiết để LLM tự sửa. |
| **LLM đổi đề tài quá xa (Context Drift)** | Thấp | Prompt ép buộc LLM tập trung vào việc khắc phục điểm yếu của dòng họ (lineage) alpha hiện tại, giữ nguyên mục tiêu kinh tế cốt lõi. |

---

## 5. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **AC-1 (Zero Rule-Based Code in Decision Path)**:
   - Trong `decision_nodes.py` và `alpha_agent.py`, không còn bất kỳ chuỗi bọc template cứng nào (`ts_decay_linear(group_neutralize(...))` hay `add(..., rank(...))`).
   - Mọi quyết định sửa đổi công thức khi alpha không đạt đều đi qua lời gọi LLM Refiner.
2. **AC-2 (100% LLM Decision Integrity)**:
   - Biểu thức được gửi đi mô phỏng ở các vòng tối ưu tiếp theo phản ánh 100% cấu trúc do LLM tạo ra.
3. **AC-3 (Compiler Guardrail Invariance)**:
   - Mọi biểu thức từ LLM phải vượt qua `ExpressionCompiler.validate` và `dedupe` trước khi gửi lên WorldQuant Brain Direct API.
4. **AC-4 (Test Suite Compliance)**:
   - Toàn bộ unit tests và integration tests liên quan đến decision nodes, alpha agent, và graph state đều pass 100% (`uv run pytest tests/unit -m "not slow" -q`).
