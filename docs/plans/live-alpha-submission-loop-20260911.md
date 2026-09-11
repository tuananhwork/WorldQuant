# Kế hoạch Khắc phục Vòng lặp Submit Alpha Thực tế

**Trạng thái:** IN_PROGRESS

**Ngày cập nhật:** 2026-09-11

**Mục tiêu:** Khắc phục các lỗi được chứng minh qua runtime trong vòng lặp nghiên cứu, sau đó chạy lại đến khi có ít nhất một alpha được submit thật qua WQ API và xác nhận xuất hiện ở trạng thái Out-of-Sample trên WorldQuant BRAIN.

**Nguồn tham chiếu:** `README.md`, `CLAUDE.md`, `docs/dev_rules/AI_DOCUMENT_RULES.md`, `docs/dev_rules/CLAUDE.md`, `docs/dev_rules/GIT.md`, `docs/dev_rules/LLM_PROMPT_RULES.md`, log runtime của `uv run python main.py run`.

**Assumption:** Nhánh `dev` không tồn tại trong local hoặc remote; branch làm việc được tạo từ snapshot `main` hiện tại sau khi bảo toàn thay đổi chưa commit. Quyền xác thực WQ, quota và local services có thể sử dụng được mà không cần ghi credential vào repo.

**Câu hỏi mở:** Nếu WQ yêu cầu CAPTCHA, MFA, consent hoặc thao tác trình duyệt thủ công, phải dừng tại human-review và yêu cầu người dùng thao tác.

**Người/agent tạo:** Codex

**Change log:** 2026-09-11 — tạo kế hoạch từ lỗi build graph đầu tiên của vòng chạy.

2026-09-11 — cập nhật phạm vi từ trace
`32800b835b2c1545c36eb68bf5e6c37b`: 19 mô phỏng authoritative đều bị loại,
8 batch expression có field/intent không khả dụng, remediation có biến thể
trùng request sau sanitize, holdout bị suy ra từ cùng bộ metric và run kết thúc
ở `__end__` nhưng vẫn ghi `RUNNING`. Lượt này sửa các guardrail và thêm
regression tests cho admission, semantic mutation, holdout provenance và
terminal lifecycle.

2026-09-11 — vòng chạy `loop-20260911-01` đã build và gọi LLM/WQ nhưng kết thúc
`BLOCKED`; Langfuse ghi nhận một trace đầy đủ với 40 audit events, còn WQ trả
hai lỗi `Operator group_rank/ rank does not support event inputs`. Catalog cache
thực tế có 4.545 fields nhưng các field được dùng trong candidate đều có
metadata `unknown`; đối chiếu read-only với `/data-fields` cho thấy
`event_sentiment_score` là `VECTOR` thuộc News/Ravenpack News Data và
`mean_composite_sentiment_score` là `MATRIX` thuộc cùng dataset. Vì vậy
`/data-fields/summary` không đủ dữ liệu để làm catalog an toàn. Vòng tiếp theo
sẽ buộc cache yếu phải refresh bằng rich `/data-fields`, đồng thời giữ cờ event
từ metadata authoritative.

2026-09-11 — vòng `loop-20260911-02` chưa tạo run record vì WQ trả HTTP 429
ngay tại page đầu của rich catalog sau ba lần retry. Probe read-only xác nhận
headers của WQ là `1 request/second`, `30 requests/minute` và có
`Retry-After`/`ratelimit-reset` động. Retry cố định 5/10/15 giây không tôn
trọng tín hiệu này; thay đổi tiếp theo chỉ tập trung vào pacing/backoff của
catalog sync và phải giữ fail-closed khi không có rich cache.

2026-09-11 — các vòng `loop-20260911-03` và `loop-20260911-04` tiếp tục bị
429 ở page đầu. Header trả `Retry-After: 1` sau khi cửa sổ phút đã reset;
retry đúng 1,0 giây vẫn bị từ chối lặp lại. Đây là dấu hiệu cần thêm một
biên an toàn nhỏ cho giới hạn 1 request/second, không tăng vô hạn số retry.

2026-09-11 — vòng `loop-20260911-06` chờ `Retry-After: 27` giây rồi vẫn nhận
hai lần 429 với `Retry-After: 1`. Các probe cùng phiên cho thấy hai bucket
minute/second có reset khác nhau; vì vậy adapter phải chọn thời gian chờ lớn
nhất trong các header rate-limit có sẵn, thay vì ưu tiên một header duy nhất.

2026-09-11 — vòng `loop-20260911-09` đã refresh thành công rich catalog
(`live-rich-2026-09-10`, 4.367 fields, 66 operators) và gọi LLM thật, nhưng
Langfuse ghi `field_gate_status=UNSUPPORTED`, `prompt_fields_count=0`,
`terminal_gate=expression_agent`; không có simulation/submission. Kiểm tra
snapshot cho thấy WQ cung cấp category, type, dataset, region, universe, delay
và coverage, nhưng không cung cấp unit hoặc supported horizons. Hàm
`FieldIntentMapper._field_authoritative` lại bắt buộc cả hai trường không có
trong endpoint, khiến mọi intent bị đánh dấu `UNSUPPORTED_METADATA`. Fix tiếp
theo sẽ tách metadata scope/type authoritative khỏi unit contract còn thiếu;
unit gate vẫn phải fail-closed khi biểu thức thực sự trộn unit không tương thích.

2026-09-11 — vòng `loop-20260911-10` xác nhận fix metadata đã được nạp nhưng
pipeline vẫn dừng ở `expression_agent` với `field_gate_status=UNSUPPORTED` và
không có candidate/simulation/submission. Recompute trực tiếp từ rich snapshot
cho thấy `sentiment_score` có proxy authoritative (`composite_sentiment_score_2`)
nhưng `bid_ask_spread` không có field tương ứng; planner vẫn nhận cả hai intent
từ research dossier nên canonical card bị `PARTIAL`. Fix tiếp theo sẽ lọc
dossier theo active catalog trước khi gọi LLM, đưa catalog-backed intent
inventory vào prompt, và ghi rõ mọi fallback proxy trong assumptions; không
đổi `FieldIntentMapper` thành một phép ánh xạ spread giả.

2026-09-11 — vòng `loop-20260911-11` vẫn kết thúc `BLOCKED` ở
`expression_agent`, nhưng nguyên nhân thực tế xảy ra sớm hơn: packet được
research provider chuyển vào dưới dạng nguyên abstract dài, LLM đã tạo
formulation nhưng `_hypothesis_statement_consistent` loại vì tỷ lệ lexical
overlap dưới 15%. Fallback giữ packet legacy với `target_intents` rỗng,
`supporting_claim_ids` rỗng và không thể chạy field gate. Bước tiếp theo sẽ
phân biệt source-shaped packet với hypothesis ngắn do người dùng cung cấp để
cho phép tái cấu trúc có citation từ dossier; consistency gate vẫn giữ cho
packet ngắn và có chủ đích.

