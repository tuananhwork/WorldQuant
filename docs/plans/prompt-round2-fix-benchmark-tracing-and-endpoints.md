# Prompt vòng 2 sửa benchmark tracing, diagnostics và endpoints

**Trạng thái:** READY
**Ngày cập nhật:** 2026-08-30
**Mục tiêu:** Hoàn thiện scientific benchmark sau vòng 1 bằng trace đầy đủ, diagnostic semantics đúng và endpoint separation.
**Nguồn tham chiếu:** `docs/plans/prompt-fix-scientific-benchmark-evidence.md`, current benchmark implementation và audit ngày 2026-08-30.
**Assumption:** Explicit mock constants 0.45/0.65/0.35 đã được loại bỏ đúng; budget adapter fairness và synthetic provenance cần được bảo toàn.
**Câu hỏi mở:** Portfolio incremental value trong synthetic landscape phải dùng family diversity hay return covariance; chọn metric phù hợp dữ liệu có thật và ghi contract.
**Người/agent tạo:** DeepSeek Harness
**Phạm vi:** Benchmark agent trace, diagnostics, protocol variants, metrics/report endpoints và tests.
**Ngoài phạm vi:** Production graph, live adapters và alpha generator.
**Change log:** 2026-08-30 — tạo remediation prompt sau audit implementation vòng 1.

## Prompt để gửi cho chat triển khai

Bạn đang làm việc trên current uncommitted WorldQuant working tree. Đọc `CLAUDE.md`, `docs/plans/prompt-fix-scientific-benchmark-evidence.md`, current diff, benchmark protocol và reports. Không reset thay đổi vòng 1.

Thực hiện implementation test-first. Không hard-code kết quả mong muốn.

## Blocker 1 — Robustness overhead không được trace

Robustness calls dùng `adapter.simulate(var_req)` và tiêu budget, nhưng không append `ResearchDecisionTrace`. Runner tìm `ROBUSTNESS_FOLLOWUP` trong trace nên luôn đếm 0.

Yêu cầu:

1. Mỗi robustness simulation có structured trace hoặc work record với:
   - parent candidate/experiment;
   - variant type;
   - simulation index;
   - metrics/result;
   - source `ROBUSTNESS_FOLLOWUP`;
   - budget unit consumed.
2. `search_overhead_ratio` dùng trace/work counters thật.
3. Test scenario có robustness calls phải cho overhead > 0 và đúng numerator/denominator.

## Blocker 2 — Portfolio-disabled over-filtering semantics sai

Current runner tính:

```text
(raw viable - selected) / raw viable
```

Nếu portfolio disabled và selected list rỗng, metric có thể thành 100% dù không filter.

Yêu cầu:

- Nếu portfolio awareness disabled:
  - selected set mặc định bằng raw viable; hoặc
  - over-filtering metric là `N/A/not_applicable`;
  - tuyệt đối không diễn giải empty selected list là bị filter hết.
- Numerator phải đếm candidate viable pre-portfolio nhưng bị loại bởi một portfolio decision thật có reason.
- Trace portfolio selection/exclusion reason rõ ràng.

## Blocker 3 — Ablation flags vẫn inert

### `enable_evidence_compression`

Hiện chỉ đổi string finding; không tác động planner/search. Chọn một trong hai:

1. implement observable behavior hợp lệ, ví dụ memory payload/detail thực sự ảnh hưởng retrieval/context/budget; hoặc
2. loại flag khỏi confirmatory ablation và đánh dấu exploratory/presentation-only.

Không được dùng khác biệt string làm bằng chứng non-inert.

### `delayed_portfolio_filtering`

Hiện inline vs stage-2 không ảnh hưởng search trajectory. Chọn một trong:

1. delayed/inline portfolio feedback thực sự tác động candidate allocation/search selection; hoặc
2. đổi endpoint/hypothesis để đo đúng only timing/staging effect; hoặc
3. loại khỏi confirmatory ablation nếu không có observable behavior.

A0/A3 deterministic traces phải khác vì feature thật, không vì UUID/text noise.

## Blocker 4 — Thiếu endpoint separation

Benchmark result/report tối thiểu phải có:

1. pre-portfolio viable discovery rate;
2. post-portfolio selected viable rate;
3. portfolio exclusion rate với reason;
4. portfolio incremental/diversity value phù hợp synthetic data;
5. simulations to first raw viable;
6. simulations to first portfolio-selected viable;
7. FDR cho endpoint tương ứng.

Primary verdict phải nói rõ endpoint. Không dùng raw accepted list để đại diện post-portfolio outcome.

## Blocker 5 — Diagnostics còn constants giả

