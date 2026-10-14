# Quy Chuẩn Thiết Kế Kiến Trúc Codebase & Giới Hạn Bắt Buộc (Codebase Design Rules & Hard Constraints)

**Mã tài liệu:** `docs/dev_rules/CODEBASE_DESIGN_RULES.md`  
**Hiệu lực:** Bắt buộc áp dụng toàn diện trên toàn bộ codebase từ ngày 2026-10-13 (ADR-210 & ADR-211).  
**Phạm vi:** Tất cả các module trong `src/brain_research/`, bao gồm Application Services, Domain AST, LLM Contracts, Persistence, và LangGraph DAG Nodes.

---

## 1. Triết Lý Thiết Kế Cốt Lõi (Core Principles)

Mọi kỹ sư và AI Agent khi tái cấu trúc hoặc thêm mới tính năng vào hệ thống phải tuân thủ nghiêm ngặt 5 nguyên lý:

### 1.1 Deep Modules (Mô-đun Sâu > Mô-đun Nông)
- **Định nghĩa:** Một module được coi là **Deep** khi nó cung cấp một **Giao diện cực kỳ nhỏ hẹp (Small Interface)** nhưng che giấu một khối lượng logic nghiệp vụ lớn và phức tạp (**Deep Implementation**).
- **Đòn bẩy (Leverage):** Caller chỉ cần học ít khái niệm/tham số nhưng kích hoạt được năng lực xử lý mạnh mẽ.
- **Tính tập trung (Locality):** Tri thức nghiệp vụ, quy tắc kiểm tra bất biến (Invariants) và sửa lỗi chỉ tập trung tại 1 file duy nhất. Sửa một chỗ là sửa toàn bộ hệ thống.
- **Cấm tiệt:** Shallow Modules (Giao diện phình to với 15-25 tham số rời rạc kèm `**kwargs` nhưng bên trong chỉ là các lệnh gán chuyển tiếp).

### 1.2 The Two-Adapter Rule (Quy Tắc 2 Adapter Cho Mọi Seam)
- Một **Seam (Ranh giới)** chỉ được phép tồn tại khi có ít nhất **2 Adapters thực tế** cùng thỏa mãn interface đó.
- Không tạo interface/seam trừu tượng suy đoán (Speculative Abstraction) nếu chỉ có 1 adapter duy nhất trong thực tế.
- Các Seam tiêu biểu bắt buộc chuẩn hóa 2 adapter:
  1. `LLMClientProtocol`: Adapter A (OpenAICompatibleClient - Gemini/Claude), Adapter B (MockLLMClient cho TDD).
  2. `BrowserAdapter / SimulationClient`: Adapter A (DirectAPIAdapter - Live WQ Brain), Adapter B (InMemorySubmissionStore cho Test).
  3. `VectorStoreProtocol`: Adapter A (QdrantVectorStore - Production), Adapter B (InMemoryVectorStore - Fallback/Test).
  4. `StrategicDecisionService`: Adapter A (LangGraph Decision Node), Adapter B (Offline Benchmark / CLI Script).

### 1.3 The Deletion Test (Thử Nghiệm Xoá Bỏ)
- **Quy tắc vàng:** Tưởng tượng xóa bỏ hoàn toàn framework điều phối (LangGraph).
- **Tiêu chuẩn:**
  - Nếu toàn bộ thuật toán lượng hóa, logic quyết định chiến lược (Crossover, Disposition, Stagnation Jump) và quy trình sinh biểu thức bị biến mất theo đồ thị -> **VI PHẠM**.
  - Toàn bộ nghiệp vụ cốt lõi phải sống độc lập trong `src/brain_research/application/` dưới dạng các Deep Application Services. LangGraph chỉ đóng vai trò là một tầng adapter điều phối mỏng (Thin Orchestrator).

---

## 2. Kiến Trúc Chuẩn Phân Tầng (Standard Layered Architecture)

