# Prompt vòng 3 sửa cartography hydration và integration contract tests

**Trạng thái:** READY
**Ngày cập nhật:** 2026-08-30
**Mục tiêu:** Sửa việc historical experiments bị ghi nhận là failed sau restart và hoàn thiện các contract tests còn thiếu cho persistence/catalog/API.
**Nguồn tham chiếu:** `docs/plans/prompt-round2-fix-memory-transformations-and-regressions.md`, current working tree và audit vòng 2.
**Assumption:** Experiment/candidate DTO outerjoin hiện round-trip thành công; transformation và inversion fixes vòng 2 phải được giữ.
**Câu hỏi mở:** Pass/fail truth nên persist trực tiếp từ evaluation hay derive từ decision; ưu tiên persisted evaluation evidence, fallback decision chỉ khi contract được document.
**Người/agent tạo:** DeepSeek Harness
**Phạm vi:** Persistence evaluation join/DTO, research memory cartography restoration và focused integration tests.
**Ngoài phạm vi:** Graph routing và scientific benchmark.
**Change log:** 2026-08-30 — tạo prompt vòng 3 từ audit implementation vòng 2.

## Prompt để gửi cho chat triển khai

Bạn đang làm việc trên current uncommitted WorldQuant working tree. Đọc `CLAUDE.md`, prompt memory vòng 1–2, persistence models, `ResearchMemory.add_experiment()` và tests. Không reset thay đổi hiện có.

## Lỗi chính

`src/brain_research/domain/memory.py:378` hiện dùng:

```python
passed = obj.evaluation.passed if obj.evaluation else False
```

Persistence DTO mới reconstruct candidate/experiment nhưng không reconstruct `evaluation`. Vì vậy mọi historical experiment hydrate sau restart đều có:

```text
evaluation=None
passed=False
```

Kể cả experiment có decision `PROMOTE` và metrics tốt.

Hệ quả:

- cartography `failed_count` bị tăng sai;
- `passed_count` của theme tốt bị mất;
- opportunity ranking sau restart penalize các factor family từng thành công.

## Yêu cầu thiết kế

1. Persisted historical observation phải có pass-state explicit hoặc reconstruct được từ durable evidence.
2. Ưu tiên thứ tự nguồn sự thật:
   - persisted `EvaluationRecord.passed` gắn candidate;
   - explicit pass field trong experiment DTO nếu schema có;
   - documented decision mapping chỉ làm fallback;
   - không có evidence thì `UNKNOWN`, không mặc định false.
3. Nếu cartography model chỉ nhận bool, mở rộng semantics tối thiểu để unknown không bị tính là fail; không bịa pass.
4. Repository load cần join/select evaluation phù hợp, tránh duplicate rows nếu candidate có nhiều evaluation; chọn latest hoặc policy-version đúng theo contract.
5. Hydration phải restore:
   - expression/theme;
   - metrics;
   - rejection reasons;
   - decision;
   - pass/unknown status.
6. Malformed/missing joins phải observable bằng structured warning, không silent pass.
7. Không làm service startup fail chỉ vì một malformed historical row; isolate row với diagnostic.

## Contract test gaps phải hoàn thiện

### Direct API pagination

Test vòng 2 tên “pagination” hiện chỉ kiểm tra repository `limit`, chưa kiểm tra WorldQuant alpha-detail fallback.

Thêm test thật:

```text
GET /alphas/{id} -> contract fallback
/users/self/alphas?limit=50&offset=0 -> không thấy
/users/self/alphas?limit=50&offset=50 -> thấy alpha
```

Và page 3 hoặc exhausted pages. Assert:

- exact offsets;
- tìm đúng ID;
- bounded max pages;
- auth/quota errors propagate fail-closed;
- không broad-catch.

### Real catalog fail-closed

Test qua `AutonomousRunService` hoặc actual catalog-selection seam, không chỉ gọi `ResearchOpportunityEngine.field_names()` với fake catalog. Chứng minh real/non-synthetic mode thiếu verified catalog snapshot trả `BrowserContractError` trước generation/simulation.

## Tests bắt buộc

1. Persist candidate + evaluation passed + experiment PROMOTE; reload memory; cartography records one pass, zero fail.
2. Persist failed evaluation; reload; cartography records fail.
3. Missing evaluation + non-conclusive decision; cartography records unknown/does not increment fail.
4. Multiple evaluations cho candidate; deterministic latest/policy selection.
5. Service restart end-to-end preserves theme pass/fail counts.
6. Malformed historical row logs diagnostic and valid rows still hydrate.
7. Direct API target ở page 2.
8. Direct API target ở page 3 hoặc page cap exhausted.
9. Auth error và quota error propagate, không fallback/nuốt sai.
10. Real service mode thiếu catalog snapshot fail-closed before candidate generation.
11. Existing round2 DTO, transformation, inversion, opportunity tests vẫn pass.

## Acceptance criteria

- Successful historical experiment không còn bị ghi failed chỉ vì `evaluation=None`.
- Unknown evidence không bị biến thành false.
- Cartography pass/fail counts đúng sau restart.
- Direct API pagination test kiểm tra actual API fallback offsets.
- Real catalog test chạy qua service seam thật.
- Không có `except Exception: pass`.
- Không thay evaluation thresholds hoặc invent metrics.

## Verification

```bash
uv run pytest -q tests/unit/test_round2_remediations.py
uv run pytest -q tests/unit/test_direct_api.py
uv run pytest -q tests/unit/test_service_loop.py
uv run pytest -q tests/acceptance/test_closed_loop_cross_run.py
uv run pytest -q tests/unit/test_transformations.py
uv run pytest -q tests/unit/test_bugfixes.py
uv run ruff check src tests main.py
uv run mypy src/brain_research
uv run python -m compileall -q src tests main.py
```

Chạy full suite hoặc isolate test gây timeout.

## Không được làm

- Không mặc định decision bất kỳ là passed nếu contract không support.
- Không sửa graph routing hay benchmark.
- Không thay repository limit test thành bằng chứng API pagination.
- Không broad-catch auth/quota.
- Không sửa historical DB/artifacts.

## Báo cáo cuối

Nêu durable source of truth cho pass-state, join strategy, unknown semantics, cartography before/after, API/catalog contract tests và kết quả.
