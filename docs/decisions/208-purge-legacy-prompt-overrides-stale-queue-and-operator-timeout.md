# Quyết định Kiến trúc 208: Thanh Trừng Prompt Ép Nhân Rank, Sửa Lỗi Hàng Đợi Giả Thuyết và Ngăn Chặn Timeout Mô Phỏng

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-09  
**Tác giả / Agent:** Codex / Claude  
**Mục tiêu:** Khắc phục triệt để 4 điểm gãy logic khiến hệ thống suy thoái chất lượng và phát sinh 8 lỗi timeout mô phỏng trong trace `96874d07ab1eb33af1eec7d10d38910a`:
1. **Thanh trừng Prompt di sản 11k ký tự:** Gỡ bỏ hoàn toàn chuỗi prompt cũ trong `generator.py` vốn mâu thuẫn trực tiếp với ADR-206 khi ép LLM *"tránh phép cộng, bắt buộc nhân phân vị"*; bảo đảm 100% lượt sinh công thức sử dụng `GENERATION_SYSTEM_PROMPT` chuẩn mực.
2. **Sửa lỗi Hàng đợi Giả thuyết (Hypothesis Queue Invalidation):** Khi `research_agent` sinh ra một Research Packet mới ở vòng sau, `hypothesis_agent` phải ưu tiên sinh giả thuyết mới từ packet đó, cấm lấy lại các giả thuyết cũ tồn dư trong queue của packet trước.
3. **Chặn đứng bão Timeout 300s của WorldQuant Brain:** Chặn cấu trúc toán tử độc hại `days_from_last_change(ts_backfill(...))` trong `StrictAstPreflightValidator` và trong Prompt, triệt tiêu 8 lỗi `BROWSER_TIMEOUT` / `UNKNOWN_EXTERNAL_RESULT`.
4. **Đồng bộ hóa Cartographer:** Đảm bảo `DataCartographyContract` luôn trích xuất và bảo toàn trường dữ liệu phù hợp với từng giả thuyết mới.  
**Nguồn tham chiếu:**
- `docs/plans/2026-10-09-fix-stale-queue-legacy-prompt-and-operator-timeout.md`
- `docs/decisions/207-horizon-seam-alignment-vfr-concurrency-and-turnover-tradeoff-remediation.md`
- `docs/dev_rules/LLM_SCHEMA_RULES.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
**Phạm vi tác động:**
- `src/brain_research/application/generation/generator.py`
- `src/brain_research/application/ast_validator.py`
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `src/brain_research/llm_contracts/generation/prompts.py`
- `src/brain_research/llm_contracts/refinement/prompts.py`

---

## 1. Bối Cảnh & Vấn Đề Thực Tế (Context & Problem Statement)

Kiểm toán trace `96874d07ab1eb33af1eec7d10d38910a` trên Langfuse phát hiện 4 điểm gãy kỹ thuật nghiêm trọng:
1. **Prompt 11k ký tự di sản đè bẹp quy tắc ADR-206:** Tại `generator.py:1116`, hệ thống truyền `system_prompt=system_prompt` cũ vào `AlphaGenerationInput`. Prompt cũ này chứa câu lệnh: *"avoid unweighted add(rank_a, rank_b), combine via multiplicative interaction"*, ép LLM nhân phân vị và phá hỏng phân phối danh mục, gây lỗi `CONCENTRATED_WEIGHT`.
2. **Bẫy hàng đợi giả thuyết nuốt chửng Research Idea mới:** Khi `research_agent` ở Iteration 2 và Iteration 3 sinh ra các Research Packet mới toanh, `hypothesis_agent` lại tự động pop các giả thuyết cũ tồn đọng từ Iteration 1 trong `hypothesis_queue`, vứt bỏ hoàn toàn idea mới và lặp lại đề tài cũ.
3. **Bão Timeout 300s do `days_from_last_change(ts_backfill)`:** 8 candidates bị `BROWSER_TIMEOUT` / `UNKNOWN_EXTERNAL_RESULT` do kết hợp `days_from_last_change` với `ts_backfill` trên mảng 3.000 cổ phiếu, làm treo công cụ tính toán của sàn WorldQuant Brain.

---

## 2. Quyết Định Kiến Trúc (Architectural Decision)

### 2.1. Thanh Trừng Hoàn Toàn Prompt Cũ Trong `generator.py`
1. Xóa bỏ dòng 867-870 và dòng 174 trong `generator.py` cấm phép cộng và ép nhân rank.
2. Tại dòng 1116 của `generator.py`: Truyền `system_prompt=None` để `AlphaGenerationTask.build_system_prompt()` sử dụng 100% `GENERATION_SYSTEM_PROMPT` chuẩn từ `llm_contracts/generation/prompts.py`.

### 2.2. Vô Hiệu Hóa Hàng Đợi Giả Thuyết Khi Có Research Packet Mới
1. Trong `_hypothesis_agent`: Kiểm tra nếu `current_packet.packet_id` khác với `packet_id` của các item trong `current.hypothesis_queue`, xóa rỗng queue cũ (`current.hypothesis_queue = []`) và bắt buộc sinh giả thuyết mới từ `current_packet`.

### 2.3. Chốt Chặn AST và Prompt Chống `days_from_last_change(ts_backfill)`
1. Thêm quy tắc kiểm tra vào `StrictAstPreflightValidator` (`ast_validator.py`): Từ chối ngay lập tức bất kỳ biểu thức nào bọc `days_from_last_change` lên `ts_backfill(...)`.
2. Cập nhật `GENERATION_SYSTEM_PROMPT` và `REFINEMENT_SYSTEM_PROMPT` cấm kết hợp này.

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

- [ ] `AlphaGenerator` không còn truyền chuỗi prompt 11k ký tự cũ chứa lệnh cấm phép cộng.
- [ ] Khi `research_packet` đổi sang ID mới, `hypothesis_agent` không pop giả thuyết cũ từ queue.
- [ ] Biểu thức `days_from_last_change(ts_backfill(...))` bị chặn bởi AST preflight validator.
- [ ] Toàn bộ unit tests pass 100%, ruff linting và compileall sạch sẽ.
