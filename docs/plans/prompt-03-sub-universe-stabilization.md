# Kế Hoạch & Instruction Prompt: Tối Ưu Hóa & Ổn Định Tín Hiệu Trên Danh Mục Con (Sub-Universe Stabilization Engine)

**PRD/Spec tham chiếu:** [`docs/prds/worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md), [`docs/specs/worldquant-brain-configurable-evaluation-and-sim-settings-spec.md`](../specs/worldquant-brain-configurable-evaluation-and-sim-settings-spec.md)  
**Trạng thái:** READY_FOR_IMPLEMENTATION  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-08-27  
**Mục tiêu:** Xây dựng cơ chế tự động bọc trọng số thanh khoản/vốn hóa và trung hòa ngành (Sub-Universe Stabilization Engine) nhằm giải quyết dứt điểm 24.2% Alpha bị loại do lỗi `LOW_SUB_UNIVERSE_SHARPE` ($< -0.47$) và 10% bị loại do lỗi `CONCENTRATED_WEIGHT`.  
**Assumptions:** Việc nhân trọng số thanh khoản `log(volume)` hoặc chuẩn hóa phân ngành `group_rank(signal, sector)` giúp tín hiệu phân bổ đều trên toàn bộ thị trường, giữ cho Sharpe ratio ổn định kể cả khi thu nhỏ danh mục từ TOP3000 xuống TOP1000/TOP500.  
**Câu hỏi mở:** Nên ưu tiên bọc `group_rank(signal, sector)` hay `group_neutralize(signal, subindustry)` làm cấu hình mặc định cho các candidate có nguy cơ tập trung trọng số?  
**Tác giả:** AI Assistant  
**Change log:** 2026-08-27 — Khởi tạo Prompt chi tiết hướng dẫn agent xây dựng Sub-Universe Stabilization Engine.

---

## 📌 Prompt Dành Cho Agent Lập Trình (Copy nguyên văn phần dưới đây cho Agent tiếp theo)

```markdown
Bạn là một Agent lập trình Python chuyên nghiệp. Hãy xây dựng Phân hệ Tối ưu hóa & Ổn định Tín hiệu trên Danh mục Con (Sub-Universe Stabilization Engine) theo các chi tiết dưới đây:

### 1. Phạm vi & Tệp Cần Thay Đổi
- `src/brain_research/domain/transformations.py` (Thêm bộ biến đổi Sub-Universe Stabilization Wrappers)
- `src/brain_research/application/analysis.py` (Bổ sung logic phân tích rủi ro cô đọng trọng số và suy giảm sub-universe Sharpe)
- `src/brain_research/application/evaluator.py` & `src/brain_research/agents/evaluation_agent.py` (Kích hoạt tự động Stabilization Remediation khi phát hiện lỗi)
- `tests/unit/test_sub_universe_stabilization.py` (Tạo mới unit test)

### 2. Yêu cầu Chi tiết

1. **Xây dựng Bộ Biến Đổi Stabilization Wrappers (`domain/transformations.py`):**
   - Tạo class `SubUniverseStabilizer` với các phương thức biến đổi AST / Biểu thức:
     - `apply_liquidity_weighting(expr: str, volume_field: str = "volume") -> str`: Bọc biểu thức bằng trọng số thanh khoản `multiply(expr, log(volume_field))` hoặc `multiply(expr, rank(volume_field))`.
     - `apply_group_neutralization(expr: str, group_field: str = "sector") -> str`: Bọc biểu thức bằng chuẩn hóa theo ngành `group_rank(expr, group_field)` hoặc `group_neutralize(expr, group_field)`.
     - `generate_stabilized_variants(expr: str) -> List[str]`: Sinh tập hợp từ 2-4 biến thể biểu thức đã được ổn định hóa (kết hợp cả weighting + group neutralization).

2. **Cập nhật Phân Tích & Đánh Giá Rủi Ro (`application/analysis.py` & `application/evaluator.py`):**
   - Xây dựng hàm kiểm tra nguy cơ vi phạm `detect_sub_universe_risk(sim_result: EvaluationResult) -> SubUniverseRiskSummary`:
     - Phát hiện nếu `sub_universe_sharpe < -0.40` (nguy cơ dính `LOW_SUB_UNIVERSE_SHARPE`).
     - Phát hiện nếu chỉ số `weight_concentration > threshold` hoặc có warning `CONCENTRATED_WEIGHT`.
   - Trong `Evaluator.evaluate_alpha()`: Nếu phát hiện vi phạm 2 lỗi trên, tự động gắn nhãn trạng thái `NEEDS_STABILIZATION` và gửi đề xuất Remediation Plan chứa các biểu thức từ `generate_stabilized_variants`.

3. **Tích hợp Tự Động Sửa Lỗi Trong Graph Workflow (`agents/evaluation_agent.py`):**
   - Khi Alpha bị đánh giá lỗi `LOW_SUB_UNIVERSE_SHARPE` hoặc `CONCENTRATED_WEIGHT`, không loại bỏ ngay mà chuyển sang nhánh `remediate_stabilization_candidate`.
   - Tiến hành mô phỏng lại các biến thể được sinh bởi `SubUniverseStabilizer` để chọn ra biến thể có Sharpe danh mục con đạt chuẩn ($> 0.50$).

4. **Bổ sung Unit Tests (`tests/unit/test_sub_universe_stabilization.py`):**
   - Test 1: Đưa vào biểu thức đơn lẻ `rank(close / open)` -> `generate_stabilized_variants` trả về chính xác các biểu thức bọc hợp lệ như `group_rank(rank(close / open), sector)` và `multiply(rank(close / open), log(volume))`.
   - Test 2: Mô phỏng kết quả giả lập chứa cảnh báo `LOW_SUB_UNIVERSE_SHARPE` -> Evaluator nhận diện chính xác và đề xuất đúng Stabilization Remediation Plan.
   - Test 3: Đảm bảo cú pháp của các biến thể bọc mới luôn vượt qua AST validation mà không phát sinh lỗi syntax.

### 3. Lệnh Kiểm Trả Độc Lập Sau Khi Hoàn Thành (Verification Commands)
Chạy chính xác các lệnh sau từ thư mục gốc repository:
```bash
uv run pytest tests/unit/test_sub_universe_stabilization.py -q
uv run pytest -q
uv run mypy src/brain_research
uv run ruff check src tests main.py
```
```
