# Kế Hoạch Triển Khai: Thanh Trừng Prompt Ép Nhân Rank, Sửa Lỗi Hàng Đợi Giả Thuyết và Ngăn Chặn Timeout Mô Phỏng (ADR-208)

**Trạng thái:** PROPOSED  
**Ngày tạo:** 2026-10-09  
**Mục tiêu:** Khắc phục triệt để 4 điểm gãy logic và xung đột ngữ cảnh được phát hiện từ kiểm toán trace `96874d07ab1eb33af1eec7d10d38910a`:
1. **Thanh trừng Prompt di sản 11k ký tự:** Gỡ bỏ hoàn toàn chuỗi prompt cũ trong `generator.py` vốn mâu thuẫn trực tiếp với ADR-206 khi ép LLM *"tránh phép cộng, bắt buộc nhân phân vị"*; bảo đảm 100% lượt sinh công thức sử dụng `GENERATION_SYSTEM_PROMPT` chuẩn mực.
2. **Sửa lỗi Hàng đợi Giả thuyết (Hypothesis Queue Invalidation):** Khi `research_agent` sinh ra một Research Packet mới ở vòng sau, `hypothesis_agent` phải ưu tiên sinh giả thuyết mới từ packet đó, cấm lấy lại các giả thuyết cũ tồn dư trong queue của packet trước.
3. **Chặn đứng bão Timeout 300s của WorldQuant Brain:** Chặn cấu trúc toán tử độc hại `days_from_last_change(ts_backfill(...))` trong `StrictAstPreflightValidator` và trong Prompt, triệt tiêu 8 lỗi `BROWSER_TIMEOUT` / `UNKNOWN_EXTERNAL_RESULT`.
4. **Đồng bộ hóa Cartographer:** Đảm bảo `DataCartographyContract` luôn trích xuất và bảo toàn trường dữ liệu phù hợp với từng giả thuyết mới.

---

## 1. Các Giai Đoạn Triển Khai Chi Tiết

### Giai đoạn 1: Thanh Trừng Prompt Cũ & Xóa Bỏ Chỉ Thị Ép Nhân Rank
- **Files tác động:**
  - `src/brain_research/application/generation/generator.py`
  - `src/brain_research/llm_contracts/generation/prompts.py`
- **Hành động:**
  1. Xóa bỏ đoạn chỉ thị mâu thuẫn tại `generator.py:867-870` (*"avoid unweighted add, combine via multiplicative interaction"*).
  2. Xóa bỏ đoạn chỉ thị tại `generator.py:174` ép buộc chuyển sang phép nhân.
  3. Tại `generator.py:1116`: Không truyền `system_prompt=system_prompt` vào `AlphaGenerationInput`. Để `system_prompt=None` để `AlphaGenerationTask` tự động sử dụng `GENERATION_SYSTEM_PROMPT` từ `prompts.py`.

### Giai đoạn 2: Sửa Lỗi Hàng Đợi Giả Thuyết Khi Có Packet Mới
- **Files tác động:**
  - `src/brain_research/graph/nodes/hypothesis_nodes.py`
- **Hành động:**
  1. Trong `_hypothesis_agent`: Kiểm tra xem các item trong `current.hypothesis_queue` có thuộc về `current_packet.packet_id` hay không.
  2. Nếu `current_packet.packet_id` khác với `packet_id` của các item trong queue (chứng tỏ `research_agent` vừa sinh một Idea mới):
     - Xóa rỗng hàng đợi cũ (`current.hypothesis_queue = []`).
     - Bắt buộc gọi `HypothesisBatchTask` để sinh giả thuyết mới toanh từ `current_packet`.

### Giai đoạn 3: Chặn Toán Tử Gây Timeout Mô Phỏng `days_from_last_change(ts_backfill(...))`
- **Files tác động:**
  - `src/brain_research/application/ast_validator.py`
  - `src/brain_research/llm_contracts/generation/prompts.py`
  - `src/brain_research/llm_contracts/refinement/prompts.py`
- **Hành động:**
  1. Trong `StrictAstPreflightValidator` (`ast_validator.py`):
     Thêm hàm kiểm tra `check_days_from_last_change_composition(expression: str) -> tuple[bool, str | None]`. Nếu biểu thức chứa `days_from_last_change` lồng với `ts_backfill`, trả về lỗi:
     `INVALID_OPERATOR_COMPOSITION: days_from_last_change must not wrap ts_backfill; use ts_delta on backfilled series or apply days_from_last_change directly to raw discrete series.`
  2. Cập nhật `GENERATION_SYSTEM_PROMPT` và `REFINEMENT_SYSTEM_PROMPT`:
     Bổ sung quy tắc cấm kết hợp `days_from_last_change(ts_backfill(...))`.

### Giai đoạn 4: Viết Tests & Kiểm Chứng Toàn Diện (TDD)
- **Files tác động:**
  - `tests/unit/test_legacy_prompt_purged_from_generator.py`
  - `tests/unit/test_fresh_packet_invalidates_stale_hypothesis_queue.py`
  - `tests/unit/test_days_from_last_change_backfill_ast_guard.py`
- **Hành động:**
  - Viết 3 test suites mới kiểm chứng cả 3 lỗi gốc rễ trên.
  - Chạy toàn bộ 90+ test suites của dự án, kiểm tra ruff linting và compileall.
