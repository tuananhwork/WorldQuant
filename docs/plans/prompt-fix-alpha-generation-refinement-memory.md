# Prompt triển khai sửa generation, refinement, catalog và research memory

**Trạng thái:** READY
**Ngày cập nhật:** 2026-08-30
**Mục tiêu:** Cung cấp prompt độc lập để sửa các lỗi làm candidate kém chất lượng, mutation sai cấu trúc, catalog mismatch và mất kinh nghiệm cross-run.
**Nguồn tham chiếu:** `src/brain_research/application/generation.py`, `domain/transformations.py`, `domain/evaluation.py`, `agents/alpha_agent.py`, `application/service.py`, `persistence/runtime.py`, `adapters/direct_api.py` và runtime evidence.
**Assumption:** Live/catalog snapshot là nguồn sự thật cho field/operator feasibility; refinement phải giữ expression valid và sửa đúng failure mode.
**Câu hỏi mở:** Cần xác minh khả năng đọc catalog qua direct API nếu browser automation tắt; nếu chưa có contract, phải fail-closed thay vì giả định.
**Người/agent tạo:** DeepSeek Harness
**Phạm vi:** Alpha generation/refinement, catalog binding, hypothesis novelty, memory hydration, alpha-detail pagination và tests.
**Ngoài phạm vi:** LangGraph terminal routing, submission write contract và benchmark/report methodology.
**Change log:** 2026-08-30 — tạo prompt từ kết quả re-audit sau code change.

## Prompt để gửi cho chat triển khai

Bạn đang làm việc trong repository WorldQuant. Hãy đọc `CLAUDE.md`, PRD/plan liên quan và current code trước khi sửa. Thực hiện **implementation hoàn chỉnh, test-first**, không chỉ đề xuất.

### Mục tiêu bắt buộc

Sửa pipeline alpha để:

1. Transformation sửa đúng node/parameter mục tiêu, không blind-wrap whole expression.
2. Negative-Sharpe inversion luôn sinh expression compiler-valid.
3. Cho phép bounded multi-hop mutation có kiểm soát thay vì hard-stop sau một `mutation-v1`.
4. Validate và dedupe toàn bộ raw expression pool trước khi chọn top `max_candidates`.
5. Research opportunity, prompt và fallback chỉ dùng field/operator có trong active catalog.
6. Không dùng `default_catalog()` như live truth khi chạy WorldQuant real/direct API mà chưa xác minh catalog snapshot phù hợp.
7. Hydrate lại experiment details, learned failure patterns, cartography/correlation state cần thiết qua service restart.
8. Direct API fallback phải paginate khi tìm alpha details, không dừng ở 50 records đầu.
9. Hypothesis novelty phải dựa trên content fingerprint/normalized semantics, không chỉ random ID.

### Bằng chứng lỗi hiện tại phải đọc và tái hiện

- `src/brain_research/domain/transformations.py:47,84,101,118,151,185`: regex dùng `s*`, `d+`, `w+` thay vì regex classes đúng.
- Probe hiện tại:
  - input `ts_decay_linear(close,5)`, target 10;
  - actual `ts_decay_linear(ts_decay_linear(close,5),10)`;
  - expected mutation semantics là đổi window, không double-wrap.
- `src/brain_research/domain/evaluation.py:222-227`: inversion sinh `-(expression)`, compiler reject `unexpected token '('`.
- `src/brain_research/agents/alpha_agent.py:218`: lineage có `mutation-v1` thì không mutate tiếp.
- `src/brain_research/application/generation.py:638-646`: slice top N trước validation.
- `src/brain_research/application/generation.py:659-695`: fallback hard-code, gồm `free_cash_flow`.
- Historical live artifacts chứng minh `free_cash_flow` bị WorldQuant reject:
  - `.local/artifacts/4d/4d14277090199bf8fe39f36b3bf6b6ef7160f7d44023d7af8521a52ddba041dc`;
  - `.local/artifacts/a4/a49a513a228d50229bc561c1a5f4279c011d61a1e6d2f1031da243363e6c395a`.
- `src/brain_research/application/service.py:153-180`: catalog live chỉ đọc khi browser automation enabled.
- `src/brain_research/persistence/runtime.py:648-703`: query experiments nhưng chỉ trả `raw_experiment_count`.
- `src/brain_research/application/service.py:182-192`: chỉ hydrate findings/hypotheses.
- `src/brain_research/adapters/direct_api.py:360-390`: fallback `limit=50&offset=0` không paginate.

### Yêu cầu triển khai chi tiết

#### A. Transformation và mutation

- Ưu tiên transformation dựa trên parser/AST hiện có. Nếu parser chưa expose AST editable, dùng helper có test chặt chẽ; không tiếp tục regex mong manh với nested expressions.
- `apply_decay_tuning("ts_decay_linear(close,5)", 10)` phải trả semantically tương đương `ts_decay_linear(close,10)`.
- Với nested expression, chỉ thay đúng outer/selected decay theo contract đã document.
- Volume weighting/volatility normalization không được tự double-decay hoặc double-neutralize nếu không có rationale rõ.
- Inversion dùng syntax compiler-valid, ví dụ `multiply(expression,-1)`; round-trip qua compiler là bắt buộc.
- Thay `mutation-v1` boolean marker bằng bounded mutation depth hoặc structured mutation history. Default cap phải nhỏ và explicit, ví dụ 2–3; chống lặp bằng fingerprint và transformation history.

