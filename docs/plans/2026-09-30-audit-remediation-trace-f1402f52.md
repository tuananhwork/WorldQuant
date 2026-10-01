# Kế hoạch Khắc phục Triệt để Sự cố Hiệu năng Kém, Lỗ hổng Ngữ cảnh và Gãy luồng Nghiên cứu (Sau Audit Trace f1402f52cb772830c2b04b797ea1e90e)

- **Trạng thái:** PROPOSED
- **Ngày cập nhật:** 2026-09-30
- **Tác giả / Agent:** Principal Quantitative Architect & Research Engineer
- **Mục tiêu:** Khắc phục triệt để và toàn diện các nguyên nhân cốt lõi khiến Alpha tạo ra có hiệu năng kém (0/22 đạt chuẩn, 63.6% dính Concentrated Weight, Sharpe âm sâu đến -0.68) qua kiểm toán chuyên sâu 172 observations của Trace `f1402f52cb772830c2b04b797ea1e90e` (Run ID `run-4157a58e-3638-4854-a4a3-8650e5c4010f`):
  1. **Khắc phục Lỗ hổng Rò rỉ Trường Bị Cách Ly (Quarantine Leakage):** Sửa lỗi bỏ sót trích xuất `quarantined_fields` trong Batch Evaluation (`evaluation_nodes.py`) và bắt buộc lọc sạch `quarantined_fields` khỏi mọi danh sách fields xuất hiện trong User Prompt của tất cả các LLM nodes.
  2. **Khai tử Biểu thức Fallback Cơ học Chia Rank (`divide(rank, rank)`):** Xóa bỏ hoàn toàn toán tử `divide` khỏi các phép gập mảng phân vị (`rank`, `zscore`, `ts_rank`) trong `_catalog_fallback_expressions` (`generation.py`) - tác nhân gây nổ mẫu số và dồn 80% vốn vào cổ phiếu rác; bổ sung cơ chế Reprompt kèm mã lỗi AST trước khi kích hoạt fallback.
  3. **Tái cấu trúc Prompt Directive về Fitness Mechanics & Triệt tiêu "Frankenstein Expression":** Sửa nhận thức sai lệch của LLM về sàn Turnover 0.125; cấm ghép trực tiếp biến kế toán chu kỳ quý trễ với biến phái sinh phân tích thưa thớt (`analyst_revision_rank_derivative`) mà không qua chuẩn hóa và làm mượt độc lập.
  4. **Gia cố AST Guard cho Biến Phái sinh Rời rạc (`*_derivative`):** Chặn các trường dạng `*_derivative`, `*_diff` không được làm toán hạng trực tiếp cho `ts_delta` và `ts_zscore` để chống phương sai bằng 0 và bước nhảy phân phối đột biến.
  5. **Giới hạn Độ sâu Lồng ghép Toán tử Nhóm ($\le 2$ tầng):** Ngăn chặn hiện tượng triệt tiêu thông tin và phương sai gốc khi lồng ghép 3-4 tầng `group_neutralize(group_rank(group_zscore(...)))`.
- **Nguồn tham chiếu:**
  - Báo cáo kiểm toán: `audit-trace-f1402f52cb772830c2b04b797ea1e90e`
  - Quyết định kiến trúc 137: `docs/decisions/137-llm-prompt-context-purification-and-cross-node-datafield-coherence.md`
  - Quyết định kiến trúc 138: `docs/decisions/138-cross-node-intent-preservation-and-post-eval-routing-integrity.md`
  - Quy tắc phát triển: `docs/dev_rules/LLM_PROMPT_RULES.md`, `docs/dev_rules/CLAUDE.md`
  - Mã nguồn liên quan:
    - `src/brain_research/graph/nodes/evaluation_nodes.py`
    - `src/brain_research/application/generation.py`
    - `src/brain_research/agents/alpha_agent.py`
    - `src/brain_research/agents/ast_validator.py`
    - `src/brain_research/graph/nodes/expression_nodes.py`
    - `src/brain_research/graph/nodes/decision_nodes.py`
    - `src/brain_research/domain/transformations.py`
