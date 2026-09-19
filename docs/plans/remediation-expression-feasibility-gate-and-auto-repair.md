# Kế hoạch Triển khai — Tự động Sửa lỗi AST, Tối ưu hóa Cổng Khả thi Biểu thức & Nới lỏng Quy chuẩn Vệ sinh (Auto-Repair AST, Feasibility Gate Optimization & Hygiene Relaxation)

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-08  
**Mục tiêu:** Loại bỏ các điểm nghẽn nghiêm trọng trong quy trình sinh và kiểm duyệt biểu thức alpha (giảm tỷ lệ loại bỏ ứng viên trước mô phỏng từ >80% xuống <15%) thông qua 4 trụ cột kỹ thuật: (1) Tự động ổn định hóa mẫu số unconstrained divide bằng biến đổi AST, (2) Cho phép hoàn thành một phần ý niệm (Partial Intent Fulfillment) trong ExpressionFeasibilityGate, (3) Bổ sung cơ chế biện minh dựa trên Brain Catalog cho khả năng chuyển giao nguồn (Catalog-Grounded Source Transferability Justification), và (4) Tách biệt kiểm tra độ sâu lồng rank (Rank Nesting) với số lượng rank song song (Parallel Rank) trong quy chuẩn vệ sinh biểu thức.  
**Nguồn tham chiếu:**
- `docs/specs/remediation-expression-feasibility-gate-and-auto-repair.md`
- `docs/plans/worldquant-brain-two-branch-trap-remediation-plan.md`
- `src/brain_research/application/generation.py`
- `src/brain_research/application/pipeline_contracts.py`
- `src/brain_research/application/ast_validator.py`
- `src/brain_research/domain/transformations.py`
- `src/brain_research/graph/nodes/expression_nodes.py`
- `src/brain_research/graph/nodes/hypothesis_contract.py`
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`  
**Assumption:**
- Biến đổi AST tự động ổn định hóa mẫu số (`add(abs(denom), 0.0001)` hoặc `max(abs(denom), 0.001)`) bảo toàn hoàn toàn ý nghĩa kinh tế và cấu trúc logic của biểu thức mà không làm sai lệch tín hiệu alpha.
- Một biểu thức bao phủ từ 1 ý niệm (hoặc >= 33% số intents trong Hypothesis Card) là một biến thể nhân tố đơn lẻ hoặc đa nhân tố hợp lệ của giả thuyết, xứng đáng được đưa vào mô phỏng thực nghiệm.
- Brain Catalog metadata là chân lý xác thực cuối cùng; khi các trường trong `field_intent_map` có trạng thái `SUPPORTED`, giả thuyết có đủ căn cứ thực nghiệm để chuyển giao ngay cả khi bài báo nghiên cứu gốc có chất lượng suy giảm (`degraded`/`synthetic_fallback`).
- Các mô hình alpha định lượng đa nhân tố thường kết hợp từ 3 đến 5 toán tử `rank` song song độc lập. Việc chặn cứng `rank_count > 2` trước đây là một hạn chế không chính xác về mặt toán học.  
**Câu hỏi mở:** Có nên ghi nhận cảnh báo mức độ nhẹ (Telemetry Warning) khi kích hoạt Partial Intent Fulfillment để theo dõi độ phủ ý niệm trong báo cáo vòng lặp nghiên cứu hay không? (Đề xuất: Có, lưu `intent_coverage_ratio` vào telemetry và metadata của ứng viên).  
**Người/agent tạo:** Technical Remediation & Documentation Subagent  
**Change log:** 2026-09-08 — Khởi tạo kế hoạch triển khai chi tiết cho đợt khắc phục Expression Feasibility Gate, AST Auto-Repair và Hygiene Relaxation.

---

## 1. Bối cảnh & Phân tích Điểm nghẽn Cốt lõi (Problem Statement & Bottleneck Analysis)

Trong quá trình vận hành nghiên cứu alpha tự động (Autonomous Research Loop), hệ thống ghi nhận tỷ lệ ứng viên bị chặn trước khi vào bước mô phỏng (Simulation Gate) lên tới hơn 80%. Phân tích truy vết (Telemetry & Audit Trails) chỉ ra 4 nguyên nhân gốc rễ:

```
[LLM Candidate Generation]
           │
           ▼
