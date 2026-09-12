# Kế hoạch sửa root cause trước lượt chạy night live submission

- **Trạng thái:** ACTIVE
- **Ngày cập nhật:** 2026-09-12
- **Mục tiêu:** Sửa tối thiểu các lỗi đã được audit bằng evidence thực tế trong các run `run-live-alpha-05` và `night-20260911-05`, để lượt chạy live không mô phỏng hoặc tiến tới submit khi contract dữ liệu chưa hợp lệ và không làm mất lineage/policy context.
- **Nguồn tham chiếu:** Audit subagents `gpt-5.6-luna`, Langfuse traces `b1226c2acb4e0b3db57d8eb0717dce2e` và `57c5a3e670eded30358b8a60de6f26ba`, `docs/dev_rules/CLAUDE.md`, `docs/dev_rules/LLM_PROMPT_RULES.md`.
- **Giả định:** Catalog live và credential runtime hiện tại tiếp tục khả dụng; việc sửa gate không được biến dữ liệu chưa xác minh thành dữ liệu authoritative.
- **Câu hỏi mở:** Nếu catalog live không có mapping authoritative cho intent của hypothesis, lượt chạy phải fail closed và không được coi là submission.
- **Người/agent tạo:** Codex
- **Change log:** 2026-09-12 — ghi nhận scope fix tối thiểu sau audit run `run-live-alpha-05`.

## Phạm vi

1. Enforce semantic field gate ở đường đi autonomous/live direct API; state runtime ghi rõ `adapter_mode=direct_api`, còn fixture/observability giữ semantics kiểm thử và không được coi là external submission.
2. Truyền allocation theme/objective và evaluation policy động vào hypothesis prompt; không đọc threshold từ execution policy.
3. Bảo toàn `plan_id` khi expression agent tạo candidate và ghi lineage rõ ở trace.
4. Làm terminal summary phân biệt run aggregate với terminal candidate khi candidate chưa được simulation.
5. Loại bỏ các sample formula/operator và chỉ dẫn remediation mang tính prescriptive khỏi prompt bị audit phát hiện.
6. Live runtime bắt buộc resolved LLM model là `gpt-5.6-luna`, bảo toàn memory counts, dùng allocation làm context authoritative, không phát sinh candidate fixture và ghi nhận thời điểm terminal.
7. Chuẩn hóa memory ở mọi graph boundary kể cả khi runtime cung cấp `ResearchMemory` object; candidate identity top-level và nested phải đồng nhất.
8. Ghi experiment ledger cùng transaction flow trước memory persistence; terminal summary phải phản ánh lịch sử simulation/evaluation và `NOT_SUBMITTED` rõ ràng.
9. Không để allocation đã chọn `FUNDAMENTAL_VALUATION` tiếp tục dùng hypothesis/category của theme khác; candidate phải mang target categories/keywords của allocation trước khi lập card và gọi WQ.
10. Persist `current_hypothesis` kể cả khi graph chưa đưa nó vào danh sách `hypotheses`; status candidate/evaluation và graph terminal state phải được phản ánh nhất quán.

## Acceptance criteria

- Candidate có `UNSUPPORTED` hoặc `PARTIAL` field contract bị chặn trước `browser_simulate` trong autonomous/live mode.
- Hypothesis prompt chứa allocation context và giá trị từ `evaluation_policy`; test chứng minh không lấy threshold từ `policy` execution.
- Candidate sinh từ một experiment plan giữ đúng `plan_id` và `hypothesis_id`.
- Test prompt không còn exact sample alpha/formula priming hoặc remediation chỉ định operator.
- Test terminal summary ghi `simulation_attempted=false` và `evaluation_status=NOT_ATTEMPTED` cho candidate bị chặn trước simulation, trong khi run aggregate không bị ghi đè.
- Lệnh kiểm thử mục tiêu chạy pass; thay đổi được commit riêng trên branch `fix/live-alpha-submission-loop-20260911`.
- Run live không được ghi nhận model khác luna, candidate fixture, hoặc iteration terminal thiếu `completed_at`.
- Với allocation mismatch, downstream hypothesis phải được pivot sang target contract của allocation hoặc fail closed có lý do rõ; không được âm thầm simulate theme khác.
- Mỗi hypothesis đang được downstream sử dụng phải có relational row cùng run; candidate sau evaluation không còn `STATIC_VALID`.