2026-09-11 — vòng `loop-20260911-12` đã tạo hypothesis ACTIVE và intent map
`SUPPORTED` (`sentiment_score`, `momentum`, `returns`), nhưng expression
generation chọn 0 field trước khi gọi LLM vì target runtime là `TOP500` còn
rich catalog ghi universe field là `TOP3000`. Đây là quan hệ universe lồng
nhau hợp lệ, không phải catalog thiếu field. Selector sẽ coi `TOPN` lớn hơn
hoặc bằng target `TOPN` là scope bao phủ, đồng thời vẫn loại field hẹp hơn;
scope region/delay/license và mọi gate semantic khác không đổi.

2026-09-11 — vòng `loop-20260911-13` đã vượt qua catalog, hypothesis, planner,
expression generation, static validation và dedupe, rồi gọi mô phỏng WQ thật
trên browser/API adapter. Candidate thực tế là
`ts_decay_linear(anl4_capex_std,5)`, trong khi card yêu cầu
`sentiment_score`, `momentum`, `returns`; expression coverage ghi thiếu cả ba
intent, field `anl4_capex_std` không có metadata hỗ trợ và source transferability
`BLOCKED`. Vì run đang dùng mặc định `pipeline_v2_mode=shadow`, gate cho phép
simulation tiếp tục và operation kết thúc `UNKNOWN_EXTERNAL_RESULT` sau
`BROWSER_TIMEOUT`; không có alpha id, evaluation hay submission. Fix tiếp theo
phải truyền các field đã map từ card vào context generation và dùng enforced
mode cho live run để candidate không semantic mismatch bị submit hoặc simulate.

2026-09-11 — vòng `loop-20260911-14` chạy với `pipeline_v2_mode=enforced` và
đã dừng trước mô phỏng vì expression đầu tiên chỉ phủ `sentiment_score`, còn
card yêu cầu thêm `returns` và `volume`; đây là chặn semantic hợp lệ. Đồng
thời kiểm tra state cho thấy claim học thuật bị loại khỏi dossier vì một từ
tiếng Anh có diacritic (`Naïve`) bị coi là non-English, khiến alias `claim-1`
trỏ nhầm sang claim macro và source transferability thành `NOT_TRANSFERABLE`.
Bổ sung chuẩn hóa Latin diacritic giới hạn trong evidence projection; claim
alias đã được resolve về UUID packet ở bước builder. Vòng kế tiếp cần xác nhận
dossier có cả claim học thuật và macro, rồi chạy lại enforced với candidate
phủ đủ intent trước khi external simulation.

2026-09-11 — vòng `loop-20260911-15` đã xác nhận source transferability
`DIRECT` và map authoritative đủ bốn intent (`sentiment_score`, `returns`,
`momentum`, `volatility`). LLM trả bốn expression hợp lệ về cú pháp nhưng
đều không phủ đủ intent; candidate đầu tiên chỉ có sentiment và returns, nên
enforced gate dừng trước external simulation. Đây không còn là lỗi catalog hay
evidence: admission đang chỉ xét candidate đầu tiên của batch. Sửa tiếp theo
sẽ đánh giá toàn bộ batch, chọn candidate semantic-complete nếu có, hoặc dùng
fallback được dựng từ toàn bộ field mapping.

2026-09-11 — vòng `loop-20260911-17` xác nhận provider và catalog/hypothesis
đều hoạt động, nhưng vẫn dừng trước mô phỏng với
`EXPRESSION_MISSING_INTENT:volatility`. State cho thấy field map `SUPPORTED`
đã có đủ ba intent và expression LLM đầu tiên chỉ dùng `snt_social_value`
cùng `returns`. Nguyên nhân còn sót lại là `_expression_agent` không truyền
`effective_mode` vào `AlphaGenerator`, nên batch semantic admission trong
generator mặc định `shadow`; enforced gate chỉ chạy lại sau khi candidate đầu
tiên đã được chọn. Fix tiếp theo sẽ truyền mode thực tế vào cả generator và
alpha-agent call, kèm regression test, rồi rerun enforced trước khi gọi WQ.

2026-09-11 — vòng `loop-20260911-18` đã tạo candidate semantic-complete và
được WQ mô phỏng thật. API trả simulation `1JwJflcNF5hQ8NFShk7skU1` và
`alpha_id=883vX2QX`; metrics authoritative là Sharpe `0.32`, fitness `0.13`,
turnover `0.4942`, đồng thời check `CONCENTRATED_WEIGHT` thất bại. Candidate
bị loại bởi policy, không được submit. Khi graph thử các candidate còn lại,
fallback queue cũ chỉ có các expression thiếu intent hoặc đã trùng; run kết
thúc `SEMANTIC_DUPLICATE` trước khi có candidate mới. Sửa tiếp theo sẽ làm
fallback batch sinh nhiều topology nhưng mỗi topology vẫn phủ toàn bộ mapped
fields và loại expression đã có trong history, để pipeline tiếp tục thử nghiệm
thật thay vì lặp cùng một alpha.

2026-09-11 — vòng `loop-20260911-19` đã chạy bốn candidate
`semantic-complete` trên WQ thật. Mỗi request trả simulation hoàn tất và có
alpha ID, nhưng tất cả bị reject bởi Sharpe `0.17–0.30`, fitness `0.05–0.12`
và `CONCENTRATED_WEIGHT`. Sau batch, planner tạo exploration jump có field
`accrued_liabilities_total` ngoài field map của hypothesis; enforced semantic
gate đã chặn trước simulation. Bằng chứng này cho thấy fallback contract đã
đúng nhưng signal family hiện tại không hiệu quả, đồng thời exploration jump
chưa giữ card semantic contract. Vòng fix tiếp theo sẽ ưu tiên field News cho
evidence financial-news, yêu cầu per-expression intent coverage trong prompt,
và làm jump card-aware bằng các topology fallback còn mới.

2026-09-11 — vòng `loop-20260911-20` dừng trước simulation. LLM provider
trả HTTP 200 và batch có đủ bốn intent theo prompt, nhưng field mapper vừa
đổi sang `mean_composite_sentiment_score` (News matrix, `event=True`); compiler
không cho phép các operator cross-sectional trên event input. Do đó fallback
không tạo được expression contract-valid và graph giữ candidate cũ
`ts_decay_linear(anl4_capex_std,5)`, rồi enforced gate chặn với unsupported
field/missing intents. Sửa tiếp theo chỉ ưu tiên News khi field là matrix
regular (`is_event=False`); nếu không, giữ regular proxy hiện có và test rõ
quy tắc này.

2026-09-11 — vòng `loop-20260911-21` đã gọi 5 mô phỏng WQ thật và reconcile
được 5 alpha, nhưng mọi candidate đều dưới policy: Sharpe `-0.22–0.70`,
fitness `-0.06–0.66`; candidate tốt nhất vẫn fail `LOW_SHARPE`, `LOW_FITNESS`
và/hoặc `CONCENTRATED_WEIGHT`. Sau đó stagnation jump chuyển sang mutation,
nhưng mutation queue làm mất `hypothesis_id`/`card_hash` và tạo
`and(...,subindustry)` rồi `bucket(...,subindustry)`. Một request WQ đã thất
bại với `SIMULATION_ERROR: Incompatible unit ... expected Unit[], found
Unit[Group:1]`; run còn `RUNNING` tại `persist_memory` sau 5 experiment, chưa
có submission. Fix tiếp theo sẽ suy ra Group unit từ `data_type=group` dù
catalog không có chuỗi unit, cấm Group ở numeric/logical argument position,
lọc mutation/queue qua semantic gate, và bind lại toàn bộ lineage vào card.

