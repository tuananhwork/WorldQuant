# Quy tắc Git

- `main` là branch mặc định và luôn ở trạng thái chạy được.
- Tạo branch ngắn hạn cho thay đổi: `feat/*`, `fix/*`, `docs/*`, `test/*`,
  `chore/*`.
- Remote chính của dự án là private repository trên GitHub; không đưa secret,
  `.env`, database, cache, log hoặc artifact local vào commit.
- Dùng Conventional Commits: `<type>(<scope>): <message>` với `feat`, `fix`,
  `docs`, `test`, `refactor`, `chore`, `ci`, `perf`.
- Commit nhỏ, độc lập; không dùng message mơ hồ như `update`, `fix stuff`,
  `WIP`.

```bash
git switch main
git switch -c feat/<name>
git status
git diff
uv run pytest -q
uv run ruff check .
git add <files>
git commit -m "type(scope): message"
git push -u origin feat/<name>
```

- Trước khi đồng bộ: `git pull --ff-only`.
- Chỉ rebase branch local chưa chia sẻ.
- Khi cập nhật branch đã tồn tại trên remote, ưu tiên
  `git push --force-with-lease` nếu việc rewrite history thực sự cần thiết.
