# Kế hoạch remediation đa dạng fallback theo catalog và lineage

- **Trạng thái:** IN_PROGRESS
- **Ngày cập nhật:** 2026-09-14
- **Mục tiêu:** Ngăn expression fallback hội tụ vào cùng một topology khi LLM
  batch bị semantic reject, nhưng vẫn bảo toàn required intent fields, active
  scope, static validation và deterministic replay.
- **Nguồn tham chiếu:**
  `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`,
  `docs/reports/worldquant-brain-residual-expression-bias-audit.md`,
  `docs/reports/autonomous-loop-run-analyst-sentiment-generation-scope-validation-live-2.md`,
  `src/brain_research/application/generation.py`, SQLite run
  `run-analyst-sentiment-generation-scope-validation-live-2`.
- **Assumption:** Active catalog/operator metadata là nguồn duy nhất cho
  fallback topology; `card_hash`, `hypothesis_id` và bounded failure/history
  context đủ để tạo selection seed ổn định mà không cần ngẫu nhiên toàn cục.
- **Câu hỏi mở:** Đa dạng topology có cải thiện metrics hay chỉ làm tăng pass
  rate; chỉ live REAL simulations và evaluation policy mới trả lời được, không
  được suy luận từ novelty score.
- **Người/agent tạo:** Codex
- **Change log:**
  - 2026-09-14 — live run có 6 REAL simulations, metrics cao nhất chỉ Sharpe
    `0.65`/Fitness `0.41`; các candidate thắng đều lặp topology
    `group_neutralize(ts_decay_linear(group_rank(field,group),5),group)` dù
    field/group đã xoay.
  - 2026-09-14 — SQLite cho thấy LLM thường bị reject vì unsupported fields,
    sau đó fallback `limit=1` chọn candidate đầu tiên của generator order.
  - 2026-09-14 — residual expression-bias audit B-04/B-05/B-06 được xác nhận
    lại bằng trace live; scope/forwarding remediation đã pass nên không phải
    blocker hiện tại.
  - 2026-09-14 — independent audit `01a09cd6-e0f2-7a40-bbfd-f26a48b0ef96`
    xác nhận seeded pool, required-field preservation và scope/history gates
    đúng; yêu cầu forward `fallback_telemetry` từ `GenerationResult` vào
    `CANDIDATES_GENERATED` graph audit payload.
  - 2026-09-14 — live run `run-analyst-sentiment-fallback-diversity-validation-live`
    ghi `fallback_telemetry={}` ở cả 5 `CANDIDATES_GENERATED` events, nhưng
    candidate IDs có dạng `...-1-<entropy>` thay vì `...-fb-...`: đây là LLM
    candidate cuối batch sau khi 3 expression khác bị semantic reject, không
    phải catalog fallback. Vì vậy fallback telemetry rỗng là đúng; residual
    bias nằm ở nhánh giữ lại một LLM candidate hợp lệ nhưng lặp topology.
  - 2026-09-14 — live run `run-analyst-sentiment-provider-topology-rotation-validation-live`
    xác nhận fix runtime: 7 `CANDIDATES_GENERATED` events, fallback batches có
    `-fb-` IDs, pool `128`, selected `4`, required-field preservation `true`,
    và `structural_repeat` diagnostics. Metrics vẫn fail (max Sharpe `0.52`,
    Fitness `0.27`), nên quality remediation tiếp theo chưa được coi là đạt.

## 1. Bằng chứng và phạm vi

Live DB evidence:

- `CANDIDATES_GENERATED` của run validation ghi `rejection_reasons` chủ yếu là
  `semantic_rejection`, do provider tham chiếu field ngoài hypothesis scope;
- mỗi lượt fallback trả đúng một candidate với cùng operator/lookback/group
  skeleton, chỉ thay required field và group field;
- 6 simulation rows đều `REAL/SUCCEEDED`, nhưng tất cả fail Sharpe/Fitness/WQ
  checks; run kết thúc `COMPLETED_WITHOUT_SUBMISSION`;
- `regular_inputs_only=true`, field map/lineage/allocation diagnostics đã
  forward đầy đủ, loại trừ scope propagation như nguyên nhân chính.
- Run sau implementation chứng minh graph forwarding code có mặt và không bị
  lỗi serialization: `fallback_telemetry` rỗng vì fallback không được gọi.
  Candidate LLM còn sống vẫn có skeleton
  `group_neutralize(ts_decay_linear(group_rank(field,group),5),group)`, nên
  cần diversity selection/novelty handling trên provider batch trước semantic
  admission, không chỉ seeded fallback.
- Run provider-topology rotation chứng minh seeded fallback đã được gọi trong
  production-shaped flow; topology thực sự đổi nhưng metrics vẫn yếu, nên
  novelty không được coi là chất lượng alpha.

Phạm vi thay đổi:

1. Tách bounded candidate-pool capacity khỏi public return `limit` khi fallback
   được gọi từ enforced autonomous generation; không để `limit=1` cắt pool
   trước khi xét historical exclusion và semantic contract.