2026-09-11 — vòng `loop-20260911-22` exit code `0` nhưng bị `BLOCKED` trước
simulation/submission. LLM hypothesis formulation lỗi schema; fallback đã giữ
conditioning thô `sentiment_score` + `bid_ask_spread`, không có supporting claim
ID, và card coi các keyword `volume/volatility/...` như proxy allowlist. Kết quả
là `SOURCE_TRANSFERABILITY:BLOCKED`, `UNSUPPORTED_INTENT:bid_ask_spread` và
candidate cũ `ts_decay_linear(anl4_capex_std,5)` bị gate chặn. Fix tiếp theo sẽ
để fallback dùng catalog-backed intents, tổng quát hóa `bid_ask_spread` thành
`liquidity`, chọn claim nguồn đã có khi provider không trả formulation, và
không dùng `target_field_keywords` như danh sách field proxy được phép.

2026-09-11 — vòng `loop-20260911-23` đã chạy 3 mô phỏng WQ thật và nhận
authoritative alpha IDs `LL95o9A2`, `qMWE27gZ`, `Vk6dQej`; metrics lần lượt
cho thấy Sharpe `-0.45`, `-0.80`, `0.20`, fitness `-0.09`, `-0.21`, `0.02`,
và các check policy đều fail. Hai candidate từ generation queue vẫn có
`card_hash=None` vì research-decision queue bypass semantic rebinding. Sau đó
planner tạo `MODIFY_HYPOTHESIS` với hypothesis ID/statement mới nhưng giữ
canonical card cũ, dẫn đến `CARD_PARITY` trước mô phỏng thứ tư; không có
submission. Fix tiếp theo sẽ validate/bind queue ngay tại research-decision và
giữ planner variant dưới hypothesis/card hiện hành cho đến khi hypothesis node
tạo card mới.

2026-09-11 — vòng `loop-20260911-26` đã chạy 7 mô phỏng WQ thật, không còn
semantic/unit error cục bộ sau khi loại `equal(..., group)` khỏi các vị trí
numeric. Alpha IDs gồm `wpY9rNVv`, `Vk6dWLoG`, `e796jXEO`, `LL950j3e`,
`0mRj1nv1`, `883vM6Rl` và `ZY0mOoZn`; candidate tốt nhất đạt Sharpe `0.79`,
fitness `0.60`, turnover `0.2533`, nhưng vẫn fail `LOW_SHARPE`,
`LOW_FITNESS` và `CONCENTRATED_WEIGHT`. Audit state cho thấy candidate từ
planner/exploration vẫn mất `card_hash`, trong khi mutation đã bind đúng card;
fix tiếp theo sẽ bind mọi nhánh compile của research-decision và chặn
`bucket(..., field)` trước khi dispatch WQ.

2026-09-11 — vòng `loop-20260911-27` đã chạy 5 mô phỏng WQ thật, tất cả
`SUCCEEDED` ở execution mode `REAL`, với Sharpe `-0.25..0.66` và fitness
`-0.06..0.17`; không candidate nào đạt policy và không có submission attempt.
Sau failure, pivot LLM bị reject vì không cite dossier claim; fallback
opportunity đưa hypothesis mới không đồng bộ `hypothesis_id` với packet và
các intent `fnd_roe`/`fnd_roa` không có catalog mapping, làm graph dừng ở
`CARD_PARITY`/`SOURCE_TRANSFERABILITY`. Fix tiếp theo sẽ chỉ dùng fallback
claim từ evidence non-macro, đồng bộ identity packet-card, và không nhận
opportunity hypothesis thiếu claim IDs.

2026-09-11 — vòng `loop-20260911-28` dừng trước simulation với 0 WQ
requests: local CLI proxy trả payload không khớp `HypothesisFormulation`, sau
đó fallback đã tạo card nhưng vẫn giữ `bid_ask_spread` unsupported và candidate
cũ `ts_decay_linear(anl4_capex_std,5)`. Đây là schema/provider failure cộng
với lỗ hổng deterministic fallback ban đầu, không phải lỗi WQ transport. Fix
tiếp theo sẽ dùng cùng resolver catalog-backed cho initial fallback như pivot
fallback, bind claim non-macro và chỉ cho phép candidate phủ `sentiment_score`
và proxy `liquidity`.

2026-09-11 — vòng `loop-20260911-29` đã vượt qua fallback contract và chạy
4 request WQ thật (3 `SUCCEEDED`, 1 `FAILED` do expression/operator runtime),
với candidate đạt metrics trong khoảng Sharpe `-0.82..0.33` và fitness
`-0.28..0.08`; tất cả bị policy reject, chưa có submission attempt. State cuối
giữ card với intents `sentiment_score`, `returns`, `liquidity`, `volatility`
và transferability `DIRECT`. Tuy nhiên candidate queue sinh từ batch vẫn có
thể quay lại state với `card_hash=None`; fix tiếp theo sẽ bind toàn bộ generated
batch trước khi queue hóa và tiếp tục loại expression WQ không hợp lệ ở local
gate.

2026-09-11 — vòng `loop-20260911-30` đã chạy 7/7 request WQ thật thành công,
không có semantic/unit/lineage error; candidate cuối giữ `card_hash` đúng với
card và transferability `DIRECT`, với intents `sentiment_score`, `returns`,
`volatility`. Metrics nằm trong Sharpe `0.07..0.36`, fitness `0.01..0.16`,
turnover `0.2590..0.5141`; tất cả fail `LOW_SHARPE`, `LOW_FITNESS` và
`CONCENTRATED_WEIGHT`, chưa có submission attempt. LLM pivot có lúc trả các
claim ID ngoài dossier nhưng fallback evidence-bound tiếp tục hoạt động; vòng
kế tiếp cần thử signal families mới qua cùng contract.

2026-09-11 — vòng `loop-20260911-31` kết thúc `BLOCKED` sau 16/16
simulations WQ thật `SUCCEEDED`, không có semantic/unit/transport error. Best
candidate `cand-jump-9d31c67e-mut-1-2` đạt Sharpe `1.37`, fitness `1.61`,
turnover `0.1847`, nhưng WQ authoritative fail `CONCENTRATED_WEIGHT` và
`LOW_SUB_UNIVERSE_SHARPE`; toàn run có 0 submission attempt. Cookie session có
một lần hết hạn HTTP 401 nhưng adapter renewal thành công và không tạo duplicate
job. Vòng kế tiếp cần ưu tiên group/liquidity normalization để xử lý hai checks
này, không hạ policy threshold.

2026-09-11 — vòng `loop-20260911-33` kết thúc `BLOCKED` sau 13/13
simulations WQ thật `SUCCEEDED`, không có semantic/unit/lineage error. Best
candidate `candidate29-jump-412fd6bf` đạt Sharpe `0.55`, fitness `0.31`,
turnover `0.0864`, nhưng vẫn fail `LOW_SHARPE`, `LOW_FITNESS` và
`CONCENTRATED_WEIGHT`; run có 0 submission attempt. Pivot LLM tiếp tục trả
claim ID không thuộc dossier nhưng fallback evidence-bound không làm hỏng
pipeline.

