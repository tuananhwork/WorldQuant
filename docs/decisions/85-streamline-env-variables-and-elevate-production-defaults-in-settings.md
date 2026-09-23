# Quyết định Kiến trúc 85: Tinh giản Biến Môi trường (.env) và Tối ưu hóa Toàn diện Cấu hình Mặc định (Production Defaults in Settings)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-23  
**Tác giả / Agent:** System Architecture & Infrastructure Governance Team  
**Mục tiêu:** Tinh giản triệt để tệp biến môi trường `.env`, bảo đảm `.env` chỉ chứa các giá trị nhạy cảm (Credentials, Auth, API Keys, Secrets) và các cấu hình hạ tầng phụ thuộc máy cục bộ; chuyển toàn bộ các giá trị cấu hình phi nhạy cảm (Non-sensitive Configuration) vào giá trị mặc định chuẩn sản xuất (Production Defaults) bên trong `src/brain_research/config.py` (`Settings`).  
**Nguồn tham chiếu:**
- `docs/decisions/84-centralize-hardcoded-quantitative-thresholds-into-unified-config.md`
- `src/brain_research/config.py`
- `.env`
- `CLAUDE.md`
**Phạm vi tác động:** `src/brain_research/config.py`, `.env`, `.env.example`, `docs/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trước đây, tệp `.env` chứa hơn 50 dòng cấu hình hỗn tạp, bao gồm:
1. **Dữ liệu nhạy cảm thực sự:** `WQB_EMAIL`, `WQB_PASSWORD`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LLM_API_KEY_FILE`, `HF_TOKEN`.
2. **Dữ liệu phi nhạy cảm bị dư thừa:** `LLM_MODEL_NAME`, `WQB_PLATFORM_URL`, `WQB_API_BASE_URL`, `WQB_SIMULATION_MATRIX`, `RESEARCH_ALLOWED_HOSTS`, `EVALUATION_MIN_SHARPE`, `WQB_REQUEST_TIMEOUT_SECONDS`, `RESEARCH_MAX_ITERATIONS`, v.v.

**Hậu quả:**
- Gây khó khăn cho việc quản lý bảo mật và cấp phát môi trường (Dev, Staging, Production).
- Khi giá trị mặc định trong mã nguồn (`config.py`) lệch so với file `.env`, hệ thống có thể hoạt động sai lệch nếu `.env` bị thiếu hoặc không đồng bộ.
- Vi phạm nguyên tắc bảo mật tối thiểu: `.env` chỉ nên lưu trữ **Secrets & Infrastructure Endpoints**.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Chuẩn hóa Giá trị Mặc định Sản xuất trong `src/brain_research/config.py` (`Settings`)**:
   - `llm_model_name: str = "gemini-3.7-flash-high"`
   - `llm_max_retries: int = 5`
   - `wqb_browser_automation_enabled: bool = True`
   - `wqb_autonomous_submit_enabled: bool = True`
   - `wqb_submit_contract_verified: bool = True`
   - `wqb_request_timeout_seconds: float = 300.0`
   - `wqb_simulation_poll_timeout_seconds: float = 300.0`
   - `wqb_daily_submission_limit: int = 50`
   - `wqb_submit_delay_seconds: float = 30.0`
   - `research_loop_enabled: bool = True`
   - `source_timeout_seconds: float = 30.0`
   - `langfuse_enabled: bool = True`
   - `langfuse_host: str = "http://127.0.0.1:3000"`

2. **Tinh giản Tệp `.env` Chỉ Chứa Dữ liệu Nhạy cảm (Secrets Only)**:
   - Tệp `.env` được làm sạch, chỉ còn lại:
     - **LLM Credentials:** `LLM_BASE_URL`, `LLM_API_KEY_FILE` (hoặc `LLM_API_KEY`).
     - **WorldQuant Brain Auth:** `WQB_EMAIL`, `WQB_PASSWORD`, `WQB_COOKIE_CACHE_PATH`.
     - **Observability Credentials:** `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`.
     - **HuggingFace Auth:** `HF_TOKEN`.
   - Toàn bộ các tham số phi nhạy cảm khác sẽ tự động kế thừa từ `config.py` mà không cần khai báo lặp lại trong `.env`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Tệp `.env` siêu gọn gàng, rõ ràng, tập trung 100% vào bảo mật.
  - Mã nguồn `config.py` có thể chạy độc lập với các giá trị mặc định chuẩn ngay cả khi không có file `.env`.
  - Tương thích hoàn hảo với Docker, Kubernetes, CI/CD pipelines.
- **Rủi ro & Biện pháp kiểm soát:**
  - Khi cần tùy biến cục bộ cho môi trường test hoặc staging, lập trình viên vẫn có thể khai báo đè biến môi trường bất kỳ lúc nào nhờ cơ chế của `pydantic-settings`.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **AC-1:** Tệp `.env` chỉ chứa các khóa nhạy cảm (Auth, Keys, Secrets, Endpoints cục bộ).
2. **AC-2:** `Settings` trong `src/brain_research/config.py` khởi tạo thành công với đầy đủ giá trị mặc định chuẩn sản xuất.
3. **AC-3:** Toàn bộ test suite hồi quy (38 unit tests) đạt 100% pass rate khi đọc từ config mặc định.
