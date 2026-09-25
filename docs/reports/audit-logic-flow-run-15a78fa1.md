# Báo Cáo Kiểm Toán Logic Tổng Thể Hệ Thống Alpha Research — Run 15a78fa1 (21 Iterations, 66 Simulations)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-25  
**Mục tiêu:** Kiểm toán toàn diện luồng logic Research → Hypothesis → Generate → Validate → Simulate → Evaluate → Submit → Synthesis trên đợt chạy Run 2 (`run-15a78fa1-8393-4b7c-90da-02bc1c16b74f`) với 21 iterations và 66 simulations thực tế trên WorldQuant BRAIN API; làm rõ nguyên nhân dừng ở iteration 21, phân tích lỗi mô phỏng (`CONCENTRATED_WEIGHT`, `UNITS WARNING`, `LOW_SHARPE`), và đánh giá cơ chế candidate refinement.  
**Nguồn tham chiếu:**
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- Database `data/brain-research.db` (bảng `runs`, `iterations`, `audit_events`, `candidates`, `evaluations`, `simulations`, `submission_operations`, `experiments`)
- Mã nguồn: `src/brain_research/application/manager.py`, `src/brain_research/graph/workflow.py`, `src/brain_research/graph/nodes/decision_nodes.py`, `src/brain_research/agents/evaluation_agent.py`
**Assumption:**
- Dữ liệu 66 bản ghi mô phỏng WorldQuant BRAIN và 70 candidates trong DB phản ánh chính xác 100% runtime behavior của hệ thống.
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Auditor 1 (Logic Specialist)  
**Change log:** 2026-09-25 — Khởi tạo báo cáo kiểm toán logic chi tiết cho Run 15a78fa1.

---

## 1. Tóm tắt Thực trạng Lượt chạy Run 2 (Run 15a78fa1)

- **Tổng số Iteration thực hiện:** 21 iterations (`iteration-1` đến `iteration-21`).
- **Tổng số Candidate sinh ra:** 70 candidates.
- **Tổng số Lượt mô phỏng WorldQuant API:** 66 simulations (`SUCCEEDED: 62`, `UNKNOWN_EXTERNAL_RESULT/TIMEOUT: 4`).
- **Trạng thái dừng tại Iteration 21:** `BLOCKED` do `research_manager` trả về quyết định `action="TERMINATE"` với lý do `Terminate research: no viable active hypotheses or remaining hypothesis capacity`.

---

## 2. Chi tiết Các Phát hiện Kiểm toán (Findings)

### Finding 1: Giới Hạn Cứng `max_hypotheses` Trong `ResearchManager` Khiến Vòng Lặp Bị Khóa (Deadlock) Sau Khi Tích Lũy Đủ 50 Giả Thuyết
- **Evidence:**
  - Tại Iteration 21 của `run-15a78fa1`: `node=research_manager` sinh audit event `RESEARCH_ALLOCATED` với payload:
    `{"action": "TERMINATE", "priority": 10, "objective": "Terminate research: no viable active hypotheses or remaining hypothesis capacity.", "memory_counts": {"findings": 50, "hypotheses": 50, "experiments": 54}}`.
  - Trong `src/brain_research/application/manager.py` (dòng 155-165):
    ```python
    if not actionable_cards:
        if (
            self.budget.can_create_hypothesis()
            and len(hypotheses) < goal.max_hypotheses
        ):
            ...
        else:
            return ResearchAllocation(
                allocation_id=alloc_id,
                action=ResearchAction.TERMINATE,
                objective="Terminate research: no viable active hypotheses or remaining hypothesis capacity.", ...
            )
    ```
  - Trong `src/brain_research/domain/models.py`: `ResearchGoal.max_hypotheses` mặc định là 50 (hoặc 20 tùy cấu hình). Khi bộ nhớ tích lũy nạp từ DB đạt 50 giả thuyết lịch sử, `len(hypotheses) >= goal.max_hypotheses` trở thành `True`, khiến `ResearchManager` từ chối tạo thêm cơ hội nghiên cứu mới và ngắt toàn bộ run.
- **Issue:** Cơ chế quản lý dung lượng giả thuyết (`max_hypotheses`) tính tổng toàn bộ các giả thuyết lịch sử (historical accumulation) thay vì chỉ giới hạn số giả thuyết *đang hoạt động đồng thời* (active in-flight hypotheses) hoặc tự động giải phóng/lưu trữ các giả thuyết đã hoàn tất/thất bại (archived/exhausted hypotheses).
- **Root Cause:** Chưa có cơ chế phân biệt giữa *tổng dung lượng bộ nhớ lịch sử* và *hạn mức giả thuyết mở mới trong một chu kỳ nghiên cứu*.
- **Impact:** Ngăn cản hệ thống chạy liên tục hàng trăm/hàng nghìn iteration (`--max-iterations 1000`), tự ngắt sớm ngay khi chạm mốc 50 giả thuyết.
- **Recommended Fix:** 
  1. Trong `manager.py`: Khi kiểm tra `can_create_hypothesis()`, chỉ đếm các giả thuyết có trạng thái `ACTIVE` hoặc thuộc về run hiện tại, hoặc tự động archive các giả thuyết đã exhausted.
  2. Nâng hoặc điều chỉnh `goal.max_hypotheses` tỷ lệ thuận với `max_iterations` của phiên chạy.

