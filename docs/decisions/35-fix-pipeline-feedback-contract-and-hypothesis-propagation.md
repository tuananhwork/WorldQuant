# Quyết định 35: Sửa Lỗi Diễn Giải Feedback, Chuẩn Hóa Contract Toán Tử và Khôi Phục Luồng Truyền Giả Thuyết

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-08  
**Tác giả:** WorldQuant Brain Alpha Engineering Agent  
**Tham chiếu:**
- Audit báo cáo: `docs/reports/worldquant-alpha-performance-bias-audit-2026-09-07.md`
- Quyết định 31: `docs/decisions/worldquant-brain-llm-driven-hypothesis-and-falsifiable-contract.md`
- Quyết định 33: `docs/decisions/worldquant-brain-dual-band-research-and-memory-sanitization.md`
- Quyết định 34: `docs/decisions/worldquant-brain-hypothesis-diversity-and-paper-rotation.md`

---

## 1. Bối cảnh và Vấn đề (Context & Problem)

Cuộc audit ngày 2026-09-07 trên 273 candidate và 195 simulation record phát hiện các lỗi căn bản ở tầng plumbing của hệ thống:
1. **Feedback biến PASS thành lỗi (P0):** `application/analysis.py` thu thập tên check bất kể kết quả là PASS hay FAIL, khiến các alpha PASS `CONCENTRATED_WEIGHT` hay `LOW_SUB_UNIVERSE_SHARPE` vẫn bị đánh dấu rủi ro và ép vào `NEEDS_STABILIZATION`.
2. **Catalog thiếu contract toán tử và Exploration Jump lặp motif (P0/P1):** Catalog runtime có 65/66 toán tử không có signature, bị mở thành `min_args=0, max_args=16`. Điều này khiến validator cho qua các lệnh sai hợp đồng như `ts_arg_max(field)` (thiếu lookback) hay `group_backfill(x, group)` (thiếu đối số lookback `d`). Ngoài ra, `exploration_jump` chọn trường theo thứ tự alphabet đầu tiên và lặp phép toán `multiply` cố định.
3. **Hypothesis mới không truyền sang Generator (P1):** `_hypothesis_agent` trong `graph/autonomous.py` cập nhật `research_packet` cục bộ nhưng không đưa vào dictionary trả về cho LangGraph state. Generator tiếp tục nhận packet cũ, làm mất tính đồng bộ giữa hypothesis/paper mới và alpha expression được sinh ra.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Phân định chính xác trạng thái Check Result (Feedback Integrity)
- Trong `analysis.py`: Chỉ các check có trạng thái `FAIL` hoặc `FAILED` mới được đưa vào danh sách rủi ro/thất bại. Check có trạng thái `PASS`, `PASSED`, `OK` bị loại trừ dứt khoát.
- Tách biệt `LOW_SUB_UNIVERSE_SHARPE` khỏi `CONCENTRATED_WEIGHT` trong `evaluation_agent.py`, không gộp chung rủi ro tiểu vũ trụ vào trọng số tập trung.

### 2.2. Chuẩn hóa Hợp đồng Toán tử (Operator Contract Enforcement)
- Khi nạp hoặc đồng bộ danh mục toán tử trong `direct_api.py`: Nếu API trả về toán tử thiếu signature/arity hoặc là name-only, tự động đối chiếu và làm giàu (enrich) từ `BRAIN_OPERATORS_CATALOG` (chứa đầy đủ 66 toán tử chuẩn WorldQuant BRAIN).
- Kiểm tra `_is_rich_catalog`: Yêu cầu cả fields lẫn operators đều phải có metadata phong phú và arity xác định.
- Chuẩn hóa chữ ký `group_backfill(x, group, d)` bắt buộc 3 tham số trong prompt và validator.
- Nâng cấp `exploration_jump`: Không lấy đơn thuần `available_fields[0]` theo alphabet; áp dụng chọn trường đa dạng theo seed/hashing và chặn các toán tử đòi hỏi >= 2 tham số (như `ts_arg_max`) khỏi danh sách toán tử một ngôi.

### 2.3. Khôi phục Luồng truyền Trạng thái Giả thuyết (Hypothesis & Packet Fidelity)
- Trong `_hypothesis_agent` và nhánh `PIVOT`: Bắt buộc trả về `"research_packet": updated_packet.model_dump(mode="json")` trong state update.
- Trong `_generation_agent`: Đảm bảo packet được truyền cho `alpha_agent.generate` và `generator.generate` luôn đồng bộ với `current_hypothesis`.
- Trong `context_compiler.py`: Bổ sung `packet.conditioning` (target proxies) vào truy vấn token, loại bỏ stopwords tiếng Anh, và ngăn chặn các trường có cùng gốc (stem/quarterly/annual variants) chiếm toàn bộ shortlist 10-25 trường.

---

## 3. Tiêu chí Chấp nhận (Acceptance Criteria)
1. Check có `result: "PASS"` không tạo ra bất kỳ risk reason nào trong `detect_sub_universe_risk`.
2. Toàn bộ 66 toán tử khi load qua Direct API đều có `min_args` và `max_args` chính xác, không còn `0..16`.
3. Biểu thức thiếu tham số như `ts_arg_max(field)` hay `group_backfill(field, group)` bị từ chối bởi validator.
4. `_hypothesis_agent` trả về key `research_packet` trong state update LangGraph.
5. 100% unit test của toàn bộ các module liên quan pass.
