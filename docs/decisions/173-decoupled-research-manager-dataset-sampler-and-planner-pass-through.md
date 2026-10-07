# ADR-173: Decoupled ResearchManager Dataset Sampler & Planner Pass-Through

**Trạng thái**: ACTIVE  
**Ngày tạo**: 2026-10-07  
**Tác giả**: AI Agent  
**Tham chiếu**: Kế hoạch [2026-10-07-decoupled-research-manager-and-planner-refactor.md](../plans/2026-10-07-decoupled-research-manager-and-planner-refactor.md), ADR-166 (Ghost Robustness Loop), ADR-153/162 (Intent Gate)

---

## Changelog

| Ngày | Thay đổi |
|------|----------|
| 2026-10-07 | Triển khai hoàn tất 4 Phase |

---

## I. Vấn đề

Hệ thống có 5 vấn đề cốt lõi được xác định qua trace audit:

1. **21 bài văn mẫu tĩnh** (`DYNAMIC_THEME_TEMPLATES`): Chỉ cày 2 dataset quen thuộc (pv1, analyst4), bỏ phí 12 dataset còn lại.
2. **Ghost Robustness Loop**: Candidate với expression `PENDING_GENERATION` trigger `RUN_ROBUSTNESS` vô tận.
3. **Từ khóa chết**: `target_keywords` từ template đóng băng vào `AllocationContract`, bóp nghẹt VFR.
4. **EARLY_UNSUPPORTED_DATA_GATE**: FieldIntentMapper regex đánh rớt nhầm hypothesis hợp lệ khi queue rỗng.
5. **Chồng chéo trách nhiệm**: PlannerAgent vừa feasibility check vừa planning.

---

## II. Quyết định

### Phase 2: Ghost Robustness Loop Fix
**File**: `src/brain_research/application/manager.py`

Thêm **Ghost Candidate Guard** vào `ResearchManager.allocate()`:
- Kiểm tra `cand_expr not in ("PENDING_GENERATION", ...) and not cand_expr.startswith("PENDING_")` 
  trước khi trigger `RUN_ROBUSTNESS`.
- Portfolio check: thêm `not _is_ghost_candidate` guard.

### Phase 1: Dataset Reservoir Sampler
**Files**: 
- XÓA: `DYNAMIC_THEME_TEMPLATES` (L44-493), `THEME_TEMPLATES`, `get_dynamic_theme_template()`, `_derive_theme_candidate_fields()`
- THÊM: `src/brain_research/application/dataset_sampler.py` — `DatasetReservoirSampler` + `DatasetMeta`
- REFACTOR: `ResearchOpportunityEngine.discover_and_rank()` dùng dataset metadata

**Thuật toán Novelty Score**: Priority = 1/√(N_alpha_count + 1)

**Cặp dataset trực giao**: Primary (fundamental/analyst/pv) × Auxiliary (news/option/model/socialmedia)

**Category mapping**: Structural (category → theme), không hardcode keyword.

### Phase 3: Planner Pass-Through khi Queue Rỗng
**File**: `src/brain_research/graph/nodes/planning_nodes.py`

- **Giữ nguyên**: Logic pop hypothesis từ queue khi hypothesis hiện tại UNSUPPORTED và queue có dữ liệu.
- **Xóa bỏ**: Early return `EARLY_UNSUPPORTED_DATA_GATE_PIVOT_NEW_HYPOTHESIS` khi queue rỗng.
- **Thay thế**: Log pass-through message và tiếp tục tạo `ExperimentPlan`. VFR (Vector Field Retrieval) xử lý downstream.

### Phase 4: AllocationContract Dataset-Derived Fields
**File**: `src/brain_research/graph/nodes/hypothesis_contract.py`

- `_materialize_allocation_contract()` giờ bảo tồn:
  - `target_datasets`: list dataset IDs từ DatasetReservoirSampler
  - `dataset_capabilities_brief`: tóm tắt năng lực dataset

---

## III. Hậu quả

### Tích cực
1. **Zero hardcode**: Không còn template tĩnh, không còn keyword chết.
2. **14 datasets được cover**: Novelty Score đảm bảo tất cả datasets đều được khám phá.
3. **Scalable**: Khi có thêm dataset mới, hệ thống tự động phát hiện.
4. **Ghost Loop triệt tiêu**: PENDING_GENERATION không còn trigger RUN_ROBUSTNESS.
5. **VFR sovereignty**: FieldIntentMapper chỉ là metadata hint, không còn là gate.

### Tiêu cực / Rủi ro
- **Thay đổi allocation behavior**: Cặp dataset được chọn ngẫu nhiên có trọng số thay vì từ template cố định. Cần monitor trace.
- **Queue popping vẫn còn**: Planner vẫn pop hypothesis từ queue khi UNSUPPORTED. Nếu VFR cuối cùng cũng reject, sẽ waste expression budget.

---

## IV. Files thay đổi

| File | Hành động | Mô tả |
|------|-----------|-------|
| `src/brain_research/application/manager.py` | MODIFY | Ghost guard + remove templates + refactor discover_and_rank |
| `src/brain_research/application/dataset_sampler.py` | NEW | DatasetReservoirSampler + DatasetMeta |
| `src/brain_research/graph/nodes/planning_nodes.py` | MODIFY | Remove early exit, keep queue pop |
| `src/brain_research/graph/nodes/hypothesis_contract.py` | MODIFY | Add target_datasets + dataset_capabilities_brief |
| `tests/unit/test_manager_ghost_loop.py` | NEW | 4 ghost loop tests |
| `tests/unit/test_dataset_sampler.py` | NEW | 8 sampler tests |
| `tests/unit/test_manager_no_hardcode.py` | NEW | 6 no-hardcode tests |
| `tests/unit/test_planner_no_regex_gate.py` | NEW | 3 pass-through tests |
| `tests/unit/test_allocation_contract_dynamic.py` | NEW | 3 dynamic contract tests |

---

## V. Test Evidence

- **Tổng test mới**: 24 test cases
- **Test suite**: 1768 passed (trước: 1762), 16 failed (pre-existing, không liên quan)
- **Không có regression mới** từ thay đổi này