- **Assumption:**
  - Giữ nguyên các chốt chặn an toàn nộp bài (`WQB_AUTONOMOUS_SUBMIT_ENABLED=false`).
  - Áp dụng triệt để quy trình TDD Red-Green-Refactor (viết unit test trước, xác nhận fail, sau đó sửa code và xác nhận pass).
- **Change log:**
  - 2026-09-30 — Khởi tạo kế hoạch khắc phục 5 Phase toàn diện theo audit trace `f1402f52cb772830c2b04b797ea1e90e`.

---

## 1. Phân Tích Vấn Đề Kỹ Thuật & Giải Pháp Cốt Lõi

| STT | Vấn đề trong Trace `f1402f52...` | Nguyên nhân gốc rễ trong Codebase | Giải pháp Kỹ thuật Triệt để |
| :-: | :--- | :--- | :--- |
| **1** | **Rò rỉ trường bị cách ly vào Prompt (`quarantined_fields` leakage):** Tại obs `[064]`, LLM vẫn thấy `analyst_revision_rank_derivative` trong `thematic_fields` dù trường đã vào blacklist. | (a) `_evaluate_impl` trong `evaluation_nodes.py` ở chế độ batch (`if current.simulation_batch:`) hoàn toàn không gọi `extract_quarantine_culprits` và không gán `output["quarantined_fields"]`; (b) `_build_refinement_prompt` và `thematic_fields` không lọc triệt để các trường quarantine khỏi `target_field_keywords`. | (a) Bổ sung trích xuất và tích lũy `quarantined_fields` trong Batch Evaluation; (b) Ép buộc phép trừ tập hợp: `Thematic Fields = Thematic Fields \ Quarantined Fields` ở tất cả các node LLM (`alpha_agent.py`, `generation.py`). |
| **2** | **Fallback chia rank gây nổ trọng số (`divide(rank, rank)`):** Từ Round 3, hệ thống âm thầm tráo đổi toàn bộ biểu thức LLM bằng công thức fallback chia rank liên tiếp `divide(divide(rank(A), rank(B)), rank(C))`, làm dồn 80% vốn vào 2-3 mã rác $\rightarrow$ 63.6% `CONCENTRATED_WEIGHT`. | Trong `generation.py` (`_catalog_fallback_expressions`), `multifield_combiners` chứa `"divide"`, kết hợp với `multifield_unaries` (`rank`, `zscore`), `_fold("divide", terms)` sinh ra thương số của các rank mà mẫu số tiệm cận 0 không có bảo vệ. | (a) Xóa vĩnh viễn `"divide"` khỏi combiner cho các biến rank/phân vị; chỉ cho phép các phép cộng, trừ, nhân hoặc tỷ số chuẩn có bảo vệ mẫu số `add(abs(B), 1.0)`; (b) Trong `expression_nodes.py`, kích hoạt Reprompt kèm mã lỗi AST thay vì âm thầm nhảy sang fallback. |
| **3** | **LLM hiểu sai Fitness Floor 0.125 & Ghép "Frankenstein Expression":** LLM tưởng Turnover 2% bị phạt nên cố ép turnover lên 10-18% bằng cách trừ trực tiếp biến kế toán quý với đạo hàm thứ hạng phân tích rời rạc $\rightarrow$ Sharpe âm sâu (-0.68). | System Prompt trong `alpha_agent.py` hướng dẫn: *"To elevate daily Sharpe... interact structural fundamental anchors with dynamic market flow, price momentum, or analyst consensus updates"*; thiếu chỉ dẫn rõ ràng rằng Turnover < 12.5% KHÔNG bị phạt. | (a) Sửa Directive trong System Prompt: Khẳng định rõ Turnover < 12.5% được hưởng sàn 0.125 và không bị phạt, ưu tiên Sharpe và Annualized Returns; (b) Cảnh báo cấm trừ/cộng trực tiếp biến kế toán quý với biến đạo hàm thưa thớt mà không qua chuẩn hóa và làm mượt độc lập. |
| **4** | **Phương sai bằng 0 và nhảy vọt khi dùng `ts_delta` / `ts_zscore` trên biến phái sinh:** Các biến `*_derivative` là điểm phân vị rời rạc, khi đưa vào hàm chuỗi thời gian liên tục gây bất ổn định nghiêm trọng. | AST Preflight Validator chưa kiểm tra tính liên tục của toán hạng đối với các toán tử sai phân chuỗi thời gian (`ts_delta`, `ts_zscore`). | Bổ sung quy tắc trong `ast_validator.py`: Chặn các biến rời rạc dạng `*_derivative`, `*_diff` không được làm toán hạng trực tiếp cho `ts_delta`, `ts_zscore` trừ khi đã qua làm mượt (`ts_mean`, `ts_decay_linear`). |
| **5** | **Triệt tiêu thông tin do lồng ghép 3-4 tầng toán tử nhóm:** Các biểu thức lồng `group_neutralize(group_rank(group_zscore(...)))` làm phẳng hoàn toàn biên độ tín hiệu, khiến Sharpe không thể bứt phá. | Chưa có giới hạn độ sâu lồng ghép cho các toán tử nhóm (`group_*`). | Bổ sung quy tắc AST: Giới hạn tối đa 2 tầng toán tử nhóm trên một đường dẫn nhánh cú pháp để bảo toàn phương sai tín hiệu gốc. |