2026-09-11 — vòng `loop-20260911-34` không tạo simulation request: toàn bộ
candidate đầu vào bị cross-run dedupe và circuit-breaker đạt 5 duplicate,
sau đó checkpoint dừng ở `persist_memory` với trạng thái `RUNNING` và không
có submission. Đây là vòng không hợp lệ để đánh giá chất lượng WQ; vòng kế
tiếp sẽ tiếp tục từ branch hiện tại với log stdout/stderr được lưu riêng để
giữ lại lỗi process nếu runtime bị ngắt.

2026-09-11 — vòng `loop-20260911-35` kết thúc exit code `0` với trạng thái
`BLOCKED` sau 20/20 simulation WQ thật `SUCCEEDED`; không có semantic,
unit hoặc transport error. Best candidate
`candidate-51c53299-edf2-4a9d-85f3--3-dcbc7f-mut-1-1` có alpha ID
`JjxeL6Y2`, expression `and(winsorize(snt_social_value_fast_d1),reverse(rank(adv20)))`,
Sharpe `1.44`, fitness `2.53`, turnover `0.0591`, nhưng WQ authoritative
checks fail `CONCENTRATED_WEIGHT` (`0.449228 > 0.1`) và
`LOW_SUB_UNIVERSE_SHARPE` (`-0.05 < 0.68`). Run có 0 submission attempt.
Vòng kế tiếp sẽ kiểm tra một profile hợp lệ với truncation thấp hơn và
sector neutralization để phân biệt lỗi signal với lỗi cấu hình danh mục.

2026-09-11 — vòng `loop-20260911-36` chạy với profile cố định
`USA/TOP500`, `neutralization=SECTOR`, `truncation=0.01`; đã có 11/12
simulation WQ `SUCCEEDED`, nhưng request cuối chuyển thành
`UNKNOWN_EXTERNAL_RESULT` do lỗi DNS tạm thời khi poll WQ. Best candidate
đạt Sharpe `1.08`, fitness `0.42`, turnover `0.3175` nhưng fail
`LOW_SHARPE`/`LOW_FITNESS`; các candidate khác vẫn có một số
`CONCENTRATED_WEIGHT`, chưa có submission. Profile mới giảm được một phần
lỗi concentration nhưng chưa đạt policy và cần kiểm tra ở universe khác.

2026-09-11 — vòng `loop-20260911-37` dùng `USA/TOP3000`,
`neutralization=SECTOR`, `truncation=0.01` và kết thúc `BLOCKED` sau 1/3
simulation thành công. Hai expression bị WQ từ chối với lỗi
`Invalid number of inputs: 2, should be exactly 1`; candidate còn lại có
alpha ID `78ZLq0jv`, Sharpe `0.73`, fitness `0.16`, concentration pass,
nhưng fail `LOW_SHARPE`, `LOW_FITNESS` và `LOW_SUB_UNIVERSE_SHARPE`
(`-0.26 < 0.32`). Không có submission attempt.

2026-09-11 — vòng `loop-20260911-38` dùng `USA/TOP500`,
`neutralization=INDUSTRY`, `truncation=0.01`; 4/5 simulation WQ hoàn tất
với 1 expression runtime failure. Best candidate đạt Sharpe `0.76`, fitness
`0.26`, turnover `0.3548`, nhưng fail `CONCENTRATED_WEIGHT`,
`LOW_SUB_UNIVERSE_SHARPE`, `LOW_SHARPE` và `LOW_FITNESS`; chưa có submission.
Các profile setting đơn lẻ chưa tạo được candidate pass, nên vòng kế tiếp
thử một topology rank được kiểm tra bằng catalog và giữ nguyên contract.

2026-09-11 — vòng `loop-20260911-39` chạy với `USA/TOP500`,
`neutralization=SECTOR`, `truncation=0.01` và đã hoàn tất 19/19 simulation
WQ thật `SUCCEEDED`. Rank wrapper được queue và mô phỏng thật cùng các
topology group/normalize, nhưng không candidate nào pass; best Sharpe chỉ
`0.48`, fitness `0.26`, turnover `0.0581` và vẫn fail
`CONCENTRATED_WEIGHT`, `LOW_SHARPE`/`LOW_FITNESS`. Không có submission.
Vòng kế tiếp kiểm tra max-position/max-trade setting chính thức của WQ,
không hạ các policy gate.

2026-09-11 — vòng `loop-20260911-40` đã chạy 8 simulation WQ thật,
trong đó 7 `SUCCEEDED` và 1 expression bị WQ từ chối do arity; không có
submission attempt. Best candidate có alpha ID `pwPd1NVq`, Sharpe `0.52`,
fitness `0.21`, turnover `0.2271`, fail `LOW_SHARPE` và `LOW_FITNESS`.
Kiểm tra request cho thấy planner đã ghi đè profile runtime được chọn
`USA/TOP500`, `SECTOR`, truncation `0.01`, max-position/max-trade `ON` thành
`SUBINDUSTRY`, `0.08` và thiếu hai setting max; đây là lỗi cấu hình xuyên
planner chứ chưa phải bằng chứng profile max-position/max-trade. Đã thêm fix
để giữ nguyên matrix profile qua planner và regression test; vòng kế tiếp sẽ
chạy lại với cùng profile để xác nhận payload WQ thực tế.

2026-09-11 — vòng `loop-20260911-41` kết thúc exit code `0`, trạng thái
`BLOCKED`, với 20/20 simulation WQ thật `SUCCEEDED` và profile request đã
được giữ đúng `USA/TOP500`, `SECTOR`, truncation `0.01`,
`maxTrade=ON`, `maxPosition=ON`. Best candidate `candidate8c-jump-ee1eaa31-mut-2-2`
với alpha ID `A10VkrlW`, Sharpe `0.93`, fitness `0.69`, turnover `0.2141`
vẫn fail `LOW_SHARPE`, `LOW_FITNESS` và authoritative
`CONCENTRATED_WEIGHT` (`0.269105`); các candidate có turnover tốt hơn cũng
không qua Sharpe/fitness hoặc concentration. Không có submission attempt.
Vòng tiếp theo chuyển universe sang `TOP3000` nhưng giữ sector, truncation
thấp và hai max setting để kiểm tra concentration theo universe.

2026-09-11 — vòng `loop-20260911-42` giữ đúng profile request
`USA/TOP3000`, `SECTOR`, truncation `0.01`, `maxTrade=ON`,
`maxPosition=ON`; 3/4 simulation WQ hoàn tất và request thứ tư hết timeout
900 giây, nên run kết thúc `NEEDS_REVIEW` với 0 submission. Best completed
candidate có alpha ID `Vk6xpVlY`, Sharpe `0.10`, fitness `0.03`, turnover
`0.2105`, fail `LOW_SHARPE`, `LOW_FITNESS` và `CONCENTRATED_WEIGHT`.
Universe TOP3000 không cải thiện signal/concentration trong mẫu này; vòng
kế tiếp sẽ thử neutralization `INDUSTRY` với TOP500 và vẫn giữ max settings.

