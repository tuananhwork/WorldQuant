# Quy tắc AI sinh tài liệu dự án

**Trạng thái:** ACTIVE
**Ngày cập nhật:** 2026-10-28
**Mục tiêu:** Chuẩn hóa ngôn ngữ, vị trí, provenance và quyền ghi của agent khi
sinh tài liệu dự án.
**Nguồn tham chiếu:** yêu cầu workspace và quy ước thư mục hiện hành.
**Assumption:** `docs/` là root duy nhất cho tài liệu dự án; code/runtime artifact
không thuộc phạm vi của rule này.
**Câu hỏi mở:** có cần thêm loại thư mục tài liệu nào ngoài mapping hiện tại hay không.
**Người/agent tạo:** Codex
**Change log:**
- 2026-08-25 — chuẩn hóa semantic theo loại tài liệu và loại bỏ đường dẫn project-specific legacy.
- 2026-10-28 — ID và index ADR quản lý bằng `scripts/sync_decisions.py`; thêm quy tắc đánh dấu tài liệu deprecated thay vì để tài liệu lỗi thời trông như còn hiệu lực.

## Ngôn ngữ và vị trí

- PRD, plan, decision log, research report, runbook và daily report phải viết
  bằng tiếng Việt.
- Tài liệu phải nằm trong thư mục con trực tiếp dưới `docs/`, được chọn theo
  **loại tài liệu**, không theo tên project hoặc tên agent.
- Quy ước thư mục chuẩn:
  - `docs/prds/` — product requirements documents.
  - `docs/plans/` — implementation plans và execution plans.
  - `docs/specs/` — technical/API/data specifications.
  - `docs/research/` — research reports, source registries và evidence indexes.
  - `docs/decisions/` — architecture/operating decision records.
  - `docs/runbooks/` — vận hành, recovery và incident runbooks.
  - `docs/reports/` — daily/weekly/pilot reports.
  - `docs/dev_rules/` — rule và hướng dẫn dành cho agent/developer.
- Không tạo thư mục dạng `docs/<project>/`, `docs/<agent>/` hoặc bản sao rule ở
  thư mục feature. Nếu một feature có nhiều loại tài liệu, mỗi loại vẫn nằm ở
  thư mục chuẩn tương ứng và dùng chung feature slug trong tên file.
- Tên file dùng kebab-case; tên code, class, function và biến có thể dùng tiếng
  Anh theo convention của Python.

## Metadata bắt buộc

Mỗi tài liệu mới phải có: trạng thái, ngày cập nhật, mục tiêu, nguồn tham chiếu,
assumption, câu hỏi mở, người/agent tạo và change log ngắn. Tài liệu kỹ thuật
phải ghi thêm phạm vi, contract hoặc acceptance criteria khi phù hợp.

## Quy tắc quản lý Quyết định Kiến trúc & Vận hành (docs/decisions/)

Chỉ những quyết định kiến trúc cốt lõi, thay đổi công nghệ hoặc thay đổi quy trình vận hành lớn của toàn hệ thống mới cần tạo Decision Record mới.
- **TUYỆT ĐỐI KHÔNG** tạo ADR cho các lỗi phát sinh (bug fixes), tinh chỉnh prompt nhỏ, sửa type hints, hoặc thêm test cases cục bộ. Lịch sử commit Git và PR đã đủ để truy vết.
- Khi có quyết định kiến trúc lớn thật sự:

1. **Quy tắc đặt tên file bắt buộc (Mandatory File Naming Convention):**
   - Định dạng: `docs/decisions/<id>-<kebab-case-slug>.md`.
   - `<id>` lấy bằng `uv run python scripts/sync_decisions.py --next-id` (= max ID hiện có + 1).
   - Tuyệt đối **không** tạo file không có số thứ tự (như `worldquant-brain-*.md`, `alpha-*.md` hay `fix-*.md`).
   - Slug dùng tiếng Anh kebab-case, mô tả đúng bản chất kỹ thuật cốt lõi (ngắn gọn dưới 8 từ).
