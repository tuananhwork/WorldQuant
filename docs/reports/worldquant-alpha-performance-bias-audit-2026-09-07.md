# Audit performance, cú pháp và bias sinh alpha — 2026-09-07

## Phạm vi và kết luận

Audit code tại `973b99e` và snapshot chỉ đọc của `.local/brain-research.db`, sao chép nhất quán bằng SQLite backup vào `/tmp/wq-audit-20260907.sqlite`. Không chạy simulation mới, không submit, không thay đổi runtime hay logic sản phẩm.

**Kết luận:** debias prompt chưa giải quyết được bias toàn pipeline. Có lỗi diễn giải PASS thành failure, catalog thiếu contract nhưng validator vẫn cho qua, hypothesis mới không được truyền đầy đủ sang generation, và mutation tăng độ dài biểu thức thay vì kiểm chứng tín hiệu độc lập. Đây là các lỗi chức năng có bằng chứng, trước khi xét khả năng của LLM.

**Giới hạn thời gian:** candidate cuối được tạo 2026-09-07 08:16:46 UTC (15:16:46 Việt Nam); simulation cuối trong snapshot lúc 08:16:53 UTC. Commit dual-band `f027a25` lúc 14:27:16 Việt Nam; commit paper rotation/hypothesis diversity `973b99e` lúc 15:32:50. Dataset gồm nhiều phiên bản code, không có cohort sau commit cuối. Không suy ra hiệu quả của commit cuối từ dữ liệu này. Tái hiện lỗi bên dưới dùng code HEAD và catalog lưu trong run. Không xác nhận SHA process đã sinh từng candidate.

## Số liệu

Ngày được lọc theo timestamp UTC lưu trong DB, không phải ngày địa phương. Candidate được persist không đồng nghĩa tất cả đã qua dedupe/simulation. Simulation là số record, chưa quy đổi thành số request từ xa độc lập. Các run verification/manual cũng nằm trong tập này.

| Chỉ số | Toàn snapshot từ 04/09 | Ngày 07/09 UTC |
|---|---:|---:|
| Candidate records | 273 | 251 |
| Expression chuỗi khác nhau | 237 | 218 |
| Full operator skeleton khác nhau | 201 | 185 |
| Simulation records | 195 | 131 |
| REAL / SUCCEEDED | 77 | 26 |
| REAL / FAILED | 20 | 19 |
| UNKNOWN_EXTERNAL_RESULT | 97 | 85 |
| REAL / PENDING | 1 | 1 |
| Median Sharpe, chỉ REAL / SUCCEEDED | 0.22 | -0.24 |
| Median fitness, cùng tập | 0.06 | -0.06 |
| Sharpe >= 1.25 | 6 | 0 |
| Sharpe >= 1.25 và fitness >= 1 | 3 | 0 |

28 evaluation records trong snapshot đều `passed=false`. Không được đồng nhất 3 simulation vượt hai ngưỡng với 3 alpha đủ điều kiện submit: còn checks, provenance, correlation và holdout.

Full skeleton dùng Python AST cho các expression này, giữ operator và cây đối số, thay tên field bằng F và mọi literal bằng 0. Đây là proxy cấu trúc, không phải phép chứng minh tương đương đại số hoặc correlation PnL.

Ngày 07/09: `group_neutralize` xuất hiện trong 200/251 candidate, `ts_backfill` 199/251, `group_rank` 178/251. Trong 191 candidate có lineage cuối `alpha-generation-v2` và ID không chứa `-fb-`, 184 bắt đầu bằng `group_neutralize`, 154 bắt đầu bằng `group_neutralize(group_rank(`. Lineage có thể được kế thừa: không gọi tập này là raw LLM output.

50 candidate cuối có 48 full skeleton khác nhau. Vì vậy nhận xét chính xác là **hội tụ lớp bọc và cách biến đổi tín hiệu**, không phải mọi alpha giống nguyên cây AST. Độ đa dạng toàn cây cao vẫn che giấu lặp motif, vì thêm một lớp group/multiply đã tạo cây mới.

## Findings đã xác minh

### A1 — P0: PASS bị diễn giải thành failure, tạo feedback sai

