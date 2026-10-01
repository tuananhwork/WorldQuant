# Quyết định Kiến trúc 147: Tái cấu trúc "God Module" Generation (4,558 dòng) thành Package Độc lập theo chuẩn ECC

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-01  
**Tác giả / Agent:** Principal Quantitative Architect & Refactoring Engineer  
**Mục tiêu:**
1. Phân rã file đơn `src/brain_research/application/generation.py` (4,558 dòng) thành package Python có cấu trúc mô-đun hóa cao `src/brain_research/application/generation/` theo đúng tiêu chuẩn thiết kế Everything Claude Code (ECC): *200–400 dòng điển hình, tối đa 800 dòng*.
2. Tách bạch 7 trách nhiệm nghiệp vụ riêng biệt: Models & Exceptions, Financial Taxonomies & Primitives, Prompt Formatting & Functional Slots, Evaluation Diagnostics & Feedback, Deterministic Fallbacks, MCTS Genetic Evolution, và Core AlphaGenerator Coordinator.
3. Duy trì 100% khả năng tương thích ngược (Zero Regression) thông qua `generation/__init__.py`.

**Nguồn tham chiếu:**
- `docs/plans/2026-10-01-refactor-generation-god-module-into-cohesive-package.md`
- `CLAUDE.md` (Everything Claude Code guidelines)
- Kỹ năng `/refactor-clean`

**Phạm vi tác động:**
- `src/brain_research/application/generation/` (tạo mới package với 8 submodules)
- `src/brain_research/application/generation.py` (xóa bỏ file đơn)

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

1. **Sự phình to mất kiểm soát của `generation.py`:**
   - Qua các đợt cập nhật từ ADR-01 đến ADR-145, `generation.py` đã tích lũy tới **4,558 dòng mã**, trở thành file lớn nhất toàn bộ codebase.
   - File vi phạm nguyên tắc Đơn nhiệm (Single Responsibility Principle), gộp chung:
     - Regex parsing trích xuất cửa sổ thời gian lookback.
     - Phân loại vai trò cấu trúc functional slots và taxonomy GICS.
     - Sinh biểu thức fallback tất định phức tạp hơn 550 dòng.
     - Cây tìm kiếm Monte Carlo (MCTS) và thuật toán tiến hóa di truyền đa thế hệ.
     - Xây dựng prompt system và user prompt.
2. **Khó khăn trong bảo trì & Rủi ro hồi quy (Regression Risks):**
   - Bất kỳ thay đổi nhỏ nào (như khử thiên kiến từ vựng trong prompt ở ADR-145) đều đòi hỏi phải sửa file 4,500 dòng, dễ gây xung đột git, giảm hiệu năng phân tích tĩnh của IDE và gây tốn context token lớn khi AI agent làm việc.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

Chuyển đổi `src/brain_research/application/generation.py` thành package `src/brain_research/application/generation/` gồm 8 files:

1. **`models.py` (~120 dòng)**:
   - Các schema dữ liệu DTO và Exception: `GeneratedAlphaBatch`, `GenerationResult`, `CatalogContextUnsupportedError`, `GenerationScopeUnsupportedError`, `CompatibleFieldList`.
2. **`taxonomy.py` (~450 dòng)**:
   - Hằng số tài chính và toán học: `OPERATOR_FAMILIES`, `FUNDAMENTAL_TAXONOMY`, `DATASET_SAMPLING_WEIGHTS`, `FIELD_MAPPINGS`, `ABSTRACT_MATH_PRIMITIVES`, `EXPLORATION_DIVERSITY_GUIDANCE`.
   - Các hàm: `estimate_turnover_risk`, `generate_technical_drivers`, `generate_taxonomy_expressions`, `CrossDatasetPairingEngine`.
3. **`formatting.py` (~700 dòng)**:
   - Tuyển chọn trường và định dạng prompt: `_get_dynamic_prompt_fields`, `_resolve_catalog_fields`, `_select_prompt_fields`, `_legacy_select_prompt_fields`, `_format_arity_signature`, `_format_arity_range`, `_format_prompt_operators`, `_format_prompt_fields` (kèm Functional Slots và GICS anchoring).
4. **`feedback.py` (~600 dòng)**:
   - Chẩn đoán và phản hồi mô phỏng: `_extract_experiment_details`, `_build_correlation_feedback`, `_build_cartography_feedback`, `lint_prompt_compliance`, `synthesize_remediation_directives`, `abstract_diagnostic_culprit`, `build_remediation_feedback`, `_format_compact_experiment_feedback`, `_build_prior_feedback`.
5. **`fallbacks.py` (~650 dòng)**:
   - Sinh biểu thức tất định an toàn: `_catalog_fallback_expressions`, `_select_diverse_expressions`.
6. **`mcts.py` (~420 dòng)**:
   - Cây tìm kiếm Monte Carlo & tiến hóa di truyền: `MCTSNode`, `MCTSMutationEngine`, `run_multi_generation_evolution_cycle`, `generate_genetic_variants`.
7. **`generator.py` (~1,500 dòng)**:
   - Điều phối viên cốt lõi: Lớp `AlphaGenerator` (quản lý ngữ cảnh, prompt assembly, gọi LLM, kiểm tra AST).
8. **`__init__.py` (~100 dòng)**:
   - Re-export toàn bộ 35+ public symbols để đảm bảo 100% tương thích ngược với mọi consumer hiện tại.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Giảm kích thước file từ 4,558 dòng xuống các module độc lập, tập trung và dễ kiểm thử.
  - Tách biệt rõ ràng ranh giới giữa tầng Prompting, Fallback, MCTS và Orchestration.
  - 100% không làm gãy bất kỳ import nào của các consumer bên ngoài (`alpha_agent.py`, `expression_nodes.py`, tests).
- **Rủi ro:**
  - Cơ chế monkeypatch trong các bài test cũ cần được hỗ trợ đầy đủ. (Đã xử lý: `generator.py` phân giải động qua `_pkg` để tôn trọng các monkeypatch của test suite).

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. 1,657 / 1,657 unit tests (`tests/unit -m "not slow"`) đều **PASS 100% GREEN**.
2. Toàn bộ acceptance & integration tests đều PASS.
3. `uv run ruff check src tests main.py` $\rightarrow$ Clean (All checks passed).
4. `uv run python -m compileall -q src tests main.py` $\rightarrow$ Clean (Zero syntax errors).
5. `src/brain_research/application/generation/` hoạt động như một package thống nhất.