[1. Unconstrained Divide] ──(Chặn vô cớ)──► Lỗi UNCONSTRAINED_DIVIDE (Thiếu add(abs(d), 0.0001))
           │
           ▼
[2. Intent All-or-Nothing] ──(Chặn vô cớ)──► Lỗi EXPRESSION_MISSING_INTENT (Bắt buộc đủ 100% intents)
           │
           ▼
[3. Source Transfer Trap] ──(Chặn vô cớ)──► Lỗi SOURCE_TRANSFERABILITY (Packet degraded dù Catalog SUPPORTED)
           │
           ▼
[4. Rank Hygiene Trap] ──(Chặn vô cớ)──► Lỗi "too many rank transforms" (Đếm chuỗi thô rank > 2)
           │
           ▼
[Remote Brain Simulation] (Bị bỏ đói tài nguyên, hàng đợi rỗng, fallback liên tục)
```

1. **Điểm nghẽn 1 — Lỗi `UNCONSTRAINED_DIVIDE` do thiếu tự động sửa chữa mẫu số**:
   - Mô hình ngôn ngữ lớn (LLM) thường sinh ra phép chia toán học tự nhiên `divide(numerator, denominator)` hoặc `(a / b)`.
   - `ExpressionFeasibilityGate` và `StrictAstPreflightValidator` phát hiện mẫu số chưa được bảo vệ chống chia cho 0 (`unconstrained divide`) và lập tức loại bỏ ứng viên thay vì tự động ổn định hóa mẫu số.
   - Mặc dù hàm `stabilize_unstable_denominators` đã tồn tại trong `domain/transformations.py`, nó chưa được kích hoạt tự động ngay tại phễu đón nhận biểu thức thô từ LLM trước khi chuyển qua Feasibility Gate.

2. **Điểm nghẽn 2 — Lỗi `EXPRESSION_MISSING_INTENT` do tư duy "Được tất cả hoặc Không có gì" (All-or-Nothing Intent Coverage)**:
   - Khi `CanonicalHypothesisCard` chứa 3 hoặc 4 ý niệm (ví dụ: `['momentum', 'volatility', 'sentiment']`), LLM thường khám phá các biến thể nhân tố đơn (chỉ dùng `momentum`) hoặc song nhân tố (`momentum + volatility`) trong từng công thức con.
   - Logic kiểm tra hiện tại trong `ExpressionFeasibilityGate` đánh dấu `blocking_gate = "REQUIRED_INTENT_COVERAGE"` ngay khi thiếu bất kỳ 1 ý niệm nào (`missing_intents`), dẫn đến việc hủy bỏ hàng loạt công thức alpha chất lượng cao.

3. **Điểm nghẽn 3 — Bẫy `SOURCE_TRANSFERABILITY: NOT_TRANSFERABLE` khi bài báo nghiên cứu bị suy giảm chất lượng**:
   - Khi gói nghiên cứu (`ResearchPacket`) có `evidence_quality = DEGRADED` hoặc `SYNTHETIC_FALLBACK` (do lỗi tải bài báo arXiv/NBER), bộ đánh giá `SourceTransferabilityEvaluator` gán trạng thái `NOT_TRANSFERABLE`.
   - Dù `field_intent_map` đã khớp thành công 100% các trường dữ liệu hợp lệ trong Brain Catalog (`status = SUPPORTED`), `ExpressionFeasibilityGate` ở chế độ `enforced` vẫn chặn 100% ứng viên, làm tê liệt toàn bộ vòng lặp nghiên cứu.

4. **Điểm nghẽn 4 — Bẫy Quy chuẩn Vệ sinh `too many rank transforms` do đếm chuỗi thô**:
   - Bộ lọc vệ sinh tại `generation.py` sử dụng phương thức đếm chuỗi đơn giản `norm_expr.lower().count("rank(") > 2` để loại bỏ biểu thức.
   - Điều này triệt tiêu các mô hình định lượng đa nhân tố tuyến tính tiêu chuẩn như `add(rank(f1), add(rank(f2), rank(f3)))` (có 3 toán tử rank song song hoàn toàn hợp lệ và an toàn).
   - Vấn đề thực sự của toán tử rank là **độ sâu lồng nhau** (`rank(rank(rank(x)))` làm méo mó phân phối xác suất), chứ không phải số lượng rank song song ở các nhánh độc lập.

---

## 2. 4 Trụ cột Kỹ thuật Chi tiết (Four Technical Pillars)

### 2.1. Trụ cột 1: Auto-Repair Unconstrained Denominators & AST Sanitization
- **Vị trí tác động**: `src/brain_research/application/generation.py`, `src/brain_research/graph/nodes/expression_nodes.py`, `src/brain_research/domain/transformations.py`.
- **Cơ chế hoạt động**:
  1. Ngay khi nhận danh sách biểu thức thô (`raw_expressions`) từ LLM Provider, hệ thống lập tức thực hiện tiền xử lý AST Auto-Repair.
  2. Áp dụng `stabilize_unstable_denominators(raw_expr, catalog=self.catalog)` để tự động quét toàn bộ các nút `divide` trong cây AST.
  3. Nếu mẫu số chưa có cơ chế bảo vệ (`_is_already_stabilized_denom == False`), tự động bọc mẫu số thành `add(abs(denominator), 0.0001)` hoặc `max(abs(denominator), 0.001)`.
  4. Chuẩn hóa lại biểu thức qua `ExpressionCompiler.validate()` trước khi đưa vào Feasibility Gate và các bộ lọc tiếp theo.

```python
# Sơ đồ quy trình Auto-Repair mẫu số
Raw LLM Expression: "divide(ts_mean(close, 5), ts_std_dev(close, 20))"
                     │
                     ▼
