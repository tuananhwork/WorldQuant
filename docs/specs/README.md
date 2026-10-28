# docs/specs — tài liệu theo thời điểm

**Trạng thái:** ACTIVE
**Ngày cập nhật:** 2026-10-28

Các file trong thư mục này ghi lại kế hoạch/đặc tả **tại thời điểm viết**. Trường `Trạng thái` của phần lớn file cũ (PROPOSED, IN_PROGRESS, DRAFT từ 2026-09/10) không được cập nhật sau khi công việc kết thúc, nên **không** phải chỉ dẫn hiện hành.

Nguồn sự thật hiện tại, theo thứ tự ưu tiên:
1. Code và test trong `src/brain_research/`, `tests/`.
2. Quy tắc trong `docs/dev_rules/`.
3. Quyết định trong `docs/decisions/` (index: `docs/decisions/README.md`; ADR có ID lớn hơn thắng).
4. Vận hành: `docs/ops/worldquant-brain-runtime.md`.

Khi một tài liệu ở đây mâu thuẫn với các nguồn trên, tin các nguồn trên. Tài liệu mới phải đóng trạng thái (`COMPLETED` / `ABANDONED` / `SUPERSEDED by <ADR|file>`) khi công việc kết thúc (`docs/dev_rules/AI_DOCUMENT_RULES.md`).
