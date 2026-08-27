# Đặc tả adapter contracts — WorldQuant Brain Alpha Factory

**Trạng thái:** IMPLEMENTED — direct HTTP API adapter + browser-use CDP adapter; Submit write vẫn gated
**Ngày cập nhật:** 2026-08-27
**Mục tiêu:** Tách graph khỏi browser/API, LLM và persistence implementation.
**Tài liệu liên quan:** [`worldquant-brain-ui-api.md`](../worldquant_api/worldquant-brain-ui-api.md), [`worldquant-brain-alpha-state-contract.md`](worldquant-brain-alpha-state-contract.md)
**Assumption:** Adapter thật chỉ được bật sau contract validation và allowlisted host.
**Câu hỏi mở:** Submit write contract/confirmation thật chưa được xác minh.
**Người/agent tạo:** AI Assistant
**Change log:** 2026-08-25 — tạo Protocol và fixture adapter đầu tiên.
2026-08-27 — bổ sung Direct Authenticated API Adapter (httpx) và Session Resolver bên cạnh browser-use CDP runner.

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

Hệ thống hỗ trợ 2 chế độ adapter qua `WQB_ADAPTER_MODE`:
- `direct_api` (mặc định tối ưu): Gửi trực tiếp `POST /simulations`, polling `GET /simulations/{id}` và trích xuất chỉ số authoritative qua `GET /users/self/alphas` bằng `httpx`.
- `browser_cdp`: Điều khiển trình duyệt qua Chrome DevTools Protocol.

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

## 4. Trạng thái external operation

| Tình huống | Kết quả | Được retry tự động? |
|---|---|---|
| HTTP/UI xác nhận thành công | `SUCCEEDED` | Không cần |
| HTTP/UI xác nhận lỗi trước khi write | `FAILED`/`BLOCKED` | Chỉ theo policy cụ thể |
| Timeout sau click hoặc mất session | `UNKNOWN_EXTERNAL_RESULT` | Không |
| Request trùng `operation_key` | Record cũ | Không gọi write lần hai |
