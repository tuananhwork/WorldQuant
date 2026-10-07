# Plan: Decoupled Research Manager & Planner Agent Refactor

**Trạng thái**: COMPLETED  
**Ngày tạo**: 2026-10-07  
**Ngày hoàn thành**: 2026-10-07  
**Tác giả**: AI Agent  
**Mục tiêu**: Loại bỏ hardcode tĩnh, Ghost Loop, và regex cổ lỗ sĩ khỏi ResearchManager + PlannerAgent; chuyển sang kiến trúc Decoupled dựa trên Dataset Reservoir Sampling + Vector RAG  
**Tham chiếu**: Report "Tổng hợp vấn đề cốt lõi ResearchManager & PlannerAgent", ADR-166 (Ghost Robustness Loop), ADR-153/162 (Intent Gate)  
**Phạm vi thay đổi**: `src/brain_research/application/manager.py`, `src/brain_research/graph/nodes/planning_nodes.py`, `src/brain_research/graph/nodes/hypothesis_contract.py`, `src/brain_research/application/pipeline_contracts.py`, `src/brain_research/domain/manager.py`, tests/unit/  
**Rủi ro chính**: Regression toàn bộ pipeline nếu xóa template/FieldIntentMapper mà chưa có replacement sẵn sàng; cần phân giai đoạn cẩn thận.

---

## Changelog

| Ngày | Thay đổi |
|------|----------|
| 2026-10-07 | Tạo bản draft ban đầu từ report audit |
| 2026-10-07 | Triển khai hoàn tất 4 Phase. ADR-173 đã được tạo. 24 test cases mới, 1768 passed. |

---

## I. Tóm tắt 5 vấn đề cốt lõi

| # | Component | Vấn đề | File chính |
|---|-----------|--------|------------|
| 1 | ResearchManager | 21 bài văn mẫu tĩnh `DYNAMIC_THEME_TEMPLATES` hardcode (L44-493) | `application/manager.py` |
| 2 | ResearchManager | Ghost Robustness Loop khi candidate mới rỗng nhưng old robustness=NOT_TESTED | `application/manager.py` (L1443-1482) |
| 3 | ResearchManager | Từ khóa chết `target_keywords` đóng băng vào AllocationContract | `application/manager.py` (L1236-1237) |
| 4 | PlannerAgent | `FieldIntentMapper` regex cũ tạo UNSUPPORTED_DATA_GATE giả | `planning_nodes.py` (L130-196, 257) |
| 5 | PlannerAgent | Chồng chéo trách nhiệm (feasibility + plan + directive) | `planning_nodes.py`, `hypothesis_contract.py`, `planner.py` |

---

## II. Chiến lược phân giai đoạn

Refactor chia thành **4 Phase** tuần tự, mỗi phase có acceptance criteria rõ ràng và test coverage. Không merge phase N+1 trước khi phase N đã pass toàn bộ test.

---

### Phase 1: Khai tử DYNAMIC_THEME_TEMPLATES — Dataset Reservoir Sampler (Ưu tiên cao nhất)

**Mục tiêu**: Thay thế 21 bài văn mẫu tĩnh bằng Dataset Reservoir Sampler dựa trên `data/datasets/datasets.json`.

**Phạm vi write**:
- `src/brain_research/application/manager.py` (xóa L44-497 + refactor `discover_and_rank`)
- `src/brain_research/application/dataset_sampler.py` (NEW — bộ lấy mẫu dataset)
- `tests/unit/test_dataset_sampler.py` (NEW)
- `tests/unit/test_manager_no_hardcode.py` (NEW)

#### 1.1 Xóa bỏ (Delete)

| Thành phần | Vị trí | Hành động |
|------------|--------|-----------|
| `DYNAMIC_THEME_TEMPLATES` dict | `manager.py` L44-493 | **XÓA TOÀN BỘ** |
| `THEME_TEMPLATES` derived dict | `manager.py` L495-497 | **XÓA** |
| `get_dynamic_theme_template()` method | `manager.py` L499-531 | **XÓA** |
| `_derive_theme_candidate_fields()` method | `manager.py` L533-1023 | **XÓA** — thay bằng catalog-driven field discovery |
| Tham chiếu `meta.get("target_keywords")` | `manager.py` L1121, L1237 | **XÓA** reference |
| Tham chiếu `meta["title"]`, `meta["rationale"]` | `manager.py` L1100-1104, L1242-1243 | **XÓA** — thay bằng dataset metadata |

