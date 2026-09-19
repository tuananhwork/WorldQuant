# Đặc tả Kỹ thuật — Tự động Sửa lỗi AST, Tối ưu hóa Cổng Khả thi Biểu thức & Nới lỏng Quy chuẩn Vệ sinh (Auto-Repair AST, Feasibility Gate Optimization & Hygiene Relaxation)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-08  
**Mục tiêu:** Đặc tả chi tiết kiến trúc dữ liệu, thuật toán biến đổi AST tự động ổn định hóa mẫu số, hợp đồng đánh giá độ phủ ý niệm một phần (Partial Intent Fulfillment) trong ExpressionFeasibilityGate, cơ chế biện minh chuyển giao nguồn dựa trên Brain Catalog (Catalog-Grounded Source Transferability Justification), và chuẩn hóa phân tích hình học cây AST để tách biệt độ sâu lồng rank với số lượng rank song song trong mô hình alpha đa nhân tố.  
**Nguồn tham chiếu:**
- `docs/plans/remediation-expression-feasibility-gate-and-auto-repair.md`
- `src/brain_research/application/generation.py`
- `src/brain_research/application/pipeline_contracts.py`
- `src/brain_research/application/ast_validator.py`
- `src/brain_research/domain/transformations.py`
- `src/brain_research/domain/alpha.py`
- `src/brain_research/domain/models.py`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`  
**Assumption:**
- Cú pháp biểu thức tuân thủ ngữ pháp FASTEXPR của WorldQuant Brain.
- Tất cả các phép biến đổi cây AST duy trì tính bất biến (Immutability): luôn tạo mới các đối tượng nút ASTNode thay vì thay đổi trực tiếp trên cây hiện có.
- Metadata trong Brain Catalog (`BrainCatalog`) là nguồn chân lý duy nhất để xác thực tính hợp lệ của trường dữ liệu và toán tử.
- Việc ổn định hóa mẫu số với hằng số epsilon vô cùng nhỏ (`add(abs(d), 0.0001)` hoặc `max(abs(d), 0.001)`) không làm suy giảm tính đơn điệu của tín hiệu xếp hạng (rank monotonicity).  
**Câu hỏi mở:** Có nên cấu hình hóa các giá trị epsilon (`0.0001` cho `add`, `0.001` cho `max`) trong `PipelineSettings` hay giữ giá trị mặc định cứng? (Đề xuất: Đặt giá trị mặc định an toàn chuẩn hóa, cho phép tùy biến qua settings khi cần).  
**Người/agent tạo:** Technical Remediation & Documentation Subagent  
**Change log:** 2026-09-08 — Khởi tạo đặc tả kỹ thuật chi tiết cho đợt nâng cấp toàn diện Auto-Repair AST, Feasibility Gate Optimization và Hygiene Relaxation.

---

## 1. Kiến trúc Tổng quan & Sơ đồ Tương tác Thành phần (System Architecture & Data Flow)

Kiến trúc xử lý biểu thức alpha từ khi LLM sinh ra cho đến khi vào hệ thống mô phỏng (Brain Direct API / Fast Simulation Engine) được tái cấu trúc thành 4 tầng phòng thủ và hỗ trợ tuần tự:

```
┌─────────────────────────────────────────────────────────────────────────┐
│                      1. LLM Generation Layer                            │
│  - Sinh danh sách biểu thức thô từ Hypothesis, Memory, Catalog          │
└────────────────────────────────────┬────────────────────────────────────┘
                                     │ (Raw Expressions)
                                     ▼
┌─────────────────────────────────────────────────────────────────────────┐
│              2. AST Auto-Repair & Sanitization Layer                    │
│  - Quét & nhận diện Unconstrained Denominators                         │
│  - Biến đổi AST: bọc mẫu số với add(abs(denom), 0.0001) hoặc max(...)    │
│  - AST Normalization & Initial Syntax Validation                        │
└────────────────────────────────────┬────────────────────────────────────┘
                                     │ (Stabilized & Normalized Expressions)
                                     ▼