AST Parser & Tree Traversal (Detect unconstrained divide)
                     │
                     ▼
AST Rewriter: wrap denominator with add(abs(...), 0.0001)
                     │
                     ▼
Stabilized Expression: "divide(ts_mean(close, 5), add(abs(ts_std_dev(close, 20)), 0.0001))"
                     │
                     ▼
Pass to ExpressionFeasibilityGate & AST Preflight
```

### 2.2. Trụ cột 2: Partial Intent Fulfillment trong ExpressionFeasibilityGate
- **Vị trí tác động**: `src/brain_research/application/pipeline_contracts.py`.
- **Cơ chế hoạt động**:
  1. Tính toán danh sách ý niệm được bao phủ (`covered_intents`) và ý niệm còn thiếu (`missing_intents`).
  2. **Quy tắc chấp nhận mới**:
     - Nếu `len(covered_intents) >= 1` (hoặc tỷ lệ bao phủ `len(covered_intents) / len(required_intents) >= 0.33`): Biểu thức được coi là **HỢP LỆ (Admitted)** vì đã khai thác thành công ít nhất một khía cạnh cốt lõi của giả thuyết.
     - `blocking_gate` KHÔNG bị gán giá trị `"REQUIRED_INTENT_COVERAGE"`.
     - `simulation_allowed` trả về `True`.
     - `missing_intents` vẫn được ghi nhận trong danh sách lý do/metadata để phục vụ truy vết telemetry và định hướng đột biến tiếp theo (Reflection Loop).
  3. **Quy tắc chặn nghiêm ngặt**:
     - CHỈ chặn khi `len(covered_intents) == 0` (hoàn toàn không chứa bất kỳ ý niệm nào của giả thuyết), gán `blocking_gate = "REQUIRED_INTENT_COVERAGE"` với lý do `"EXPRESSION_MISSING_ALL_INTENTS"`.

### 2.3. Trụ cột 3: Catalog-Grounded Justification cho Source Transferability
- **Vị trí tác động**: `src/brain_research/application/pipeline_contracts.py`, `src/brain_research/graph/nodes/hypothesis_nodes.py`.
- **Cơ chế hoạt động**:
  1. Trong quá trình đánh giá `SourceTransferabilityEvaluator.evaluate()` hoặc kiểm tra tại `ExpressionFeasibilityGate.check()`:
  2. Nếu `card.transferability_status` ban đầu là `NOT_TRANSFERABLE` hoặc `UNVERIFIED` do chất lượng bài báo (`evidence_quality` là `DEGRADED`/`SYNTHETIC_FALLBACK` hoặc thiếu trùng lặp từ khóa claims), nhưng:
     - `field_intent_map` tương ứng có `status == IntentMapStatus.SUPPORTED`.
     - Các trường dữ liệu được gán (`selected_fields`) là trường dữ liệu chính thống (`metadata_authoritative == True`) tồn tại trong Brain Catalog.
  3. Hệ thống tự động nâng cấp trạng thái chuyển giao thành:
     `TransferabilityStatus.TRANSFERABLE_WITH_JUSTIFICATION`
  4. Ghi nhận lý do định lượng:
     `"Transferred with Catalog-Grounded Justification: academic research packet is degraded/synthetic, but active Brain catalog authoritatively supports required intents with verified fields."`
  5. Cho phép `ExpressionFeasibilityGate` phê duyệt ứng viên vào bước mô phỏng mà không bị chặn ở cổng `SOURCE_TRANSFERABILITY`.

### 2.4. Trụ cột 4: Tách biệt Rank Nesting và Parallel Rank Hygiene
- **Vị trí tác động**: `src/brain_research/application/generation.py`, `src/brain_research/application/ast_validator.py`.
- **Cơ chế hoạt động**:
  1. Xây dựng hàm kiểm tra cấu trúc AST chuyên biệt: `analyze_rank_topology(ast_node) -> tuple[int, int]`, trả về `(max_nested_depth, parallel_count)`.
  2. Phân biệt rõ ràng 2 chỉ số:
     - **Độ sâu lồng nhau (Rank Nesting Depth)**: Số cấp toán tử `rank` nằm bên trong đối số của một toán tử `rank` khác (ví dụ: `rank(rank(x))` có depth = 2; `rank(rank(rank(x)))` có depth = 3).
     - **Số lượng rank song song (Parallel Rank Count)**: Tổng số toán tử `rank` xuất hiện ở các nhánh độc lập trong biểu thức đa nhân tố (ví dụ: `add(rank(a), add(rank(b), rank(c)))` có depth = 1, parallel count = 3).
  3. **Quy tắc kiểm duyệt mới**:
     - Cho phép tối đa **4 đến 5 toán tử rank song song** (`parallel_count <= 5`) để hỗ trợ mô hình đa nhân tố chất lượng cao.
     - Nghiêm cấm và loại bỏ các biểu thức có **độ sâu lồng rank vượt quá ngưỡng** (`max_nested_depth > 2` hoặc `> 3`), ghi nhận lỗi `"excessive nested rank depth"`.
     - Loại trừ toán tử `ts_rank` (chuỗi thời gian) và `group_rank` (nhóm ngành) khỏi việc tính nhầm vào toán tử `rank` mặt cắt ngang.

---

## 3. Kế hoạch Triển khai theo Giai đoạn (Phased Implementation Plan)

Triển khai theo quy trình Test-Driven Development (TDD) nghiêm ngặt với 5 giai đoạn rõ ràng:

```
[Phase 1: TDD Red Phase] ──► Viết unit tests chứng minh 4 điểm nghẽn và kỳ vọng mới
           │
           ▼
