# Kế hoạch remediation tương thích scope catalog ở expression generation

- **Trạng thái:** IN_PROGRESS
- **Ngày cập nhật:** 2026-09-14
- **Mục tiêu:** Làm cho expression generation chỉ dùng field/operator phù hợp với
  active catalog scope trước khi gọi LLM và trước khi dựng fallback, để pipeline
  không tự tạo candidate chắc chắn bị reject vì event-input hoặc field ngoài
  scope.
- **Nguồn tham chiếu:**
  `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`,
  `src/brain_research/application/context_compiler.py`,
  `src/brain_research/application/generation.py`,
  SQLite run `run-analyst-sentiment-rotation-validation-live`.
- **Assumption:** `CatalogField.is_event` là metadata authoritative đủ để phân
  biệt event input với regular cross-sectional input; một regular expression
  generation không được dùng event field trừ khi có contract event-specific rõ
  ràng.
- **Câu hỏi mở:** Nếu active intent map chỉ còn event fields sau metadata gate,
  pipeline phải fail-closed hay có thể chuyển sang proxy regular; remediation
  này giữ nguyên mapper/rotation và chỉ cho generation dùng các field regular đã
  resolve, không tự phát minh proxy.
- **Người/agent tạo:** Codex
- **Change log:**
  - 2026-09-14 — live SQLite run chứng minh field rotation và lineage đã hoạt
    động; 3 REAL simulations đều thấp (Sharpe `0.36–0.58`, Fitness
    `0.19–0.24`), lượt tiếp theo bị `GENERATION_BLOCKED`.
  - 2026-09-14 — trace rejection diagnostics xác định 3 `invalid_syntax` do
    `vec_avg` nhận event fields và 8 `out_of_context` do catalog fallback dùng
    field ngoài active scope. Không có submission operation.
  - 2026-09-14 — independent audit `01a09cd6-e0f2-7a40-bbfd-f26a48b0ef96`
    yêu cầu sửa: event-only required intent không được tiếp tục generation,
    blocked generation phải forward telemetry vào audit, và event allocation
    field phải được ghi là unresolved thay vì drop im lặng.
  - 2026-09-14 — re-audit xác nhận event-only map và telemetry đã đúng, nhưng
    phát hiện mixed map (regular + event required intent) vẫn gọi provider; mọi
    required event intent phải fail-closed ở regular generation path.

## 1. Bằng chứng và phạm vi

Live DB evidence:

- `runs.state_json` của validation run ghi `policy.autonomous_submit_enabled=0`;
- state cuối chọn `anl4_fs_detail_estimates_basic_af_v4_nd_eps_median` sau khi
  loại `mean`, `low`, `number`, chứng minh exclusion/forwarding không còn là
  blocker chính;
- 3 simulation rows là `REAL`/`SUCCEEDED` nhưng evaluation fail;
- final generation ghi `invalid_syntax` cho event inputs và `out_of_context` cho
  các field fallback không nằm trong active prompt/intent/allocation scope.

Phạm vi thay đổi:

1. Thêm một catalog-aware regular-input gate cho prompt field retrieval, lọc
   `is_event=True` trước khi field list được đưa vào regular expression prompt;
   giữ metadata, compatibility telemetry và intent fields đã resolve.
2. Làm fallback generator nhận explicit allowed field scope/required fields và
   chỉ tạo topology từ field nằm trong scope; nếu không còn fallback hợp lệ thì
   trả rỗng với reason cấu trúc, không mở rộng ngầm ra toàn catalog.
3. Forward scope/telemetry vào generation audit để DB có thể phân biệt
   `event_field_excluded`, `out_of_context` và `fallback_unavailable`.
4. Bổ sung unit/contract tests cho event filtering, scope-bounded fallback,
   required intent preservation và fail-closed behavior.
5. Fail-closed trước provider call khi SUPPORTED intent map có bất kỳ required
   event field nào (kể cả mixed regular + event map);
   giữ reason và incompatible field names trong `GenerationResult`/graph event.