┌─────────────────────────────────────────────────────────────────────────┐
│              3. Expression Feasibility Gate Layer                       │
│  - Card Parity & Catalog Metadata Authoritative Check                   │
│  - Catalog-Grounded Justification for Source Transferability             │
│  - Partial Intent Fulfillment (Chấp nhận khi covered_intents >= 1)      │
│  - Chặn nghiêm ngặt: len(covered_intents) == 0 (MISSING_ALL_INTENTS)    │
│  - Semantic Deduplication (Fingerprint & AST Signature)                 │
└────────────────────────────────────┬────────────────────────────────────┘
                                     │ (Feasible & Deduplicated Candidates)
                                     ▼
┌─────────────────────────────────────────────────────────────────────────┐
│              4. AST Preflight & Topology Hygiene Layer                  │
│  - Phân tích hình học Rank: Nested Rank Depth vs Parallel Rank Count    │
│  - Cho phép Parallel Rank Count <= 5 (Đa nhân tố)                       │
│  - Chặn Nested Rank Depth > 2 (Bóp méo phân phối)                       │
│  - Group Logical & Operator Arity Checks                                │
└────────────────────────────────────┬────────────────────────────────────┘
                                     │ (Hygienic & Valid Candidates)
                                     ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                      5. Brain Simulation Engine                         │
│  - Fast Remote Direct API Simulation / Local Vectorized Runner          │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Đặc tả Chi tiết Trụ cột 1: Auto-Repair Unconstrained Denominators & AST Sanitization

### 2.1. Nhận diện Nút Mẫu số Bất ổn định trong AST (Dangerous Denominator Detection)
Toán tử chia trong FASTEXPR bao gồm:
1. Dạng hàm tiền tố: `divide(numerator, denominator)`
2. Dạng toán tử trung tố: `numerator / denominator` (khi parse thành AST sẽ có dạng `operator: /` hoặc `function: divide`).

Một mẫu số được coi là **đã được bảo vệ (Stabilized)** khi thỏa mãn một trong các điều kiện sau:
- Là một hằng số dương khác không (ví dụ: `100`, `1.5`).
- Được bọc bởi hàm `add` với toán tử `abs` và hằng số dương (ví dụ: `add(abs(x), 0.0001)` hoặc `add(0.0001, abs(x))`).
- Được bọc bởi hàm `max` với toán tử `abs` và hằng số dương (ví dụ: `max(abs(x), 0.001)`).
- Đã được chuẩn hóa qua các toán tử rank/zscore an toàn có cận xác định (`rank(x) + 0.1`).

Nếu không thỏa mãn các điều kiện trên, mẫu số được phân loại là **Mẫu số Chưa Được Kiểm soát (Unconstrained Denominator)** và bắt buộc phải qua bước Auto-Repair.

### 2.2. Thuật toán Biến đổi Cây AST (AST Rewriting Algorithm)
Thuật toán biến đổi đệ quy duyệt cây AST từ dưới lên (Bottom-Up Traversal) và thay thế nút mẫu số không an toàn:

```python
def stabilize_ast_node(node: ASTNode, wrap_fn: str = "add", eps_val: float = 0.0001) -> ASTNode:
    new_children = [stabilize_ast_node(c, wrap_fn, eps_val) for c in (node.children or node.args)]
    val = (node.value or node.name or "").lower()

    if (node.kind in ("function", "operator") or getattr(node, "node_type", "") == "operator") and val in ("divide", "/"):
        if len(new_children) == 2:
            numerator, denominator = new_children[0], new_children[1]
            denom_str = denominator.to_expr().strip()
            
            if not _is_already_stabilized_denom(denom_str):
                val_denom = (denominator.value or denominator.name or "").lower()
                # Tối ưu hóa: Tránh lặp abs(abs(x))
                if val_denom == "abs" and len(denominator.children or denominator.args) == 1:
                    abs_node = denominator
                else:
                    abs_node = ASTNode(kind="function", value="abs", children=[denominator])
                
                const_node = ASTNode(kind="number", value=str(eps_val))
                stabilized_denom = ASTNode(
                    kind="function", 
                    value=wrap_fn, 
                    children=[abs_node, const_node]
                )
                return ASTNode(kind="function", value="divide", children=[numerator, stabilized_denom])
                
    return ASTNode(kind=node.kind, value=node.value, children=new_children)
```