2. **Cấu trúc nội dung chuẩn của Decision Record:**
   - Tiêu đề: `# Quyết định Kiến trúc <id>: <Tiêu đề Tiếng Việt>`
   - Metadata bắt buộc ở đầu file:
     ```markdown
     **Trạng thái:** DRAFT | PROPOSED | APPROVED | ACTIVE | SUPERSEDED
     **Ngày cập nhật:** YYYY-MM-DD
     **Tác giả / Agent:** <Tên agent/role>
     **Mục tiêu:** <1-2 câu tóm tắt mục tiêu cốt lõi>
     **Nguồn tham chiếu:** <Danh sách file specs/plans/code liên quan>
     **Phạm vi tác động:** <Danh sách module/files bị ảnh hưởng>
     ```
   - Các phần nội dung bắt buộc:
     - `## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)` (kèm số liệu probe/audit cụ thể)
     - `## 2. Quyết định Kiến trúc (Architectural Decision)` (chi tiết giải pháp kỹ thuật)
     - `## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)` (trade-offs, backward compatibility)
     - `## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)`
3. **Index bắt buộc (`docs/decisions/README.md`) — chỉ cập nhật bằng script:**
   - Sau khi tạo ADR: `uv run python scripts/sync_decisions.py --add docs/decisions/<file>.md` hoặc `--reindex`.
   - Trước khi commit: `uv run python scripts/sync_decisions.py --check` phải pass (mọi file có trong bảng, thứ tự tăng dần theo ID).
   - Không sửa tay bảng Timeline.
4. **Thay thế quyết định:** khi ADR mới thay thế ADR cũ, đổi trạng thái ADR cũ thành `SUPERSEDED` và ghi ID thay thế; không xóa ADR cũ.

## Tài liệu lỗi thời (Deprecated)

- Tài liệu mô tả thành phần đã bỏ (ví dụ UI Dashboard `ui/`, browser-use/CDP runner) giữ nguyên chỗ nhưng dòng đầu sau tiêu đề phải là `**Trạng thái:** DEPRECATED — <lý do, ngày, tài liệu thay thế>`.
- Không trích dẫn tài liệu DEPRECATED làm căn cứ cho thay đổi mới.
- Plan/spec phải đóng trạng thái (`COMPLETED`, `ABANDONED` hoặc `SUPERSEDED by <ADR|file>`) trong cùng commit kết thúc công việc. Plan/spec cũ chưa đóng trạng thái được coi là lịch sử (`docs/plans/README.md`).
- Lệnh, đường dẫn và giá trị mặc định trong tài liệu ACTIVE phải khớp code hiện tại; khi đổi default trong `config.py` thì cập nhật `docs/ops/worldquant-brain-runtime.md` trong cùng commit.

## Tính trung thực của nội dung

- Không tự điền thông tin chưa kiểm chứng; ghi `TBD — cần xác minh qua ...`.
- Tách rõ `FACT`, `ASSUMPTION`, `PROPOSAL`, `DECISION` và `OPEN QUESTION`.
- Mọi claim research phải có source URI, publication date, as-of date và hash
  snapshot nếu claim được dùng để sinh alpha.
- Không đưa secret, cookie, token, password, raw credential hoặc dữ liệu cá nhân
  vào tài liệu, screenshot, prompt log hay artifact.
- Không biến fixture, mô phỏng hoặc giả định thành kết quả production/WorldQuant
  thật.

## Quyền ghi của agent

- Research Agent chỉ được ghi research artifact, source registry và research
  report trong `docs/research/`.
- Planner chỉ được ghi/đề xuất PRD, plan, decision log và runbook trong đúng
  thư mục loại tài liệu; không tự phê duyệt thay đổi phạm vi.
- Browser Agent chỉ được ghi evidence đã redact và operation report trong
  `docs/specs/` hoặc `docs/reports/` theo loại artifact.
- Không agent nào được tự sửa PRD/plan để làm cho một gate đã fail trở thành
  pass.
- Thay đổi phạm vi phải cập nhật PRD trước, rồi mới cập nhật plan và decision
  log liên quan.

## Kiểm tra trước khi hoàn tất

1. File nằm đúng thư mục loại tài liệu và viết bằng tiếng Việt.
2. Không có secret hoặc claim không có nguồn.
3. Không còn đường dẫn legacy dạng `docs/<project>/` hoặc bản sao rule.
4. Acceptance criteria có thể kiểm chứng.
5. Out-of-scope và open questions được ghi rõ.
6. Nếu là plan, mỗi bước có dependency, acceptance và rollback/stop condition.