```
┌────────────────────────────────────────────────────────────────────────┐
│                        ORCHESTRATION LAYER                             │
│         (LangGraph DAG: 22 Thin Nodes, mỗi node <= 100 dòng)           │
│   • Bọc bắt buộc bằng @typed_node decorator                           │
│   • Chỉ thực hiện chuyển giao I/O, ủy quyền cho Application Service    │
└──────────────────────────────────┬─────────────────────────────────────┘
                                   │ [Clean Seam: Typed DTOs]
                                   ▼
┌────────────────────────────────────────────────────────────────────────┐
│                      APPLICATION SERVICES LAYER                        │
│   • StrategicDecisionService (Quyết định, phân bổ, crossover, rollback)│
│   • AlphaGenerator / GenerationService (Sinh biểu thức qua DTO)        │
│   • RefinementService (Tinh chỉnh alpha, contrast, lineage)            │
│   • RobustnessService / PromotionService / AnalysisService             │
└──────────────────┬─────────────────────────────────┬───────────────────┘
                   │                                 │
                   ▼                                 ▼
┌──────────────────────────────────┐ ┌───────────────────────────────────┐
│        DOMAIN KERNEL             │ │       LLM CONTRACTS LAYER         │
│  (src/brain_research/domain/)    │ │  (src/brain_research/llm_contracts)│
│                                  │ │                                   │
│ • ExpressionStabilizer (Facade)  │ │ • BaseLLMTask (Task Execution)    │
│ • FastExpr AST Parser & Nodes    │ │ • StrictContractModel (Inputs)    │
│ • ExpressionCompiler & Catalog   │ │ • 100% English Prompts (No sample)│
└──────────────────────────────────┘ └───────────────────────────────────┘
```

---

## 3. Các Giới Hạn Bắt Buộc (Hard Constraints)

### C1: Cấm Parameter Sprawl - Bắt Buộc Dùng Typed DTO
- **Quy tắc:** Mọi public method của Application Service nhận từ 3 tham số ngữ cảnh trở lên **bắt buộc** phải đóng gói thành 1 immutable DTO kế thừa `StrictContractModel`.
- **Ví dụ chuẩn:**
  - `AlphaGenerator.generate(request: GenerationRequest) -> GenerationResult`
  - `RefinementService.refine(payload: RefinementInput) -> list[AlphaCandidate]`
  - `StrategicDecisionService.decide(context: GraphStateModel) -> dict[str, Any]`
- **Nghiêm cấm:** Hàm nhận 15-25 keyword arguments rời rạc, hoặc sử dụng `**kwargs` để che giấu tham số không có schema.

### C2: Chủ Quyền Công Thức Pure LLM & Kiểm Định Bất Biến Qua `ExpressionStabilizer` (ADR-176, ADR-212)
- **Quy tắc Pure LLM Sovereignty:** Tuyệt đối cấm code Python tự ý chèn, bọc, cắt tỉa hay sửa đổi cây AST của biểu thức do LLM sinh ra (`auto_patch_safe_denominators`, `auto_prune_ast_depth`, `auto_align_quantiles`, `auto_flatten_nested_group_ranks`).
- **Quy tắc Fail-Closed:** Khi LLM thất bại sau cơ chế retry/reprompt ở bất kỳ bước nào, hệ thống bắt buộc phải **Fail-Closed** (dừng nhánh hoặc pop giả thuyết tiếp theo), tuyệt đối cấm fallback sang rule-based để chế công thức mẫu (`_catalog_fallback_expressions`) hay cắt ghép AST cơ học.
- **Cổng Chẩn Đoán Tĩnh (`validate_and_diagnose`):** Mọi biểu thức FASTEXPR do LLM sinh ra phải được kiểm định bất biến qua cổng `ExpressionStabilizer.validate_and_diagnose(raw_expression)` (không mutate biểu thức) để trả về chẩn đoán lỗi cụ thể cho LLM tự sửa trong vòng lặp Reprompt:
  ```python
  from brain_research.domain.ast.stabilizers import ExpressionStabilizer

  res = ExpressionStabilizer().validate_and_diagnose(raw_expression)
  # Kiểm định không sửa đổi (was_modified=False):
  # Đảm bảo cú pháp hợp lệ, depth <= 2 group operators (ADR-203),
  # mẫu số được bảo vệ khỏi điểm 0, và độ sâu AST <= 8.
  ```

### C3: Quy Chuẩn Graph Node Mỏng (Thin Node Standard)
- **Độ dài tối đa:** Mỗi file node trong `src/brain_research/graph/nodes/` **không được vượt quá 300 dòng code** (các node điều phối chính phải < 100 dòng).
- **Bắt buộc dùng `@typed_node`:**
  ```python
  @typed_node
  def node(current: GraphStateModel) -> dict[str, Any] | GraphStateModel:
      # CẤM: current = GraphStateModel.from_state(state) thủ công
      # CẤM: output = dict(state); output.update(...) thủ công
      return service.execute(current)
  ```
