# Báo cáo audit warning đơn vị từ WorldQuant BRAIN

**Trạng thái:** VERIFIED — audit qua direct HTTP API, chưa triển khai remediation  
**Ngày cập nhật:** 2026-09-05  
**Mục tiêu:** Ghi nhận các pattern expression đang tạo check UNITS warning trên các alpha OS hiện có, làm cơ sở cho kế hoạch chặn warning trước simulation/submission.  
**Nguồn tham chiếu:** WorldQuant BRAIN Direct API endpoint GET /users/self/alphas?stage=OS&limit=100&offset=0; chi tiết từng alpha qua GET /alphas/{alpha_id}; code adapter tại src/brain_research/adapters/direct_api.py.  
**As-of:** 2026-09-05; account response reported 31 OS alphas.  
**Assumption:** Check UNITS và message do WorldQuant BRAIN engine phát ra là authoritative cho unit behavior; local compiler hiện chưa có đầy đủ unit metadata.  
**Câu hỏi mở:** Cần xác minh thêm unit contract của từng field/operator qua catalog live trước khi tự động rewrite expression.  
**Người/agent tạo:** Codex  
**Change log:** 2026-09-05 — tạo audit report từ API probe và phân loại pattern warning.

## Phạm vi và phương pháp

- Chỉ đọc dữ liệu alpha OS từ Direct API; không dùng browser automation.
- Không ghi credential, cookie, token hoặc raw authentication data vào tài liệu.
- Với mỗi alpha, đọc checks trong block is hoặc response alpha detail.
- Một record được xem là unit warning khi check có result WARNING hoặc nội dung chứa INCOMPATIBLE UNIT/UNIT[.

## Kết quả FACT

- Tổng số alpha OS được API trả về: 31.
- Alpha có unit warning: 14/31.
- Tổng số unit warning: 15.
- Tất cả warning quan sát được đều thuộc check name: UNITS.
- Không có kết luận rằng các alpha không warning là unit-safe cho mọi setting khác; kết quả chỉ đúng với response và settings đã probe.

## Phân loại pattern

### Pattern A — Numeric epsilon dimensionless được cộng vào expression có unit

Các dạng quan sát được:

- add(adv20, 0.001)
- add(ts_mean(volume, 60), 0.001)
- add(equity, 0.001)
- add(assets, 0.001)
- add(subtract(high, low), 0.001)

WQ thường báo input index 1 là Unit[], trong khi input còn lại là CSPrice, CSShare, TSPrice, hoặc tổ hợp price/share.

Alpha đại diện: Vk6JedeY, le8XARo5, QP3J2OzG, vRkqMXrb, O0r0zxg7, RRVJdv9g, vRjWoKeA, YP7VodKA, QP7xm6ZQ, xAjLOLdb, d5jJ6X0E.

**Diễn giải:** Epsilon 0.001 được dùng để guard denominator, nhưng phép add vẫn trộn literal dimensionless với field/unit-bearing. Đây là warning tĩnh có thể nhận diện trước simulation nếu biết unit contract.

### Pattern B — Literal 1 được trừ với price-bearing expression

Dạng quan sát:

subtract(1, divide(close, open))

WQ quan sát được expected Unit[] nhưng found Unit[CSPrice:1] cho input index 1.

Alpha đại diện: 9qVYNk02, O0r0zxg7, e797Nkzl, akLkOpJx.

**Diễn giải:** Không được tự động kết luận 1 - close/open tương đương về unit theo WQ. Rewrite sang reverse hoặc multiply(-1, ...) có thể thay đổi hypothesis và phải được kiểm chứng riêng.

### Pattern C — Nested warning bị che bởi combiner ở ngoài

Một số expression có outer add giữa các tín hiệu đã rank/group-rank, nhưng warning thực tế nằm trong subtree denominator, ví dụ add(subtract(high, low), 0.001) hoặc add(ts_mean(volume, n), 0.001).

**Yêu cầu:** Audit phải đi hết AST, không chỉ kiểm tra root operator.

## Khoảng trống trong implementation

- src/brain_research/domain/alpha.py có ExpressionCompiler nhưng chưa có unit propagation cho field/literal/operator.
- CatalogField chưa lưu unit metadata đủ để tái tạo Unit[...] của WQ.
- src/brain_research/application/generation.py chưa có prompt rule rõ ràng cấm numeric literal trong add/subtract với unit-bearing input.
- src/brain_research/adapters/direct_api.py chỉ gửi unitHandling=VERIFY và lưu checks; warning không được chuyển thành structured feedback để ngăn tái sinh.

## Giới hạn bằng chứng

- API response được dùng để phân loại hiện tượng, không suy ra đầy đủ algebra unit của toàn bộ catalog.
- Chưa có probe mới sau remediation; chưa có bằng chứng rằng rewrite nào giữ nguyên performance.
- Các alpha OS hiện có không được sửa hoặc submit lại trong audit này.