`application/analysis.py:1269` thu tên check cả trong nhánh không FAIL; sau đó `:1290` và `:1305` chỉ kiểm tra tên. `application/evaluator.py:442` gọi helper này và `:480` ép `passed=False`, `NEEDS_STABILIZATION` khi có risk.

Reproduction trên HEAD:

```python
detect_sub_universe_risk({"checks": [
    {"name": "CONCENTRATED_WEIGHT", "result": "PASS"},
    {"name": "LOW_SUB_UNIVERSE_SHARPE", "result": "PASS"},
]})
# has_risk=True, concentrated_weight=True, low_sub_universe_sharpe=True
```

Trong 26 simulation thành công ngày 07/09, concentration thực tế PASS 20, FAIL 6; sub-universe PASS 14, FAIL 12. Helper hiện tại có thể tạo false risk cho các PASS đó. Đây không có nghĩa sửa lỗi sẽ làm 26 alpha đạt chuẩn: Sharpe/fitness vẫn yếu.

`application/planner.py:792` ưu tiên remediation group khi có concentration/sub-universe; `:1033` chọn mọi operator có chữ group và arity cho phép. Kết quả thực tế:

```text
group_neutralize(S, subindustry)
→ group_rank(group_neutralize(S, subindustry), exchange)
→ group_scale(..., pv13_hierarchy_f4_513_sector)
→ group_zscore(..., pv13_4l_scibr)
→ group_backfill(..., pv13_hierarchy_min22_sector)
```

`agents/evaluation_agent.py:80` còn gom lý do SUB_UNIVERSE vào CONCENTRATED_WEIGHT; performance sub-universe yếu không tự chứng minh concentration. Cần sửa và làm sạch/recompute findings bị ảnh hưởng trước khi tái sử dụng memory.

### A2 — P0: catalog thiếu signature nhưng được coi hợp lệ

Catalog của các run mới: 4,367 fields, 66 operators; 65 operators không có definition/signature. `ts_arg_max`, `group_mean`, `group_backfill` đều có `min_args=0, max_args=16`, category/definition null.

`adapters/direct_api.py:259` đánh giá rich catalog chỉ bằng metadata của field; vì thế cache giàu field nhưng nghèo operator có thể được trả sớm ở `:1411`. Unknown arity được mở thành 0–16 tại `:409`; nhánh name-only cũng làm vậy tại `:1436`.

Reproduction: `ExpressionCompiler(runtime_catalog).validate('ts_arg_max(accrued_liabilities_total)').valid` trả True. BRAIN trả `Required attribute "lookback" must have a value` cho các jump cùng dạng.

19 FAILED ngày 07/09 gồm 17 lỗi thiếu lookback và 2 lỗi truyền 2 đối số trong khi cần đúng 3. Đây là failure cú pháp/contract, không phải bằng chứng alpha kinh tế yếu.

Prompt `application/generation.py:1573` cũng hướng dẫn `group_backfill(x, group)` mà không có lookback. Cần kiểm tra contract từng operator; không thể suy luận chữ group đồng nghĩa mọi operator group đều dùng hai đối số hay đều giảm concentration.

### A3 — P1: exploration jump có bias thứ tự catalog và giữ nguyên tín hiệu gốc

`domain/transformations.py:1463`: chọn field đầu tiên theo alphabet chưa có trong expression. `:1493`: ưu tiên operator time-series được cho phép unary; với catalog 0–16, `ts_arg_max` lọt qua. `:1512`: thử combiner theo thứ tự cố định và trả ứng viên valid đầu tiên. Validator unit loại một số combiner, khiến runtime tái hiện `multiply`.

Reproduction HEAD với catalog run mới cho đúng expression đã lưu:

```text
S = group_neutralize(ts_zscore(ts_backfill(
    fn_amortization_of_intangible_assets_q,252),60),subindustry)

S
→ multiply(S, ts_arg_max(accrued_liabilities_total))
→ multiply(previous, ts_arg_max(accrued_liabilities_total_2))
→ multiply(previous, ts_arg_max(accumulated_amortization_customer_intangibles))
```

Tên field khác không chứng minh dữ liệu khác; hậu tố `_2` cũng chưa chứng minh độc lập. Cả ba vẫn chứa nguyên S. `graph/autonomous.py:2138` chọn jump sau stagnation, có circuit breaker 3 jump; circuit breaker tồn tại nhưng chưa sửa nguyên nhân và không biến jump thành kiểm định orthogonality.

