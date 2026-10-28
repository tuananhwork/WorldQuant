# Quy Chuẩn Thiết Kế Kiến Trúc Codebase & Giới Hạn Bắt Buộc (Codebase Design Rules)

**Trạng thái:** ACTIVE
**Ngày cập nhật:** 2026-10-28
**Phạm vi:** Toàn bộ `src/brain_research/` (application, domain, llm_contracts, persistence, adapters, graph, agents, cli).
**Change log:**
- 2026-10-13 — Khởi tạo theo ADR-210/211.
- 2026-10-28 — Đối soát với code thực tế: bỏ các class không tồn tại (`RefinementService`, `AnalysisService`, `VectorStoreProtocol`, `MockLLMClient`), thay giới hạn "node ≤ 100 dòng" (không còn đúng với mô hình method-object) bằng quy tắc entry mỏng + phase module, bổ sung quy tắc đồng thời cho research lanes (ADR-221).

---

## 1. Triết Lý Thiết Kế Cốt Lõi

### 1.1 Deep Modules
- Một module **Deep** có giao diện nhỏ nhưng che giấu logic lớn. Caller học ít khái niệm; tri thức và bất biến tập trung một chỗ.
- Cấm Shallow Modules: giao diện 15–25 tham số rời rạc kèm `**kwargs` mà bên trong chỉ chuyển tiếp.

### 1.2 The Two-Adapter Rule
- Một seam/interface chỉ tồn tại khi có ít nhất **2 adapter thực tế** (production + test double tính là 2). Không tạo abstraction suy đoán.
- Các seam hiện có:
  1. `LLMClientProtocol` (`llm_contracts/base.py`): `OpenAICompatibleClient` (`application/llm.py`) và test double theo đúng protocol (`MagicMock(spec=LLMClientProtocol)` hoặc fake client).
  2. `BrowserAdapter` (`adapters/browser.py`): `BrainDirectApiAdapter` (live WQ Direct API) và `FixtureBrowserAdapter` (test/offline).
- Vector store **không** phải seam: `adapters/vector_store.py` là module hàm với cache client theo path (Qdrant local). Không tạo `VectorStoreProtocol` khi chưa có adapter thứ hai.

### 1.3 The Deletion Test
- Tưởng tượng xóa LangGraph: logic quyết định (disposition, crossover, stagnation, routing), sinh/tinh chỉnh biểu thức, đánh giá và tối ưu phải còn sống trong `application/`, `agents/`, `graph/decision/` và test được không cần chạy đồ thị.
- LangGraph chỉ là tầng điều phối: nối node, chuyển state, ghi event.

---

## 2. Kiến Trúc Phân Tầng (enforced bởi `tests/unit/test_architecture_layers.py`)

```
graph/ (23 node, autonomous.py + autonomous_edges.py)  ── điều phối, method-object stages
   │
   ▼
application/ (service_run_*, generation/, optimizer*, robustness, promotion, planner, llm, tracing)
agents/      (research_agent, data_cartographer/, alpha/, evaluation_agent, browser_agent)
   │
   ▼
domain/ (models_*, run_state, run_events, ast/, catalog_*, evaluation policy)   llm_contracts/<task>/
   ▲                                                                            ▲
persistence/ (SQLAlchemy, checkpoint)        adapters/ (direct_api, vector_store, auth)
```

- `domain` và `llm_contracts` không import tầng cao hơn.
- `persistence` không import `adapters`/`graph`/`agents`; `adapters` không import `graph`/`agents`.
- `application` không import `graph`, trừ composition root `service_run_once.py` (nơi duy nhất build graph).

---

## 3. Các Giới Hạn Bắt Buộc (Hard Constraints)

### C1: Typed DTO thay cho Parameter Sprawl
- Public method của service nhận từ 3 tham số ngữ cảnh trở lên phải nhận một DTO bất biến (`StrictContractModel` hoặc model miền tương đương).
- Ví dụ thực tế: `AlphaGenerator.generate(GenerationRequest)`, `RefinementInput` (`llm_contracts/refinement/schemas.py`), `StrategicDecisionService.decide(state)`.
- Cấm thêm kwargs rời rạc mới hoặc `**kwargs` không có schema. Các chữ ký legacy còn nhận nhiều kwargs được thu gọn khi có dịp chạm vào, không mở rộng thêm.

