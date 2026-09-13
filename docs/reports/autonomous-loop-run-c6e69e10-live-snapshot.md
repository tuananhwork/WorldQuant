# Báo cáo live run `run-c6e69e10-0fc8-409f-aeb2-5f491cbac98a`

## Metadata

- **Trạng thái:** COMPLETED_WITHOUT_SUBMISSION
- **Ngày cập nhật:** 2026-09-13
- **Mục tiêu:** Kiểm chứng durable timeout reconciliation và terminal flow sau
  commit `b7f9285`.
- **Nguồn tham chiếu:** `.local/brain-research.db`, `.local/checkpoints.sqlite`,
  `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`, commit
  `b7f9285`.
- **Assumption:** Simulation có `execution_mode=REAL` và external alpha ID là
  evidence Direct API; không coi đó là submission.
- **Câu hỏi mở:** Candidate chất lượng thấp được dừng đúng budget; cần tiếp tục
  sửa diversity/semantic contract để tìm candidate pass.
- **Người/agent tạo:** Codex
- **Change log:** 2026-09-13 — ghi nhận terminal completed-without-submission
  và kiểm tra allocation/field forwarding.

## Evidence

- Allocation/hypothesis chọn theme `PRICE_MOMENTUM_REVERSAL`.
- Candidate contract giữ `field_intents=["volume", "returns"]`.
- `CANDIDATES_GENERATED` ghi `candidate_count=4`, `rejected_count=1`; duplicate
  được loại trước simulation.
- Hai candidate REAL đã hoàn tất:
  - `j23MkWAO`: Sharpe `-1.26`, Fitness `-0.74`;
  - `mLglng05`: Sharpe `-0.18`, Fitness `-0.05`.
- Không có candidate đạt evaluation gate, không có robustness hoặc submission
  preflight, và không có submission operation mới cho run này.
- Run kết thúc ở `persist_memory` với
  `status=COMPLETED_WITHOUT_SUBMISSION`; đây là terminal status hợp lệ sau khi
  budget/queue policy dừng, không phải graph non-terminal.

## Contract finding từ optimizer cohort trước

SQLite của run `run-4b63a236…` cho thấy optimizer đã simulate các variant có
expression thêm field `accrued_liabilities_total`, mặc dù active hypothesis
contract chỉ có `volume` và `returns`. Các variant đó có Fitness `1.06` và
Sub-universe Sharpe `0.67` nhưng Sharpe `1.11`, WQ check `LOW_SHARPE`; chúng
không được submit. Dù vậy, việc optimizer tự ý đổi field family là một
semantic-forwarding violation và có thể làm tín hiệu gần pass nhưng không còn
đúng thesis.

## Kết luận

Timeout reconciliation chưa bị kích hoạt trong run này nhưng run đã terminalize
đúng. Alpha vẫn chưa được submit. Bước tiếp theo là ràng buộc optimizer variants
với active field-intent contract, sau đó chạy live cohort mới để đo lại chất
lượng và tiếp tục tới submission gate.