2026-09-11 — vòng `loop-20260911-43` chạy đúng profile
`USA/TOP500`, `INDUSTRY`, truncation `0.01`, `maxTrade=ON`,
`maxPosition=ON`; có 19/20 simulation WQ usable và 1 runtime failure do
expression `bucket(...)` thiếu `buckets/range`. Không candidate nào pass;
best `candidatefb-rank-98ddf08f-mut-1-1` có alpha ID `mLgogeo2`, Sharpe
`0.80`, fitness `0.56`, turnover `0.0699`, nhưng fail `LOW_SHARPE`,
`LOW_FITNESS` và `CONCENTRATED_WEIGHT`. Vì profile SUBINDUSTRY ở loop 40 là
mẫu gần đây duy nhất có concentration pass, vòng tiếp theo sẽ giữ TOP500,
đổi neutralization sang `SUBINDUSTRY`, truncation thấp và giữ hai max setting.

2026-09-11 — vòng `loop-20260911-44` chạy với profile
`USA/TOP500`, `SUBINDUSTRY`, truncation `0.01`, `maxTrade=ON`,
`maxPosition=ON`; 4/5 simulation WQ hoàn tất, một expression bị WQ từ chối
do incompatible group unit. Best candidate có alpha ID `78ZLZeO8`, Sharpe
`0.15`, fitness `0.04`, turnover `0.1829`, nhưng fail
`LOW_SHARPE`, `LOW_FITNESS` và `CONCENTRATED_WEIGHT`. Profile
SUBINDUSTRY với truncation thấp cũng không tái hiện concentration pass của
vòng 40; chưa có submission. Cần chuyển trọng tâm sang đa dạng hóa hypothesis
/field family trước khi tiếp tục quét setting đơn lẻ.

2026-09-11 — vòng `loop-20260911-45` chạy bằng CLI với `--theme
fundamental_valuation`; packet thực tế đã chọn nhóm field earnings/analyst
estimates cùng price-volume, profile vẫn đúng `USA/TOP500`, `SECTOR`,
truncation `0.01`, `maxTrade=ON`, `maxPosition=ON`. Có 8/8 simulation WQ
thật `SUCCEEDED`, nhưng best candidate `candidate-73e7eb25-e761-4683-8cdf--1-a29511`
(alpha ID `0mRYYjwr`) chỉ đạt Sharpe `0.40`, fitness `0.18`, turnover
`0.0557`, fail `LOW_SHARPE`, `LOW_FITNESS` và `CONCENTRATED_WEIGHT`; không
có submission attempt. Field-family diversification đã hoạt động nhưng
signal này chưa đủ mạnh; vòng kế tiếp thử theme `analyst_sentiment`.

2026-09-11 — vòng `loop-20260911-46` chạy với `--theme analyst_sentiment`
và profile `USA/TOP500`, `SECTOR`, truncation `0.01`, `maxTrade=ON`,
`maxPosition=ON`. Hai simulation WQ thật `SUCCEEDED`; best candidate
`cand-plan-1b7c90ad` có alpha ID `akLKRer5`, Sharpe `0.47`, fitness `0.19`,
turnover `0.1844`, nhưng fail `LOW_SHARPE`, `LOW_FITNESS` và
`CONCENTRATED_WEIGHT`. LLM formulation fallback đã làm run kết thúc
`BLOCKED`; không có submission attempt. Analyst theme cũng chưa tạo signal
đủ mạnh, nên vòng tiếp theo kiểm tra volume/liquidity family.

2026-09-11 — vòng `loop-20260911-47` với `--theme volume_liquidity` đã
thực sự tạo được một signal mạnh: candidate
`candidate-54c2ca7d-0e75-4f3f-84d1--1-69db48`, alpha ID `QP3vOYVp`, đạt Sharpe
`4.97`, fitness `3.14`, turnover `0.4993`, và các threshold Sharpe/fitness
đều PASS. Tuy nhiên WQ authoritative metrics chỉ có `37` long và `38`
short, nên fail `CONCENTRATED_WEIGHT` và `LOW_SUB_UNIVERSE_SHARPE` (`-0.83`);
không có submission. Một candidate khác có concentration PASS nhưng signal
yếu. Vòng tiếp theo giữ volume/liquidity theme và thử TOP3000 để kiểm tra
liệu universe rộng hơn có duy trì signal đồng thời vượt diversification gate.

2026-09-11 — vòng `loop-20260911-48` giữ `--theme volume_liquidity` và đổi
profile sang `USA/TOP3000`, `SECTOR`, truncation `0.01`, `maxTrade=ON`,
`maxPosition=ON`. Có 7/7 simulation WQ thật `SUCCEEDED`, nhưng 0/7 qua
policy và không có submission attempt. TOP3000 giúp phần lớn candidate có
long/short count khoảng `1400` và concentration PASS, nhưng signal yếu; best
candidate đạt Sharpe `0.19`, fitness `0.07`, turnover `0.0383`, vẫn fail
`LOW_SHARPE` và `LOW_FITNESS`. Một candidate có Sharpe `-0.44` và một
candidate chỉ có `7/7` vị thế tiếp tục fail concentration; một expression
khác bị WQ từ chối vì lookback `0`. Vòng kế tiếp cần giữ lợi ích
diversification của TOP3000 nhưng tìm field/topology có signal mạnh hơn,
không hạ policy gate.

2026-09-11 — vòng `loop-20260911-49` giữ `--theme volume_liquidity`,
`USA/TOP3000`, truncation `0.01`, max settings `ON` và thử
`neutralization=INDUSTRY`. Run tạo 4 simulation WQ thật `SUCCEEDED` và 2
expression bị WQ từ chối vì lookback `0`; 0/4 qua policy, không có submission.
Các Alpha thật gồm `xAYrpVPN` với Sharpe `-0.55`, fitness `-0.20` và
`78ZLPnnZ` với Sharpe `-0.07`, fitness `-0.02`; candidate tốt nhất
`9qVx538d` chỉ đạt Sharpe `0.44`, fitness `0.12`, turnover `0.2758`, dù
long/short `1426/1473` và không còn concentration failure. TOP3000 + INDUSTRY
giải quyết diversification nhưng chưa tạo signal đủ mạnh; tiếp tục giữ
policy gate và đổi topology/neutralization có kiểm soát.

2026-09-11 — vòng `loop-20260911-50` giữ `USA/TOP3000`, truncation `0.01`,
`maxTrade=ON`, `maxPosition=ON` và thử `neutralization=SUBINDUSTRY` với
`--theme volume_liquidity`. Có 5 attempts, 4 simulation WQ thật
`SUCCEEDED`, 0/4 qua policy và không có submission. Best candidate
`cand-plan-e3b6e5e7`, alpha `npKvEppa`, đạt Sharpe `0.85`, fitness `0.31`,
turnover `0.1973`, long/short `1411/1421`, nhưng fail `LOW_SHARPE` và
`LOW_FITNESS`; candidate kế tiếp `om6EdvNb` đạt `0.72/0.22`. Một variant
khác fail `CONCENTRATED_WEIGHT`, còn một expression bị WQ từ chối vì arity.
Diversification đã ổn trên TOP3000/SUBINDUSTRY, nhưng volume family vẫn chưa
đạt signal threshold; vòng sau đổi sang price/momentum/reversal.

