# Kế hoạch Thực thi: Tái Cấu Trúc Deep Application Services, GenerationRequest DTO & Phổ Quát Hoá Typed Nodes

**Ngày:** 2026-10-13  
**Mục tiêu:** Hiện thực hóa ADR-211 qua 3 giai đoạn hoàn thiện.

---

## Giai đoạn 1: Thu gọn `generator.py` bằng `GenerationRequest` DTO
1. Tạo class `GenerationRequest(StrictContractModel)` trong `src/brain_research/application/generation/schemas.py`.
2. Định nghĩa đầy đủ các trường của request sinh alpha:
   - `packet: ResearchPacket`
   - `mode: str = "exploration"`
   - `parent_candidate: AlphaCandidate | CandidateExperiment | None = None`
   - `mutation_targets: list[str] | None = None`
   - `ast_distance_constraints: tuple[float, float] | None = None`
   - `prior_experiments: list[CandidateExperiment] | None = None`
   - `cartography: Any | None = None`
   - `memory: Any | None = None`
   - `policy: Any | None = None`
   - `excluded_expressions: list[str] | None = None`
   - `temperature: float | None = None`
   - `reflection_directives: list[str] | None = None`
   - `diagnostic_culprits: list[str] | None = None`
   - `negative_constraints: list[str] | str | None = None`
   - `excluded_field_names: list[str] | set[str] | None = None`
   - `failure_context: Any | None = None`
   - `region: str = "USA"`
   - `delay: int = 1`
   - `universe: str = "TOP3000"`
   - `target_keywords: list[str] | None = None`
   - `target_categories: list[str] | None = None`
   - `allocation_contract: dict[str, Any] | None = None`
   - `simulation_settings: dict[str, Any] | None = None`
   - `canonical_hypothesis_card: Any | None = None`
   - `field_intent_map: Any | None = None`
   - `pipeline_v2_mode: str = "exploration"`
   - `quarantined_fields: list[str] | None = None`
   - `selected_prompt_fields: list[str] | None = None`
3. Cập nhật `AlphaGenerator.generate()` chấp nhận trực tiếp `request: GenerationRequest` (đồng thời giữ overload/fallback cho keyword arguments để tương thích ngược nếu cần).
4. Viết test TDD: `tests/unit/test_generation_request_dto.py`.

---

## Giai đoạn 2: Chiết xuất `StrategicDecisionService` từ `decision_nodes.py`
1. Tạo module nghiệp vụ sâu: `src/brain_research/application/decision_service.py`.
2. Định nghĩa `DecisionContext(StrictContractModel)` và `DecisionOutcome(StrictContractModel)`.
3. Di chuyển logic quyết định từ `decision_nodes.py` vào `StrategicDecisionService.decide(context: DecisionContext) -> DecisionOutcome`:
   - Phản chiếu và phân bổ LLM Strategist (`reflect_and_decide_strategy`).
   - Xử lý multi-candidate batch dispositions (PROMOTE, DEEP_REFINE, RETIRE).
   - Xử lý Crossover Fallback từ lịch sử và research memory.
   - Xử lý Exploration Jump trên Stagnation Circuit Breaker.
   - Peak candidate rollback attempts.
4. Rút gọn `_decision_agent` trong `decision_nodes.py` xuống dưới 50 dòng: chỉ làm nhiệm vụ parse `context = DecisionContext.from_model(current)`, gọi `decision_service.decide(context)` và merge kết quả.
5. Viết test TDD: `tests/unit/test_strategic_decision_service.py`.

---

## Giai đoạn 3: Phổ quát hoá `typed_node` trên toàn bộ các Graph Nodes
1. Cập nhật `_expression_agent`, `_decision_agent`, `_hypothesis_agent`, v.v. sử dụng decorator `typed_node(func)`.
2. Chuẩn hóa hàm node trả về `dict[str, Any] | GraphStateModel`, xoá bỏ 30-40 dòng convert `GraphStateModel.from_state()` lặp lại ở mỗi node.
3. Chạy regression test suites toàn diện.
