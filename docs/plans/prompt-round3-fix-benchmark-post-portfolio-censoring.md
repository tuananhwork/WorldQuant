# Prompt vòng 3 sửa post-portfolio metrics, censoring và benchmark attribution

**Trạng thái:** READY
**Ngày cập nhật:** 2026-08-30
**Mục tiêu:** Sửa các lỗi methodological còn lại trong benchmark sau khi robustness tracing và unavailable diagnostics đã được triển khai.
**Nguồn tham chiếu:** `docs/plans/prompt-round2-fix-benchmark-tracing-and-endpoints.md`, current working tree và audit vòng 2.
**Assumption:** Robustness traces, budget accounting, portfolio-disabled semantics, `UNVERIFIED` status và synthetic provenance hiện là nền đúng cần bảo toàn.
**Câu hỏi mở:** Confirmatory variants có tiếp tục giữ evidence compression/delayed filtering hay downgrade exploratory; nếu domain mechanism chưa tồn tại, phải downgrade thay vì tạo treatment giả.
**Người/agent tạo:** DeepSeek Harness
**Phạm vi:** Benchmark trace lifecycle, post-portfolio endpoint computation, Phase 5 report tables, HHI classification và ablation validity.
**Ngoài phạm vi:** Production graph, persistence và live WorldQuant execution.
**Change log:** 2026-08-30 — tạo prompt vòng 3 từ audit implementation vòng 2.

## Prompt để gửi cho chat triển khai

Bạn đang làm việc trên WorldQuant working tree có thay đổi benchmark vòng 1–2 chưa commit. Đọc `CLAUDE.md`, benchmark prompts trước, current diff, protocol, metrics, report và tests. Không reset hoặc hard-code expected scientific outcome.

## Blocker 1 — Post-portfolio metrics đang copy raw metrics

Tại `src/brain_research/benchmark/metrics.py:1133-1134`:

```python
simulations_to_first_selected_viable = sim_to_first
post_portfolio_fdr = fdr_p2
```

Đây là sai semantics. Candidate raw viable đầu tiên có thể bị portfolio exclude; post-portfolio FDR có thể khác raw FDR.

### Yêu cầu

1. Tính `simulations_to_first_selected_viable` từ simulation order của candidate thực sự nằm trong selected set.
2. Nếu không có selected viable candidate, dùng censored/None theo metric contract, không copy raw.
3. Tính `post_portfolio_fdr` trên selected set với endpoint truth tương ứng.
4. Raw/pre và selected/post phải có denominators/provenance riêng.

## Blocker 2 — Delayed Stage-2 outcome không được back-propagate vào trace

Khi `delayed_portfolio_filtering=True`, Stage 2 cập nhật candidate status nhưng decision traces đã tồn tại và không nhận:

- selected/excluded outcome;
- exclusion reason;
- portfolio decision index;
- selected timestamp/simulation index.

Yêu cầu cập nhật traces hoặc tạo dedicated portfolio trace liên kết bằng candidate/experiment ID. Không mutate trace mơ hồ nếu immutable contract; dùng structured follow-up event nếu phù hợp.

Metrics post-portfolio phải derive từ trace/result này, không suy từ empty list.

## Blocker 3 — Censoring không đồng bộ trace classification

Primary trace được append trước robustness. Khi thiếu budget:

```text
candidate.status = UNVERIFIED
is_robust = False
```

nhưng trace có thể vẫn giữ `ROBUST_DISCOVERY`.

Yêu cầu:

- trace classification cuối phải là unverified/censored hoặc có explicit final outcome;
- robust discovery metrics không được đếm trace này;
- reason phải ghi `INSUFFICIENT_ROBUSTNESS_BUDGET`;
- raw viability có thể vẫn được giữ ở endpoint raw, nhưng không robust endpoint.

## Blocker 4 — Report chưa hiển thị endpoint separation

`ResearchIntelligenceReport` có fields mới nhưng `Phase5AblationReport.to_markdown()` chưa có table cho chúng.

Thêm report section tối thiểu:

| Variant | Pre-Portfolio Rate | Post-Portfolio Selected Rate | Exclusion Rate | Sims to First Raw | Sims to First Selected | Raw FDR | Post FDR | Portfolio Incremental/Diversity |