Các field hiện hard-code như:

- stale count/rate;
- dead-end continuation;
- hypothesis abandonment;
- misleading/repeated failure count;
- rejected-pattern avoidance;
- fixed prior 0.50 calibration.

Mỗi field phải:

- tính từ trace có contract rõ; hoặc
- đổi type thành optional và trả `None/UNAVAILABLE` kèm reason.

Không trả 0 nếu thực tế là “không instrument”. Calibration prior phải đến từ scenario/protocol/model prediction; nếu không có prediction, metric unavailable.

## Blocker 6 — Theme HHI không catalog-driven

Không dùng fixed token set tám field. Dùng:

- active catalog field names;
- explicit field-to-theme/family mapping;
- hoặc matched synthetic family ID từ landscape.

HHI phải tính từ observed count distribution, không chỉ set unique.

## Blocker 7 — Unverified candidate được mặc định robust khi hết budget

Nếu không đủ budget cho required robustness checks:

- candidate phải là unverified/censored;
- không được mặc định `is_robust=True`;
- endpoint robust discovery không được tính candidate đó là success;
- report phải ghi censored reason.

## Report semantics

- Takeaway chỉ xuất hiện khi condition/rule được đáp ứng.
- T2/T3 không chỉ interpolate số; phải nêu descriptive metric hoặc conditional conclusion.
- Low sample/inert/unavailable metrics phải dẫn đến `INCONCLUSIVE` cho claim liên quan.
- Giữ nhãn `SYNTHETIC BENCHMARK ENVIRONMENT`.
- Không rewrite historical report im lặng; output mới phải có version/provenance nếu regenerate.

## Tests bắt buộc

1. Robustness calls xuất hiện trong trace và overhead ratio > 0.
2. Overhead ratio khớp exact robustness calls / total simulation calls.
3. Portfolio disabled + raw viable > 0 không thể có 100% over-filtering.
4. Candidate portfolio-excluded có explicit reason và tăng numerator đúng một.
5. Pre/post portfolio endpoint được report riêng.
6. Portfolio incremental metric thay đổi khi selected family diversity thay đổi.
7. Evidence compression flag phải thay observable search behavior, hoặc không còn confirmatory variant.
8. Delayed filtering flag phải thay deterministic execution behavior, hoặc không còn confirmatory variant.
9. Same active behavior tạo same deterministic trace; inert-flag detector phải fail nếu chỉ text khác.
10. Stale/dead-end/misleading metrics không instrumented trả unavailable, không 0.
11. HHI đếm custom catalog fields/families ngoài fixed set cũ.
12. Candidate thiếu robustness budget bị censored/unverified, không robust.
13. Report không claim bottleneck khi metric unavailable hoặc nonsignificant.
14. Budget fairness vẫn enforce cho baseline, discovery và robustness calls.
15. Fast Phase 5 output có endpoint/diagnostic provenance rõ.

## Acceptance criteria

- Robustness overhead không còn luôn 0.
- Portfolio-disabled semantics đúng.
- Confirmatory ablation không chứa inert flags.
- Report tách raw và portfolio-selected endpoints.
- Không còn measured diagnostic constants giả.
- HHI catalog/family-driven.
- Unverified candidate không được coi robust.
- Statistical guardrails không bị nới.
- Synthetic provenance được giữ.

## Verification

```bash
uv run pytest -q tests/unit/test_benchmark_phase1_leakage.py
uv run pytest -q tests/unit/test_benchmark_phase4_empirical.py
uv run pytest -q tests/unit/test_benchmark_phase5_ablation.py
uv run pytest -q tests/unit/test_phase6_decoupling.py
uv run pytest -q tests/unit/test_benchmark* tests/acceptance/test_benchmark*
uv run ruff check src tests main.py
uv run mypy src/brain_research
uv run python -m compileall -q src tests main.py
```

Chạy fast deterministic Phase 5 matrix và in:

- raw viable count;
- selected viable count;
- robustness call count;
- total simulation count;
- overhead ratio;
- portfolio exclusion reasons;
- unavailable diagnostics;
- report verdict.

Không dùng fast smoke làm final N=90 scientific verdict.

## Không được làm

- Không sửa production graph/generation.
- Không hard-code trace counts hoặc expected outcomes.
- Không dùng string-only difference để chứng minh flag non-inert.
- Không gọi synthetic result là live WorldQuant evidence.
- Không xóa/nới statistical tests để tạo PASS.

## Báo cáo cuối

Nêu trace schema, metric formulas, unavailable semantics, ablation matrix, endpoint tables, tests, fast-run evidence và methodological limitations còn lại.