#### B. Generation và catalog

- Validate/normalize/fingerprint tất cả raw expressions trước; sau đó score và lấy top N valid unique.
- Fallback phải được xây từ active catalog hoặc filter bằng catalog capability. Không được giữ fallback field mà catalog không có.
- Research opportunity candidate fields phải intersect active catalog trước khi vào hypothesis/prompt.
- Prompt chỉ liệt kê field/operator thật sự khả dụng theo region/universe/delay hiện tại.
- Nếu real execution không lấy được verified catalog snapshot, phải trả blocked/review reason rõ; không âm thầm dùng default catalog làm live truth.
- Có thể tiếp tục dùng default catalog cho unit tests/offline synthetic mode, nhưng mode/provenance phải explicit.

#### C. Hypothesis novelty và memory

- Tạo normalized hypothesis fingerprint từ statement/theme/field family phù hợp.
- Duplicate semantic hypothesis với UUID khác không được thêm lại vô hạn.
- `load_research_memory()` phải trả experiment data dùng được, không chỉ count.
- Service phải hydrate những phần thực sự được generation/planner dùng: prior experiments, contextual failure patterns, cartography và known correlations nếu chúng đã được persist.
- Không bịa lại data không có trong DB; capability thiếu phải explicit.

#### D. Direct API pagination

- Khi `GET /alphas/{id}` không dùng được, paginate `/users/self/alphas` theo response contract cho tới khi:
  - tìm thấy ID;
  - hết records/next page;
  - chạm bounded page cap;
  - auth/quota/contract error.
- Không dùng broad `except Exception` để nuốt auth/quota errors.

### Test-first bắt buộc

Viết tests cho ít nhất:

1. Exact decay replacement với whitespace và nested calls.
2. Volume/volatility transformation không double-wrap ngoài contract.
3. Mọi transformed expression round-trip compiler-valid.
4. Negative-Sharpe inversion round-trip compiler-valid.
5. Candidate được mutate nhiều hơn một hop trong cap, nhưng không vượt cap và không lặp fingerprint.
6. 8 invalid expressions đứng trước 8 valid expressions vẫn trả đủ N valid nếu pool đủ.
7. Fallback không dùng field absent khỏi custom catalog.
8. Research opportunity/hypothesis fields là subset của active catalog.
9. Real mode thiếu verified catalog phải fail-closed; offline mode vẫn dùng fixture/default catalog rõ ràng.
10. Memory restart hydrate lại experiment details và learned context.
11. Duplicate hypothesis statement với UUID khác bị dedupe.
12. Alpha nằm ở page 2/3 được tìm thấy; auth/quota error không bị nuốt.
13. Regression cho historical `free_cash_flow` mismatch bằng custom live catalog không có field đó.

### Acceptance criteria

- Không còn regex sai `s*`/`d+`/`w+` trong transformation logic.
- Không còn `inv_expr = f"-({expression})"` nếu compiler không hỗ trợ grouped unary negation.
- Không còn hard-stop `"mutation-v1" in lineage`.
- Top N được chọn từ valid unique candidates, không từ raw candidates.
- Fallback và research prompts catalog-bound.
- Real execution không dùng catalog chưa verified như bằng chứng live.
- Experiment memory được hydrate và có test restart.
- Alpha lookup paginate bounded.
- Không nới compiler để chấp nhận field không tồn tại.

### Verification bắt buộc

```bash
uv run pytest -q tests/unit/test_transformations.py
uv run pytest -q tests/unit/test_alpha_pipeline.py
uv run pytest -q tests/unit/test_direct_api.py
uv run pytest -q tests/acceptance/test_closed_loop_cross_run.py
uv run ruff check src tests main.py
uv run mypy src/brain_research
uv run python -m compileall -q src tests main.py
```

Chạy thêm các test mới và full suite nếu khả thi. Không tuyên bố live fix nếu chưa có live read-only contract evidence.

### Quy tắc thay đổi

- Không sửa graph terminal routing trong nhiệm vụ này, trừ seam tối thiểu cần truyền catalog/memory và phải nêu rõ.
- Không sửa benchmark để làm metric đẹp hơn.
- Không sửa/xóa runtime DB, artifacts hoặc historical reports.
- Không bật autonomous submit.
- Không thay đổi evaluation threshold để tăng pass rate giả tạo.
- Cuối lượt phải báo file sửa, migration nếu có, test results, compatibility risks và phần chưa thể live-verify.

### Stop conditions

Dừng và báo blocker nếu:

- live catalog read contract chưa có và implementation sẽ phải đoán endpoint/schema;
- memory schema cần migration nhưng repository không có migration strategy phù hợp;
- pagination contract không thể xác minh từ adapter fixtures/docs hiện tại;
- yêu cầu cần credentials hoặc external write.