### A4 — P1: hypothesis và generator bị lệch; field retrieval thu hẹp không đúng cơ chế

`graph/autonomous.py:578` tạo updated packet sau LLM formulation và cập nhật biến `current` cục bộ. Nhưng output `:650` chỉ trả hypothesis/hypotheses/decision. `_with_event` (`graph/workflow.py:166`) chỉ trả current_node/audit_events, không serialize toàn bộ current. **Packet đã sửa không được phát ra state update.** Nhánh pivot cũng đổi hypothesis mà không đồng bộ packet.

Đã gọi trực tiếp `_hypothesis_agent` trên state của `verify-dual-band-01`, reset current hypothesis và dùng fake LLM trả statement mới. Output có statement mới, không có key `research_packet`; merge output vào state vẫn giữ packet cũ. Reproduction hoàn toàn offline, không gọi LLM thật.

`graph/autonomous.py:740` và `:753` truyền `current.research_packet` cho generation, không truyền nội dung current_hypothesis như nguồn thay thế. Trong run `verify-dual-band-01`, current_hypothesis nói profitability/valuation nhưng packet vẫn là abstract về AI investing; candidate dùng biến FX translation. Run cuối đã pivot thành macro/sector rotation trong khi packet vẫn là paper clinical-stage biotechnology và candidate dùng amortization.

`application/context_compiler.py:227` retrieval dùng hypothesis/mechanism/topic/formula; không dùng conditioning/target proxies. Matching token không bỏ stopwords thông dụng và phá hòa bằng tên field (`:325`). Cụm Annual/Quarterly của cùng biến có thể chiếm nhiều slot; không có quota theo data family độc lập.

Replay top-20 từ packet/catalog của hai run `verify-dual-band-01` và `auto-submit-run-20260907-075237-2491` cho **đúng cùng danh sách**: 18 Fundamental + exchange/subindustry. Danh sách tập trung accrued liabilities, FX adjustments, derivatives, repayment of credit; conditioning lại là valuation_multiples/operating_profitability. Run cuối cho 17 Fundamental, 2 Price Volume, 1 News dù conditioning analyst_revisions/valuation_multiples.

Cần phân biệt: không phải mọi fundamental field đều xấu; vấn đề là mapping từ cơ chế tới proxy không được kiểm chứng, nên tên hypothesis mới không đảm bảo search space mới.

### A5 — P1: debias chủ yếu bằng lời nhắc; tiêu chí novelty chưa đủ

- `application/generation.py:1375`: diversity trong batch là Jaccard của tập token; ứng viên đầu lấy theo priority. Không phân biệt signal core và wrapper, không đo tính độc lập kinh tế.
- `:1420`: nhận `ast_distance_constraints` nhưng không sử dụng trong thân generate. Blacklist `:1613` được đưa vào prompt, không phải hard gate của hàm này.
- `:1680` trở đi vẫn ưu tiên formula patterns +100, số category, entropy, distinct subtrees và time-series hygiene. Đây là prior về cấu trúc/độ phức tạp; catalog thiếu category còn làm phần scoring phụ thuộc metadata thiếu hụt.
- `application/exploration.py:93`: hàm mang tên hierarchical similarity dùng token sets + field/operator overlap; field group chung cũng tham gia, không phải tree edit distance đầy đủ.
- `persistence/runtime.py:483` có cross-run exact/fingerprint dedupe; không nên kết luận là không có dedupe. Nhưng đổi field/wrapper có thể tạo fingerprint khác mà không tạo factor mới.
- Exploration bỏ failed-experiment prose nhưng vẫn nhận memory/cartography/correlation/prior_experiments; `generation.py:1767` có thể reorder bằng memory score. “Stateless” hiện chủ yếu mô tả một phần prompt.
- `agents/alpha_agent.py:490` còn subspace mandate chỉ định non-price và archetype; `generation.py:1490` exploitation chỉ định decay [10,60], deepen group neutralization, winsorize/quantile. Việc bỏ vài formula examples không xóa các prior này.

### A6 — P1: fallback và vận hành làm giảm hiệu suất học