- Dùng N/A cho unavailable/censored.
- Ghi denominator và sample scope.
- Primary verdict phải nêu endpoint đang dùng.
- Không đổi primary endpoint im lặng; schema/protocol fingerprint phải phản ánh contract nếu thay.

## Blocker 5 — Ablation non-inertness đang dựa vào artificial RNG override

Current code làm flags khác nhau bằng cưỡng ép `rng.choice` parameter alternatives. Điều này tạo trace khác nhưng không đại diện đúng mechanism:

- evidence compression phải ảnh hưởng evidence payload/retrieval/context/work units;
- delayed portfolio filtering phải ảnh hưởng thời điểm feedback/selection/search allocation.

Chọn một trong:

1. implement domain mechanism thật và test causal trace; hoặc
2. downgrade variant khỏi confirmatory matrix, đánh dấu exploratory/presentation-only;
3. loại public flag nếu không có behavior hợp lệ.

Không giữ artificial candidate perturbation chỉ để pass “non-inert” test.

## Blocker 6 — HHI classification vẫn hard-code operator set

Dùng active catalog:

- `operator_map` để loại operator tokens;
- `field_names` hoặc synthetic matched family để đếm themes;
- structural group names như `subindustry` phải được phân loại rõ, không tự động coi là alpha factor.

Ưu tiên matched family ID nếu landscape đã cung cấp truth. HHI phải dựa trên observed counts, không unique set.

## Tests bắt buộc

1. Raw viable đầu tiên bị exclude, selected candidate xuất hiện sau: two sims-to-first metrics khác nhau đúng.
2. No selected viable: selected metric censored/None.
3. Raw FDR và post FDR khác nhau khi portfolio loại false positive/true positive.
4. Delayed Stage-2 selected/excluded outcomes xuất hiện trong trace với reasons.
5. Inline và delayed paths đều cung cấp cùng portfolio outcome schema.
6. Insufficient robustness budget cập nhật trace thành unverified/censored; không robust count.
7. Raw viable endpoint vẫn có thể đếm candidate unverified nếu contract cho phép, nhưng robust endpoint không đếm.
8. Markdown report có complete pre/post endpoint table và N/A formatting.
9. Report primary endpoint/provenance rõ.
10. Evidence-compression treatment tác động mechanism thật hoặc variant bị downgrade exploratory.
11. Delayed-filter treatment tác động feedback mechanism thật hoặc variant bị downgrade.
12. Test fail nếu variants chỉ khác bởi forced RNG parameter choice.
13. HHI nhận operator custom từ catalog và không đếm nó như theme.
14. HHI dùng family counts cho synthetic landscape.
15. Robustness overhead/budget tests vòng 2 vẫn pass.
16. Portfolio-disabled selected=raw semantics vẫn pass.
17. Low-N/inconclusive và synthetic disclaimers vẫn pass.

## Acceptance criteria

- Không còn copy raw values vào post-portfolio fields.
- Stage-2 outcomes có trace/provenance.
- `UNVERIFIED` đồng bộ candidate và trace.
- Markdown report hiển thị endpoint separation.
- Confirmatory variants không dựa vào artificial RNG treatment.
- HHI catalog/family-driven.
- Statistical guardrails và budget fairness giữ nguyên.

## Verification

```bash
uv run pytest -q tests/unit/test_benchmark_round2_remediation.py
uv run pytest -q tests/unit/test_benchmark_phase5_ablation.py
uv run pytest -q tests/unit/test_phase6_decoupling.py
uv run pytest -q tests/unit/test_benchmark* tests/acceptance/test_benchmark*
uv run ruff check src tests main.py
uv run mypy src/brain_research
uv run python -m compileall -q src tests main.py
```

Chạy fast deterministic Phase 5 và in per variant:

- raw viable count/rate;
- selected count/rate;
- raw/selected first simulation;
- raw/post FDR;
- exclusion reasons;
- censored/unverified count;
- robustness overhead;
- variant confirmatory/exploratory status.

Không dùng fast run làm final scientific verdict.

## Không được làm

- Không copy raw metric sang post metric.
- Không hard-code selected order/FDR.
- Không dùng forced RNG difference để chứng minh mechanism.
- Không sửa production graph/generation.
- Không gọi synthetic evidence là live WorldQuant evidence.
- Không nới verdict thresholds.

## Báo cáo cuối

Nêu endpoint formulas, trace schema, censoring semantics, ablation status, report schema/provenance, tests và methodological limitations.