- **Nghiêm cấm:** Viết logic tính toán PnL, giải thuật di truyền, hoặc xây dựng prompt phức tạp trực tiếp bên trong thân hàm của graph node. Mọi logic đó phải nằm trong `Application Service`.

### C4: Bất Biến Dữ Liệu (Immutability & Domain Isolation)
- Dữ liệu transport và DTOs bắt buộc kế thừa `StrictContractModel` (`frozen=True, extra="forbid"`).
- Phân lập triệt để giữa:
  - `domain/models.py`: Chứa các thực thể kinh tế lượng thực tế (`AlphaCandidate`, `CandidateSimulation`, `ResearchHypothesis`). Cấm import prompt hay schema vận chuyển LLM vào đây.
  - `llm_contracts/`: Chứa các contract giao tiếp với LLM (`InputT`, `OutputT`, `Task`).
  - `application/`: Chứa các orchestration DTOs (`GenerationRequest`, `StabilizationResult`).

### C5: Nguyên Tắc Thanh Trừng Không Tàn Dư (The Zero-Residue Purge Mandate)
Khi một ADR hoặc yêu cầu kỹ thuật tuyên bố bãi bỏ, khai tử hoặc thay đổi lớn (deprecation/purge) một module, class, enum, hoặc tính năng:
- **Xóa sạch từ gốc (Purge at the Root):** Xóa file (`git rm`) hoặc xóa triệt để hàm/class. **TUYỆT ĐỐI CẤM** tạo compatibility stubs (như `class X: """[DEPRECATED] Compatibility stub for legacy tests."""`). Nếu code sản xuất không dùng, nó không được phép tồn tại trong codebase dù chỉ 1 dòng.
- **Xóa Test Đồng Bộ (Atomic Test Eradication):** Xóa toàn bộ các file test phục vụ riêng cho tính năng đã chết. CẤM giữ lại test file cũ rồi nạp mock rỗng để ép pass giả tạo; CẤM viết "test bia mộ" (`assert not hasattr(obj, "...")`).
- **Thực thi Fail-Closed (Cấm Silent Fallback):** Khi đầu vào hoặc LLM không khớp, ném lỗi rõ ràng (`ValueError`, `RuntimeError`) hoặc Fail-Closed an toàn. Tuyệt đối cấm tự ý gán fallback ngầm về giá trị/hành vi cũ (Defensive Fallback Reflex).
- **Cắt tỉa Chữ ký Hàm (No Ghost Parameters):** Cắt bỏ dứt điểm tham số cũ khỏi hàm/method. Tuyệt đối không giữ lại tham số với `default=None` chỉ để callers cũ không bị lỗi `TypeError`.
- **Cổng Kiểm Toán Không Tàn Dư (Zero-Residue Forensic Gate):** Chạy lệnh kiểm toán regex trên `src/`:
  `grep -rnE "\b(TÊN_CLASS_HOẶC_MODULE_BỊ_XÓA)\b" src/`
  Kết quả bắt buộc phải là **0 hit (rỗng 100%)** trước khi đánh dấu hoàn thành.

---

## 4. Danh Mục Kiểm Tra Khi Code Review (Review Checklist)

Trước khi commit bất kỳ thay đổi kiến trúc nào:
- [ ] Hàm mới/sửa có vi phạm Parameter Sprawl không? (Nếu > 3 tham số -> Đã gom vào DTO chưa?)
- [ ] Node LangGraph có vượt quá 100 dòng không? Có chứa logic nghiệp vụ thuần túy không?
- [ ] Nghiệp vụ có vượt qua **The Deletion Test** không? (Có thể viết unit test cho service mà không cần LangGraph state không?)
- [ ] Các biểu thức toán học do LLM sinh ra có được kiểm định qua `ExpressionStabilizer.validate_and_diagnose()` (không mutate AST) kết hợp Reprompt và tuân thủ Fail-Closed không?
- [ ] Đã có test suite TDD chứng minh tính đúng đắn cho service độc lập chưa?
- [ ] `uv run ruff check` và `uv run python -m compileall` có đạt 100% sạch không?