### 2.3. Hợp đồng Giao diện & Fallback Phục hồi (Function Contract)
```python
def stabilize_unstable_denominators(
    expression: str, 
    catalog: BrainCatalog | None = None
) -> str:
    """Tự động phân tích cú pháp và ổn định hóa mọi mẫu số không an toàn trong biểu thức.
    
    Quy tắc thử nghiệm ưu tiên:
    1. Thử nghiệm bọc bằng add(abs(denom), 0.0001) -> Kiểm tra tính hợp lệ qua ExpressionCompiler.
    2. Nếu không thành công, thử nghiệm bọc bằng max(abs(denom), 0.001).
    3. Nếu cú pháp ban đầu hoàn toàn hỏng không thể parse AST, trả về nguyên trạng chuỗi ban đầu.
    """
```

### 2.4. Điểm Tích hợp trong Pipeline
1. **Tại `AlphaGenerator._generate_structured_candidates` (`generation.py`)**:
   - Chạy `stabilize_unstable_denominators` trên từng `raw_expr` thu nhận từ LLM trước khi ghi nhận vào `valid_unique_exprs`.
2. **Tại `_expression_agent` (`expression_nodes.py`)**:
   - Khi khôi phục ứng viên từ fallback hoặc queue, luôn chạy qua bộ biến đổi ổn định hóa mẫu số để đảm bảo tính an toàn số học tuyệt đối.

---

## 3. Đặc tả Chi tiết Trụ cột 2: Partial Intent Fulfillment trong ExpressionFeasibilityGate

### 3.1. Hợp đồng Đánh giá Độ phủ Ý niệm (Intent Coverage Evaluation Contract)
Trong `CanonicalHypothesisCard`, thuộc tính `required_intents: list[str]` chứa danh sách các ý niệm kinh tế/định lượng mà giả thuyết đề ra (ví dụ: `["momentum", "volatility", "sentiment"]`).

Mỗi biểu thức sau khi phân tích cú pháp sẽ trích xuất danh sách các trường dữ liệu được tham chiếu (`used_fields`).
Qua `FieldIntentMapper`, hệ thống xác định tập hợp các ý niệm thực tế có mặt trong biểu thức:
$$\text{CoveredIntents} = \{ \text{intent} \in \text{CardIntents} \mid \text{Fields}(\text{intent}) \cap \text{UsedFields} \neq \emptyset \}$$

Chỉ số độ phủ ý niệm (Intent Coverage Ratio):
$$\text{CoverageRatio} = \frac{|\text{CoveredIntents}|}{\max(1, |\text{RequiredIntents}|)}$$

### 3.2. Logic Phân loại Trạng thái & Cơ chế Cổng Chặn
Bảng logic quyết định trong `ExpressionFeasibilityGate.check()`:

| Điều kiện Thực tế | Trạng thái Độ phủ | Quyết định Cổng (`blocking_gate`) | Cho phép Mô phỏng (`simulation_allowed`) | Ghi chú & Lý do (`reasons`) |
|:---|:---|:---:|:---:|:---|
| $|\text{CoveredIntents}| = |\text{RequiredIntents}|$ | `SUPPORTED` | `None` | **`True`** | Đầy đủ 100% ý niệm. |
| $1 \le |\text{CoveredIntents}| < |\text{RequiredIntents}|$ | `PARTIAL` | `None` | **`True`** | Hoàn thành một phần (Admitted). Ghi nhận `missing_intents` vào telemetry. |
| $|\text{CoveredIntents}| = 0$ và $|\text{RequiredIntents}| > 0$ | `UNSUPPORTED` | `"REQUIRED_INTENT_COVERAGE"` | **`False`** | Chặn: `EXPRESSION_MISSING_ALL_INTENTS`. |
| Chế độ `mode = "audit"` | Bất kỳ | `None` | **`True`** | Chế độ audit chỉ ghi nhận, không chặn. |

