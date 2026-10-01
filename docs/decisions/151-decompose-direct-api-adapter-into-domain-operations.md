# Quyết định Kiến trúc 151: Phân rã Monolithic Adapter direct_api (3,112 dòng) theo Ranh giới Nghiệp vụ WorldQuant Brain API

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-01  
**Tác giả / Agent:** Principal Quantitative Architect & Refactoring Engineer  
**Mục tiêu:**
1. Phân rã adapter đơn khối `src/brain_research/adapters/direct_api.py` (3,112 dòng) thành package `src/brain_research/adapters/direct_api/` gồm 4 modules nghiệp vụ chuyên biệt theo chuẩn ECC (<600 dòng/file).
2. Tách bạch 4 trách nhiệm kết nối sàn WorldQuant Brain:
   - `client.py` (~350 dòng): Quản lý HTTP session, cookie authentication, CSRF, header injection, và `ApiRatePacer` (rate limiter chống 429).
   - `catalog.py` (~500 dòng): Logic đồng bộ operators & fields catalog, `_is_rich_catalog`, phân trang delta detection, parse signature arity.
   - `simulation.py` (~600 dòng): Chuẩn hóa settings, tạo lệnh mô phỏng (`POST /simulations`), polling tiến độ (`GET /simulations/{id}`), giải mã metrics và phân loại lỗi.
   - `submission.py` (~500 dòng): Giao thức kiểm tra trước nộp bài (`GET /alphas/{id}/check`), giao thức nộp thật 2 bước (`POST /alphas/{id}/submit`), và đồng bộ hóa hiệu năng Out-of-Sample (OS Tracking PnL).
3. Rút gọn `src/brain_research/adapters/direct_api.py` thành Thin Adapter Facade (~350 dòng) kế thừa `BrowserAdapter`, bảo đảm 100% tương thích ngược (Zero Regression).

**Nguồn tham chiếu:**
- `docs/plans/2026-10-01-comprehensive-codebase-architecture-refactor.md`
- `docs/decisions/150-refactor-ast-transformations-into-domain-ast-package.md`
- `CLAUDE.md`

**Phạm vi tác động:**
- `src/brain_research/adapters/direct_api/` (package mới)
- `src/brain_research/adapters/direct_api.py` (thin adapter facade)

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

1. **Adapter đơn khối gộp quá nhiều trách nhiệm:**
   - `direct_api.py` (3,112 dòng) là điểm kết nối duy nhất giữa nền tảng tự hành và máy chủ WorldQuant Brain tại Mỹ.
   - File vừa gộp quản lý session/rate pacer, vừa gộp parse metadata 66 toán tử và 4,300+ trường, vừa gộp polling luồng mô phỏng và giao thức an toàn nộp bài 2 bước.
2. **Rủi ro an toàn nộp bài (Submission Safety):**
   - Theo chính sách của dự án (`CLAUDE.md`), việc nộp bài thật (`REAL`) phải tuân thủ nghiêm ngặt cờ an toàn (`WQB_AUTONOMOUS_SUBMIT_ENABLED=false`).
   - Việc gom chung logic submission vào cùng file với các logic tiện ích phụ (như đồng bộ catalog hay trích xuất metrics) làm tăng nguy cơ lỗi ngoài ý muốn khi chỉnh sửa adapter.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

Tạo package `src/brain_research/adapters/direct_api/` gồm 4 modules:
1. **`client.py`**: Chuyên trách quản lý HTTP Client, cookies, rate pacing (`ApiRatePacer`, `_PoolRateLimiter`).
2. **`catalog.py`**: Chuyên trách trích xuất và chuẩn hóa metadata fields/operators (`_field_specs`, `_operator_specs`, `_parse_signature_arity`, `enrich_catalog_operator`, `_is_rich_catalog`).
3. **`simulation.py`**: Chuyên trách chuẩn hóa simulation settings, polling và giải mã metrics (`_normalize_settings`, `_finite_metrics`, `_metric_sets`, `_safe_checks`).
4. **`submission.py`**: Chuyên trách kiểm tra trước nộp bài (`/alphas/{id}/check`), giao thức nộp thật 2 bước (`/alphas/{id}/submit`) và đồng bộ OS tracking.
5. **`direct_api.py`**: Thin Facade `BrainDirectApiAdapter` kế thừa `BrowserAdapter` và re-export các biểu tượng công khai.

---

## 3. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. 100% tests liên quan đến direct_api (`test_direct_api.py`, `test_rate_pacer.py`, `test_submission_precheck.py`, `test_live_contract_probes.py`) đều PASS.
2. `uv run ruff check src/brain_research/adapters/` đạt chuẩn 100%.
3. `uv run python -m compileall -q src/brain_research/adapters/` biên dịch sạch.
4. `direct_api.py` giảm kích thước từ 3,112 dòng xuống dưới 400 dòng.
