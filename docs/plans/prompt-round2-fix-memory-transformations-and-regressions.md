# Prompt vòng 2 sửa memory hydration, transformation và regression

**Trạng thái:** READY
**Ngày cập nhật:** 2026-08-30
**Mục tiêu:** Sửa các lỗi còn lại sau implementation vòng 1 trong research memory round-trip, expression transformations và test compatibility.
**Nguồn tham chiếu:** `docs/plans/prompt-fix-alpha-generation-refinement-memory.md`, current working tree và audit implementation ngày 2026-08-30.
**Assumption:** Compiler-valid inversion `multiply(expr,-1)`, pre-validation candidate selection, bounded mutation, catalog fail-closed và pagination vòng 1 là hướng đúng cần bảo toàn.
**Câu hỏi mở:** Persisted experiment cần join candidate table hay dùng dedicated memory DTO; chọn cách tối thiểu nhưng phải round-trip đầy đủ data planner thực sự cần.
**Người/agent tạo:** DeepSeek Harness
**Phạm vi:** Persistence/domain memory DTO, service hydration, transformations, research opportunity empty-field handling và tests.
**Ngoài phạm vi:** Graph routing và benchmark.
**Change log:** 2026-08-30 — tạo remediation prompt sau audit implementation vòng 1.

## Prompt để gửi cho chat triển khai

Bạn đang làm việc trên current uncommitted WorldQuant working tree. Đọc `CLAUDE.md`, `docs/plans/prompt-fix-alpha-generation-refinement-memory.md`, current diff và tests. Không reset hoặc overwrite thay đổi vòng 1.

Thực hiện implementation test-first cho các blocker sau.

## Blocker 1 — Experiment memory không hydrate được

Current repository trả experiment dict có:

```python
candidate_id=...
```

nhưng `CandidateExperiment` yêu cầu:

```python
candidate: AlphaCandidate
```

và forbid extra `candidate_id`. Service gọi `memory.add_experiment(exp_dict)`, nhận Pydantic ValidationError rồi nuốt bằng:

```python
except Exception:
    pass
```

Đọc:

- `src/brain_research/persistence/runtime.py:648-718`;
- `src/brain_research/domain/models.py:489-506`;
- `src/brain_research/domain/memory.py`;
- `src/brain_research/application/service.py:200-215`;
- persistence candidate/simulation/evaluation tables.

### Yêu cầu

1. Thiết kế DTO/round-trip tối thiểu và type-safe giữa persistence và `ResearchMemory`.
2. Nếu planner cần full `CandidateExperiment`, repository phải reconstruct đủ:
   - candidate ID;
   - expression;
   - fingerprint;
   - lineage/status nếu có;
   - simulation/evaluation evidence cần thiết;
   - experiment type/decision/metrics/reasons.
3. Nếu chỉ cần compact historical observation, dùng model riêng đúng contract; không ép dict thiếu dữ liệu vào `CandidateExperiment`.
4. Không silent catch. Validation failure phải observable bằng audit/log/error có context nhưng không lộ secret.
5. Hydrate lại cartography/contextual patterns/known correlations nếu chúng đã được persist và thực sự được planner/generator sử dụng. Nếu chưa persist, đánh dấu capability unavailable, không bịa data.

## Blocker 2 — Transformation vẫn double-wrap

Audit probe:

```text
ts_decay_linear(close,5)
→ volume:
group_neutralize(ts_decay_linear(multiply(ts_decay_linear(close,5),ts_rank(volume,5)),5),subindustry)
```

và:

```text
group_neutralize(close,subindustry)
→ nested group_neutralize(...group_neutralize(close...)...)
```

Sửa `apply_volume_weighting` và `apply_volatility_normalization` để bảo toàn existing structure:

- nếu đã có outer decay, mutate signal bên trong decay;
- nếu đã neutralized nhưng chưa decay, không lồng neutralize lần hai;
- nếu đã volume weighted/vol normalized cùng parameter, idempotent;
- không thêm decay/neutralization dư chỉ để expression valid.