## Rủi ro, rollback và stop condition

- **Rủi ro:** Gate chặt hơn có thể làm lượt chạy fail closed khi catalog thiếu metadata; đây là kết quả an toàn và cần evidence catalog mới trước khi nới gate.
- **Evidence mới:** Run `night-20260911-05` tạo 4 simulation REAL nhưng cả 4 evaluation fail (Sharpe/fitness và distinct holdout); không có `submission_operations`, `submit_preflight`, `browser_submit` hay OS confirmation. Allocation `FUNDAMENTAL_VALUATION` vẫn lệch với volatility/liquidity expressions. Ledger đã có 4 rows; relational `research_hypotheses` vẫn thiếu row của hypothesis được tham chiếu.
- **Evidence bổ sung:** Run `night-20260911-06` tạo 4 simulation REAL thành công và 1 API reject `lookback=0`; mọi evaluation đều fail và không có submission. Guard alignment trước đó chỉ bao phủ pivot/current-hypothesis branch, còn nhánh LLM-generated initial hypothesis vẫn cho phép card `Price Volume` dưới allocation `FUNDAMENTAL_VALUATION`; cần áp dụng cùng contract ở mọi nhánh tạo hypothesis.
- **Evidence bổ sung:** Run `night-20260911-07` vẫn ghi card `Price Volume` vì hypothesis fallback sau log divergence chưa đi qua alignment. Đồng thời candidate projections 2–5 giữ `STATIC_VALID` do repository chỉ INSERT khi candidate ID đã tồn tại; relational `research_hypotheses` vẫn thiếu row khi chỉ còn hypothesis ID trong experiments/packet.
- **Evidence bổ sung:** Run `night-20260911-08` đã có simulation REAL và lineage/ledger nhưng evaluation fail; terminal summary lại ghi `simulation_attempted=false`/null sau khi graph clear simulation state, và hypothesis/card ID terminal lệch experiment ID. Allocation contract cần thay hoàn toàn stale keywords/intents, không merge signal cũ vào target mới.
- **Evidence bổ sung:** Run `night-20260911-09` tạo 12 simulation REAL nhưng exit `139` sau loop vô hạn; DB/trace còn `RUNNING` vì route `NEW_HYPOTHESIS` trả về `persist_memory`, node này xóa decision rồi quay lại `research_decision`. Route phải chuyển trực tiếp sang hypothesis flow và so sánh decision theo enum/string.
- **Evidence bổ sung:** Run `night-20260911-10` đã loại bỏ loop và terminal đúng aggregate, nhưng sau `NEW_HYPOTHESIS` vẫn dùng candidate/card/plan/hypothesis cũ cho experiment; hypothesis mới được persist nhưng hypothesis ID cũ trong experiment thiếu relational row. Cần reset candidate pending trước expression generation và bảo toàn mọi hypothesis ID được experiment tham chiếu.
- **Evidence bổ sung:** Run `night-20260911-11` xác nhận candidate pending/card mới đã được rebinding và không còn loop; 5 simulation REAL đều fail evaluation. Terminal candidate vẫn bị lấy từ experiment cũ (`EVALUATED`) thay vì active pending candidate (`BLOCKED`), graph status/ended-at chưa terminal, và memory snapshot/finding chưa bao phủ lineage mới.
- **Evidence bổ sung:** Run `night-20260911-12` tạo 4 simulation REAL nhưng planner ném `ValueError: no catalog-valid low-performance intervention is available`; CLI exit `1`, DB/checkpoint còn `RUNNING` và `terminal_summary=null`. Đây là fail-closed đúng về submission nhưng sai về terminal persistence; planner phải biến exhaustion thành `BLOCKED` có summary.
- **Evidence bổ sung:** Run `night-20260911-13` terminal hóa an toàn với 4 simulation REAL nhưng các experiment vẫn tham chiếu `hyp-75e47d6a648b` thuộc run cũ, trong khi hypothesis mới chỉ xuất hiện sau đó. Hypothesis ID/lineage phải được scope theo run trước khi tạo card và experiment, tránh cross-run reuse.
- **Evidence bổ sung:** Run `night-20260911-14` terminal hóa `BLOCKED` sau 4 simulation REAL; WQ tạo các alpha `le8Exkol`, `0mRxoAXr`, `le8Ex3wN`, `blRJpbwM` nhưng evaluation đều dưới ngưỡng (Sharpe `0.19–0.64`, fitness `0.09–0.26`), không có submission/preflight/browser/OS confirmation. Graph status và aggregate simulation count đã đúng, nhưng terminal summary còn lấy `candidate_disposition=GENERATED`, `decision=null` và cần ưu tiên active pending candidate/decision; hypothesis/card active cũng phải giữ parity với allocation khi chuyển sang nhánh blocked.
- **Evidence bổ sung:** Run `night-20260911-15` đã sửa đúng terminal summary (`decision=NEW_HYPOTHESIS`, `candidate_disposition=BLOCKED`, aggregate simulation/evaluation và `NOT_SUBMITTED`), với 4 simulation REAL nhưng 0 submission. Tuy nhiên cả 4 experiment vẫn dùng hypothesis/card “Signal Correlation” (analyst, sentiment, price/volume, volatility) trong khi opportunity `opp-fundamen-f18de3` của allocation `FUNDAMENTAL_VALUATION` yêu cầu Enterprise Multiple/Cash Flow Yield Spread và các category/keyword fundamental cụ thể. Pivot hypothesis sau evaluation fail không sinh candidate; cần truyền exact opportunity contract tới mọi nhánh tạo hypothesis/card, fail closed trước WQ simulation khi lệch contract, và cập nhật card hash trước parity validation.
- **Evidence bổ sung:** Run `night-20260911-16` bị gián đoạn sau 18 simulation REAL (17 external IDs distinct, 17 evaluation durable; evaluation thứ 18 chỉ còn trong checkpoint), tại `analyze` sau route `after_simulation`; DB/iteration vẫn `RUNNING`, `completed_at` và `terminal_summary` còn null, không có submission. Năm hypothesis/card được tạo nhưng một card (`hyp-1766c...`) mất toàn bộ keyword enterprise-value/FCF và rơi về intents generic; các card còn lại cũng không giữ đủ opportunity categories/30 candidate fields. Cần finalizer ở run boundary để reconcile latest state và terminal hóa khi continuation bị interruption/timeout, đồng thời materialize và validate immutable opportunity contract trước mọi `browser_simulate`.
- **Evidence bổ sung:** Run `night-20260911-17` đã fail-closed đúng tại `ALLOCATION_CONTRACT_BLOCKED`, persisted `BLOCKED` với completed time, 4 simulation REAL thành công và 1 WQ validation reject (`lookback=0`), 4 evaluation fail, 0 submission. Tuy vậy audit xác nhận nhánh `NEW_HYPOTHESIS` vẫn để model ghi đè contract: final hypothesis/card/packet mất toàn bộ allocation keywords, plan chỉ còn generic intents và expression dùng các field ngoài opportunity; cần rebind contract một lần nữa ở branch boundary và truyền contract vào plan/expression context, đồng thời kiểm tra candidate-field propagation trước WQ.
- **Rollback:** Revert commit fix này nếu test regression chứng minh contract fixture bị phá; không revert các commit lịch sử hoặc thay đổi không thuộc scope.
- **Stop condition:** Nếu live WQ API/catalog/submit contract không xác minh được, dừng lượt chạy ở gate tương ứng; không dùng simulation success để kết luận REAL submission.