Ngày 07/09 có 36 candidate `-fb-`: 12 lần mỗi dạng `ts_zscore(F,5)`, `group_zscore(F,G)`, `rank(F)`. Đây là template fallback lặp giữa run, không nên tính là 36 phát hiện kinh tế mới. `generation.py:1790` fallback chỉ chạy khi không còn candidate valid, nhưng không gắn yêu cầu bảo toàn cơ chế nghiên cứu cho từng fallback.

85 UNKNOWN ngày 07/09 đều có error_code `SIMULATION_RESERVATION_REQUIRES_RECONCILIATION`. Đây là reservation chưa reconcile, không đủ bằng chứng 85 request từ xa thất bại hoặc bị rate-limit. Cần tách funnel reservation → submitted → settled → evaluated và reconcile trước khi tính yield hoặc học từ failure.

### A7 — P1: dữ liệu này chưa chứng minh OOS performance

26/26 simulation thành công ngày 07/09 có `holdout_is_derived=true`, và IS/test bằng nhau. `domain/models.py:390` sao chép train sang test khi thiếu holdout để tương thích schema. Không được dùng các bản sao đó để chứng minh generalization hay train-test stability.

Có strict holdout/submission checks tại `domain/evaluation.py:443` trở đi; audit không kết luận submit gate đã bị vượt qua. Vấn đề được xác nhận là tập dữ liệu đo ở đây chưa có holdout độc lập. Các kiến nghị walk-forward/family-level holdout là yêu cầu thí nghiệm tiếp theo, không phải kết quả đã đo.

## Vì sao tests vẫn xanh?

Đã chạy trên HEAD:

```sh
.venv/bin/python -m pytest -q \
  tests/unit/test_debiasing_generation.py \
  tests/unit/test_mutate_expression_debiasing.py \
  tests/unit/test_planner_debiasing.py \
  tests/unit/test_prompt_debiasing_and_english_standardization.py
```

**44 passed in 0.77s.** Đây là kiểm tra focused, không phải toàn suite. Nhiều test dùng default/custom catalog và mock LLM, assert loại bỏ token/template định danh. Chúng không đo phân phối raw → selected → mutated → simulated, không bắt PASS-only false risk, cũng không replay catalog runtime thiếu 65 signature.

## Cơ chế cần bổ sung, theo thứ tự

1. **Sửa tính đúng trước:** check result enum phải FAIL mới tạo failure; tách thiếu metric khỏi metric xấu; yêu cầu operator contract đầy đủ; quarantine catalog thiếu contract; regression từ các lỗi thật kể trên.
2. **Khôi phục fidelity của hypothesis:** phát updated packet vào graph state, đồng bộ mọi pivot, retrieval từ target proxies và mechanism đã chốt; candidate phải giải thích từng field đo gì, direction/horizon nào, điều kiện bác bỏ nào. Không map được thì trả insufficient coverage.
3. **Đa dạng có kiểm chứng:** đo đồng thời full AST, signal-core AST bỏ wrapper hợp lệ, field-family/dataset lineage và PnL correlation trên dữ liệu thực. Quota exploration theo cơ chế/data family; same-core mutations tính vào ngân sách exploitation, không tính là discovery mới.
4. **Refinement theo lỗi cụ thể:** syntax → sửa contract; coverage/concentration → đo missingness và weight distribution; Sharpe yếu → ablation hoặc bỏ hypothesis. Không bọc group theo mọi failure. Mutation thay đổi một yếu tố có mục đích, giới hạn complexity và stop khi marginal information không tăng.
5. **Đánh giá nghiên cứu:** so candidate với baseline đơn giản cùng hypothesis; giữ budget thử nghiệm tương đương; ghi tổng số trials; walk-forward/holdout độc lập theo family. Theo dõi yield trên settled valid simulations, không trên reservation records.
6. **Observability của debias:** lưu per-candidate provenance raw LLM/fallback/mutation, input field shortlist + scores, mode, source paper, code SHA/model/prompt hash, trước/sau sanitizer, rejection stage. Chạy so sánh A/B có kiểm soát; entropy operator không đủ làm KPI chất lượng.

Ưu tiên sửa A1 + A2 + A4 trước khi tăng temperature, số agent hay số simulation. Audit này không quy mọi Sharpe thấp cho các lỗi đó: sau khi sửa plumbing vẫn cần thí nghiệm để đo chất lượng kinh tế và contribution thực sự của từng thay đổi.