2026-09-11 — vòng `loop-20260911-51` đổi theme sang
`price_momentum_reversal` nhưng giữ `USA/TOP3000`, `SUBINDUSTRY`, truncation
`0.01`, `maxTrade=ON`, `maxPosition=ON`. Cả 4/4 simulation WQ thật
`SUCCEEDED`, run kết thúc `BLOCKED`, 0/4 qua policy và không có submission.
Best alpha `xAYvKY2g` đạt Sharpe `0.51`, fitness `0.17`, turnover `0.1534`,
long/short `1421/1410`; hai candidate đầu còn fail concentration, và một
candidate fail `LOW_SUB_UNIVERSE_SHARPE` (`0.17`). Price/momentum không vượt
được volume family; vòng tiếp theo chuyển sang quality/profitability để đổi
field family.

2026-09-11 — vòng `loop-20260911-52` dùng theme `quality_profitability` với
`USA/TOP3000`, `SUBINDUSTRY`, truncation `0.01`, `maxTrade=ON`,
`maxPosition=ON`. Có 2/2 simulation WQ thật `SUCCEEDED`, 0/2 qua policy và
không có submission. Alpha `LL9KLrj2` đạt Sharpe `-0.33`, fitness `-0.10`,
long/short `1398/1434`; `LL9KVjne` đạt `-0.03/-0.00`, long/short `926/935`.
Cả hai fail `LOW_SHARPE`, `LOW_FITNESS` và `LOW_SUB_UNIVERSE_SHARPE`; packet
thực tế vẫn dùng mixed volume/analyst/returns fields thay vì quality-only.
Vòng kế tiếp đổi sang volatility/risk và profile SECTOR.

2026-09-11 — vòng `loop-20260911-53` dùng theme `volatility_risk` với
`USA/TOP3000`, `SECTOR`, truncation `0.01`, `maxTrade=ON`, `maxPosition=ON`.
Có 3/3 simulation WQ thật `SUCCEEDED`, 0/3 qua policy và không có
submission. Best alpha `Vk6NVKYJ` chỉ đạt Sharpe `-0.06`, fitness `-0.01`,
turnover `0.1448`, long/short `1457/1443`; mutation `wpYoqYj2` đạt
`-0.13/-0.02`; candidate còn lại `LL9KjWN9` fail concentration với
long/short `232/222`. Theme volatility không tạo signal hữu ích; threshold
runtime vẫn giữ nguyên Sharpe `1.25` và fitness `0.70`, không được hạ.

2026-09-11 — vòng `loop-20260911-54` giữ theme `volume_liquidity` nhưng thử
universe trung gian `USA/TOP1000`, `SECTOR`, truncation `0.01`,
`maxTrade=ON`, `maxPosition=ON`. Có 5 attempts, 4 simulation WQ thật
`SUCCEEDED`, 0/4 qua policy và không có submission; một expression bị WQ từ
chối do arity. Best alpha `1YxWQOVK` chỉ đạt Sharpe `0.21`, fitness `0.07`,
long/short `488/521`, và fail concentration; các candidate khác đạt tối đa
Sharpe `0.17`, fitness `0.04`. TOP1000 không đạt cân bằng giữa signal và
diversification, nên vòng sau quay lại TOP500/SECTOR để tái kiểm tra signal
family đã từng đạt Sharpe cao hơn.

2026-09-11 — vòng `loop-20260911-55` quay lại `volume_liquidity` với
`USA/TOP500`, `SECTOR`, truncation `0.01`, `maxTrade=ON`, `maxPosition=ON`.
Có 5 attempts, 4 simulation WQ thật `SUCCEEDED`, 0/4 qua policy và không có
submission; một expression bị WQ từ chối do arity. Alpha `P0Z59pvM` đạt
Sharpe `0.52`, fitness `0.19`, nhưng chỉ có `36/37` long/short và
`CONCENTRATED_WEIGHT=0.5`. Variant `P0Z5Er8p` cải thiện diversification lên
`250/250`, nhưng chỉ Sharpe `0.44`, fitness `0.18` và fail
`LOW_SUB_UNIVERSE_SHARPE`; `YP5adepM` còn yếu hơn. Vòng sau giữ TOP500,
đổi neutralization sang INDUSTRY.

2026-09-11 — vòng `loop-20260911-56` giữ `volume_liquidity`, profile
`USA/TOP500`, `INDUSTRY`, truncation `0.01`, `maxTrade=ON`,
`maxPosition=ON`. Có 4/4 simulation WQ thật `SUCCEEDED`, 0/4 qua policy và
không có submission; một candidate trước đó bị loại vì lookback `0`. Best
alpha `ZY0aZVZQ` đạt Sharpe `0.25`, fitness `0.12`, turnover `0.144`,
long/short `219/278`, nhưng fail concentration; mutation `ZY0akW21` gần như
tương đương. Candidate `wpYowKJd` đạt `-0.20/-0.05` và fail cả
`LOW_SUB_UNIVERSE_SHARPE`; INDUSTRY không cải thiện signal, vòng sau đổi
theme analyst sentiment trên TOP500/SECTOR.

2026-09-11 — vòng `loop-20260911-57` thử `analyst_sentiment` với
`USA/TOP500`, `SECTOR`, truncation `0.01`, `maxTrade=ON`, `maxPosition=ON`.
Có 5/5 simulation WQ thật `SUCCEEDED`, 0/5 qua policy và không có
submission. Best mutation `RRVeYE6z` chỉ đạt Sharpe `0.23`, fitness `0.10`,
turnover `0.2094`, long/short `236/269`, nhưng vẫn fail
`CONCENTRATED_WEIGHT`, `LOW_SHARPE`, `LOW_FITNESS` và
`LOW_SUB_UNIVERSE_SHARPE` (`0.07`). Các candidate còn lại có Sharpe âm hoặc
thấp hơn; analyst theme không tái hiện kết quả loop46.

2026-09-11 — vòng `loop-20260911-58` không tạo simulation request: process
đi qua `persist_memory` sau khi LLM hypothesis diverged, checkpoint giữ một
candidate `STATIC_VALID` nhưng `simulation_count=0`, không có Alpha ID và
không có submission attempt. Đây là một run no-op của orchestration, không
được coi là WQ success/failure; vòng kế tiếp retry cùng profile
`TOP3000/SUBINDUSTRY` với volume theme.

2026-09-11 — vòng `loop-20260911-59` retry theme `volume_liquidity` với
`USA/TOP3000`, `SUBINDUSTRY`, truncation `0.01`, `maxTrade=ON`,
`maxPosition=ON`. Có 3/3 simulation WQ thật `SUCCEEDED`, 0/3 qua policy và
không có submission. Alpha `1YxWn6ez` và mutation `0mRPKpK2` cùng đạt Sharpe
`0.07`, fitness `0.02`, long/short `1522/1310`, turnover `0.1156`; candidate
`1YxWa9kM` chỉ có `10/9`, Sharpe `-0.07`, fitness `-0.01` và fail
`CONCENTRATED_WEIGHT`/`LOW_SUB_UNIVERSE_SHARPE`. Retry không tái hiện mức
`0.85/0.31` của loop50, cần tiếp tục đa dạng hóa candidate family.

