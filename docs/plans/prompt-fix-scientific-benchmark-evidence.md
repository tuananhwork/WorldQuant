# Prompt triển khai sửa scientific benchmark và tính trung thực của evidence

**Trạng thái:** READY
**Ngày cập nhật:** 2026-08-30
**Mục tiêu:** Cung cấp prompt độc lập để sửa Phase 5 benchmark, ablation và report sao cho mọi diagnostic claim được đo từ trace và không hard-code conclusion.
**Nguồn tham chiếu:** `src/brain_research/benchmark/`, `reports/scientific_benchmark_phase4_report.*`, `reports/scientific_benchmark_phase5_report.*`, tests benchmark và re-audit ngày 2026-08-30.
**Assumption:** Synthetic benchmark chỉ chứng minh hành vi trong synthetic landscape; không được diễn giải như live WorldQuant evidence.
**Câu hỏi mở:** Endpoint chính cần giữ raw single-alpha discovery hay bổ sung portfolio-incremental endpoint; implementation phải giữ backward compatibility hoặc ghi quyết định rõ.
**Người/agent tạo:** DeepSeek Harness
**Phạm vi:** Benchmark trace, diagnostics, ablation variants, metrics, verdict/report semantics và tests.
**Ngoài phạm vi:** Production LangGraph, live simulation adapter, alpha generator và submission.
**Change log:** 2026-08-30 — tạo prompt từ kết quả re-audit sau code change.

## Prompt để gửi cho chat triển khai

Bạn đang làm việc trong repository WorldQuant. Hãy đọc `CLAUDE.md`, benchmark protocol/report code và reports hiện tại trước khi sửa. Thực hiện **implementation test-first**, không được chỉ đổi wording để che metric sai.

### Mục tiêu bắt buộc

Làm Phase 5 scientific benchmark trung thực và có khả năng attribution bằng cách:

1. Xóa mọi diagnostic rate hard-code/mock khỏi kết quả scientific report hoặc thay bằng giá trị đo trực tiếp từ execution trace.
2. Mỗi ablation variant phải thay đúng feature được tuyên bố; flag nào không được execution loop sử dụng thì phải implement thật hoặc loại khỏi scientific claim.
3. A1/A3 phải là ablation đơn biến hoặc được đổi tên/mô tả rõ là bundled variant.
4. Phân biệt rõ:
   - raw viable alpha discovery;
   - post-portfolio selected discovery;
   - portfolio incremental/orthogonal value.
5. Report takeaway phải được derive từ actual result/verdict; không in kết luận cố định.
6. Giữ simulation-call budget fairness đã có và thêm test chứng minh robustness calls cũng tiêu budget.
7. Đánh dấu rõ synthetic evidence, không gọi đó là kết quả WorldQuant production/live.

### Bằng chứng lỗi hiện tại phải đọc và tái hiện

- `src/brain_research/benchmark/runner.py:832-835`:

```python
# Mock over-filtering & overhead rates based on variant configuration
over_filt = 0.45 if spec.kwargs.get("enable_portfolio_awareness") else 0.0
hhi = 0.65 if not spec.kwargs.get("mask_planner_influence") else 0.25
overhead = 0.35 if spec.kwargs.get("enable_memory") else 0.05
```

- `src/brain_research/benchmark/diagnosis.py` còn các constant như `avg_sharpe_improvement=0.25`, `calibration_error=0.15`, stale/dead-end rates bằng 0.
- `src/brain_research/benchmark/protocol.py:312-355`:
  - A1 tắt cả portfolio awareness và delayed filtering;
  - A3 tắt delayed filtering và evidence compression.
- `src/brain_research/benchmark/agents.py`: `delayed_portfolio_filtering` và `enable_evidence_compression` được lưu nhưng không được dùng trong `run()`.
- Portfolio stage tạo `portfolio_selected_discoveries`, nhưng result vẫn trả raw `accepted_discoveries=accepted` cho primary metric.
- `src/brain_research/benchmark/report.py` in hard-coded takeaways về portfolio over-filtering, budget degradation và objective alignment.
- Existing Phase 5 report nêu 45% over-filtering; con số này hiện xuất phát từ constant, không phải trace.

### Yêu cầu thiết kế

#### A. Execution trace có cấu trúc

Mở rộng benchmark result/trace tối thiểu để ghi được:

- số candidate proposed;
- số simulation calls thực tế;
- candidate viable trước portfolio;
- candidate bị/được portfolio chọn;
- reason cho mỗi portfolio exclusion;
- theme/family đã explore;
- planner choice distribution;
- memory retrieval/use count;
- overhead work units hoặc simulation/time-equivalent đã định nghĩa;
- dead-end continuation;
- hypothesis abandonments;
- stale memory hits;
- robustness calls.

Không cần mô phỏng wall-clock nếu benchmark deterministic; có thể dùng deterministic work units, nhưng phải document contract.

#### B. Diagnostic metric phải được tính từ trace