6. Forward bounded generation scope telemetry cả ở success và
   `NO_VALID_GENERATION_CANDIDATE` blocked path; allocation event fields phải
   xuất hiện trong unresolved diagnostics.

Không thay đổi:

- catalog thành danh sách tĩnh hoặc hardcode công thức alpha;
- field mapper/rotation, semantic gate, duplicate gate, evaluation thresholds,
  WQ checks hoặc submit authorization;
- external adapter, database schema và browser flow.

## 2. Contract và acceptance criteria

### Contract

- Catalog retrieval vẫn là nguồn duy nhất; cùng catalog, packet, scope và
  exclusion snapshot phải cho kết quả deterministic.
- Regular expression prompt không expose event field. Nếu một required intent
  đã được mapper xác nhận nhưng là event-only, generation phải fail-closed với
  reason actionable và không tự đổi sang field không có trong map.
- Fallback expression chỉ được tham chiếu field thuộc
  `allowed_context_fields`, required intent fields đã resolve hoặc group field
  được catalog xác nhận trong cùng scope.
- Không candidate nào đi tới static validation/simulation nếu expression scope
  đã bị reject; rejection reason phải giữ được trong generation telemetry.
- `out_of_context` không được sửa bằng cách mở rộng allowed scope thành toàn
  catalog.

### Acceptance

- Có test đỏ trước implement chứng minh event field lọt vào regular prompt và
  fallback có thể tham chiếu field ngoài scope; sau implement các test xanh.
- Có test chứng minh required regular intent fields vẫn được giữ sau event
  filtering và field map/lineage telemetry không bị mất.
- Có test chứng minh fallback với active scope nhỏ chỉ trả expression trong
  scope; scope rỗng/không đủ thì trả rỗng và reason bounded.
- Có test chứng minh event-only required intent không gọi provider và trả
  `incompatible_required_intent_fields`; event allocation field xuất hiện trong
  `unresolved_allocation_fields`.
- Graph test chứng minh generation-block audit payload giữ
  `regular_inputs_only`, excluded/incompatible fields và allocation diagnostics.
- Focused generation/context/graph tests, Ruff và compileall pass trên file
  thay đổi; không claim full suite xanh nếu còn failure ngoài phạm vi.
- Independent audit kiểm tra không có catalog hardcode, không nới semantic gate,
  không làm mất telemetry và không mở rộng scope fallback.
- Live direct-API validation đọc bằng SQLite/CLI chứng minh generation không còn
  `invalid_syntax` do event input hoặc `out_of_context` do fallback; nếu vẫn
  không có candidate thì phải có reason mới, bounded và có thể hành động.
- Chỉ sau live validation mới xem xét lượt submit-enabled riêng; simulation ID
  không được coi là submission ID.

## 3. Phân công và thứ tự

1. Codex tạo plan này và commit trước implementation.
2. Một subagent bounded implement retrieval/fallback scope contract cùng tests;
   không sửa adapter, evaluation hoặc submit path.
3. Codex chạy red/green focused tests và kiểm tra diff/telemetry.
4. Một agent khác độc lập audit acceptance criteria, đặc biệt event-only intent,
   fallback scope và preservation của required fields.
5. Codex chạy live direct API validation, đọc SQLite/audit events, ghi report
   `.md` rồi mới quyết định vòng remediation tiếp theo.

## 4. Rủi ro, rollback và stop condition

Rủi ro chính là lọc event quá rộng làm mất một hypothesis hợp lệ hoặc làm prompt
không còn đủ field. Mitigation là chỉ áp dụng regular-only ở expression path,
giữ metadata/intent telemetry, và fail-closed khi scope thật sự không đủ thay vì
chọn field ngoài scope.

Rollback an toàn: revert commit remediation code sau khi giữ nguyên test/report;
không xóa DB/audit log, không đổi threshold và không retry mù khi external result
không rõ.

Dừng trước simulation nếu scope snapshot, field map, card hash hoặc lineage không
nhất quán; dừng trước submission nếu evaluation/robustness/preflight chưa pass.