### 3.3. Mã nguồn Hợp đồng Chuẩn hóa (`pipeline_contracts.py`)
```python
# Cập nhật logic trong ExpressionFeasibilityGate.check()
covered_intents = [
    binding.intent
    for binding in intent_map.bindings
    if (
        set(binding.selected_fields) & set(used_fields)
        or (set(used_fields) & FieldIntentMapper._approved_proxy_names.get(_norm(binding.intent), set()))
    )
    and binding.mapping_kind is not MappingKind.UNSUPPORTED
]
missing_intents = [value for value in intent_map.required_intents if value not in covered_intents]

# Quy tắc mới: CHỈ chặn khi hoàn toàn không có intent nào được bao phủ
if intent_map.required_intents and len(covered_intents) == 0:
    blocking_gate = blocking_gate or "REQUIRED_INTENT_COVERAGE"
    reasons.append("EXPRESSION_MISSING_ALL_INTENTS")
elif missing_intents:
    # Không chặn simulation nếu đã bao phủ ít nhất 1 intent, chỉ ghi nhận telemetry
    reasons.extend([f"PARTIAL_INTENT_COVERED:{value}" for value in covered_intents])
    reasons.extend([f"EXPRESSION_MISSING_INTENT_INFO:{value}" for value in missing_intents])
```

---

## 4. Đặc tả Chi tiết Trụ cột 3: Catalog-Grounded Justification cho Source Transferability

### 4.1. Bản chất Vấn đề & Cơ sở Biện minh Thực nghiệm
Trong môi trường nghiên cứu định lượng tự động:
- Các nguồn bài báo nghiên cứu bên ngoài (academic papers từ arXiv, NBER, RePEc) có thể gặp sự cố thu thập dữ liệu (HTTP 403, PDF parsing error), dẫn đến việc sinh ra `ResearchPacket` ở trạng thái `evidence_quality = DEGRADED` hoặc `SYNTHETIC_FALLBACK`.
- Tuy nhiên, nếu giả thuyết nghiên cứu được ánh xạ thành công sang các trường dữ liệu chuẩn tắc trong Brain Catalog (`FieldIntentMap.status == SUPPORTED` với `metadata_authoritative == True`), giả thuyết đó hoàn toàn có cơ sở khoa học và dữ liệu thực tế trên sàn để tiến hành kiểm nghiệm mô phỏng.

### 4.2. Ma trận Trạng thái Chuyển giao Nguồn (Source Transferability State Matrix)

```
                       ┌────────────────────────────────────────┐
                       │  Research Packet Claim Resolution     │
                       └───────────────────┬────────────────────┘
                                           │
                    ┌──────────────────────┴──────────────────────┐
                    ▼                                             ▼
          Claims Resolved & Direct                      Claims Degraded / Macro /
          Asset Class Matching                          Weak Lexical Alignment
                    │                                             │
                    ▼                                             ▼
       [Status: DIRECT]                              ┌──────────────────────────┐
       (Simulation Allowed)                          │ Check Active Catalog Map │
                                                     └────────────┬─────────────┘
                                                                  │
                                      ┌───────────────────────────┴───────────────────────────┐
                                      ▼                                                       ▼
                        FieldIntentMap == SUPPORTED                             FieldIntentMap != SUPPORTED
                        (Authoritative Fields Exist)                            (No Valid Fields in Catalog)
                                      │                                                       │
                                      ▼                                                       ▼
                      [Status: TRANSFERABLE_WITH_JUSTIFICATION]                  [Status: NOT_TRANSFERABLE]
                      (Catalog-Grounded Justification)                           (Blocked at Feasibility)
                      (Simulation Allowed)
```