#### 1.2 Thêm mới: `DatasetReservoirSampler`

File mới: `src/brain_research/application/dataset_sampler.py`

```python
"""Dataset Reservoir Sampler for orthogonal dataset pair allocation.

Reads metadata from data/datasets/datasets.json and selects dataset pairs
using Novelty Score = 1 / sqrt(N_usage + 1) weighted sampling.
"""

class DatasetReservoirSampler:
    """Sample orthogonal dataset pairs with novelty-weighted priority."""

    def __init__(self, datasets_path: str = "data/datasets/datasets.json"):
        ...

    def load_datasets(self) -> list[DatasetMeta]:
        """Load and deduplicate datasets from JSON."""
        ...

    def compute_novelty_score(self, dataset_id: str, usage_count: int) -> float:
        """Priority = 1 / sqrt(N_usage + 1). Favor underexplored datasets."""
        ...

    def sample_orthogonal_pair(
        self,
        cartography: FactorCartography,
        exclude_ids: set[str] | None = None,
    ) -> tuple[DatasetMeta, DatasetMeta]:
        """Pick 1 primary (Fundamental/Analyst) + 1 auxiliary (Option/News/Model) dataset pair."""
        ...

    def get_dataset_capabilities_brief(self, dataset: DatasetMeta) -> str:
        """Extract capability summary from dataset description and field count."""
        ...
```

#### 1.3 Refactor `ResearchOpportunityEngine.discover_and_rank()`

**Trước (hiện tại)**: Iterate qua 7 FactorTheme → mỗi theme lấy template tĩnh → match field qua regex.

**Sau**: 
1. Gọi `DatasetReservoirSampler.sample_orthogonal_pair()` để lấy cặp dataset.
2. Dùng dataset metadata (category, description, fieldCount) để sinh `ResearchOpportunity` động.
3. Title + economic_rationale sinh từ dataset capabilities, KHÔNG từ template.
4. `target_categories` lấy từ dataset.category, KHÔNG hardcode.
5. `candidate_fields` lấy từ catalog field names filtered by dataset, KHÔNG từ keyword matching.
6. Giữ nguyên UCB1 scoring logic (L1152-1210) — chỉ thay nguồn input.

#### 1.4 Acceptance Criteria

- [ ] `DYNAMIC_THEME_TEMPLATES` không tồn tại trong codebase
- [ ] `grep -r "DYNAMIC_THEME_TEMPLATES" src/` trả về 0 kết quả
- [ ] `grep -r "target_keywords.*momentum\|gross_margin" src/brain_research/application/manager.py` trả về 0
- [ ] Datasets.json được đọc dynamically, hỗ trợ N datasets tùy ý
- [ ] Unit test: `test_sampler_novelty_weights_favor_unused()`  
- [ ] Unit test: `test_sampler_orthogonal_pair_different_categories()`
- [ ] Unit test: `test_discover_rank_no_template_dependency()`
- [ ] Tất cả existing test `uv run pytest tests/unit -m "not slow" -q` vẫn pass

---

### Phase 2: Sửa Ghost Robustness Loop (Hotfix)

**Mục tiêu**: Triệt tiêu vòng lặp rỗng khi candidate mới rỗng nhưng `latest_robustness.status == NOT_TESTED`.

**Phạm vi write**:
- `src/brain_research/application/manager.py` (L1443-1482: robustness gate logic)
- `tests/unit/test_manager_ghost_loop.py` (NEW)

#### 2.1 Root Cause

Tại `ResearchManager.allocate()` L1443-1482:

```python
# HIỆN TẠI (đã patch một phần với ADR-166):
is_same_candidate = (
    latest_robustness is not None
    and getattr(latest_robustness, "candidate_id", None) == cand_id
)
rob_status = getattr(latest_robustness, "status", None) if is_same_candidate else None
```

**Vấn đề**: Khi iteration mới bắt đầu, `latest_exp` trỏ vào experiment mới chưa có candidate_id thực sự. `cand_id = None`, `is_same_candidate = False`, `rob_status = None`, dẫn đến luôn trigger `RUN_ROBUSTNESS`.

