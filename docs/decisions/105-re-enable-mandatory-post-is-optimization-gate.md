# Quyết định Kiến trúc 105: Tái Kích Hoạt Cổng Tối Ưu Hóa Alpha Hậu In-Sample (Mandatory Post-IS Optimization Gate) Trước Khi Nộp Sàn

**Trạng thái:** APPROVED
**Ngày cập nhật:** 2026-09-24
**Tác giả / Agent:** Claude Code Autonomous Research System
**Mục tiêu:** Khôi phục trọn vẹn tinh thần của Quyết định Kiến trúc 41 (Post-IS Optimization Loop): Bắt buộc mọi Alpha sau khi vượt qua đánh giá In-Sample (IS Passed) phải trải qua chu trình tối ưu hóa leo đồi Pareto (Decay, Truncation, Neutralization Sweep) thông qua `AlphaOptimizerEngine` trước khi chuyển sang cổng nộp bài (`submit_preflight`), triệt tiêu hiện tượng che khuất router (routing shadowing) do Quyết định 86/94 gây ra.
**Nguồn tham chiếu:** `docs/decisions/41-post-is-alpha-optimization-loop.md`, `docs/specs/post-is-alpha-optimization-spec.md`, `docs/decisions/86-accurate-simulation-check-telemetry-and-eager-promotion-routing.md`, `docs/decisions/94-resolve-execution-flow-conflicts-and-eliminate-queue-pollution.md`, Trace `20b574dadfa53ec6d20bc7934c72a85f`.
**Phạm vi tác động:** `src/brain_research/config.py`, `src/brain_research/graph/nodes/persistence_nodes.py`, `src/brain_research/graph/nodes/decision_promotion.py`, `tests/`.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong đợt kiểm toán Trace `20b574dadfa53ec6d20bc7934c72a85f`, ứng viên `candidatepk-refine-b4d0e2c9` đạt Sharpe `1.32`, Fitness `1.01`, Turnover `3.68%` và lập tức được nộp lên sàn (Alpha ID `VkadG6OG`).

Mặc dù Alpha này đã vượt qua ngưỡng chấp thuận cơ bản của sàn WorldQuant Brain, việc nộp ngay lập tức khi vừa chớm chạm chuẩn đã bộc lộ điểm nghẽn kiến trúc:
1. **Lãng phí tiềm năng (Under-Exploitation):** Một Alpha đạt Sharpe 1.32 hoàn toàn có thể đạt Sharpe 1.5 - 1.8+ và Fitness 1.2+ nếu được tinh chỉnh vi mô các tham số làm mượt (`decay`), cắt đuôi ngoại lai (`truncation`) và trung hòa nhóm ngành (`group_neutralize`).
2. **Che khuất điều phối (Routing Shadowing):** Trong `_route_after_research_decision` (`persistence_nodes.py`), nhánh điều hướng khẩn cấp từ Quyết định 86/94:
   ```python
   if current.evaluation is not None and current.evaluation.passed:
       return "submit_preflight"
   ```
   đã nằm đè lên và vô hiệu hóa hoàn toàn nhánh `optimize_agent` của Quyết định 41, khiến `optimize_agent` chỉ còn nhận các alpha trượt tiệm cận (`near_pass`), còn alpha đã đỗ thì bị tước quyền tối ưu hóa.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### A. Tái cấu trúc Router điều phối 2 tầng (Two-Tier Post-IS Gate)
Trong `src/brain_research/graph/nodes/persistence_nodes.py` (`_route_after_research_decision`):
- Khi một Candidate đạt `current.evaluation.passed == True`:
  1. Kiểm tra cờ `settings.enable_post_is_optimization`.
  2. Nếu bật tối ưu hóa và ứng viên **chưa trải qua tối ưu** (`state.get("optimization_report") is None`):
     $$\rightarrow \text{Điều hướng sang } \mathbf{optimize\_agent}$$
  3. Nếu ứng viên **đã hoàn thành tối ưu hóa** (`state.get("optimization_report") is not None`):
     $$\rightarrow \text{Điều hướng sang } \mathbf{submit\_preflight} \text{ (hoặc } \mathbf{robustness\_agent} \rightarrow \mathbf{submit\_preflight}\text{)}$$
  4. Nếu cấu hình tắt tối ưu hóa (`enable_post_is_optimization = False`):
     $$\rightarrow \text{Điều hướng trực tiếp sang } \mathbf{submit\_preflight} \text{ (Eager Submit)}$$

### B. Cơ chế Leo đồi Pareto có kiểm soát trong `_optimize_agent`
- `_optimize_agent` sử dụng `AlphaOptimizerEngine` để sinh 4–8 biến thể tham số (Decay Sweep, Truncation Tuning, Neutralization Alignment).
- Đánh giá biến thể qua hàm điểm số đa mục tiêu:
  $$\text{Composite Score} = \frac{\text{Sharpe} \times \sqrt{\max(\text{Fitness}, 0)}}{1.0 + 0.5 \times \max(\text{Turnover}, 0.01)}$$
- Biến thể mới chỉ được chọn thay thế bản cũ nếu `evaluation.passed == True` và cải thiện ít nhất 2% điểm số (`min_improvement = 0.02`).
- Cơ chế **Dừng sớm (Early Stopping)**: Nếu sau 1 bước thử nghiệm không có biến thể nào vượt qua bản hiện tại, hệ thống dừng lại ngay và giữ nguyên bản gốc tốt nhất để nộp.
- Luôn ghi nhận `output["optimization_report"]` vào GraphState để router nhận biết chu trình tối ưu đã hoàn tất.

### C. Cấu hình linh hoạt trong `Settings`
- Thêm trường `enable_post_is_optimization: bool = Field(default=True, ...)` trong `src/brain_research/config.py` để dễ dàng bật/tắt qua biến môi trường `ENABLE_POST_IS_OPTIMIZATION`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - 100% Alpha nộp lên sàn đều là phiên bản tinh hoa nhất trên biên Pareto.
  - Tối đa hóa giá trị điểm số và tỷ lệ phân bổ vốn trên WorldQuant Brain.
  - Vẫn duy trì an toàn 100%: nếu không có biến thể nào tốt hơn, bản gốc đạt chuẩn ban đầu được bảo toàn nguyên vẹn để nộp.
- **Rủi ro & Biện pháp kiểm soát:**
  - *Tốn thêm simulation budget:* Giới hạn tối đa 3 bước (`max_steps = 3`), dừng sớm khi không cải thiện và kiểm soát chặt qua `remaining_budget`.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **AC-1 (Router Gate):** Khi `evaluation.passed == True` và chưa có `optimization_report`, `_route_after_research_decision` trả về `"optimize_agent"`.
2. **AC-2 (Post-Optimization Transition):** Khi `evaluation.passed == True` và đã có `optimization_report`, `_route_after_research_decision` trả về `"submit_preflight"`.
3. **AC-3 (Configurable Toggle):** Khi `enable_post_is_optimization = False`, hệ thống nộp ngay (`"submit_preflight"`).
4. **AC-4 (Unit Test Coverage):** Thêm test suite `tests/unit/test_post_is_optimization_routing.py` kiểm chứng 100% các nhánh điều hướng trên.