---

## 2. Kế Hoạch Triển Khai Chi Tiết (5 Phases)

### Phase 1: Bịt Kín Lỗ Hổng Rò Rỉ `quarantined_fields` (Quarantine Integrity)
- **Mục tiêu:** Đảm bảo mọi trường gây lỗi `CONCENTRATED_WEIGHT`, `NAN`, hoặc `ZERO_DIVISION` bị phát hiện đều được ghi nhận vào `quarantined_fields` ngay cả trong chế độ batch, và bị loại bỏ 100% khỏi User Prompt của mọi node LLM.
- **Tác vụ cụ thể:**
  1. Cập nhật `src/brain_research/graph/nodes/evaluation_nodes.py`:
     - Trong khối `if current.simulation_batch:`, duyệt qua tất cả các phần tử trong `batch_evals`. Với mỗi phần tử không đạt (`not eval_item.passed`), gọi `is_quarantine_trigger_failure` và `extract_quarantine_culprits`.
     - Hợp nhất tất cả các culprits phát hiện được vào `output["quarantined_fields"]`.
  2. Cập nhật `src/brain_research/agents/alpha_agent.py`:
     - Trong `_resolve_thematic_fields`: Đảm bảo `all_excluded_fields` lấy hiệu tập hợp triệt để. Nếu một trường nằm trong `all_excluded_fields`, loại bỏ nó khỏi cả `prioritized`, `regular`, và vector search results.
     - Trong `_build_refinement_prompt` và `refine_candidate_with_llm`: Lọc sạch `quarantined_fields` khỏi `user_payload["available_catalog_context"]["thematic_fields"]`.
  3. Cập nhật `src/brain_research/application/generation.py`:
     - Đảm bảo `prompt_fields` loại bỏ toàn bộ các trường nằm trong `quarantined_fields` của state/packet.