### 4.3. Quy định Hợp đồng Kỹ thuật
Trong `SourceTransferabilityEvaluator.evaluate()` và `ExpressionFeasibilityGate.check()`:
1. Khi `packet.evidence_quality in {DEGRADED, SYNTHETIC_FALLBACK, UNKNOWN}` hoặc `relevant_claims` rỗng:
2. Kiểm tra `field_intent_map`:
   - Nếu `field_intent_map is not None` và `field_intent_map.status is IntentMapStatus.SUPPORTED`:
   - Gán `status = TransferabilityStatus.TRANSFERABLE_WITH_JUSTIFICATION`.
   - Gán `reason = "Transferred with Catalog-Grounded Justification: academic claims degraded but Brain catalog authoritatively supports required intents."`.
3. `ExpressionFeasibilityGate` công nhận trạng thái `TRANSFERABLE_WITH_JUSTIFICATION` là hợp lệ để mô phỏng (`is_transferable = True`).

---

## 5. Đặc tả Chi tiết Trụ cột 4: Tách biệt Rank Nesting và Parallel Rank Hygiene

### 5.1. Định nghĩa Toán học & Hình học Cây AST

1. **Độ sâu Lồng Rank (Rank Nesting Depth — $D_{rank}$)**:
   Số cấp toán tử `rank` nằm lồng trực tiếp bên trong đối số của một toán tử `rank` tổ tiên:
   $$D_{rank}(Node) = \begin{cases} 
   1 + \max_{c \in Children} D_{rank}(c) & \text{nếu } Node.val = \text{"rank"} \\
   \max_{c \in Children} D_{rank}(c) & \text{ngược lại}
   \end{cases}$$
   - Biểu thức `rank(close)`: $D_{rank} = 1$.
   - Biểu thức `rank(rank(close))`: $D_{rank} = 2$.
   - Biểu thức `rank(rank(rank(close)))`: $D_{rank} = 3$ (Vi phạm hình học, bóp méo phân phối xác suất nghiêm trọng).

2. **Số lượng Rank Song song (Parallel Rank Count — $N_{rank}$)**:
   Tổng số toán tử `rank` độc lập xuất hiện trong toàn bộ cây AST:
   $$N_{rank}(Node) = \sum_{c \in Children} N_{rank}(c) + \mathbf{1}_{\{Node.val = \text{"rank"}\}}$$
   - Biểu thức `add(rank(f1), add(rank(f2), rank(f3)))`: $N_{rank} = 3, D_{rank} = 1$ (Hợp lệ tuyệt đối trong mô hình 3 nhân tố).
   - Biểu thức `add(add(rank(f1), rank(f2)), add(rank(f3), rank(f4)))`: $N_{rank} = 4, D_{rank} = 1$ (Hợp lệ tuyệt đối trong mô hình 4 nhân tố).

### 5.2. Bảng Quy chuẩn Vệ sinh Cú pháp (Expression Hygiene Rules)

| Chỉ số AST | Ngưỡng Cho phép | Hành vi Xử lý | Lý do / Thông báo Lỗi |
|:---|:---:|:---:|:---|
| **$D_{rank}$ (Nested Depth)** | $\le 2$ | **HỢP LỆ** | Cấu trúc phân phối ổn định. |
| **$D_{rank}$ (Nested Depth)** | $> 2$ | **TỪ CHỐI (REJECT)** | `"hygiene: excessive nested rank depth (depth > 2 distorting signal distribution)"` |
| **$N_{rank}$ (Parallel Count)** | $\le 5$ | **HỢP LỆ** | Mô hình định lượng đa nhân tố tiêu chuẩn. |
| **$N_{rank}$ (Parallel Count)** | $> 5$ | **TỪ CHỐI (REJECT)** | `"hygiene: excessive parallel rank count (> 5 distinct rank transforms)"` |
| **Toán tử `ts_rank`, `group_rank`** | Không tính vào $D_{rank}, N_{rank}$ của `rank` | **HỢP LỆ** | `ts_rank` là biến đổi chuỗi thời gian, `group_rank` là phân hạng theo ngành, có ngữ nghĩa toán học độc lập. |