---

### Finding 2: Lỗi Phân Bổ Trọng Số Cực Đoan (`CONCENTRATED_WEIGHT`) Do Thiếu Normalization Bao Bọc Ngoài Cùng
- **Evidence:**
  - Trong 66 simulations của Run 15a78fa1, có hơn 40% candidates bị trượt kiểm tra WorldQuant do `WQ_CHECK_FAILED:CONCENTRATED_WEIGHT` (ví dụ `candidate-pkt-bc0c2c067646-1-1b1f3b`, `candidate-pkt-bc0c2c067646-2-79276d`, `candidate-pkt-fe1b2f333d5e-1-f96775`).
  - Biểu thức ví dụ: `group_neutralize(ts_decay_linear(add(rank(divide(volume,max(abs(ts_mean(volume,20)),1))),add(rank(subtract(correlation_last_360_days_spy,correlation_last_60_days_spy)),rank(ts_backfill(earnings_per_share_minimum,60)))),10),sector)`.
  - Mặc dù có `group_neutralize`, nhưng do dùng phân nhóm `sector` (quá rộng) hoặc kết hợp các hàm `add` của nhiều `rank` mà không có bước `rank(...)` hoặc `group_rank(...)` bọc ngoài cùng trước khi neutralize, phân phối điểm số bị lệch đuôi (heavy tails), dẫn đến một số ít cổ phiếu nhận tỷ trọng vốn quá 8% (vượt ngưỡng cho phép của WorldQuant).
- **Issue:** Các biểu thức cộng/nhân đa nhân tố sau khi decay vẫn có thể sinh ra phân phối phi chuẩn nếu không được chuẩn hóa phân vị (cross-sectional ranking) ở tầng cuối.
- **Root Cause:** Validator và Generator chưa bắt buộc quy tắc "Final Layer Normalization" (chuẩn hóa phân vị tầng cuối) đối với các biểu thức kết hợp đa nhân tố.
- **Impact:** Các alpha có PnL dương và Sharpe tốt (như PnL $2.65M, Sharpe 0.54) bị đánh rớt trực tiếp bởi WorldQuant check `CONCENTRATED_WEIGHT`.
- **Recommended Fix:** Trong `generation.py` và AST fixer: Đảm bảo cấu trúc biểu thức chuẩn: `group_neutralize(ts_decay_linear(group_rank(inner_signal, subindustry), lookback), subindustry)` hoặc `group_zscore(..., subindustry)`.

---

### Finding 3: Cảnh Báo Không Tương Thích Đơn Vị (`UNITS WARNING`) Với Toán Tử `max`
- **Evidence:**
  - Simulation log ghi nhận: `Incompatible unit for input of "max" at index 1, expected "Unit[TSPrice:1,TSShare:1]", found "Unit[]"`.
  - Biểu thức gây lỗi: `divide(volume, max(abs(ts_mean(volume, 20)), 1))`.
  - WorldQuant engine gán đơn vị cho `volume` là `TSPrice*TSShare` hoặc `Shares`. Khi dùng hằng số `1` không có thứ nguyên bên trong `max(volume, 1)`, hệ thống phân tích đơn vị của WorldQuant phát hiện xung đột thứ nguyên.
- **Issue:** Sử dụng hằng số vô hướng `1` hoặc `0.0001` làm cận dưới trong hàm `max` của các trường có đơn vị (như `volume`, `close`, `assets`) làm phát sinh cảnh báo đơn vị.
- **Root Cause:** Ổn định mẫu số theo kiểu `max(field, 1)` xung đột với hệ thống kiểm tra đơn vị nghiêm ngặt của BRAIN. Cách chuẩn của BRAIN cho phép dùng `add(abs(field), 0.0001)` hoặc dùng các toán tử xếp hạng/zscore trước khi chia (`divide(rank(volume), max(rank(adv20), 0.01))`).
- **Impact:** Tăng nguy cơ bị gắn cờ cảnh báo đơn vị và giảm điểm chất lượng của Alpha.
- **Recommended Fix:** Cập nhật hướng dẫn ổn định mẫu số: Ưu tiên chuẩn hóa không thứ nguyên bằng `rank(...)` hoặc `group_rank(...)` trước khi thực hiện phép chia tỷ lệ.

---

## 3. Kết luận và Khuyến nghị Triển khai
1. Sửa `manager.py`: Không để giới hạn `max_hypotheses` chặn việc khám phá ý tưởng mới khi chạy chế độ loop dài hạn.
2. Tinh chỉnh cấu trúc biểu thức sinh ra trong `generation.py`: Bắt buộc chuẩn hóa nhóm phân ngành hẹp (`subindustry`) và rank tầng cuối để triệt tiêu hoàn toàn lỗi `CONCENTRATED_WEIGHT`.
3. Chuẩn hóa phép chia an toàn qua cross-sectional ranking để tránh `UNITS WARNING`.
