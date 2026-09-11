# Kế hoạch sửa root cause trước lượt chạy night live submission

- **Trạng thái:** ACTIVE
- **Ngày cập nhật:** 2026-09-12
- **Mục tiêu:** Sửa tối thiểu các lỗi đã được audit bằng evidence thực tế trong run `run-live-alpha-05`, để lượt chạy `night-20260911-01` không mô phỏng hoặc tiến tới submit khi contract dữ liệu chưa hợp lệ và không làm mất lineage/policy context.
- **Nguồn tham chiếu:** Audit subagent `gpt-5.6-luna`, Langfuse trace `b1226c2acb4e0b3db57d8eb0717dce2e`, `docs/dev_rules/CLAUDE.md`, `docs/dev_rules/LLM_PROMPT_RULES.md`.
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

## Acceptance criteria

- Candidate có `UNSUPPORTED` hoặc `PARTIAL` field contract bị chặn trước `browser_simulate` trong autonomous/live mode.
- Hypothesis prompt chứa allocation context và giá trị từ `evaluation_policy`; test chứng minh không lấy threshold từ `policy` execution.
- Candidate sinh từ một experiment plan giữ đúng `plan_id` và `hypothesis_id`.
- Test prompt không còn exact sample alpha/formula priming hoặc remediation chỉ định operator.
- Test terminal summary ghi `simulation_attempted=false` và `evaluation_status=NOT_ATTEMPTED` cho candidate bị chặn trước simulation, trong khi run aggregate không bị ghi đè.
- Lệnh kiểm thử mục tiêu chạy pass; thay đổi được commit riêng trên branch `fix/live-alpha-submission-loop-20260911`.
- Run live không được ghi nhận model khác luna, candidate fixture, hoặc iteration terminal thiếu `completed_at`.

## Rủi ro, rollback và stop condition

- **Rủi ro:** Gate chặt hơn có thể làm lượt chạy fail closed khi catalog thiếu metadata; đây là kết quả an toàn và cần evidence catalog mới trước khi nới gate.
- **Rollback:** Revert commit fix này nếu test regression chứng minh contract fixture bị phá; không revert các commit lịch sử hoặc thay đổi không thuộc scope.
- **Stop condition:** Nếu live WQ API/catalog/submit contract không xác minh được, dừng lượt chạy ở gate tương ứng; không dùng simulation success để kết luận REAL submission.