Ưu tiên structural parser/helper hiện có. Test exact semantics, không chỉ `compiler.validate(...).valid`.

## Blocker 3 — Existing inversion test đang fail

Implementation mới trả compiler-valid:

```text
multiply(rank(close), -1)
```

nhưng `tests/unit/test_bugfixes.py` còn expect `-(rank(close))`.

Giữ implementation compiler-valid; cập nhật test contract và các assertions liên quan. Không revert về syntax compiler reject.

## Blocker 4 — Research opportunity có thể có field rỗng

Sau catalog intersection, `candidate_fields=[]` có thể tạo hypothesis:

```text
Utilizing key factors:
```

Quy định rõ behavior:

- bỏ opportunity không còn field khả dụng; hoặc
- map theme sang available field family có evidence; hoặc
- trả capability-unavailable.

Không tạo hypothesis rỗng và không tự thêm field ngoài catalog.

## Bảo toàn các phần vòng 1 đã đúng

- bounded multi-hop mutation;
- validate/dedupe raw pool trước top N;
- compiler-valid inversion;
- fallback catalog filtering;
- real mode thiếu verified catalog fail-closed;
- semantic hypothesis dedupe;
- bounded alpha pagination;
- auth/quota phải propagate fail-closed, không broad-catch.

## Tests bắt buộc

1. DB/repository round-trip reconstruct historical experiment thành memory object hợp lệ.
2. Service restart có experiment history; assert planner/memory nhìn thấy expression, metrics và rejection reasons.
3. Malformed historical record không bị silent pass; có explicit diagnostic.
4. `ts_decay_linear(close,5)` volume weighting không double-decay.
5. `ts_decay_linear(close,5)` volatility normalization không double-decay.
6. `group_neutralize(close,subindustry)` không double-neutralize.
7. Reapply transformation cùng parameters là idempotent.
8. Exact transformed expression và compiler validity đều được assert.
9. Existing inversion tests expect compiler-valid syntax và pass.
10. Custom catalog không overlap theme fields không tạo opportunity/hypothesis rỗng.
11. Catalog-filtered opportunity fields luôn non-empty và subset active catalog.
12. Pagination page 2/3 có focused test nếu chưa có.
13. Real mode catalog read failure có focused fail-closed test nếu chưa có.
14. Semantic duplicate hypothesis khác UUID có focused test tại memory layer.

## Acceptance criteria

- Không còn `except Exception: pass` quanh memory hydration.
- Historical experiments thật sự xuất hiện trong `ResearchMemory` sau restart.
- Transformation edge cases không double-wrap.
- `tests/unit/test_bugfixes.py` green.
- Opportunity không chứa empty candidate fields.
- Không nới compiler/catalog để làm invalid field pass.
- Không đổi evaluation thresholds.

## Verification

```bash
uv run pytest -q tests/unit/test_transformations.py
uv run pytest -q tests/unit/test_alpha_pipeline.py
uv run pytest -q tests/unit/test_bugfixes.py
uv run pytest -q tests/unit/test_direct_api.py
uv run pytest -q tests/unit/test_service_loop.py
uv run pytest -q tests/acceptance/test_closed_loop_cross_run.py
uv run ruff check src tests main.py
uv run mypy src/brain_research
uv run python -m compileall -q src tests main.py
```

Sau đó chạy full suite; nếu timeout, xác định chính xác test group treo.

## Không được làm

- Không sửa graph routing hoặc benchmark.
- Không nuốt validation errors.
- Không chỉ update tests để chấp nhận double-wrap.
- Không revert inversion về syntax invalid.
- Không sửa historical DB/artifacts.

## Báo cáo cuối

Nêu memory schema trước/sau, dữ liệu được hydrate, transformation semantics, tests, migrations nếu có, compatibility và phần chưa live-verify.