2026-09-11 — vòng `loop-20260911-60` thử lại `volume_liquidity` với
`USA/TOP3000`, `SECTOR`, truncation `0.01`, `maxTrade=ON`, `maxPosition=ON`.
Có 3/3 simulation WQ thật `SUCCEEDED` trong report, 0/3 qua policy và không
có submission; một expression bị WQ từ chối vì lookback `0`. Alpha
`d5OanmLw` đạt Sharpe `0.03`, fitness `0.00`, long/short `1251/1632`, còn
`akLaNbeR` đạt `0.01/0.00`; candidate `0mRPzqrp` đạt `-0.19/-0.04`.
TOP3000/SECTOR lần này không tạo signal đủ mạnh; vòng sau đánh giá chung hai
profile TOP500/SECTOR và TOP3000/SUBINDUSTRY.

2026-09-11 — vòng `loop-20260911-61` thử đồng thời matrix profiles nhưng
planner giữ profile active `USA/TOP500`, `SECTOR`, truncation `0.01`,
`maxTrade=ON`, `maxPosition=ON`. Có 3 simulation attempts, 2/3
`SUCCEEDED`, 0/3 qua policy và chưa submission. Vòng này tạo signal mạnh
nhất từ đầu: alpha `om6aYO8E` có Sharpe `11.89`, fitness `9.62`, turnover
`0.5454`, nhưng long/short chỉ `33/36`, fail `CONCENTRATED_WEIGHT` và
`LOW_SUB_UNIVERSE_SHARPE` (`0.47`). Mutation `LL9KRNXe` giữ Sharpe `6.77`,
fitness `4.70`, long/short `31/38`, turnover `0.5262`; lần này
`LOW_SUB_UNIVERSE_SHARPE` PASS nhưng vẫn fail concentration. Candidate
`6XrMwv37` có `255/252` và concentration PASS nhưng signal chỉ `0.50/0.20`.
Đã thêm fix `3280e02` để queue rank stabilization cho mọi concentration
near-pass sau simulation, không hạ threshold; regression test và ruff pass.

2026-09-11 — vòng `loop-20260911-62` chưa exercise được rank fix: candidate
duy nhất bị WQ từ chối trước khi có metrics vì `lookback=0`, run kết thúc
`BLOCKED` với 0 simulation success và 0 submission. Đây là lỗi expression
generation/runtime validation riêng, không phải evidence thay đổi policy;
vòng kế tiếp retry cùng profile để thu được near-pass sau evaluation.

2026-09-11 — vòng `loop-20260911-63` retry `volume_liquidity` với
`USA/TOP500`, `SECTOR`, truncation `0.01`, `maxTrade=ON`, `maxPosition=ON`.
Có 6/6 simulation WQ thật `SUCCEEDED`, 0/6 qua policy và không có
submission. Best `GrdmeOoZ` đạt Sharpe `0.46`, fitness `0.18`, long/short
`248/257`, nhưng vẫn fail `LOW_SHARPE`, `LOW_FITNESS` và concentration; các
candidate khác thấp hơn, một candidate có Sharpe `-0.70`. Rank
stabilization không kích hoạt vì không candidate nào đạt core thresholds;
vòng sau tiếp tục retry profile near-pass TOP500/SECTOR.

2026-09-11 — vòng `loop-20260911-32` kết thúc `RUNNING` sau 11/11
simulations WQ thật `SUCCEEDED`, không có semantic/unit/lineage error. Best
candidate `candidatef4-jump-8957bbf1` đạt Sharpe `0.55`, fitness `0.31`,
turnover `0.0864`, nhưng vẫn fail `LOW_SHARPE`, `LOW_FITNESS` và
`CONCENTRATED_WEIGHT`; chưa có submission attempt. Card giữ các intent
catalog-backed và các pivot LLM sai claim ID tiếp tục được fallback evidence-bound
xử lý. Vòng tiếp theo tiếp tục search topology mới với nguyên policy.

2026-09-11 — vòng `loop-20260911-25` tiếp tục chạy 5 mô phỏng WQ thật với
card lineage đầy đủ ở 4 candidate generation đầu; alpha IDs gồm `e796YMqE`,
`O0rJ30Qq`, `e796joR6` (reused cho neutralized variant) và `WjPL5w2x`.
Metrics tốt nhất là Sharpe `0.48`, fitness `0.26`, turnover `0.0581`, vẫn
fail `LOW_SHARPE`, `LOW_FITNESS` và `CONCENTRATED_WEIGHT`. Mutation của
exploration jump được bind đúng card, nhưng artifact WQ ghi
`Incompatible unit ... equal ... Unit[Group:1]`; run kết thúc `RUNNING` tại
`persist_memory`, chưa submission. Vòng kế tiếp cần
tiếp tục đa dạng hóa topology/field combination để tránh lặp cùng signal
family yếu.

2026-09-11 — vòng `loop-20260911-24` xác nhận các candidate queue đầu đã giữ
đúng hypothesis/card lineage và chạy 5 mô phỏng WQ thật. Alpha IDs là
`0mRjVn2q`, `9qVEeaOx`, `j23eprXe` (một response được WQ reuse) và `QP3YxYjW`;
metrics tốt nhất Sharpe `0.48`, fitness `0.26`, turnover `0.0581`, nhưng vẫn
fail `LOW_SHARPE`, `LOW_FITNESS` và `CONCENTRATED_WEIGHT`. Exploration jump ban
đầu không có card metadata nhưng semantic gate đã cho qua; mutation kế tiếp
được bind đúng card nhưng artifact WQ đã trả lỗi Group-unit ở `equal`. Run kết
thúc `RUNNING` tại `persist_memory` sau 5 experiment, chưa submission. Vòng
tiếp theo tiếp tục tìm candidate đạt toàn bộ policy.

## Phạm vi

- Điều tra và sửa tối thiểu các lỗi chặn `uv run python main.py run`.
- Giữ prompt tiếng Anh thuần, không thêm sample alpha, không bypass safety gate.
- Kiểm tra runtime result, Langfuse trace/log và trạng thái WQ sau mỗi fix.
- Chỉ commit các thay đổi cần thiết trên branch làm việc hiện tại.
- Fail-closed semantic admission cho live pipeline; không để `shadow` cho phép
  candidate thiếu intent/field đi vào external simulation.
- Bảo đảm remediation sau sanitize tạo external request khác biệt; loại biến
  thể no-op trước khi enqueue/cache.
- Không dùng holdout suy ra để chứng minh generalization hoặc promotion.
- Kết thúc run `ABANDON` bằng trạng thái terminal và terminal summary đầy đủ.

Ngoài phạm vi là refactor kiến trúc không liên quan, thay đổi PRD, chỉnh sửa credential, bypass anti-bot hoặc coi fixture/simulation là submission thật.

## Acceptance criteria bổ sung cho trace 32800

