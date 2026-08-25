# WorldQuant BRAIN — API được UI truy cập

**Trạng thái:** OBSERVED — read-only discovery, không phải public API contract
**Ngày cập nhật:** 2026-08-25
**Mục tiêu:** Ghi lại các route/API nghiệp vụ đã quan sát từ UI để làm input cho
contract validation; không suy diễn các write endpoint chưa được kiểm tra.
**Nguồn tham chiếu:** phiên Chrome đã đăng nhập; platform UI và network requests
được render trong phiên đó.
**Assumption:** endpoint, schema, quyền và selector có thể thay đổi; mọi live
automation phải xác minh lại trước khi dùng.
**Câu hỏi mở:** simulation/submission write contract, auth/CSRF, quota và
reconciliation flow cần được kiểm tra trong một phase có kiểm soát.
**Owner/agent:** WorldQuant research tooling
**Change log:** 2026-08-25 — tạo bản ghi read-only ban đầu.

Ngày kiểm tra: 2026-08-25
Phạm vi: `https://platform.worldquantbrain.com/` trong phiên Chrome đã đăng nhập sẵn.
API host quan sát được: `https://api.worldquantbrain.com`

## Phương pháp và giới hạn

- Mở các route chính trên UI, theo dõi request/resource do trình duyệt phát sinh và kiểm tra dữ liệu được render.
- Các biến động được viết dưới dạng template: `{user_id}`, `{competition_id}`, `{achievement_id}`, `{level}`.
- Không ghi token, cookie, thông tin xác thực hoặc ID tài khoản thực vào tài liệu.
- Không bấm các thao tác có thể thay đổi dữ liệu như `Simulate`, `Submit Alpha`, `Mark as Read`, tạo team hoặc cập nhật hồ sơ.
- Các endpoint bên dưới là những endpoint đã được UI gọi hoặc tải trong phiên kiểm tra; đây không phải tài liệu API công khai đầy đủ.
- Các request nghiệp vụ đọc được tải thành công trong UI; một số request nền còn có `OPTIONS` preflight. Telemetry/Sentry và asset tĩnh không được xem là API nghiệp vụ chính.

## Bootstrap dùng chung trên các trang đã đăng nhập

| Method | Endpoint | Vai trò quan sát được |
|---|---|---|
| GET | `/authentication` | Kiểm tra trạng thái xác thực của phiên |
| GET | `/configuration` | Cấu hình platform |
| GET | `/captcha` | Tài nguyên/trạng thái CAPTCHA |
| GET | `/users/{user_id}` | Hồ sơ người dùng hiện tại |
| GET | `/users/self/agreements` | Các thỏa thuận của người dùng |
| GET | `/users/self/tutorial/summary` | Tóm tắt tiến độ tutorial |
| GET | `/users/self/messages?order=-dateCreated&limit=5` | Các message mới nhất |
| GET | `/users/{user_id}/settings/simulation` | Cài đặt mô phỏng |
| GET | `/users/{user_id}/alphas` | Danh sách alpha của người dùng |
| GET | `/users/self/messages/summary` | Số lượng/tóm tắt message |
| GET | `/users/{user_id}/competitions` | Trạng thái tham gia competition của người dùng |
| GET | `/simulations` | Dữ liệu mô phỏng dùng bởi editor/list UI |
| GET | `/users/self/teams?status=ACTIVE%1fPENDING&members.self.status=ACCEPTED&order=-dateCreated` | Team active/pending mà người dùng đã chấp nhận |
| GET | `/users/self/teams?status=ACTIVE%1fPENDING&members.self.status=PENDING&order=-dateCreated` | Lời mời/team pending |
| GET | `/users/self/teams?status=COMPLETED%1fTERMINATED&order=-dateCreated` | Team đã hoàn tất/kết thúc |

## Theo màn hình UI

### Simulate — `/simulate`

| Method | Endpoint | Ghi chú |
|---|---|---|
| GET | `/operators` | Danh sách operator cho expression editor |
| GET | `/data-fields?instrumentType=EQUITY&region=USA&delay=1&universe=TOP3000` | Field suggestions/dữ liệu cho editor |
| GET | `/suggest/fields` | Gợi ý field trong editor |
| GET | `/users/self/streak` | Streak hiển thị trên màn hình |
| OPTIONS | `/users/{user_id}/alphas` | Preflight quan sát được trước request alpha |
| OPTIONS | `/simulations` | Preflight quan sát được trước request simulation |

Các tab `Code`, `Results`, `Settings` đã được mở ở chế độ chỉ đọc. Khi chưa mô phỏng alpha, UI hiển thị “Simulate an alpha to view the results here” và không phát sinh thêm endpoint nghiệp vụ.

### Alphas — `/alphas/unsubmitted`

| Method | Endpoint | Ghi chú |
|---|---|---|
| GET | `/users/{user_id}/alphas` | Bảng alpha, gồm unsubmitted/submitted theo UI |
| GET | `/users/self/alphas/summary` | Tổng hợp alpha |

Asset competition được tải trong bảng alpha:

- `GET /competitions/{competition_id}/icon`

### Learn — `/learn`

