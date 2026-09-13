# Kế hoạch remediation xoay field theo diagnostic feedback

- **Trạng thái:** IN_PROGRESS
- **Ngày cập nhật:** 2026-09-14
- **Mục tiêu:** Ngăn vòng lặp tiếp tục dùng cùng một field authoritative sau khi
  diagnostic đã xác định field đó là culprit, đồng thời giữ semantic coverage,
  lineage và replay determinism của contract.
- **Nguồn tham chiếu:**
  `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`,
  `src/brain_research/application/pipeline_contracts.py`,
  `src/brain_research/graph/autonomous.py`,
  SQLite run `run-analyst-sentiment-live`.
- **Assumption:** `excluded_field_names` hiện đã được phân tích và forward trong
  `GraphState`, nhưng chưa được dùng làm input của `FieldIntentMapper`.
- **Câu hỏi mở:** Không có cho remediation bounded này; pool authoritative rỗng
  phải fail-closed thay vì tự chọn lại field đã bị loại.
- **Người/agent tạo:** Codex
- **Change log:**
  - 2026-09-14 — independent audit commit `f2e1f5a` phát hiện exact-match pool
    không fallback sang proxy pool sau exclusion và hai path không persist map đã
    remap; yêu cầu sửa trước live acceptance.
  - 2026-09-14 — second independent audit commit `b739160` xác nhận exact/proxy
    fallback và zero-call gate đã đạt, nhưng phát hiện hai blocked semantic paths
    trong `autonomous.py` vẫn giữ stale map; yêu cầu clear/persist map trước live.
  - 2026-09-14 — final audit commit `edfd5c2` xác nhận hai blocked paths đã
    persist map đúng, nhưng yêu cầu bổ sung round-trip `GraphStateModel` và
    lineage assertions trước live acceptance.
  - 2026-09-14 — live run thử nghiệm bị dừng ở research fetch timeout trước khi
    tạo row trong SQLite; không có external simulation/submission.
  - 2026-09-14 — live run cho thấy cùng field
  `anl4_fs_detail_estimates_basic_af_v4_nd_eps_median` lặp qua 5 candidate dù
  state đã ghi field này vào `excluded_field_names`.

## 1. Evidence và phạm vi

Live SQLite evidence:

- `runs.state_json.excluded_field_names` có field analyst-estimate gây lỗi;
- `runs.state_json.field_intent_map.bindings[0].selected_fields` vẫn giữ đúng
  field đó;
- năm simulation authoritative chỉ đạt Sharpe `0.42–0.46`, Fitness
  `0.16–0.27`;
- các candidate sau đó chỉ bọc/mutate cùng subtree, không đổi field family.

Phạm vi thay đổi:

1. Cho `FieldIntentMapper.map` nhận danh sách field bị loại trừ và dùng nó trong
   lựa chọn deterministic authoritative candidate; exclusion phải được áp dụng
   trước khi ưu tiên exact match để vẫn fallback được sang proxy hợp lệ.
2. Forward `GraphState.excluded_field_names` ở mọi graph call site tạo lại intent
   map trước planner, expression, static simulation gate và candidate rebinding.
3. Persist lại `field_intent_map` ở mọi successful và blocked path sau khi map
   được tái tạo, gồm simulation guard, screening, exploration jump; blocked path
   không được để checkpoint giữ stale map chọn field đã loại.
4. Nếu mọi authoritative candidate của intent đều bị loại, trả trạng thái
   unsupported/fail-closed với reason có cấu trúc; không silently tái sử dụng
   field bị loại.
4. Thêm unit/contract tests chứng minh rotation, determinism với cùng exclusion
   set và fail-closed khi pool rỗng.

 Không thay đổi:

- công thức alpha cụ thể, prompt sample hoặc operator prescription;
- evaluation thresholds, WQ checks hoặc autonomous-submit authorization;
- catalog retrieval thành danh sách tĩnh;
- external adapter và database schema.

## 2. Contract và acceptance criteria

### Contract

- Với cùng `card_hash`, `hypothesis_id`, catalog và cùng
  `excluded_field_names`, mapper phải replay ra cùng binding.
- Field trong `excluded_field_names` không được xuất hiện trong binding được dùng
  cho candidate mới.
- Nếu còn authoritative regular candidates, mapper chọn trong bounded pool sau
  exclusion bằng seed deterministic; không dùng event/unknown metadata.
- Nếu pool sau exclusion rỗng, intent binding là `UNSUPPORTED`, map không phải
  `SUPPORTED`, và candidate không được đi tới simulation.
- Mọi graph call site dùng cùng exclusion snapshot để không làm thay đổi ngầm
  semantic gate giữa planner, expression và simulation.

### Acceptance

- `uv run pytest` có test đỏ trước implement cho rotation, exact-to-proxy
  fallback và empty-pool gate, sau đó xanh với test mới và regression suite liên
  quan.
- Ruff và compileall pass trên các file thay đổi.
- DB/live run sau implement chứng minh field map sau failure đổi sang một field
  authoritative khác hoặc dừng fail-closed nếu catalog không còn field hợp lệ.
- Không có simulation cho coverage `UNSUPPORTED`/`PARTIAL`; audit ghi field map,
  exclusions và reason.
- Graph-level tests chứng minh map tái tạo được persist và empty-pool không gọi
  external adapter.
- Blocked semantic paths phải persist map `UNSUPPORTED`/`PARTIAL` tương ứng hoặc
  clear map một cách tường minh trước checkpoint.
- Graph tests phải deserialize output qua `GraphStateModel.from_state()` và xác
  nhận `card_hash`, `hypothesis_id`, candidate/plan lineage không bị mất.
- Mỗi code change được commit riêng; report live `.md` được ghi và commit trước
  remediation tiếp theo.

## 3. Phân công và thứ tự

1. Codex tạo plan này trước khi sửa code.
2. Một subagent bounded implement `pipeline_contracts.py`, graph call sites và
   unit tests; write scope không mở rộng sang adapter/submission.
3. Independent audit đã yêu cầu changes; sửa exact/proxy fallback, persistence
   và graph-level tests trong commit tiếp theo.
4. Codex kiểm tra diff, chạy red/green evidence; một review context độc lập audit
   lại acceptance criteria.
5. Chạy direct API thật, đọc SQLite/audit log, ghi run report.

## 4. Rủi ro, rollback và stop condition

Rủi ro chính là exclusion quá rộng làm intent map unsupported hoặc đổi field
contract giữa các node. Dừng trước external simulation nếu card hash, field map
hoặc coverage không nhất quán.

Rollback an toàn: revert commit remediation code sau khi giữ nguyên test/report;
không xóa DB/audit log, không sửa threshold để biến near-pass thành pass. Nếu live
run gặp unknown external result, reconcile thành `NEEDS_REVIEW` và không retry mù.