#### 2.2 Fix

```python
# BỔ SUNG guard: Chỉ trigger robustness khi candidate thực sự tồn tại và có expression
if latest_exp.evaluation and latest_exp.evaluation.passed:
    cand_id = latest_exp.candidate.candidate_id if latest_exp.candidate else None
    cand_expr = latest_exp.expression if latest_exp else None
    
    # Guard 1: Skip nếu candidate rỗng (ghost candidate)
    if not cand_id or not cand_expr or cand_expr in ("PENDING_GENERATION", ""):
        pass  # Fall through to normal allocation, not robustness
    else:
        # Existing robustness logic with ADR-166 fixes...
```

#### 2.3 Acceptance Criteria

- [ ] Unit test: candidate rỗng (cand_id=None) → KHÔNG trigger RUN_ROBUSTNESS
- [ ] Unit test: candidate thực (cand_id="cand-xxx", expression="rank(close)") → trigger RUN_ROBUSTNESS bình thường
- [ ] Unit test: candidate đã FRAGILE → KHÔNG re-trigger RUN_ROBUSTNESS
- [ ] Existing robustness test vẫn pass

---

### Phase 3: Khai tử FieldIntentMapper regex trong PlannerAgent

**Mục tiêu**: Loại bỏ `FieldIntentMapper` regex-based feasibility check khỏi planner gate; chuyển giao 100% cho Vector RAG (Qdrant VFR).

**Phạm vi write**:
- `src/brain_research/graph/nodes/planning_nodes.py` (L123-278)
- `src/brain_research/application/pipeline_contracts.py` (FieldIntentMapper class — KHÔNG xóa class, chỉ disable tại planner gate)
- `tests/unit/test_planner_no_regex_gate.py` (NEW)

#### 3.1 Chiến lược

> **QUAN TRỌNG**: `FieldIntentMapper` được dùng ở **rất nhiều nơi** (35+ references) — không chỉ planner. Chúng ta KHÔNG xóa class, mà chỉ:

1. **Tại `_planner_agent()`**: Loại bỏ việc dùng `FieldIntentMapper` để gate hypothesis (L123-196). Intent mapping vẫn được truyền xuống downstream nodes cho mục đích metadata, nhưng KHÔNG còn quyền BLOCK.
2. **Xóa bỏ `EARLY_UNSUPPORTED_DATA_GATE_PIVOT_NEW_HYPOTHESIS`** (L254-278): Khi FieldIntentMapper trả về UNSUPPORTED, planner KHÔNG tự ý pivot sang NEW_HYPOTHESIS nữa. Thay vào đó, cho hypothesis tiếp tục xuống expression_nodes nơi VFR sẽ validate.
3. **Giữ nguyên** FieldIntentMapper ở các node khác (expression_nodes, decision_nodes, hypothesis_nodes) vì chúng dùng cho mục đích khác (field selection guidance, NOT hard gating).

#### 3.2 Thay đổi cụ thể trong `_planner_agent()`

```python
# TRƯỚC (blocking gate):
if is_unsupported:
    # ... pivot or EARLY_UNSUPPORTED_DATA_GATE ...
    return output

# SAU (pass-through with metadata annotation):
# FieldIntentMapper kết quả chỉ là metadata hint cho downstream.
# Không block tại planner. VFR ở expression_nodes sẽ validate.
if intent_map is not None and is_unsupported:
    logger.info(
        "Planner: FieldIntentMapper reports UNSUPPORTED for hypothesis %s, "
        "but deferring validation to downstream Vector RAG (VFR).",
        current.current_hypothesis.hypothesis_id,
    )
    # Annotate but do NOT block
```

#### 3.3 Acceptance Criteria

- [ ] `EARLY_UNSUPPORTED_DATA_GATE_PIVOT_NEW_HYPOTHESIS` không còn xuất hiện trong planning_nodes.py
- [ ] Hypothesis với intent chỉ match qua VFR (không match regex) vẫn được plan
- [ ] Existing pipeline flow không bị break: experiment_plan vẫn được tạo
- [ ] Unit test: hypothesis bị FieldIntentMapper đánh UNSUPPORTED → planner vẫn tạo plan (pass-through)
- [ ] Unit test: hypothesis với zero supported intents → annotated but not blocked