2. Chọn deterministic subset từ pool bằng seed dẫn xuất từ card/hypothesis và
   bounded feedback/history; cùng seed + catalog + scope + exclusions phải
   replay cùng output.
3. Với required intent fields, chỉ chọn candidate đã validate và tham chiếu đủ
   required fields; không đổi diversity thành field drift.
4. Forward bounded fallback selection telemetry (pool size, selected count,
   seed fingerprint, required-field preservation) vào generation result và
   `CANDIDATES_GENERATED` graph audit payload.
5. Bổ sung tests chứng minh topology diversity giữa seed khác nhau, replay cùng
   seed, historical exclusion và active scope vẫn fail-closed.

Không thay đổi:

- evaluation thresholds, semantic coverage gates, WQ checks hoặc submit gate;
- catalog thành danh sách tĩnh, thêm formula mẫu hoặc ép operator cụ thể;
- field mapper/rotation, adapter HTTP, database schema hoặc browser/UI;
- fallback callers ngoài autonomous AlphaGenerator nếu không truyền selection
  seed explicit.

## 2. Contract và acceptance criteria

### Contract

- Fallback topology chỉ được build từ operator/field/group metadata của active
  catalog và `allowed_field_scope` hiện hành.
- `limit` chỉ giới hạn số candidate trả về, không giới hạn pool search trước
  historical exclusion khi selection seed được bật.
- Candidate fallback phải giữ toàn bộ `required_fields` đã resolve; nếu không
  còn candidate hợp lệ thì trả rỗng với reason bounded, không dùng generic field.
- Với cùng catalog, scope, required fields, exclusions và seed, output phải
  deterministic; seed khác có thể chọn topology khác nhưng không được bypass
  compiler/semantic gate.
- Selection diversity không được coi là evidence chất lượng; evaluation vẫn là
  authority duy nhất cho pass/promotion.

### Acceptance

- Test đỏ trước implement chứng minh `limit=1` có pool topology lớn nhưng luôn
  trả generator đầu tiên; test xanh sau implement chứng minh seed khác có thể
  chọn topology khác và seed giống nhau replay ổn định.
- Test chứng minh mọi seeded fallback expression giữ đủ required intent fields,
  không tham chiếu field ngoài `allowed_field_scope`, và historical exclusions
  vẫn được tôn trọng.
- Graph test chứng minh `fallback_telemetry` không bị rơi khi
  `GenerationResult` được chuyển thành audit event.
- Integration test chứng minh `AlphaAgent` forwards enforced seed/telemetry
  vào `GenerationResult` ở chính call shape mà autonomous graph sử dụng; nếu
  fallback path không nhận seed thì test phải fail closed thay vì ghi nhận
  diversity giả.
- Test chứng minh một provider batch có nhiều expression nhưng chỉ một
  expression semantic-admitted không được bypass structural diversity
  diagnostics; nếu candidate hợp lệ lặp topology lịch sử thì phải giữ candidate
  mới có cấu trúc khác hoặc đi qua bounded fallback, không đổi evaluation gate.
- Focused generation/fallback/graph tests, Ruff, compileall và diff-check pass;
  broad suite failure ngoài scope phải được ghi riêng.
- Independent audit xác nhận không có hardcoded formula/operator prescription,
  không nới semantic/evaluation gates và không làm mất lineage telemetry.
- Live direct-API run đọc bằng SQLite/CLI phải cho thấy fallback topology hoặc
  AST/operator signature thay đổi giữa các lượt trong cùng bounded run; metrics
  vẫn được đánh giá bởi policy hiện hành.
- Nếu metrics vẫn fail, ghi report mới và chuyển root-cause loop tiếp theo;
  không claim alpha submitted từ simulation ID.

## 3. Phân công và thứ tự

1. Codex tạo plan này và commit trước implementation.
2. Một subagent bounded sửa helper fallback, AlphaGenerator/AlphaAgent
   boundary forwarding và tests;
   không sửa evaluation/submit/adapter.
3. Codex chạy focused red/green và kiểm tra live-scope compatibility.
4. Một agent độc lập audit pool/seed/required-field invariants và diff.
5. Chạy direct API thật, đọc SQLite/audit events, ghi `.md` report rồi chọn
   remediation tiếp theo. Nếu telemetry vẫn rỗng, không coi diversity đã
   đạt và tiếp tục truy vết object/call boundary.

## 4. Rủi ro, rollback và stop condition

Rủi ro chính là seed chọn topology hợp lệ nhưng kinh tế học kém hơn hoặc làm
giảm tỷ lệ candidate pass compiler. Mitigation: compiler + semantic gate vẫn
chạy trước simulation; chỉ pool bounded, catalog-derived và required-field
preserving được phép.

Rollback bằng revert commit code/test sau khi giữ report và DB evidence; không
xóa audit/checkpoint, không đổi threshold, không retry mù external result.

Dừng trước simulation nếu required-field coverage, active scope, card hash hoặc
lineage không nhất quán; dừng trước submission nếu evaluation/robustness/
preflight chưa pass.
