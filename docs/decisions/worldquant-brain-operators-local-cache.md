# Quyết định Kiến trúc — Cơ chế Local-First Caching và Rich Metadata cho Toán tử WorldQuant BRAIN

**Trạng thái:** APPROVED
**Ngày cập nhật:** 2026-09-03
**Mục tiêu:** Thiết lập cơ chế lưu trữ snapshot cục bộ và quản lý metadata phong phú cho 66 toán tử WorldQuant BRAIN (`/operators`), ngăn chặn việc gọi API mạng lặp lại trong chu kỳ nghiên cứu, đồng thời bảo toàn độ chính xác contract arity và an toàn bảo mật.
**Tài liệu liên quan:** [`worldquant-brain-ui-api.md`](../worldquant_api/worldquant-brain-ui-api.md), [`worldquant-brain-hybrid-data-catalog.md`](./worldquant-brain-hybrid-data-catalog.md), [`worldquant-brain-runtime.md`](../ops/worldquant-brain-runtime.md).
**Assumption:** Endpoint `GET https://api.worldquantbrain.com/operators` trả về mảng JSON đúng 66 phần tử với các trường `name`, `category`, `scope`, `definition`, `description`, `documentation`, `level`. Endpoint là read-only qua browser session auth, không cần bypass hay thêm security gate.
**Câu hỏi mở:** Tần suất sàn cập nhật toán tử mới (toán tử FASTEXPR rất ổn định, ước tính rất hiếm khi thay đổi).
**Người/agent tạo:** Codex / Claude Code
**Change log:** 2026-09-03 — ban hành quyết định kiến trúc Local-First Caching và Rich Metadata Model cho toán tử WorldQuant BRAIN.

---

## 1. Bối cảnh & Vấn đề thực tế (Grounded Fact)

1. **Hiện trạng ban đầu:**
   - Trong mô hình ban đầu, `CatalogOperator` chỉ lưu 3 trường tối thiểu: `name`, `min_args`, `max_args`.
   - Mỗi lần `sync_rich_catalog()` hoặc khi catalog snapshot chưa có metadata phong phú, adapter lại thực hiện cuộc gọi `GET /operators` qua mạng.
   - Hàm `_operator_specs()` cũ bỏ qua toàn bộ metadata thực tế trả về từ sàn (`category`, `scope`, `definition`, `description`, `documentation`, `level`), khiến ngữ cảnh toán học hữu ích bị thất thoát.
   - Nếu API không trả về `minArgs` hay `arity`, parser cũ gán mặc định `min_args=0, max_args=16` mà không phân tích chữ ký hàm (`signature`) từ `definition`.
2. **Dữ liệu kiểm chứng thực tế (Live Probe):**
   - Probe thực tế qua browser session xác nhận: `GET https://api.worldquantbrain.com/operators` trả về HTTP 200, JSON array gồm đúng 66 bản ghi.
   - Mỗi bản ghi có đầy đủ các khóa: `name`, `category`, `scope` (danh sách, ví dụ: `["REGULAR"]`), `definition`, `description`, `documentation`, `level` (ví dụ: `"ALL"`).
   - 7 danh mục (`category`) chuẩn hóa gồm: *Arithmetic*, *Logical*, *Time Series*, *Cross Sectional*, *Vector*, *Transformational*, *Group*.
   - Không chứa bất kỳ khóa nhạy cảm nào (không có cookie, token hay credentials).

---

## 2. Các phương án cân nhắc (Tradeoffs)

| Phương án | Ưu điểm | Nhược điểm | Kết luận |
|---|---|---|---|
| **A. Gọi `GET /operators` mỗi lần chạy workflow** | Luôn lấy dữ liệu mới nhất từ sàn. | Tăng độ trễ khởi động, phụ thuộc kết nối mạng, tăng nguy cơ lỗi mạng chập chờn. | **BÁC BỎ** |
| **B. Hardcode danh sách 66 toán tử cứng vào code** | Không tốn request mạng, tốc độ tức thì. | Mất tính động khi tài khoản hoặc sàn có cập nhật, khó kiểm tra delta với live API. | **BÁC BỎ** |
| **C. Local-First Snapshot + TTL Staleness + Conservative Arity Parsing** | Nạp từ local snapshot tức thì (<5ms), 0 request mạng khi cache hợp lệ, bảo toàn 100% metadata phong phú, phân tích arity thận trọng không gây lỗi validator, hỗ trợ force refresh qua CLI. | Cần cơ chế kiểm tra tính hợp lệ và cập nhật snapshot khi hết hạn hoặc khi người dùng yêu cầu. | **CHẤP THUẬN (SELECTED)** |

---

## 3. Quyết định Kiến trúc Chốt

1. **Mở rộng mô hình `CatalogOperator` tương thích ngược:**
   - Bổ sung các trường tùy chọn: `category: str | None`, `scope: list[str]`, `definition: str | None`, `description: str | None`, `documentation: str | None`, `level: str | None`.
   - `min_args` và `max_args` có giá trị mặc định (`min_args=0, max_args=16`), đảm bảo tương thích 100% với các fixture và snapshot cũ chỉ có `name`, `min_args`, `max_args`.
   - Chuẩn hóa kiểu dữ liệu an toàn qua validator trước khi gán (`scope` luôn là `list[str]`, `documentation` nếu là object/dict được chuyển thành chuỗi an toàn).
