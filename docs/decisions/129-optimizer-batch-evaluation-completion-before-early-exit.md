# Quyết định Kiến trúc 129: Đánh Giá Trọn Vẹn Biến Thể Đã Mô Phỏng Trong Batch Trước Khi Ngắt Vòng Lặp Tối Ưu Hóa (Complete Batch Evaluation Before Early Exit)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-29  
**Tác giả / Agent:** Lead Quantitative Optimization Architect  
**Mục tiêu:** Khắc phục hiện tượng biến thể đã mô phỏng xong trên sàn WorldQuant Brain nhưng bị bỏ qua không đánh giá và thiếu chỉ số trên cây trace Langfuse do lệnh `break` ngắt sớm giữa batch. Đảm bảo toàn bộ các biến thể đã hoàn tất mô phỏng trong batch hiện tại đều được đánh giá đầy đủ, tạo span `optimizer:variant`, ghi nhận score chips và cạnh tranh danh hiệu Step Winner trước khi ngắt các batch chưa mô phỏng phía sau.  
**Nguồn tham chiếu:**
- `docs/decisions/126-optimizer-elite-fast-track-ast-sovereignty-and-batch-parallel-simulation.md`
- `docs/decisions/127-optimizer-adaptive-pruning-subindustry-priority-and-pass-early-exit.md`
- `src/brain_research/application/optimizer.py`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- Langfuse trace ID thực tế: `2230b3d179139db61dc2d89d5195d0a5`
**Phạm vi tác động:**
- `src/brain_research/application/optimizer.py`
- `tests/unit/test_optimizer_adaptive_pruning.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong kiến trúc tối ưu hóa theo đợt song song (Batch Parallel Simulation theo ADR 126 và ADR 127):
1. **Chế độ chạy song song theo batch:**
   - Các biến thể tối ưu được chia thành từng batch (ví dụ `batch_size = 4`) và gửi đi mô phỏng đồng thời thông qua `ThreadPoolExecutor` hoặc `browser.simulate_batch`.
   - Toàn bộ 4 biến thể trong batch đều tiêu tốn tài nguyên và thời gian chờ để hoàn tất mô phỏng trên nền tảng WorldQuant Brain. Khi hoàn thành, mảng kết quả mô phỏng `batch_sim_results` đã nằm sẵn trong bộ nhớ.
2. **Vấn đề ngắt sớm bên trong batch (Intra-Batch Premature Break):**
   - Khi duyệt qua `batch_sim_results` để đánh giá chính sách và ghi nhận điểm số (`LangfuseTracer.record_score` gắn vào `optimizer:variant:{cand_id}`):
   - Nếu một biến thể ở đầu hoặc giữa batch (ví dụ biến thể thứ 2 - `v5` trong batch 4 con `[v4, v5, v6, v7]`) đạt chuẩn dừng sớm (`is_pass_step_exit` theo ADR 127 hoặc `is_elite_peak` theo ADR 126):
     ```python
     if is_pass_step_exit:
         early_exit_triggered = True
         break  # <--- Ngắt trực tiếp vòng lặp for duyệt các item trong batch hiện tại
     ```
   - Lệnh `break` này làm vòng lặp dừng ngay lập tức, bỏ qua hoàn toàn các biến thể còn lại trong batch (`v6, v7`):
     - Không chạy hàm `evaluate_simulation`.
     - Không mở span `optimizer:variant:cand-opt-s1v6` và `s1v7`.
     - Không ghi nhận score chips (Sharpe, Fitness, Verdict, Passed) lên Langfuse.
     - Dù biến thể `v7` đã được mô phỏng xong và đạt Fitness $1.45$ (cao hơn cả `v5` đạt $1.41$), nó vẫn bị bỏ rơi mà không được xét duyệt làm Winner của Step.
   - Khi người dùng kiểm tra trên giao diện Langfuse (điển hình tại Trace `2230b3d179139db61dc2d89d5195d0a5`), họ thấy các span `simulate_alpha` của `v6` và `v7` vẫn có kết quả metrics đầy đủ khi click vào, nhưng trên cây trace lại không hề hiện chỉ số đánh giá.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Hoàn thành đánh giá toàn bộ biến thể đã mô phỏng trong Batch (Complete Batch Evaluation):**
   - Loại bỏ lệnh `break` cục bộ bên trong vòng lặp `for (var_idx, ...), sim_res in zip(batch, batch_sim_results):`.
   - Khi gặp điều kiện `is_elite_peak` hoặc `is_pass_step_exit`:
     - Thiết lập cờ `early_exit_triggered = True`.
     - Lưu lại lý do ngắt `termination_reason`.
     - Ghi nhận Winner tạm thời nếu biến thể đó cải thiện điểm số.
     - **Tiếp tục** vòng lặp `for` để đánh giá trọn vẹn các biến thể còn lại trong `batch_sim_results`.
2. **Ngắt vòng lặp ở cấp độ Batch (Inter-Batch Termination):**
   - Chỉ thực hiện `break` ở vòng lặp cấp ngoài (`while var_ptr < len(prepared_variants):`) sau khi toàn bộ kết quả của batch hiện tại đã được đánh giá xong xuôi:
     ```python
     if early_exit_triggered:
         variants_skipped += len(prepared_variants) - var_ptr
         break
     ```
   - Nhờ đó, các batch tiếp theo (chưa gửi request mô phỏng) sẽ được bỏ qua đúng tinh thần tiết kiệm quota của ADR 126 & ADR 127, trong khi $100\%$ các mô phỏng đã hoàn tất đều được trực quan hóa đầy đủ trên cây trace.
3. **Bảo đảm tính tối ưu của Step Winner:**
   - Nếu các biến thể phía sau trong cùng batch (như `v7`) có điểm số Composite Fitness Score cao hơn biến thể kích hoạt sớm (`v5`), hệ thống vẫn cập nhật `step_best_cand`, `step_best_sim`, `step_best_eval` thành biến thể tốt nhất thực sự của toàn batch.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Chi phí mô phỏng (Simulation Quota):** Không tăng thêm $1$ mô phỏng nào, vì batch đã được gửi đi mô phỏng song song trước khi bước vào hàm đánh giá.
- **Thời gian xử lý:** Đánh giá cục bộ bằng Python (`evaluate_simulation`) và ghi điểm Langfuse chỉ mất $< 1$ giây cho phần còn lại của batch.
- **Trải nghiệm người dùng & Observability:** Khắc phục triệt để hiện tượng trace không nhất quán (chỗ có badge chỉ số, chỗ không có dù simulation đã xong).

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Test TDD:**
   - Cập nhật / bổ sung unit test trong `tests/unit/test_optimizer_adaptive_pruning.py`:
   - Mô phỏng một batch 4 biến thể, trong đó biến thể thứ 2 đạt chuẩn Pass-First Early Exit.
   - Kiểm tra rằng tất cả 4 biến thể trong batch đều được evaluate, có trong `history` và biến thể có điểm cao nhất trong batch được chọn làm Step Winner.
   - Kiểm tra rằng các batch tiếp theo không bị gọi mô phỏng (số lần gọi mô phỏng đúng bằng kích thước 1 batch = 4).
2. **Linter & Type Checking:**
   - `uv run ruff check src tests main.py` vượt qua không lỗi.
3. **Toàn bộ Test Suite:**
   - `uv run pytest tests/unit/test_optimizer_adaptive_pruning.py tests/unit/test_optimizer_elite_fast_track_and_batch_sim.py` pass 100%.