### C2: Pure LLM Sovereignty & `ExpressionStabilizer` (ADR-176, ADR-212, ADR-219)
- Cấm mã Python tự chèn/bọc/cắt/sửa AST của biểu thức do LLM sinh (`auto_patch_*`, rule-based mutation).
- **Fail-closed:** khi LLM thất bại sau retry/reprompt thì dừng nhánh hoặc chuyển giả thuyết; cấm fallback rule-based tạo công thức.
- Mọi biểu thức FASTEXPR đi qua `ExpressionStabilizer.validate_and_diagnose()` (`domain/ast/stabilizers.py`, không mutate) và chẩn đoán được trả lại LLM qua `execute_with_reprompt`.

### C3: Graph Node mỏng ở entry, logic ở phase module
- Hàm được đăng ký trong `autonomous.py` (node entry) chỉ dựng dependency, gọi stage/service và trả state patch; bọc `@typed_node` hoặc nhận `GraphState` rồi chuyển `GraphStateModel.from_state` đúng một lần.
- Stage lớn là **method-object** tách thành chuỗi phase module: `*_base.py` khai báo state có kiểu, các module sau thêm phase method, module entry giữ `run`. Mỗi file ≤ 800 dòng (ngưỡng ECC); vượt ngưỡng thì tách phase, không nén logic.
- Cấm đặt công thức PnL, giải thuật tìm kiếm hay dựng prompt phức tạp trực tiếp trong hàm entry của node.
- Guard chặn quyết định (ví dụ `_hypothesis_budget_breaker`, `_motif_circuit_breaker`) là phase của stage, có forensic tag và test hộp đen qua node.

### C4: Bất biến dữ liệu & phân lập miền
- DTO vận chuyển kế thừa `StrictContractModel` (`frozen=True, extra="forbid"`).
- `domain/models*.py`: thực thể nghiệp vụ (`AlphaCandidate`, `SimulationResult`, `EvaluationDecision`, `CandidateExperiment`, `ResearchHypothesis`). `GraphState` (TypedDict) và `GraphStateModel` nằm ở `domain/run_state.py`. Cấm đặt envelope phản hồi LLM vào domain.
- `llm_contracts/<task>/`: `schemas.py`, `prompts.py`, `task.py`.
- Cấm gọi `.get()` trên Pydantic model; truy cập thuộc tính hoặc `model_dump()`. Kiểm tra `is not None` trước khi đọc thuộc tính của giá trị Optional.

### C5: Zero-Residue Purge Mandate
Khi bãi bỏ một module/class/enum/tính năng:
- Xóa tận gốc (`git rm` hoặc xóa hẳn hàm/class); cấm compatibility stub, ghost parameter (`default=None` chỉ để caller cũ không lỗi) và silent fallback về hành vi cũ.
- Xóa test dành riêng cho khái niệm đã chết; cấm "test bia mộ" (`assert not hasattr(...)`).
- Kiểm tra `grep -rnE "\b(TÊN_BỊ_XÓA)\b" src/` trả về 0 hit trước khi hoàn tất.

### C6: Đồng thời giữa các research lane (ADR-221)
- `research_parallel_lanes > 1` chạy nhiều vòng nghiên cứu bằng thread trong cùng tiến trình. Mọi tài nguyên dùng chung toàn tiến trình phải an toàn đa luồng:
  - cache/singleton mở tài nguyên độc quyền (Qdrant local storage, SQLite file) tạo dưới lock, kiểm tra-rồi-tạo trong cùng critical section;
  - giới hạn bên ngoài (slot simulation của WQ) đi qua một gate dùng chung (`shared_simulation_gate`), không đếm riêng theo lane;
  - không ghi biến module-level có thể thay đổi mà không có lock.
- Mỗi lane có `run_id` riêng; không chia sẻ `GraphState` giữa lane.
- Thêm singleton/cache mới phải kèm test đồng thời (Barrier nhiều thread, assert cùng một instance) giống `test_concurrent_lanes_share_one_client_for_the_same_path`.

---

## 4. Review Checklist

- [ ] Service mới/sửa có > 3 tham số ngữ cảnh rời rạc không? Nếu có, đã gom vào DTO chưa?
- [ ] Node entry có chứa logic nghiệp vụ không? File stage có vượt 800 dòng không?
- [ ] Logic có vượt qua Deletion Test (test được không cần chạy graph) không?
- [ ] Biểu thức LLM có đi qua `validate_and_diagnose()` + reprompt và fail-closed không?
- [ ] Tài nguyên dùng chung mới có an toàn đa luồng (C6) không?
- [ ] `uv run ruff check src tests main.py` và `uv run mypy src/brain_research main.py` sạch; test liên quan pass.