---

### Phase 4: Đơn giản hóa AllocationContract — Loại bỏ từ khóa chết

**Mục tiêu**: AllocationContract chỉ chứa `target_datasets` và `dataset_capabilities_brief`, không còn `target_keywords` hardcode.

**Phạm vi write**:
- `src/brain_research/graph/nodes/hypothesis_contract.py` (`_materialize_allocation_contract`, `_allocation_contract_targets`)
- `src/brain_research/application/manager.py` (opportunity → allocation flow)
- `tests/unit/test_allocation_contract_dynamic.py` (NEW)

#### 4.1 Thay đổi `_materialize_allocation_contract()`

**Trước**: Chứa `target_keywords` từ template tĩnh.

**Sau**: 
- `target_datasets`: list[str] — Dataset IDs được cấp phát (e.g. `["fundamental6", "news18"]`)
- `dataset_capabilities_brief`: str — Tóm tắt năng lực dataset
- `target_categories`: list[str] — Category từ dataset metadata (giữ lại, nhưng lấy dynamic)
- **XÓA**: `target_keywords` khi nguồn là template tĩnh

#### 4.2 Thay đổi `_allocation_contract_targets()`

Hiện tại hàm này dựa vào `ThemeBanditEngine().get_theme_guidance(theme)` để lấy target_categories và target_keywords mặc định. Cần refactor để ưu tiên dataset-derived metadata từ Phase 1.

#### 4.3 Acceptance Criteria

- [ ] AllocationContract không chứa từ khóa tĩnh từ template
- [ ] AllocationContract chứa dataset IDs khi có
- [ ] `_allocation_contract_mismatches()` vẫn hoạt động với contract mới
- [ ] Unit test: contract từ DatasetReservoirSampler → pass validation

---

## III. Dependency Graph giữa các Phase

```
Phase 2 (Ghost Loop Fix) ──────────────────────────── [Độc lập, hotfix ưu tiên]
                                                         │
Phase 1 (Dataset Reservoir Sampler) ─────────┬───────────┤
                                             │           │
Phase 3 (Khai tử regex gate planner) ────────┘           │
                                                         │
Phase 4 (AllocationContract refactor) ───────────────────┘
```

- **Phase 2** có thể làm song song với Phase 1 (independent hotfix).
- **Phase 3** nên làm sau Phase 1 vì khi đã có DatasetReservoirSampler, VFR sẽ có nguồn dữ liệu mạnh hơn để thay thế regex.
- **Phase 4** làm cuối cùng vì phụ thuộc cả Phase 1 (dataset-derived contract) và Phase 3 (no more keyword dependency).

---

## IV. Rollback Plan

Mỗi phase có tag riêng:
- `pre-phase-1-dataset-sampler`
- `pre-phase-2-ghost-loop-fix`
- `pre-phase-3-regex-gate-removal`
- `pre-phase-4-allocation-contract`

Nếu regression ở bất kỳ phase nào: `git revert` toàn bộ commits của phase đó.

---

## V. Test Coverage Requirements

| Phase | File test mới | Test cases tối thiểu |
|-------|--------------|---------------------|
| 1 | `test_dataset_sampler.py`, `test_manager_no_hardcode.py` | 6+ |
| 2 | `test_manager_ghost_loop.py` | 3+ |
| 3 | `test_planner_no_regex_gate.py` | 3+ |
| 4 | `test_allocation_contract_dynamic.py` | 3+ |

Tổng cộng: **15+ test cases mới**, đảm bảo coverage >= 80%.

---

## VI. Câu hỏi mở

1. **VFR (Qdrant Vector Engine)**: Hiện tại VFR đã sẵn sàng thay thế hoàn toàn FieldIntentMapper ở expression_nodes chưa? Cần audit thêm.
2. **Dataset metadata freshness**: `datasets.json` có cần cơ chế auto-refresh không? Hiện tại fetch lần cuối 2026-09-25.
3. **Backward compatibility**: Checkpoints cũ với `allocation_contract` chứa `target_keywords` tĩnh — cần migration path hay chấp nhận invalidate?
4. **ThemeBanditEngine dependency**: Phase 4 cần review xem ThemeBanditEngine có phụ thuộc vào template keywords không.
