# Quy tắc AI sinh tài liệu dự án

**Trạng thái:** ACTIVE
**Ngày cập nhật:** 2026-08-25
**Mục tiêu:** Chuẩn hóa ngôn ngữ, vị trí, provenance và quyền ghi của agent khi
sinh tài liệu dự án.
**Nguồn tham chiếu:** yêu cầu workspace và quy ước thư mục hiện hành.
**Assumption:** `docs/` là root duy nhất cho tài liệu dự án; code/runtime artifact
không thuộc phạm vi của rule này.
**Câu hỏi mở:** có cần thêm loại thư mục tài liệu nào ngoài mapping hiện tại hay không.
**Người/agent tạo:** Codex
**Change log:** 2026-08-25 — chuẩn hóa semantic theo loại tài liệu và loại bỏ
đường dẫn project-specific legacy.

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

Mọi quyết định kiến trúc, công nghệ hoặc thay đổi quy trình vận hành lớn của hệ thống
**bắt buộc phải được tài liệu hóa** để các AI agent và developer kế thừa có đầy đủ ngữ cảnh:

1. **Một file riêng cho mỗi quyết định lớn:**
   - Mỗi quyết định lớn phải được lưu trong 1 file mới độc lập: `docs/decisions/<kebab-case-slug>.md`.
   - Cấu trúc chuẩn gồm: Metadata bắt buộc, Bối cảnh & Vấn đề thực tế (với dẫn chứng/probe kiểm chứng), Các phương án cân nhắc (Tradeoffs), Quyết định chốt, Tác động kiến trúc, Kế hoạch kiểm chứng và Rollback.
2. **Cơ chế quản lý Timeline Decisions (`docs/decisions/README.md`):**
   - Bắt buộc duy trì file index tổng hợp cùng cấp: `docs/decisions/README.md`.
   - Mỗi khi tạo một quyết định mới, **phải cập nhật bảng Timeline** trong `docs/decisions/README.md` gồm:
     - `Ngày` (Date)
     - `Mã / Quyết định` (Tên file kèm liên kết markdown)
     - `Trạng thái` (DRAFT / PROPOSED / APPROVED / ACTIVE / SUPERSEDED)
     - `Tóm tắt` (Mục tiêu cốt lõi trong 1-2 câu)
     - `Phạm vi / Tác động` (Các module/agent bị ảnh hưởng)
   - File `README.md` này là nguồn tra cứu dòng thời gian duy nhất (Single Source of Truth) giúp AI coding nắm bắt lịch sử quyết định nhanh chóng mà không cần duyệt toàn bộ cây thư mục.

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
