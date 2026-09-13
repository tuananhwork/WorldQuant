# Quy tả kỹ thuật: Tích hợp Hugging Face Token (HF_TOKEN)

**Trạng thái:** ACTIVE
**Ngày cập nhật:** 2026-03-31
**Mục tiêu:** Tích hợp và tự động áp dụng `HF_TOKEN` từ cấu hình `.env` vào runtime environment để loại bỏ cảnh báo unauthenticated request và nâng cao rate limit khi tải weights từ Hugging Face Hub.
**Nguồn tham chiếu:** Hugging Face Hub documentation, `src/brain_research/config.py`, `src/brain_research/adapters/vector_store.py`.
**Assumption:** Token Hugging Face hợp lệ (`hf_...`) được lưu trong biến môi trường `HF_TOKEN` và được mã hóa an toàn qua `SecretStr`.
**Câu hỏi mở:** Không có.
**Người/agent tạo:** RLM Agent
**Change log:** 2026-03-31 — Tạo tài liệu quy tả kỹ thuật tích hợp HF_TOKEN.

---

## 1. Phạm vi (Scope)

- Thêm biến môi trường `HF_TOKEN` vào `.env.example` và thiết lập giá trị token được cung cấp vào `.env`.
- Cập nhật class `Settings` trong `src/brain_research/config.py`:
  - Khai báo trường `hf_token: SecretStr | None = None`.
  - Tự động đồng bộ `hf_token` sang `os.environ["HF_TOKEN"]` và `os.environ["HUGGING_FACE_HUB_TOKEN"]` khi tải cấu hình.
  - Ẩn thông tin nhạy cảm trong phương thức `Settings.redacted()`.
- Cập nhật `src/brain_research/adapters/vector_store.py`:
  - Đảm bảo `get_embedding_model()` kích hoạt token trước khi khởi tạo `SentenceTransformer`.
- Thêm unit test kiểm thử việc load token, sync môi trường, và che mờ token nhạy cảm trong `redacted()`.

## 2. Tiêu chí nghiệm thu (Acceptance Criteria)

1. `HF_TOKEN` có mặt trong file `.env` với token do người dùng cung cấp và mẫu biến được cập nhật trong `.env.example`.
2. `Settings.load_settings()` và `Settings()` tự động đọc `HF_TOKEN` và đẩy vào `os.environ["HF_TOKEN"]` & `os.environ["HUGGING_FACE_HUB_TOKEN"]`.
3. `Settings.redacted()` ẩn token dưới dạng `"<redacted>"`.
4. Chạy `uv run python main.py run --loop --max-iterations ...` không còn hiển thị warning `You are sending unauthenticated requests to the HF Hub`.
5. Tất cả unit tests liên quan vượt qua thành công, ruff check không báo lỗi.

## 3. Rủi ro & Phương án khôi phục (Risks & Rollback)

- **Rủi ro:** Token bị rò rỉ vào log.
  - **Khắc phục:** Sử dụng `pydantic.SecretStr` và cập nhật `Settings.redacted()`.
- **Rollback:** Nếu xảy ra lỗi runtime, loại bỏ `hf_token` khỏi `Settings` và khôi phục `.env.example`.
