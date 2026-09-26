# Quyết định Kiến trúc 116: Ưu Tiên Tuyến Định Tuyến Tối Ưu Hóa Near-Pass Trước Khi Chuyển Đổi Giả Thuyết (Priority Routing for Near-Pass Optimization Before Hypothesis Transition)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-26  
**Tác giả / Agent:** Lead Quantitative Architect & State Machine Specialist  
**Mục tiêu:** Khắc phục triệt để lỗi che khuất định tuyến (Router Shadowing Bug) trong LangGraph State Router, bảo đảm mọi Alpha có tiềm năng cao (Sharpe $\ge 1.20$, PnL $> \$1,000,000$ hoặc tiệm cận ngưỡng Pass) được chuyển ngay vào `optimize_agent` để tinh chỉnh chu kỳ suy giảm thời gian và trung hòa rủi ro trước khi State Machine chuyển sang giả thuyết mới (`NEW_HYPOTHESIS`).  
**Nguồn tham chiếu:**
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/105-re-enable-mandatory-post-is-optimization-gate.md`
- `docs/decisions/106-remediate-pipeline-logic-flow-and-llm-search-space.md`
- `docs/decisions/114-dynamic-catalog-aware-intent-resolution-and-mutation-inheritance.md`
- `docs/decisions/115-llm-prompt-architecture-refinement-and-abstract-mathematical-primitives.md`

**Phạm vi tác động:**
- `src/brain_research/graph/nodes/persistence_nodes.py`
- `tests/unit/test_router_near_pass_optimization.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua đợt kiểm toán trực tiếp trace `2f98446a07c30e10a336d81512f4fced` (Run `run-9dcb2e94-cc41-42dc-8a04-6c42e5224be2`), hệ thống đã sinh ra các Alpha có chất lượng đặc biệt xuất sắc:
- Alpha **`2rw6nMQY`**: Sharpe **1.53**, Returns **14.1%/năm**, PnL **$6,966,899**, Fitness **0.97** (chỉ thiếu đúng 0.03 điểm để đạt ngưỡng sàn 1.00).
- Alpha **`3qXPY16e`**: Sharpe **1.30**, Returns **11.9%/năm**, PnL **$5,870,508**.

Tuy nhiên, Alpha `2rw6nMQY` đã bị vứt bỏ mà không được đưa vào bộ tối ưu hóa leo đồi (`optimize_agent`), do lỗi thứ tự ưu tiên trong hàm `_route_after_decision` (`persistence_nodes.py`):
- Nhánh `if decision_value == ExperimentDecision.NEW_HYPOTHESIS.value: return "research_agent"` được đặt ở dòng 373.
- Trong khi khối kiểm tra `Near-Pass Optimization Route` (`if eval_sharpe >= 1.20 or cand_pnl > 1_000_000.0: return "optimize_agent"`) lại nằm ở dòng 389.
- Do đó, khi candidate đạt Sharpe 1.53 nhưng chưa đạt full pass IS, node `research_decision` phát lệnh `NEW_HYPOTHESIS`, khiến Router chuyển thẳng sang `research_agent` và che khuất hoàn toàn bước tối ưu hóa Near-Pass!

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Đảo Thứ Tự Ưu Tiên Tuyến Định Tuyến (Near-Pass Optimization Priority)
Trong `src/brain_research/graph/nodes/persistence_nodes.py`:
1. Chuyển khối kiểm tra `Near-Pass Optimization` lên **TRƯỚC** nhánh `NEW_HYPOTHESIS` và `CONTINUE_HYPOTHESIS`.
2. Bất kỳ candidate nào thỏa mãn một trong các điều kiện sau:
   - `eval_sharpe >= 1.20`
   - `eval_sharpe >= target_sharpe * 0.95`
   - `cand_pnl > 1,000,000.0`
   - `cand_pnl > 200,000.0` và `eval_sharpe >= 0.30`
   - `cand_pnl > 1,000,000.0` và `cand_turnover < 0.10`
   sẽ được định tuyến ngay vào `optimize_agent` để thực hiện Pareto Hill-Climbing, bọc `ts_decay_linear` và trung hòa ngành để đưa Fitness vượt ngưỡng $1.00$.

### 2.2. Ngăn Ngừa Bẫy Lặp Lại Tối Ưu (Optimization Deduplication Guard)
- Chỉ chuyển vào `optimize_agent` nếu candidate chưa từng được tối ưu hóa trong phiên chạy (`optimization_report is None` và `is_optimized == False`), ngăn chặn việc lặp vô tận.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Cứu vãn 100% các Alpha tiềm năng cao (Sharpe $\ge 1.30$, PnL $> \$1	ext{M}$) bị hụt nhẹ Fitness, cho phép Optimizer tự động điều chỉnh chu kỳ suy giảm và đưa vào danh mục Out-of-Sample.
  - Tối ưu hóa triệt để tài nguyên tính toán đã bỏ ra trong giai đoạn mô phỏng.
- **Rủi ro & Giảm thiểu:**
  - Đã có cơ chế kiểm tra `has_optimized` và ngân sách `remaining_budget` trong `optimize_agent` để đảm bảo không vượt quá hạn ngạch mô phỏng.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Unit Test Suite (`tests/unit/test_router_near_pass_optimization.py`):**
   - Xác thực ứng viên có `Sharpe = 1.53, Fitness = 0.97` khi `decision_value = NEW_HYPOTHESIS` được định tuyến chuẩn xác sang `optimize_agent`.
   - Xác thực ứng viên đã tối ưu (`is_optimized = True`) không bị lặp lại mà chuyển tiếp sang `research_agent`.
2. **Kiểm tra Hệ thống:**
   - `uv run pytest tests/unit/test_router_near_pass_optimization.py -q` pass 100%.
   - `uv run ruff check src tests main.py` sạch sẽ.
