# Quyết định Kiến trúc 02: Cơ chế Hybrid Data Catalog cho WorldQuant BRAIN

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-03  
**Mục tiêu:** Khắc phục triệt để hiện tượng LLM nhận toàn bộ metadata `unknown` (`[category=unknown, type=unknown, description=unknown, operators=unknown]`), đồng thời loại trừ rủi ro nghẽn mạng và HTTP 429 khi chạy quy trình nghiên cứu tự động.  
**Tài liệu liên quan:** [`worldquant-brain-ui-api.md`](../worldquant_api/worldquant-brain-ui-api.md), [`worldquant-brain-alpha-adapter-contracts.md`](../specs/worldquant-brain-alpha-adapter-contracts.md), [`worldquant-brain-runtime.md`](../ops/worldquant-brain-runtime.md).  
**Assumption:** WorldQuant BRAIN cung cấp endpoint `/data-fields` giàu metadata qua phân trang và endpoint `/data-fields/summary` dạng mảng ID gọn nhẹ.  
**Câu hỏi mở:** Tần suất sàn WorldQuant bổ sung các trường dữ liệu mới (ước tính 1-2 lần mỗi quý).  
**Người/agent tạo:** Codex / Claude Code  
**Change log:** 2026-09-03 — ban hành quyết định kiến trúc Hybrid Data Catalog (Local-First + Manual Sync CLI + Delta Detection).

---

## 1. Bối cảnh & Vấn đề thực tế (Grounded Fact)

- **Hiện tượng:** Trong trace Langfuse `worldquant:autonomous_run: d7739c7d7475121939c50a6b975cfab1`, prompt gửi tới LLM (`llm:GeneratedAlphaBatch`) chứa toàn bộ metadata `unknown`:  
  `Allowed fields: adv20 [category=unknown, type=unknown, description=unknown, operators=unknown]; assets [...]; ...`
- **Nguyên nhân gốc rễ:**
  1. Khi chạy thực tế (`execution_mode: REAL`), `read_catalog()` gọi endpoint `GET /data-fields/summary`.
  2. Qua kiểm tra thực tế (live probe), `/data-fields/summary` chỉ trả về mảng 4.545 phần tử chỉ có duy nhất trường `{"id": "<name>"}`, hoàn toàn không chứa `description`, `category`, `type` hay `operators`.
  3. Để tránh bịa đặt dữ liệu (hallucination), parser `_field_specs()` buộc phải gán `unknown` cho các trường thiếu, làm mất toàn bộ ngữ cảnh toán học/nghiệp vụ khi LLM thiết kế alpha.
  4. Ngược lại, endpoint giàu dữ liệu `GET /data-fields?delay=1&instrumentType=EQUITY&...` trả về 4.367 fields với đầy đủ mô tả, danh mục cha con, kiểu dữ liệu (`MATRIX`, `VECTOR`), nhưng áp dụng giới hạn nghiêm ngặt `limit <= 50` và rate limit rất nhạy (dễ gặp `HTTP 429: API rate limit exceeded`).

---

## 2. Các phương án cân nhắc (Tradeoffs)

| Phương án | Ưu điểm | Nhược điểm | Kết luận |
|---|---|---|---|
| **A. Fetch full API mỗi lần chạy workflow** | Luôn có data mới nhất. | Cần 88 HTTP requests, mất ~50s khởi động, rủi ro chạm 429 làm sập cả workflow. | **BÁC BỎ** |
| **B. Hardcode từ điển tĩnh trong mã nguồn** | Không phụ thuộc mạng. | Nặng repository, không phản ánh các trường mới của tài khoản trên sàn. | **BÁC BỎ** |
| **C. Hybrid: Local-First Runtime + Manual Sync CLI + Delta Detection** | Tốc độ runtime siêu nhanh (<50ms), 0% rủi ro 429, LLM nhận full rich metadata, phát hiện field mới chỉ tốn 1 request nhẹ. | Người dùng cần chủ động chạy lệnh sync khi có thông báo field mới. | **CHẤP THUẬN (SELECTED)** |

---

## 3. Quyết định Kiến trúc Chốt

1. **Local-First Runtime:**
   - Khi chạy workflow nghiên cứu (`service.py` / `autonomous.py`), `read_catalog()` **ưu tiên nạp trực tiếp file snapshot cục bộ** (`.local/artifacts/catalog_snapshot.json`) nếu snapshot chứa metadata phong phú (`_is_rich_catalog(cached) == True`).
   - Thời gian nạp giảm xuống dưới 50ms, tuyệt đối không gọi network I/O trong chu kỳ chạy tự động.
2. **Baseline Enrichment Fallback:**
   - Nếu snapshot cục bộ chưa được sync, khi nạp từ API tóm tắt (`/data-fields/summary`), hệ thống tự động bù metadata từ từ điển nền tảng `BRAIN_FIELDS_CATALOG` (`catalog_data.py`) cho các trường cốt lõi (`close`, `open`, `volume`, `assets`, `cap`, `capex`, `cash`, `cashflow_op`, `sales`, ...).
3. **Manual Sync CLI (`python main.py catalog sync [--delay 2.1]`):**
   - Cung cấp công cụ phân trang có bảo vệ tốc độ (mặc định nghỉ 2.1s giữa các trang, vượt giới hạn 1 request/giây của WQ) và cơ chế tự động tạm dừng lũy tiến khi gặp `HTTP 429`.
   - Ghi đè an toàn thông qua file tạm `.tmp` (atomic replacement).
4. **Lightweight Delta Detection (`python main.py catalog check`):**
   - Chỉ tốn đúng **1 HTTP request** tới `/data-fields/summary` để so sánh tập hợp: `set(API_IDs) - set(Local_IDs)`. Báo ngay cho người dùng nếu phát hiện có field mới mà không tốn quota.
5. **Recommended Operators Rule Mapper:**
   - Xây dựng bảng ánh xạ toán tử chuẩn hóa dựa trên `type` và `category` thực tế (ví dụ: `matrix` + `analyst` -> `group_neutralize, group_rank, ts_zscore`).

---

## 4. Tác động & Kế hoạch Kiểm chứng

- **Tác động mã nguồn:** Bổ sung `src/brain_research/adapters/catalog_sync.py`; mở rộng `direct_api.py`, `browser_use.py`, `main.py`.
- **Kiểm thử tự động:** Bộ kiểm thử đơn vị mới `tests/unit/test_catalog_sync.py` đạt 100% PASS, kiểm chứng đầy đủ các kịch bản delta check, phân trang backoff, local-first cache hit và baseline enrichment.
- **Kế hoạch Rollback:** Nếu file snapshot bị hỏng, `read_catalog()` tự động fallback về live API hoặc `default_catalog()` nội bộ.
