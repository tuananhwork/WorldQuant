# Quy tắc Git

**Ngày cập nhật:** 2026-10-28 — khớp quy trình thực tế: agent làm việc trên branch được giao, autosave trong phiên cloud, CI GitHub có thể hết quota.

## Branch

- `main` là branch mặc định và luôn ở trạng thái chạy được.
- Người: branch ngắn hạn `feat/*`, `fix/*`, `docs/*`, `test/*`, `chore/*`, `refactor/*`.
- Agent: chỉ commit/push lên branch được giao trong phiên (ví dụ `refactor/long-files-and-dead-code`); không tự tạo PR nếu chưa được yêu cầu.
- Không đưa secret, `.env`, database (`data/*.db`), checkpoint, cache, log hay `.local/` vào commit.

## Commit

- Conventional Commits: `<type>(<scope>): <message>` với `feat`, `fix`, `docs`, `test`, `refactor`, `chore`, `ci`, `perf`.
- Commit nhỏ, độc lập, message mô tả đúng thay đổi; không dùng `update`, `fix stuff`.
- Ngoại lệ duy nhất cho message `wip:` là `scripts/autosave_push.sh`: trong container cloud có thể bị thu hồi bất cứ lúc nào, script commit `wip: autosave <time>` định kỳ để không mất code. Commit có chủ đích vẫn phải viết message chuẩn; các commit autosave được squash khi merge vào `main`.

## Kiểm tra trước khi commit/push

```bash
git status && git diff
uv run ruff check src tests main.py
uv run mypy src/brain_research main.py
uv run pytest tests/unit/<file_liên_quan>.py -q            # vòng TDD
uv run pytest tests/unit -m "not slow" -q -p no:cacheprovider   # trước khi push thay đổi src (chạy nền)
git add <files> && git commit -m "type(scope): message"
git push -u origin <branch>
```

- Khi CI GitHub đỏ do hết quota Actions (private repo), kiểm chứng bằng các lệnh local ở trên và ghi rõ trong báo cáo; không push commit rỗng hay re-run để "kích" CI.

## Đồng bộ

- Trước khi đồng bộ: `git pull --ff-only`.
- Chỉ rebase branch local chưa chia sẻ; branch đã có người khác dùng thì merge.
- Rewrite history trên remote chỉ khi thật sự cần, bằng `git push --force-with-lease`.