### Phase 2: Khai Tử Fallback Chia Rank Cơ Học & Kích Hoạt Semantic Reprompt
- **Mục tiêu:** Chấm dứt vĩnh viễn việc sinh ra các biểu thức thô thiển dạng `divide(rank, rank)` và không âm thầm tráo đổi biểu thức của LLM.
- **Tác vụ cụ thể:**
  1. Cập nhật `src/brain_research/application/generation.py`:
     - Trong `_catalog_fallback_expressions`: Xóa `"divide"` khỏi `multifield_combiners` khi kết hợp với `multifield_unaries` (`rank`, `zscore`, `reverse`).
     - Chỉ cho phép `divide` khi kết hợp các trường ma trận gốc với mẫu số được bảo vệ: `divide(field_a, add(abs(field_b), 1.0))`.
     - Cấm tuyệt đối cấu trúc lồng chia `divide(divide(..., ...), ...)`.
  2. Cập nhật `src/brain_research/graph/nodes/expression_nodes.py`:
     - Khi biểu thức của LLM bị từ chối bởi `ExpressionSemanticGate` hoặc `StrictAstPreflightValidator`, không vội nhảy sang fallback cơ học.
     - Tạo cơ chế Reprompt có chẩn đoán lỗi cụ thể (ví dụ: `EXPRESSION_MISSING_INTENTS` hoặc `UNCONSTRAINED_DIVIDE`) gửi lại cho LLM để sửa chữa biểu thức kinh tế gốc.

### Phase 3: Tái Cấu Trúc Prompt Directive về Fitness & Anti-Frankenstein
- **Mục tiêu:** Cung cấp hiểu biết toán học định lượng chuẩn mực cho LLM trong System Prompt của cả `alpha_agent.py` và `generation.py`.
- **Tác vụ cụ thể:**
  1. Cập nhật System Prompt trong `src/brain_research/agents/alpha_agent.py`:
     - `reflect_and_decide_strategy`: Làm rõ quy tắc Fitness: *Turnover dưới 12.5% bị kẹp ở 0.125 nghĩa là không bị phạt. Không cố tình đẩy turnover lên bằng cách thêm nhiễu hoặc rút ngắn decay.*
     - Sửa mục 8 Multi-Horizon Signal Dynamics: *Không bao giờ trừ/cộng trực tiếp biến kế toán quý (ebitda, debt, equity) với biến đạo hàm rời rạc (`*_derivative`). Phải chuẩn hóa `group_zscore` và làm mượt thời gian riêng biệt từng nhân tố trước khi phối hợp.*
  2. Cập nhật System Prompt trong `refine_candidate_with_llm` và `refine_with_strategic_directive`:
     - Bổ sung khuyến nghị sử dụng các toán tử chuỗi thời gian phi tuyến tính: `ts_regression`, `ts_rank`, `signed_power`, `ts_decay_exp_window`.
     - Nhấn mạnh tương tác trực giao với biến giá/khối lượng thực (`returns`, `volume`, `adv20`, `vwap`) để căn thời điểm giao dịch thay vì dùng biến phái sinh thưa thớt.
  3. Cập nhật `evaluation_nodes.py`: Tinh gọn phản hồi `reflection_feedback` để phản ánh đúng lỗi định lượng cụ thể, tránh lặp lại văn bản lý thuyết sáo rỗng.

### Phase 4: Gia Cố Rào Chắn AST (AST Guards for Derivatives & Nesting Depth)
- **Mục tiêu:** Ngăn chặn các lỗi cấu trúc toán học ở cấp độ kiểm tra tĩnh AST.
- **Tác vụ cụ thể:**
  1. Cập nhật `src/brain_research/agents/ast_validator.py` và `src/brain_research/domain/transformations.py`:
     - Thêm kiểm tra `DiscreteDerivativeContinuityGuard`: Nếu một toán tử là `ts_delta` hoặc `ts_zscore`, kiểm tra xem đối số của nó có chứa trường dạng `*_derivative`, `*_diff` hay không. Nếu có và không bọc qua hàm làm mượt (`ts_mean`, `ts_decay_linear`), báo lỗi `DISCRETE_DERIVATIVE_TIMESERIES_UNSTABLE`.
     - Thêm kiểm tra `GroupOperatorNestingDepthGuard`: Đếm số lượng toán tử nhóm lồng nhau liên tiếp trên cùng một nhánh. Nếu $> 2$, báo lỗi `EXCESSIVE_GROUP_OPERATOR_NESTING` để buộc LLM đơn giản hóa và bảo toàn biên độ tín hiệu.

