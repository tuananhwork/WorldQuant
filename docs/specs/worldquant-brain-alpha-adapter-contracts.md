# Đặc tả adapter contracts — WorldQuant Brain Alpha Factory

**Trạng thái:** IMPLEMENTED — direct HTTP API adapter (đã dọn dẹp và loại bỏ browser-use CDP runner); Submit write vẫn gated
**Ngày cập nhật:** 2026-09-01
**Mục tiêu:** Tách graph khỏi browser/API, LLM và persistence implementation.
**Tài liệu liên quan:** [`worldquant-brain-ui-api.md`](../worldquant_api/worldquant-brain-ui-api.md), [`worldquant-brain-alpha-state-contract.md`](worldquant-brain-alpha-state-contract.md)
**Assumption:** Adapter thật chỉ được bật sau contract validation và allowlisted host.
**Câu hỏi mở:** Submit write contract/confirmation thật chưa được xác minh.
**Người/agent tạo:** AI Assistant
**Change log:** 2026-08-25 — tạo Protocol và fixture adapter đầu tiên.
2026-08-27 — bổ sung Direct Authenticated API Adapter (httpx) và Session Resolver bên cạnh browser-use CDP runner.
2026-08-29 — bổ sung quy trình xác minh 2 bước cho Submit contract (kiểm tra dateSubmitted và status ACTIVE để tránh bẫy HTTP 201 hallucination) và xử lý HTTP 403 check failures thành SubmissionStatus.FAILED.

## 1. BrowserAdapter

```python
class BrowserAdapter(Protocol):
    def simulate(self, request: SimulationRequest) -> SimulationResult: ...
    def submit(self, request: SubmissionRequest) -> SubmissionRecord: ...
```

Adapter phải:

- chỉ thao tác trên session/host đã được policy cho phép;
- verify UI state trước và sau navigation/action;
- trả về external id và evidence refs khi reconcile thành công;
- raise `BrowserOperationTimeoutError` nếu action đã bắt đầu nhưng trạng thái cuối chưa rõ;
- không làm browser retry sau timeout; graph/operation store điều khiển quyết định tiếp theo;
- reserve `operation_key` bền vững trước khi gọi Simulate; reservation `PENDING`
  sau crash được chuyển thành `UNKNOWN_EXTERNAL_RESULT`, không bấm lại;
- không ghi cookie/token/password vào exception, log hoặc evidence.

## 1.1 Direct API Adapter & Auth Session

Hệ thống sử dụng adapter `direct_api` (`BrainDirectApiAdapter`) qua `WQB_ADAPTER_MODE=direct_api` (hoặc `fixture` cho test):
- `direct_api` (mặc định): Gửi trực tiếp `POST /simulations`, polling `GET /simulations/{id}` và trích xuất chỉ số authoritative qua `GET /users/self/alphas` bằng `httpx`. (Thành phần browser automation cũ đã được loại bỏ).

Nguồn xác thực phiên (`BrainAuthSession`):
1. Chuỗi cookie trực tiếp (`WQB_COOKIE_STRING`)
2. File lưu cookie (`WQB_COOKIE_FILE`)
3. Trích xuất cookie nền an toàn qua CDP (`WQB_CDP_URL`) mà không cần thao tác DOM.

## 2. SubmissionStore

`create_pending(record)` phải atomic theo `operation_key` và trả `(record, created)`.
Nếu `created=False`, caller dùng record đã có và không gọi browser. Đây là invariant
chống duplicate submission trong cùng một process và giữa các worker.

Implementation local: `InMemorySubmissionStore` cho fixture; production boundary:
`SqlAlchemySubmissionStore` dùng bảng `submission_operations`.

## 3. LLM adapter boundary

LLM adapter hiện đã triển khai qua OpenAI-compatible client. Contract vận hành:

- OpenAI-compatible base URL/model/auth lấy từ runtime secret;
- structured output parse vào Pydantic model, malformed output là `BLOCKED_GENERATION`;
- timeout, token/cost usage và prompt/model version được ghi vào state/audit;
- không đưa credential hoặc browser state vào prompt.

## 4. Quy trình Quản lý Catalog & Đồng bộ Dữ liệu (Hybrid Catalog Contract)

- **Local-First Runtime:** `read_catalog()` luôn ưu tiên nạp từ cache cục bộ `.local/artifacts/catalog_snapshot.json` khi cache này chứa metadata đầy đủ (`_is_rich_catalog() == True`), loại bỏ hoàn toàn các lời gọi API phân trang trong lúc chạy workflow.
- **Baseline Enrichment:** Khi chỉ có danh sách ID thô từ live API (ví dụ `/data-fields/summary`), adapter tự động hợp nhất các thuộc tính ngữ nghĩa (`category`, `data_type`, `description`, `recommended_operators`) từ từ điển nền tảng `BRAIN_FIELDS_CATALOG` cho các core field.
- **Manual Sync Engine (`catalog_sync.py`):**
  - Đồng bộ có kiểm soát tốc độ (`delay_seconds=0.6s`) qua `GET /data-fields` (trang 50 fields).
  - Tự động backoff (5s, 10s, 20s) khi gặp HTTP 429 và ghi đè an toàn (atomic file replace).
  - Tự động phát hiện thay đổi (Delta Detection) thông qua phép trừ tập hợp giữa `/data-fields/summary` và snapshot cục bộ.

## 5. Quy trình xác minh hai bước (Two-Step Submit Verification) & Trạng thái External Operation

Khi gọi submit Alpha qua endpoint `POST /alphas/{id}/submit`:
1. **Bẫy HTTP 201 Created:** API WorldQuant BRAIN trả về `HTTP 201 Created` để xác nhận đã tiếp nhận request submit. Tuy nhiên, backend WorldQuant tiến hành kiểm tra bất đồng bộ các tiêu chuẩn nộp (bao gồm Self-Correlation check đối với các Alpha đã nộp trước đó). Nếu bị vi phạm (Self-Correlation > 0.70 hoặc Low Fitness), Alpha sẽ bị từ chối nộp và giữ nguyên ở trạng thái `UNSUBMITTED` (hoặc trả về `HTTP 403 Forbidden` kèm thông tin `checks`).
2. **Quy trình xác minh hai bước:**
   - **Bước 1:** Kiểm tra HTTP Status Code (`200/201/204`).
   - **Bước 2 (Bắt buộc):** Reconcile bằng `GET /alphas/{alpha_id}` để đối soát xem `dateSubmitted` có giá trị hợp lệ HOẶC `status == "ACTIVE"` / `stage == "OS"`. Chỉ khi thỏa mãn cả 2 bước mới được gắn nhãn `SubmissionStatus.SUCCEEDED`.
   - Nếu `dateSubmitted` là `None` hoặc API trả về HTTP 403 (kèm kết quả check FAIL), adapter ghi nhận `SubmissionStatus.FAILED` (không kết luận nhầm là `SUCCEEDED` hay lỗi Auth).

| Tình huống | Kết quả | Được retry tự động? |
|---|---|---|
| HTTP 201 + Reconcile `dateSubmitted` hợp lệ / `ACTIVE` | `SUCCEEDED` | Không cần |
| HTTP 201 nhưng `dateSubmitted=None` hoặc HTTP 403 check fail | `FAILED` | Tùy chọn điều chỉnh công thức |
| HTTP/UI xác nhận lỗi trước khi write | `FAILED`/`BLOCKED` | Chỉ theo policy cụ thể |
| Timeout sau click hoặc mất session | `UNKNOWN_EXTERNAL_RESULT` | Không |
| Request trùng `operation_key` | Record cũ | Không gọi write lần hai |