| Method | Endpoint | Ghi chú |
|---|---|---|
| GET | `/tutorials?limit=50` | Danh sách tutorial |
| GET | `/video-courses` | Danh sách khóa học/video |
| GET | `/data-fields/summary` | Thống kê field dùng ở Learn |
| GET | `/suggest/fields` | Gợi ý field |

### Data — `/data`

| Method | Endpoint | Ghi chú |
|---|---|---|
| GET | `/data-categories` | Các category/dataset summary |

### Data sets — `/data/data-sets`

| Method | Endpoint |
|---|---|
| GET | `/data-sets?delay=1&instrumentType=EQUITY&limit=20&offset=0&region=USA&universe=TOP3000` |
| GET | `/data-categories` |

### Data fields — `/data/data-fields`

| Method | Endpoint |
|---|---|
| GET | `/data-fields?delay=1&instrumentType=EQUITY&limit=20&offset=0&region=USA&universe=TOP3000` |
| GET | `/data-categories` |

### Competitions — `/competitions`

| Method | Endpoint | Ghi chú |
|---|---|---|
| GET | `/competitions?limit=10&offset=0` | Danh sách competition và phân trang |

### Competition detail — `/competition/challenge`

| Method | Endpoint |
|---|---|
| GET | `/competitions/challenge/banner` |
| GET | `/competition-levels` |
| GET | `/competitions/challenge/boards/leader` |
| GET | `/competitions/challenge` |
| GET | `/competitions/challenge/logo` |
| GET | `/competition-levels/{level}/icon` |

### Competition detail — `/competition/{competition_id}`

Đã kiểm tra với competition `IQC2026S3`.

| Method | Endpoint |
|---|---|
| GET | `/competitions/{competition_id}/banner` |
| GET | `/competition-levels` |
| GET | `/competitions/{competition_id}/boards/leader` |
| GET | `/competitions/{competition_id}` |
| GET | `/competitions/{competition_id}/logo` |
| GET | `/competitions/{competition_id}/boards/leader?limit=30&offset=0&aggregate=team` |
| GET | `/users/{user_id}/image` |

`/users/{user_id}/image` được dùng để tải avatar trong leaderboard; `{user_id}` ở đây có thể là user khác xuất hiện trong bảng xếp hạng.

### Team — `/team/active`, `/team/past`, `/team/invitations`

Ba màn hình đều tải các endpoint team trong phần bootstrap ở trên, cụ thể là ba biến thể `/users/self/teams?...`. Trong phiên hiện tại không có team đang tham gia nên không quan sát được endpoint detail của một team cụ thể.

### Profile performance — `/profile/performance`

| Method | Endpoint |
|---|---|
| GET | `/users/self/achievements` |
| GET | `/users/self/activities` |
| GET | `/users/self/activities/simulations` |
| GET | `/users/self/activities/submissions` |

### Profile achievements — `/profile/achievements`

| Method | Endpoint |
|---|---|
| GET | `/users/self/achievements` |
| GET | `/achievements/{achievement_id}/icon` |

### Profile agreements — `/profile/agreements`

| Method | Endpoint |
|---|---|
| GET | `/users/self/agreements` |
| GET | `/competitions/challenge/logo` |

### Messages — `/messages/announcements`, `/messages/notifications`

| Method | Endpoint |
|---|---|
| GET | `/users/self/messages?type=ANNOUNCEMENT&order=-dateCreated&limit=10&offset=0` |
| GET | `/users/self/messages?type=NOTIFICATION&order=-dateCreated&limit=10&offset=0` |
| GET | `/users/self/messages/summary` |

### IQC, Consultant program và Referral

- `/iqc` và `/consultant-program/` chủ yếu là trang nội dung/marketing; ngoài bootstrap chung không quan sát được API nghiệp vụ riêng trong lần kiểm tra.
- `/referral` không render nội dung nghiệp vụ trong phiên hiện tại; chỉ quan sát được bootstrap chung và CAPTCHA.
- `Community`, `FAQ` và `Support` dẫn sang `support.worldquantbrain.com`, là host khác và không được gộp vào danh sách API của platform này.

## Các endpoint ghi dữ liệu chưa kiểm tra

UI có các nút `Simulate`, `Submit Alpha`, `Mark as Read`, tạo/chỉnh sửa team và cập nhật hồ sơ. Những nút này có khả năng phát sinh `POST`, `PATCH` hoặc `DELETE`, nhưng không được bấm để tránh thay đổi dữ liệu trong tài khoản. Vì vậy tài liệu này chỉ xác nhận các request đọc và preflight đã quan sát, không khẳng định toàn bộ write API của platform.

## Tóm tắt nhanh

- API nghiệp vụ nằm dưới `https://api.worldquantbrain.com`.
- Phần lớn endpoint UI quan sát được dùng `GET`.
- Query chính phụ thuộc context UI: `instrumentType`, `region`, `delay`, `universe`, `limit`, `offset`, trạng thái team và loại message.
- Không nên dùng trực tiếp các endpoint này nếu chưa xử lý cơ chế xác thực, CSRF/CORS, rate limit và quyền truy cập tương ứng của tài khoản.