- [AC-7]: Candidate có `UNSUPPORTED_METADATA`, `MISSING_INTENT` hoặc
  `MISSING_FIELD` bị loại trước external simulation trong mode live/enforced;
  không thay đổi chính sách ngưỡng để làm candidate pass.
- [AC-8]: Hai candidate sau `sanitize_ast_root_wrappers` chỉ được enqueue nếu
  expression hoặc simulation settings khác nhau; wrapper có cùng giá trị với
  setting hiện hữu bị nhận diện là no-op.
- [AC-9]: Evaluation/promotion đánh dấu `holdout_is_derived` là không đủ để
  xác nhận holdout độc lập; không coi alias metric là bằng chứng OS thật.
- [AC-10]: Decision `ABANDON` ghi trạng thái terminal tương ứng, route kết thúc
  không để run ở `RUNNING`, và trace có `terminal_summary`.
- [AC-11]: Prompt feedback vẫn giữ metric/reason code nhưng không chứa chỉ dẫn
  operator/công thức sửa lỗi; prompt field/policy tiếp tục dynamic và English-only.

## Bằng chứng ban đầu

Lệnh `uv run python main.py run` ngày 2026-09-11 kết thúc với exit code 1 trước khi gọi LLM/WQ. LangGraph fail tại `src/brain_research/graph/autonomous.py:5107` khi introspect conditional route; `get_type_hints()` báo `NameError: name 'GraphState' is not defined`.

## Phụ thuộc

- Python/uv environment và các local services theo `README.md`.
- LangGraph runtime, Langfuse nếu đang bật, local CLI proxy và WQ authentication.
- Branch `fix/live-alpha-submission-loop-20260911` là branch duy nhất cho lượt làm việc.

## Kế hoạch và nghiệm thu

1. Tạo test tái hiện route wrapper không làm mất type-hint runtime; test phải fail trước fix.
2. Sửa wiring tracing tối thiểu; test mới và test tracing hiện có phải pass.
3. Chạy lại CLI end-to-end, chờ process kết thúc, lưu run id/status/error và kiểm tra trace/log.
4. Xử lý rate-limit theo header server, biên an toàn cho giới hạn 1 request/second và pacing tối thiểu giữa các request; không dùng summary làm fallback cho real execution.
5. Khi catalog đã an toàn, tiếp tục xử lý các lỗi thực tế theo cùng chu kỳ test → fix → commit → rerun.
6. Nghiệm thu chỉ khi đồng thời có:
   - `uv run python main.py run ...` exit code 0;
   - runtime có candidate hợp lệ và simulation/evaluation đạt policy;
   - WQ API trả kết quả submit thật (`REAL`), không phải fixture/mock;
   - alpha id được xác nhận trên `https://platform.worldquantbrain.com/alphas/submitted` hoặc live API tương đương ở OS.

## Rủi ro, rollback và stop condition

- Nếu authentication, quota, consent, CAPTCHA hoặc MFA cần người dùng: dừng trước external write và báo rõ thao tác cần làm.
- Nếu external response không xác định sau write: không retry mù; reconcile bằng alpha id/API trước.
- Rollback code bằng revert commit của branch này; không reset hoặc sửa `dev`/`main`.
- Không kết luận thành công từ unit test, fixture, local simulation hoặc log không có external alpha id.
- Nếu enforced mode làm tỷ lệ candidate bị loại trước mô phỏng tăng đột biến,
  dừng live rerun và kiểm tra catalog/field mapping; không tự động quay lại
  shadow để che lỗi contract.

## Audit tuân thủ `docs/dev_rules` — 2026-09-11

### FACT

Audit phạm vi feedback loop gần nhất (`12dc725..34d795b`) và trace
`worldquant:autonomous_run:14af14af75de2d9bbff0d584675f6c001` xác nhận metrics
đã được đưa vào các lượt sinh alpha sau khi simulation hoàn tất. Tuy nhiên,
prompt runtime có dòng `High Turnover (0.81 > inf)`: `_expression_agent` chưa
truyền `evaluation_policy` đang hoạt động vào `AlphaGenerator`, nên ngưỡng
được format bằng fallback vô hạn thay vì policy thực tế.

Audit prompt cũng phát hiện remediation feedback có thể đưa tên operator hoặc
cách sửa cụ thể từ reflection/error text vào prompt. Điều này vi phạm
`docs/dev_rules/LLM_PROMPT_RULES.md`: feedback chỉ được nêu metric, contract,
trade-off và chẩn đoán khách quan.

### SCOPE VÀ ACCEPTANCE CRITERIA

- Truyền đúng `GraphStateModel.evaluation_policy` vào mọi đường gọi generation
  chính của `expression_agent`; prompt phải hiển thị ngưỡng động của policy và
  không hiển thị `inf` khi policy có giá trị.
- Chuẩn hóa remediation feedback thành chẩn đoán generic, không chứa tên
  operator/công thức sửa lỗi cụ thể; không làm mất metric, reason code hoặc
  catalog contract cần thiết để LLM tự quyết định cấu trúc.
- Regression tests phải kiểm tra policy forwarding và prompt compliance.
- Không thay đổi threshold, catalog, browser adapter hoặc submission behavior.

### RỦI RO VÀ ROLLBACK

Rủi ro chính là prompt mất thông tin remediation hữu ích nếu sanitizer quá
mạnh; regression test phải giữ lại reason code/metric và các contract-level
diagnostics. Rollback bằng revert commit sửa audit này; không reset branch hoặc
ghi đè checkpoint runtime.

### PROCESS GAP

Các thay đổi feedback trước audit đã được implement trước khi cập nhật plan và
không có bước delegate/independent audit theo `docs/dev_rules/CLAUDE.md`. Đây là
vi phạm quy trình đã xảy ra; lượt này khắc phục docs-first, thêm một lượt audit
độc lập ở fresh review context và ghi nhận gap trung thực, không coi gap lịch sử
là đã pass retroactively.

## IMPLEMENTATION EVIDENCE — 2026-09-11

- Commit chính: `3c11f21`; audit follow-up: `94d50fb`.
- Đã delegate ba scope disjoint cho semantic admission, holdout provenance và
  request identity; sau đó audit độc lập fresh context trên commit chính.
- Audit độc lập phát hiện ba điểm cần bổ sung và cả ba đã được disposition trong
  `94d50fb`: holdout derived không còn phụ thuộc execution mode; planner variant
  được chặn nếu sanitize thành request đã chạy; graph state và legacy checkpoint
  mặc định `enforced`.
- Regression/targeted suite: `86 passed`; `ruff check src tests main.py` pass;
  `compileall` pass; mypy các module mới/chạm trọng tâm pass trước follow-up.
- Full unit suite không được tuyên bố pass: đã chạy đến `286 passed` trước khi
  dừng tại hai test baseline ngoài scope (`context_compiler` ordering và prompt
  legacy chứa ví dụ field). Full mypy vẫn còn các lỗi baseline ở những vùng khác;
  không dùng các kết quả này làm bằng chứng live WQ submission.
- Không chạy lại REAL WQ submission sau fix để tránh quota/external side effect;
  acceptance về alpha id trên WQ vẫn là điều kiện chưa được xác nhận.