[Phase 2: Pillar 1 Auto-Repair] ──► Nâng cấp transformations.py & generation.py
           │
           ▼
[Phase 3: Pillar 2 & 3 Gate Optimization] ──► Nâng cấp pipeline_contracts.py
           │
           ▼
[Phase 4: Pillar 4 Hygiene Relaxation] ──► Nâng cấp ast_validator.py & generation.py
           │
           ▼
[Phase 5: Verification & Full Regression] ──► Chạy toàn bộ test suite, kiểm tra coverage >= 80%
```

### Phase 1: Chuẩn bị Test-Driven Development (TDD Red Phase)
- **Mục tiêu**: Xây dựng bộ test suite hoàn chỉnh mô phỏng chính xác các ca lỗi hiện tại và xác định rõ ràng hành vi kỳ vọng mới.
- **Các file test cần tạo / cập nhật**:
  1. `tests/unit/test_auto_repair_ast.py`:
     - Test tự động bọc mẫu số cho các biểu thức: `divide(a, b)`, `divide(ts_mean(x, 5), ts_std_dev(y, 10))`, `a / b`.
     - Test không bọc lặp lại nếu mẫu số đã an toàn: `divide(a, add(abs(b), 0.001))`.
     - Test bảo toàn cú pháp và tính chuẩn hóa của biểu thức sau khi sửa chữa.
  2. `tests/unit/test_feasibility_partial_intents.py`:
     - Test card có 3 required intents `['momentum', 'volatility', 'sentiment']`.
     - Test biểu thức chỉ chứa trường của intent `'momentum'` -> Feasibility Gate phê duyệt (`simulation_allowed = True`).
     - Test biểu thức không chứa bất kỳ trường nào của cả 3 intents -> Bị chặn với lỗi `EXPRESSION_MISSING_ALL_INTENTS`.
  3. `tests/unit/test_source_transferability_catalog_justification.py`:
     - Test packet có `evidence_quality = DEGRADED` nhưng `field_intent_map` có `status = SUPPORTED` -> Tự động cấp `TRANSFERABLE_WITH_JUSTIFICATION` và Feasibility Gate không chặn.
  4. `tests/unit/test_rank_hygiene_topology.py`:
     - Test biểu thức đa nhân tố `add(rank(f1), add(rank(f2), rank(f3)))` (3 parallel ranks) -> Được chấp nhận (Hygienic).
     - Test biểu thức lồng sâu `rank(rank(rank(f1)))` (nested depth = 3) -> Bị loại bỏ với lỗi nested rank depth.
- **Hành động**: Chạy pytest để xác nhận các test mới ở trạng thái Red (Fail có chủ đích).

### Phase 2: Triển khai Trụ cột 1 — Auto-Repair Unconstrained Denominators
- **Mục tiêu**: Tích hợp cơ chế tự động sửa chữa mẫu số vào quy trình sinh biểu thức.
- **Nhiệm vụ cụ thể**:
  1. Củng cố hàm `stabilize_unstable_denominators` trong `src/brain_research/domain/transformations.py`, hỗ trợ xử lý cả dạng hàm `divide(a, b)` và dạng toán tử infix `a / b`.
  2. Tích hợp tiền xử lý trong `AlphaGenerator._generate_structured_candidates` tại `src/brain_research/application/generation.py`: Chạy `stabilize_unstable_denominators` trên từng biểu thức thô từ LLM trước khi gọi `self.compiler.validate()`.
  3. Cập nhật `_expression_agent` trong `src/brain_research/graph/nodes/expression_nodes.py` để đảm bảo mọi ứng viên fallback hoặc candidate queue đều được tự động ổn định hóa mẫu số.
- **Kiểm chứng**: Chạy `uv run pytest tests/unit/test_auto_repair_ast.py -q` -> Toàn bộ pass (Green).

### Phase 3: Triển khai Trụ cột 2 & Trụ cột 3 — Tối ưu hóa Feasibility Gate & Transferability
- **Mục tiêu**: Xóa bỏ bẫy All-or-Nothing Intent và bẫy Source Transferability khi có sự hỗ trợ của Catalog.
- **Nhiệm vụ cụ thể**:
  1. Chỉnh sửa `ExpressionFeasibilityGate.check()` trong `src/brain_research/application/pipeline_contracts.py`:
     - Kiểm tra `len(covered_intents)`. Nếu `len(covered_intents) > 0`, KHÔNG gán `blocking_gate = "REQUIRED_INTENT_COVERAGE"`.
     - Chỉ gán `blocking_gate` khi `len(covered_intents) == 0` và thêm lý do `"EXPRESSION_MISSING_ALL_INTENTS"`.
  2. Bổ sung logic Catalog Justification trong `SourceTransferabilityEvaluator.evaluate()` và `ExpressionFeasibilityGate.check()`:
     - Nếu `packet.evidence_quality` bị suy giảm hoặc claims không liên kết hoàn hảo, nhưng `intent_map.status == IntentMapStatus.SUPPORTED` và các trường được chọn có `metadata_authoritative == True`:
     - Chuyển `card.transferability_status` thành `TransferabilityStatus.TRANSFERABLE_WITH_JUSTIFICATION`.
     - Thiết lập `is_transferable = True`.
- **Kiểm chứng**: Chạy `uv run pytest tests/unit/test_feasibility_partial_intents.py tests/unit/test_source_transferability_catalog_justification.py -q` -> Toàn bộ pass (Green).

### Phase 4: Triển khai Trụ cột 4 — Tách biệt Rank Nesting & Parallel Rank Hygiene
- **Mục tiêu**: Cho phép alpha đa nhân tố kết hợp tối đa 4-5 rank song song và chỉ chặn rank lồng nhau sâu.
- **Nhiệm vụ cụ thể**:
  1. Bổ sung hàm phân tích hình học rank AST trong `src/brain_research/application/ast_validator.py`:
     - `compute_rank_nesting_depth(ast_node: ASTNode) -> int`
     - `count_parallel_rank_operators(ast_node: ASTNode) -> int`
  2. Cập nhật bộ lọc vệ sinh biểu thức trong `src/brain_research/application/generation.py`:
     - Thay thế phép đếm chuỗi thô `low.count("rank(") > 2` bằng kiểm tra AST topology.
     - Chặn khi `nested_depth > 2` (hoặc `> 3`).
     - Cho phép `parallel_rank_count <= 5`.
     - Loại trừ `ts_rank` và `group_rank` khỏi việc tính toán sai lệch.
- **Kiểm chứng**: Chạy `uv run pytest tests/unit/test_rank_hygiene_topology.py -q` -> Toàn bộ pass (Green).

### Phase 5: Xác minh Toàn diện, Benchmarking & Tích hợp Hệ thống
- **Mục tiêu**: Đảm bảo toàn bộ hệ thống hoạt động ổn định, không có lỗi hồi quy (regression) và đáp ứng tất cả các tiêu chí chất lượng.
- **Nhiệm vụ cụ thể**:
  1. Chạy toàn bộ test suite: `uv run pytest -q`.
  2. Kiểm tra coverage đạt chuẩn >= 80%: `uv run pytest --cov=src --cov-report=term-missing`.
  3. Chạy linter và type checker: `uv run ruff check src tests main.py` và `uv run mypy src/brain_research main.py`.
  4. Đo lường tỷ lệ ứng viên vượt qua Feasibility Gate trong mô phỏng nội bộ để xác nhận tỷ lệ drop-off giảm từ >80% xuống <15%.

---

## 4. Tiêu chí Nghiệm thu (Acceptance Criteria: AC-1 đến AC-7)

| Mã AC | Tên Tiêu chí | Mô tả Chi tiết & Điều kiện Đạt | Phương pháp Kiểm chứng |
|:---|:---|:---|:---|
| **AC-1** | **Tự động Ổn định Mẫu số (AST Auto-Repair)** | Mọi biểu thức chứa phép chia chưa được bảo vệ (`divide(a, b)` hoặc `a / b`) được tự động biến đổi thành `divide(a, add(abs(b), 0.0001))` hoặc `divide(a, max(abs(b), 0.001))` mà không gây lỗi cú pháp AST. | Unit test kiểm tra AST rewriting trên tập 20 biểu thức mẫu đa dạng. |
| **AC-2** | **Triệt tiêu Lỗi UNCONSTRAINED_DIVIDE** | Tỷ lệ loại bỏ ứng viên do lỗi `UNCONSTRAINED_DIVIDE` tại ExpressionFeasibilityGate và AST Validator giảm về 0% đối với các biểu thức có thể sửa chữa được. | Test pipeline flow: 100% biểu thức chia hợp lệ vượt qua gate an toàn. |
| **AC-3** | **Chấp nhận Hoàn thành Ý niệm Một phần** | Biểu thức chứa ít nhất 1 ý niệm (hoặc >= 33% số required intents) trong Hypothesis Card được Feasibility Gate chấp thuận (`simulation_allowed = True`), không bị gán `blocking_gate`. | Test card có 3 intents, biểu thức chứa 1 intent được chấp thuận và gán đúng metadata. |
| **AC-4** | **Chặn Triệt để Thiếu Toàn bộ Ý niệm** | Chỉ khi biểu thức hoàn toàn không chứa bất kỳ ý niệm nào của giả thuyết (`len(covered_intents) == 0`), Feasibility Gate mới kích hoạt chặn với mã lý do `EXPRESSION_MISSING_ALL_INTENTS`. | Test biểu thức chứa các trường hoàn toàn lệch khỏi card bị chặn chính xác. |
| **AC-5** | **Catalog-Grounded Transferability** | Khi gói nghiên cứu có `evidence_quality = DEGRADED` hoặc `SYNTHETIC_FALLBACK` nhưng `field_intent_map` có `status = SUPPORTED`, hệ thống cấp quyền `TRANSFERABLE_WITH_JUSTIFICATION` và cho phép mô phỏng. | Test tích hợp với degraded research packet và verified catalog fields. |
| **AC-6** | **Nới lỏng Rank Song song Đa nhân tố** | Cho phép tối đa 4 đến 5 toán tử `rank` song song độc lập trong các mô hình đa nhân tố tuyến tính (ví dụ: `add(rank(a), add(rank(b), rank(c)))`) mà không bị phạt điểm hoặc từ chối vệ sinh. | Test hygiene validator với các biểu thức 3-way, 4-way, 5-way parallel rank. |
| **AC-7** | **Chặn Nghiêm ngặt Rank Lồng nhau Sâu** | Biểu thức có độ sâu lồng rank vượt quá 2 (`rank(rank(rank(x)))`) bị từ chối với lý do rõ ràng về độ sâu lồng nhau, không đánh đồng với rank song song. | Test AST topology validator từ chối biểu thức nested rank depth > 2. |

---

## 5. Ma trận Rủi ro & Chiến lược Giảm thiểu (Risk Matrix & Mitigation)

| STT | Rủi ro Tiềm ẩn | Mức độ | Khả năng | Biện pháp Kiểm soát & Phòng ngừa | Kế hoạch Dự phòng |
|:---|:---|:---:|:---:|:---|:---|
| **R-1** | **Biến đổi AST làm sai lệch ngữ nghĩa gốc**: Bọc mẫu số làm thay đổi tính chất toán học của phân phối tín hiệu. | Trung bình | Thấp | Sử dụng hằng số vô cùng bé `0.0001` (hoặc `0.001` cho max) để giá trị gần như không đổi khi mẫu số khác 0, chỉ kích hoạt hiệu ứng bảo vệ khi mẫu số tiệm cận 0. | Cung cấp cờ cấu hình `AUTO_REPAIR_EPSILON` cho phép tinh chỉnh ngưỡng bảo vệ. |
| **R-2** | **Trôi dạt giả thuyết do Partial Intent**: Ứng viên chỉ dùng 1 intent phụ làm sai lệch mục tiêu nghiên cứu chính của giả thuyết. | Trung bình | Trung bình | `FieldIntentMapper` tiếp tục ưu tiên các trường thuộc intent cốt lõi; ghi chú `missing_intents` vào telemetry để Reflection Loop bù đắp trong các vòng lặp sau. | Nếu phát hiện trôi dạt trên thực tế, nâng ngưỡng tối thiểu lên bao phủ bắt buộc ít nhất 1 Primary Core Intent. |
| **R-3** | **Quá tải tài nguyên mô phỏng**: Việc nới lỏng cổng khả thi khiến số lượng ứng viên vào mô phỏng tăng vọt. | Cao | Trung bình | Giữ nguyên cơ chế giới hạn số lượng ứng viên đa dạng (`_select_diverse_expressions` với `max_candidates`) và kiểm tra trùng lặp ngữ nghĩa (`semantic_signature`). | Kích hoạt dynamic candidate queue bounding để giới hạn số lượng mô phỏng mỗi vòng lặp. |
| **R-4** | **Phức tạp tính toán khi phân tích AST Rank Topology**: Quét cây AST phân biệt nested vs parallel làm chậm quá trình tiền xử lý. | Thấp | Rất thấp | Cây AST của biểu thức alpha FASTEXPR có độ sâu tối đa < 15 nút; thuật toán đệ quy duyệt cây mất < 0.1ms cho mỗi biểu thức. | Đệm kết quả phân tích AST vào thuộc tính của ASTNode trong quá trình parse ban đầu. |

---

## 6. Điều kiện Rollback & Tiêu chí Dừng Khẩn cấp (Rollback & Stop Conditions)

### 6.1. Điều kiện Kích hoạt Rollback Tức thì
Nếu xuất hiện bất kỳ điều kiện nào dưới đây sau khi triển khai, tiến hành rollback mã nguồn về phiên bản ổn định trước đó:
1. Xuất hiện lỗi cú pháp AST nghiêm trọng (`SyntaxError`, `ASTParseException`) trên các biểu thức đã qua Auto-Repair làm sập tiến trình worker.
2. Tỷ lệ mô phỏng thất bại từ phía WorldQuant Brain Direct API do lỗi cú pháp tăng đột biến > 5%.
3. Xuất hiện biểu thức trôi dạt hoàn toàn không liên quan đến giả thuyết vượt qua Feasibility Gate (vi phạm Semantic Parity).
4. Suy giảm độ bao phủ kiểm thử (Test Coverage) xuống dưới ngưỡng tiêu chuẩn 80%.

### 6.2. Quy trình Rollback & Khôi phục
1. **Dừng vòng lặp nghiên cứu**: Chạy lệnh `uv run python main.py emergency-stop` hoặc kích hoạt Soft Pause `uv run python main.py pause`.
2. **Khôi phục mã nguồn**: Hoàn nguyên các commit thuộc phạm vi đợt cải tiến thông qua git revert có kiểm soát:
   - `git checkout <stable-commit-hash> -- src/brain_research/application/generation.py src/brain_research/application/pipeline_contracts.py src/brain_research/application/ast_validator.py`
3. **Xác thực lại hệ thống**: Chạy `uv run pytest tests/unit -m "not slow" -q` để đảm bảo hệ thống trở về trạng thái cơ sở an toàn.
4. **Báo cáo sự cố**: Ghi nhận nhật ký sự cố vào `docs/reports/` và thông báo cho supervisor.
