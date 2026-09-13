# Báo cáo lượt chạy thật trước remediation

**Ngày:** 2026-09-13  
**Run ID:** `run-eddd159a-f79a-448a-a925-7e3c548dae22`  
**Nguồn evidence:** SQLite `.local/brain-research.db`; không dùng browser.  
**Mục đích:** baseline để đối chiếu với implementation sau commit remediation.

## Trạng thái cuối

Lượt chạy kết thúc graceful sau khi process cũ bị treo không ghi thêm DB ở
`persist_memory`. SIGTERM đã kích hoạt terminal handler và DB ghi:

```text
status=COMPLETED_WITHOUT_SUBMISSION
terminal_gate=persist_memory
terminal_reason=COMPLETED_WITHOUT_SUBMISSION
simulation_attempted=true
simulation_status=SUCCEEDED
evaluation_status=FAILED
submission_attempted=false
submission_status=NOT_SUBMITTED
```

Process bắt đầu lúc `2026-09-13 09:30:23` (DB UTC), trước commit
`a328b1c` lúc `2026-09-13 10:02:22` (UTC). Vì vậy đây là baseline của code
trước remediation; không dùng nó để kết luận behavior của commit mới.

## Kết quả định lượng

| Chỉ số | Kết quả |
|---|---:|
| Candidate đã evaluate | 20 |
| Candidate còn `STATIC_VALID` chưa simulate | 1 |
| Simulation | 20, đều `REAL` và reconcile `SUCCEEDED` |
| Evaluation pass | 0/20 |
| Best Sharpe | 0.61 |
| Best Fitness | 0.33 |
| Submission operation của run | 0 |
| Audit event | 156 |

Các rejection chính trong DB là `THRESHOLD_FAILED:sharpe`,
`THRESHOLD_FAILED:fitness`, `WQ_CHECK_FAILED:CONCENTRATED_WEIGHT` và ở một
số candidate là `LOW_SUB_UNIVERSE_SHARPE`. Không có alpha nào của run đủ điều
kiện để đi vào submit.

## Trace end-to-end quan sát được

Luồng node đã đi qua đầy đủ các chặng chính:

```text
load_policy
 -> load_catalog
 -> research_agent
 -> research_manager
 -> hypothesis_agent
 -> planner_agent
 -> expression_agent
 -> static_validate
 -> dedupe
 -> browser_simulate / external result reconcile
 -> evaluate
 -> analyze
 -> research_decision
 -> persist_memory
```

Sau mỗi vòng reject, hệ thống tiếp tục tạo candidate mới; DB ghi nhiều lần
`MUTATION_EMPTY`, sau đó chuyển sang `HYPOTHESIS_ACCEPTED` và lập kế hoạch
mới. Đây là dấu hiệu remediation không tạo được biến đổi expression hữu ích,
dù routing node không bị mất.

Evidence forward-data đáng chú ý:

- Hypothesis card có đủ 8 required intents và `field_intent_map.status=SUPPORTED`.
- Expression coverage của một nhánh chỉ có `returns` và `volatility`, thiếu
  nhiều intent của hypothesis; tức field selection không được bảo toàn thành
  semantic coverage của expression.
- Candidate cuối trong state là `STATIC_VALID`, queue đã rỗng sau khi
  shutdown, nhưng không có evaluation/submission tương ứng.
- `diagnostic_feedback` chứa các chỉ dẫn như smoothing, ranking và safe
  denominator, nhưng các candidate sau đó vẫn lặp cấu trúc cộng/rank hoặc
  gặp concentrated weight; feedback chưa được chuyển thành mutation có thể
  kiểm chứng.

## Kết luận baseline

Không phải lỗi thiếu simulate hay mất trace. Lỗi chính của baseline nằm ở
hiệu quả nghiên cứu và truyền ngữ nghĩa giữa các node:

1. Hypothesis/field binding đầy đủ trên giấy nhưng expression thực tế không
   bao phủ các intent bắt buộc.
2. `analyze -> research_decision -> expression_agent` chưa biến failure
   diagnostics thành một mutation khác biệt, có bounded risk control.
3. Loop có thể giữ process sống tại `persist_memory` sau khi đã có candidate
   reject; terminal state chỉ được ghi khi shutdown.
4. Không có pass candidate nên submit gate đúng ra không được mở.

Commit tiếp theo phải chạy lại cùng các invariant này bằng run ID mới, với
evidence DB tách biệt và chỉ được coi là thành công khi có
`submission_operations.status=SUCCEEDED`, `alpha_id` thật và event reconcile
tương ứng.