---

## 6. Tiêu chuẩn Nghiệm thu Kỹ thuật & Bảng Kiểm chứng (AC-1 đến AC-7 Verification Matrix)

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                        Ma trận Kiểm chứng Nghiệm thu Kỹ thuật                          │
├────────┬─────────────────────────┬────────────────────────────┬────────────────────────┤
│ Mã AC  │ Đầu vào Thử nghiệm      │ Hành vi Kỳ vọng            │ Tiêu chuẩn Thành công  │
├────────┼─────────────────────────┼────────────────────────────┼────────────────────────┤
│ AC-1   │ "divide(a, b)"          │ AST Auto-Repair bọc mẫu    │ normalized_expression  │
│        │                         │ số thành add(abs(b),0.0001)│ chứa add(abs(b),0.0001)│
├────────┼─────────────────────────┼────────────────────────────┼────────────────────────┤
│ AC-2   │ Expression có chia thô  │ Không bị từ chối bởi       │ 0% lỗi UNCONSTRAINED_  │
│        │ qua Feasibility Gate    │ lỗi UNCONSTRAINED_DIVIDE   │ DIVIDE trong audit     │
├────────┼─────────────────────────┼────────────────────────────┼────────────────────────┤
│ AC-3   │ Card có 3 intents,      │ Feasibility Gate chấp thuận│ simulation_allowed ==  │
│        │ Expression có 1 intent  │ (PARTIAL_INTENT_COVERED)   │ True, blocking == None │
├────────┼─────────────────────────┼────────────────────────────┼────────────────────────┤
│ AC-4   │ Card có 3 intents,      │ Feasibility Gate chặn      │ blocking_gate ==       │
│        │ Expression có 0 intent  │ chính xác                  │ REQUIRED_INTENT_COV... │
├────────┼─────────────────────────┼────────────────────────────┼────────────────────────┤
│ AC-5   │ Packet DEGRADED nhưng   │ Cấp quyền TRANSFERABLE_    │ is_transferable == True│
│        │ Catalog SUPPORTED       │ WITH_JUSTIFICATION         │ simulation_allowed     │
├────────┼─────────────────────────┼────────────────────────────┼────────────────────────┤
│ AC-6   │ 3-way, 4-way, 5-way     │ Bộ lọc vệ sinh không loại  │ hygienic_valid_exprs   │
│        │ parallel rank           │ bỏ công thức               │ chứa đầy đủ ứng viên   │
├────────┼─────────────────────────┼────────────────────────────┼────────────────────────┤
│ AC-7   │ rank(rank(rank(x)))     │ Bộ lọc vệ sinh từ chối     │ reject reason: nested  │
│        │ (depth = 3)             │ chính xác lỗi nested depth │ rank depth > 2         │
└────────┴─────────────────────────┴────────────────────────────┴────────────────────────┘
```

---

## 7. Ràng buộc Hiệu năng, Độ phức tạp & Tính Toàn vẹn Bộ nhớ

1. **Thời gian thực thi (Latency SLA)**:
   - Toàn bộ chu trình Auto-Repair AST, Partial Intent Verification và Rank Topology Analysis phải hoàn tất trong thời gian $\le 5\text{ms}$ cho mỗi ứng viên trên CPU đơn luồng.
2. **Tính Bất biến Dữ liệu (State Immutability)**:
   - Các phương thức kiểm tra và biến đổi không được đột biến in-place đối tượng `ASTNode`, `CanonicalHypothesisCard` hay `GraphStateModel`. Mọi thay đổi đều phải tạo mới đối tượng qua `model_copy(update=...)` hoặc trả về cây AST độc lập.
3. **Bộ nhớ & Rò rỉ Tài nguyên (Memory Footprint)**:
   - Các cấu trúc dữ liệu trung gian trong quá trình duyệt cây AST phải được dọn dẹp tự động bởi Python Garbage Collector; không duy trì tham chiếu vòng giữa các nút cha - con.
