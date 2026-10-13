# Quyết định Kiến trúc & Vận hành (ADR-204): Khắc Phục Toàn Diện 7 Điểm Gãy Hệ Thống Từ Trace 4e21340b

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-10-09  
**Tác giả / Vai trò:** Lead Quantitative Architect & Observability Specialist  
**Mục tiêu:** Ban hành quyết định chuẩn hóa và khắc phục 7 điểm gãy hệ thống (Theme Contract Mismatch, Datafield Hallucination, AST Depth Bloat, Concentrated Weight Bias, Orphaned Promoted Alphas, Tracing Desynchronization, Reflection Waste) làm suy giảm hiệu năng luồng tạo alpha tự động.

---

## 1. Bối Cảnh (Context)
Qua kiểm toán chuyên sâu trace `4e21340bb6c4a0ae73b841dfd12a96ff` (Run `run-5bab8ca9-e8dc-41a3-92ee-d35b7e84924a`, 848 observations, 197 generations, 2.01M tokens, latency 5h 35m) và đối chiếu với cơ sở dữ liệu `data/brain-research.db` cùng codebase, hệ thống phát hiện 7 điểm gãy nghiêm trọng:
1. **Crash tại Iteration 6:** `browser_simulate` kích hoạt `ALLOCATION_CONTRACT_BLOCKED` do `ALLOCATION_CONTRACT_THEME_MISSING`, vì ADR-200/201 đã bỏ theme mà node contract check vẫn fail-closed.
2. **Ảo giác trường dữ liệu tại Cartographer:** LLM trả về các trường ngoài catalog (`actual_eps`, `eps_mean`), làm hỏng 2 vòng lặp (Iteration 4 & 5) vì `GENERATION_BLOCKED`.
3. **Bùng nổ 82 lượt Syntax Repair:** Đốt 391K tokens và 47.1 phút vì các đột biến làm độ sâu AST vượt quá 10 (`depth 11 > limit 10`).
4. **Bẫy Concentrated Weight:** 56.8% candidate bị sàn WorldQuant Brain đánh rớt do dùng `divide`/`ts_zscore` không bọc rank bên ngoài.
5. **Alpha tinh hoa `RR6Egerd` bị bỏ rơi:** Alpha đạt Sharpe 2.10, Fitness 1.24, vượt qua 6/6 bài kiểm tra Robustness nhưng bị `submit_preflight` bỏ qua, không ghi vào bảng `submission_operations`.
6. **Mất đồng bộ Tracing:** Observation `worldquant:iteration-3` trên Langfuse kéo dài 5h 21m gom 221 spans vào một khối duy nhất vì các vòng lặp nội bộ không mở span con.
7. **Lãng phí 1.08M tokens Reflection:** Node `finding_synthesis_reflection` sinh văn xuôi dài dòng không chuyển hóa thành tham số kỹ thuật AST.

---

## 2. Quyết Định Kiến Trúc (Decisions)

### 2.1. Chuẩn Hóa Dataset-Driven Exploration Contract
- Cho phép `selected_theme` là `None` trong `_allocation_contract_mismatches` khi chế độ thám hiểm dataset (ADR-200/201) hoạt động.

### 2.2. Lọc Giao Tập Catalog Nghiêm Ngặt Tại Data Cartographer
- Bắt buộc thực hiện phép giao tập: `[f for f in contract.final_selected_fields if f in catalog.field_names]`. Mọi trường ngoài catalog bị loại bỏ tức thì trước khi tạo prompt cho `expression_agent`.

### 2.3. Tự Động Gọt Tỉa AST (AST Depth Pruning & Flattening)
- Tích hợp bộ tiền xử lý biến đổi cây AST (`prune_ast_depth(max_depth=9)` và `flatten_nested_wrappers`) vào `optimizer.py` và `AlphaRefinement`, đảm bảo biểu thức trước khi validate không bao giờ vượt quá độ sâu 9.

### 2.4. Ngăn Chặn Phân Bổ Trọng Số Tập Trung (Anti-Concentration Rank Shield)
- Tự động bọc `rank()` hoặc `group_rank()` ở tầng ngoài cùng cho các tín hiệu chứa `ts_zscore` hoặc phép chia phân tán, bảo đảm phân phối tín hiệu đều khắp universe cổ phiếu.

### 2.5. Cơ Chế Thu Hoạch Alpha Tinh Hoa (Harvested Alphas Persistence)
- Khi alpha đạt chứng chỉ `PROMOTED` mà `autonomous_submit_enabled: false`, `submit_preflight` bắt buộc phải lưu bản ghi `SubmissionOperationRecord` với trạng thái `PENDING_APPROVAL` để hỗ trợ lệnh CLI `approve-submit`.

### 2.6. Đồng Bộ Tracing Langfuse Chu Kỳ Nội Bộ
- Tạo `iteration_cycle` span con khi đồ thị LangGraph thực hiện tái lặp nội bộ, đảm bảo mỗi chu kỳ sinh - mô phỏng - tối ưu hóa có timeline riêng biệt.

### 2.7. Tinh Gọn Reflection Sang Cấu Trúc Kỹ Thuật
- Chuyển đổi định dạng output của `finding_synthesis_reflection` thành `ReflectionDirectives` kỹ thuật ngắn gọn, cắt giảm 70% lượng token tiêu thụ.

---

## 3. Hệ Quả & Lợi Ích (Consequences)
- **Độ tin cậy:** Triệt tiêu hoàn toàn sự cố crash giữa chừng và ảo giác trường dữ liệu.
- **Tiết kiệm chi phí & thời gian:** Cắt giảm ít nhất 40-50 phút latency và hơn 1 triệu tokens LLM cho mỗi run 5 giờ.
- **Nâng cao tỷ lệ nộp alpha:** Tận dụng 100% alpha đạt chuẩn như `RR6Egerd`, đưa trực tiếp vào hàng đợi thu hoạch an toàn.