- `over_filtering_rate`: numerator/denominator explicit, ví dụ viable pre-portfolio nhưng không selected / viable pre-portfolio.
- `theme_exploration_hhi`: tính từ observed theme/family counts.
- `search_overhead_ratio`: tính từ defined overhead units / total units.
- Sharpe improvement/calibration/stale/dead-end metrics: tính thật hoặc trả `None/UNAVAILABLE`; tuyệt đối không điền constant giả.
- Nếu metric không applicable, report phải hiển thị `N/A` với reason.

#### C. Ablation isolation

- Mỗi scientific ablation chính chỉ thay một independent feature so với A0.
- Nếu cần giữ A1–A5 backward compatibility, có thể:
  - sửa kwargs thành one-factor-at-a-time;
  - hoặc thêm isolated variants và hạ các bundled variants xuống exploratory.
- Flag `delayed_portfolio_filtering` và `enable_evidence_compression` phải có observable behavior và test, nếu tiếp tục tồn tại.
- Hai variant có cùng seed/scenario/budget và cùng active behavior phải cho identical deterministic trace; test này dùng để phát hiện inert flag.

#### D. Endpoint separation

Report tối thiểu phải có:

1. Pre-portfolio viable discovery rate.
2. Post-portfolio selected viable rate.
3. Portfolio diversity/incremental endpoint phù hợp synthetic landscape.
4. Simulation calls to first viable alpha.
5. False discovery rate.

Không dùng post-portfolio gate để âm thầm thay đổi raw discovery endpoint. Mỗi verdict phải chỉ rõ endpoint nào được đánh giá.

#### E. Report generation

- Không hard-code architectural conclusion.
- Takeaway chỉ xuất hiện nếu rule dựa trên actual metrics được thỏa.
- Nếu evidence không đủ hoặc variant inert/confounded, report phải nói `INCONCLUSIVE` và lý do.
- Header/report metadata phải ghi rõ `SYNTHETIC BENCHMARK`.
- Historical reports cũ không được rewrite im lặng. Nếu regenerate, tạo output/version mới hoặc cập nhật change log/provenance rõ.

### Test-first bắt buộc

Viết tests cho ít nhất:

1. Diagnostics thay đổi khi trace input thay đổi; không thể luôn trả 0.45/0.65/0.35.
2. Metric unavailable trả N/A/None, không constant.
3. A1 isolated chỉ thay portfolio awareness; A3 isolated chỉ thay staged delay.
4. Mỗi flag có observable execution difference hoặc test fail nếu inert.
5. Raw accepted discoveries và portfolio-selected discoveries được report riêng.
6. Candidate viable nhưng portfolio-excluded làm tăng measured over-filtering numerator.
7. Theme HHI được tính từ actual counts.
8. Robustness simulations tiêu cùng budget counter.
9. Report không in “portfolio bottleneck” nếu result không support.
10. Report in `INCONCLUSIVE` cho sample thấp, inert hoặc confounded ablation.
11. Same seed/scenario/budget reproducible.
12. Không có literal diagnostic constants cũ trong scientific calculation path.

### Acceptance criteria

- Xóa comment/code `Mock over-filtering & overhead rates` khỏi scientific runner.
- Không còn hard-coded diagnostic constants được trình bày như measured data.
- A1/A3 semantics khớp tên và chỉ thay feature đã khai báo, hoặc được đánh dấu bundled/exploratory.
- `delayed_portfolio_filtering` và `enable_evidence_compression` không còn inert nếu vẫn public.
- Benchmark result phân biệt raw và portfolio-selected discoveries.
- Report takeaway hoàn toàn conditional/data-derived.
- Budget fairness tests vẫn pass.
- Existing statistical verdict guardrails không bị nới để tạo PASS.

### Verification bắt buộc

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

Chạy một fast deterministic Phase 5 matrix và cung cấp output chứng minh diagnostics được derive từ trace. Không cần chạy full N=90 nếu quá lâu, nhưng không được thay fast smoke result cho final scientific verdict.

### Quy tắc thay đổi

- Không sửa production graph/generation để làm benchmark đẹp hơn.
- Không hard-code expected result vào agent hoặc report.
- Không xóa failing scientific assertion; sửa root cause.
- Bảo toàn hoặc migrate report schema có version rõ.
- Không diễn giải synthetic result như live WorldQuant evidence.
- Tôn trọng current working-tree changes ở `benchmark/runner.py` và `test_benchmark_phase5_ablation.py`; đọc diff trước khi sửa, không overwrite mù.
- Cuối lượt báo:
  - metric contracts;
  - ablation matrix trước/sau;
  - file/schema thay đổi;
  - tests và fast benchmark results;
  - phần evidence vẫn unavailable.

### Stop conditions

Dừng và báo blocker nếu:

- không thể định nghĩa denominator hợp lệ cho diagnostic metric từ available trace;
- thay đổi endpoint làm mất backward compatibility mà chưa có schema/version decision;
- scientific claim cần live WorldQuant covariance/returns nhưng benchmark chỉ có synthetic data.