2. **Phân tích chữ ký toán tử thận trọng (Conservative Arity Parsing):**
   - Nếu bản ghi API có khai báo arity rõ ràng (`min_args`, `max_args`, `minArgs`, `arity`), ưu tiên sử dụng contract đó.
   - Nếu không có arity trực tiếp nhưng `definition` chứa dạng chữ ký hàm chuẩn `op_name(arg1, arg2, ...)`:
     - Tách tham số an toàn: các tham số có giá trị mặc định (`=`) hoặc nằm trong dấu ngoặc vuông (`[...]`) được tính là tùy chọn (chỉ tăng `max_args`).
     - Các tham số bắt buộc làm tăng cả `min_args` và `max_args`.
     - Nếu có `...` hoặc `*args`, `max_args` được giới hạn an toàn ở mức 16.
   - Nếu `definition` không phải chữ ký hàm hoặc không chắc chắn: gán arity là unknown (`min_args=0, max_args=16`), **tuyệt đối không suy đoán arity bừa bãi** làm hỏng hợp đồng kiểm tra tĩnh (`ExpressionCompiler`).
3. **Cơ chế Snapshot Cục bộ Độc lập (`operators_snapshot.json`):**
   - Lưu tại: `.local/artifacts/operators_snapshot.json` (hoặc `settings.artifact_root / "operators_snapshot.json"`).
   - Cấu trúc metadata nguồn rõ ràng: `source: "worldquant_brain_api"`, `endpoint: "/operators"`, `fetched_at` (ISO 8601 UTC), `record_count`, `sha256` (băm SHA256 của nội dung), và mảng `operators`.
   - Không chứa bất kỳ cookie, token, mật khẩu hay thông tin xác thực nào.
   - Ghi file nguyên tử (atomic write) thông qua file tạm `.tmp` để chống hỏng file khi bị ngắt quãng giữa chừng.
4. **Nguyên tắc Local-First Runtime & TTL:**
   - Mặc định `ttl_seconds = 7 ngày` (168 giờ).
   - Khi chạy `sync_rich_catalog()` hoặc `read_catalog()`: nếu snapshot cục bộ tồn tại và chưa quá hạn TTL, nạp trực tiếp từ snapshot, không gửi request `GET /operators` lên sàn.
   - Khi snapshot hết hạn hoặc bị hỏng (malformed JSON): tự động ghi log cảnh báo và gọi API để tạo mới snapshot.
5. **Nâng cấp công cụ dòng lệnh (CLI):**
   - `python main.py catalog sync --operators-only`: tải và cập nhật riêng 66 toán tử trong <1 giây mà không cần quét qua hơn 4.500 trường dữ liệu.
   - `python main.py catalog sync --force-operators`: ép buộc tải lại toán tử từ sàn kể cả khi snapshot cục bộ vẫn còn hiệu lực.
   - `python main.py catalog check --check-operators`: kiểm tra delta toán tử giữa local và live API cùng với delta của các data fields.
   - `python main.py doctor`: hiển thị chi tiết trạng thái `operators_snapshot_status` (sự tồn tại, thời điểm fetch, số lượng bản ghi, mã băm SHA256).

---

## 4. Tác động & Kế hoạch Kiểm chứng

- **Tác động mã nguồn:**
  - `src/brain_research/domain/alpha.py`: mở rộng `CatalogOperator`, thêm `OperatorsSnapshot`.
  - `src/brain_research/adapters/direct_api.py`: bổ sung `_parse_signature_arity`, cập nhật `_operator_specs` và `read_catalog`.
  - `src/brain_research/adapters/catalog_sync.py`: thêm `load_operators_snapshot`, `save_operators_snapshot`, `sync_operators`, cập nhật `CatalogDelta`, `check_catalog_delta`, `sync_rich_catalog`.
  - `main.py`: cập nhật CLI `catalog sync`, `catalog check`, và lệnh chẩn đoán `doctor`.
  - `docs/ops/worldquant-brain-runtime.md`: tài liệu hóa các cờ tham số CLI mới.
- **Kiểm thử tự động:**
  - Tạo mới bộ kiểm thử `tests/unit/test_operators_sync.py` (13 test cases) kiểm tra đầy đủ: bóc tách 66 bản ghi, cache hit không gọi mạng, hết hạn TTL tự động tải lại, force refresh, phục hồi khi cache hỏng, kiểm tra lỗi xác thực, xác thực không rò rỉ secret, tương thích ngược với `ExpressionCompiler` và các lệnh CLI.
  - Chạy toàn bộ test suite: 556 test cases PASS 100%.
  - Linting qua Ruff và kiểm tra cú pháp qua `compileall` đạt chuẩn hoàn toàn.

---

## 5. Kế hoạch Rollback

- Nếu file snapshot `operators_snapshot.json` bị lỗi cú pháp, hệ thống tự động bắt ngoại lệ, ghi log cảnh báo và gọi lại endpoint live hoặc sử dụng từ điển nền tảng `BRAIN_OPERATORS_CATALOG`.
- Do mô hình `CatalogOperator` duy trì giá trị mặc định cho toàn bộ trường mới, mọi code và fixture cũ phụ thuộc vào `name`, `min_args`, `max_args` tiếp tục hoạt động mà không cần sửa đổi.