### Phase 5: Kiểm Thử Đơn Vị (TDD), Đo Kiểm Đoạn Mã & Nghiệm Thu
- **Mục tiêu:** Đảm bảo 100% các sửa đổi đều có kiểm thử hồi quy và đạt chuẩn coverage.
- **Tác vụ cụ thể:**
  1. Tạo file test mới `tests/unit/test_audit_remediation_trace_f1402f52.py`:
     - Test 1: Kiểm tra batch evaluation trích xuất đúng `quarantined_fields` khi candidate dính `CONCENTRATED_WEIGHT`.
     - Test 2: Kiểm tra `_resolve_thematic_fields` và prompt building loại bỏ hoàn toàn các trường trong `quarantined_fields`.
     - Test 3: Kiểm tra `_catalog_fallback_expressions` không bao giờ sinh ra biểu thức dạng `divide(rank, rank)` hoặc `divide(divide(...))`.
     - Test 4: Kiểm tra AST Validator chặn biểu thức dùng `ts_delta(analyst_revision_rank_derivative, 5)` mà không có làm mượt.
     - Test 5: Kiểm tra AST Validator chặn biểu thức lồng 3 tầng group operators `group_neutralize(group_rank(group_zscore(...)))`.
     - Test 6: Kiểm tra System Prompt của Strategist và Modeler chứa đúng nội dung hướng dẫn về Fitness floor 0.125 và chống Frankenstein Expression.
  2. Chạy kiểm thử: `uv run pytest tests/unit/test_audit_remediation_trace_f1402f52.py -q`.
  3. Kiểm tra linting và typing: `uv run ruff check src tests main.py` và `uv run mypy src/brain_research main.py`.

---

## 3. Rủi Ro & Kế Hoạch Giảm Thiểu (Risks & Mitigations)

| Rủi ro | Mức độ | Kế hoạch Giảm thiểu |
| :--- | :---: | :--- |
| **Rủi ro 1: LLM không sửa được khi Reprompt dẫn tới treo vòng** | Trung bình | Đặt giới hạn `max_repair_attempts <= 2`. Nếu sau 2 lần vẫn lỗi, kích hoạt fallback an toàn (chỉ dùng các toán tử an toàn đã qua kiểm định, tuyệt đối không chia rank). |
| **Rủi ro 2: Chặn `*_derivative` làm giảm số lượng biểu thức sinh ra** | Thấp | Không cấm dùng biến `*_derivative`, chỉ cấm đưa trực tiếp vào `ts_delta`/`ts_zscore` mà không làm mượt; LLM vẫn có thể dùng `group_rank` hoặc làm mượt trước. |
| **Rủi ro 3: Bỏ sót trường quarantine ở các điểm tích hợp khác** | Trung bình | Kiểm tra tập trung ở tầng `GraphStateModel` và các adapter compiler trước khi sinh prompt. |

---

## 4. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

- [ ] Toàn bộ các trường trong `quarantined_fields` bị lọc sạch khỏi Prompt trong `AlphaRefinementResponse` và `expression_agent`.
- [ ] Fallback pool `_catalog_fallback_expressions` không còn bất kỳ biểu thức nào chứa `divide(rank, ...)` hoặc `divide(divide(...))`.
- [ ] AST Validator phát hiện và từ chối các biểu thức lồng $> 2$ tầng group operators hoặc dùng `ts_delta`/`ts_zscore` trực tiếp trên `*_derivative`.
- [ ] System prompt được chuẩn hóa 100% tiếng Anh, phản ánh đúng cơ chế toán học Fitness floor 0.125.
- [ ] Toàn bộ unit tests mới trong `tests/unit/test_audit_remediation_trace_f1402f52.py` đạt 100% PASS.
- [ ] Không có lỗi linting (`ruff check`) hoặc type checking (`mypy`).
- [ ] Ghi nhận Quyết định Kiến trúc ADR-139 vào `docs/decisions/` và cập nhật Timeline trong `docs/decisions/README.md`.
