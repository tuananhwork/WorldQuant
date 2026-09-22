# Quyết định Kiến trúc 67: Mở Rộng Ngân Sách Tinh Chỉnh Alpha Ngôi Sao Lên 6 Thế Hệ và Hạn Mức Giả Thuyết Động (Expanded Elite Refinement Budget & Dynamic Hypothesis Cap)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-21  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Mở rộng ngân sách tinh chỉnh cho Alpha hạng Elite từ 4 lên 6 thế hệ liên tiếp, tăng số lượng biến thể khám phá đồng thời lên 4 biến thể/lượt, và thiết lập cơ chế Hạn mức Giả thuyết Động (Dynamic Hypothesis Experiment Cap lên tới 12 thử nghiệm) để đảm bảo các Alpha triệu đô có đủ không gian tối ưu hóa đạt chuẩn thượng hạng trước khi nộp lên WorldQuant Brain.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/decisions/65-multi-turn-deep-refinement-and-elite-alpha-exploitation.md`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/agents/alpha_agent.py`
**Phạm vi tác động:**
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/graph/nodes/persistence_nodes.py`
- `tests/unit/test_alpha_refiner_llm.py`
- `tests/unit/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

1. **Nhu cầu tối ưu hóa đa tầng cho Alpha Thượng Hạng**:
   - Để nâng cấp một Alpha từ mức "chớm đạt chuẩn sàn" (Sharpe 1.4, Turnover 45%, Margin 5 bps) lên mức "Alpha Thượng hạng" (Sharpe $\ge 2.0$, Turnover $\le 15\%$, Margin $\ge 30$ bps, 0 lỗi biên), LLM cần trải qua một chu trình 5–6 bước toán học liên tiếp.
2. **Điểm nghẽn hạn mức hiện tại**:
   - Ngân sách 4 thế hệ hiện tại đôi khi bị kết thúc sớm khi LLM vừa tìm ra hướng đột phá.
   - Hạn mức cố định `max_experiments_per_hypothesis = 5` đang xung đột, chặn đứng dòng họ Alpha Elite trước khi hoàn thành hết các thế hệ tinh chỉnh.
   - Số lượng biến thể sinh ra mỗi vòng (`limit = 3`) có thể mở rộng lên 4 để tăng cường độ đa dạng cấu trúc toán học.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1 Mở Rộng Ma Trận Độ Sâu Tinh Chỉnh (Expanded Refinement Depth Matrix)
| Hạng Ứng Viên | Điều Kiện Kích Hoạt | Độ Sâu Tối Đa Cũ | **Độ Sâu Tối Đa Mới (`max_depth`)** |
| :--- | :--- | :---: | :---: |
| **ELITE** | $	ext{PnL} \ge \$1,000,000$ HOẶC $	ext{Sharpe} \ge 1.25$ | 4 thế hệ | **6 thế hệ** |
| **PROMISING** | $	ext{PnL} \ge \$500,000$ HOẶC $	ext{Sharpe} \ge 0.80$ | 3 thế hệ | **4 thế hệ** |
| **STANDARD** | Ý tưởng thông thường | 2 thế hệ | **2 thế hệ** |

### 2.2 Mở Rộng Số Lượng Biến Thể Tinh Chỉnh (`limit = 4`)
* Mỗi lần gọi `AlphaAgent.refine_candidate_with_llm`, LLM sinh đồng thời **4 biến thể tái cấu trúc toán học** độc lập kèm phân tích kinh tế định lượng.

### 2.3 Cơ Chế Hạn Mức Giả Thuyết Động (Dynamic Hypothesis Experiment Cap)
* Trong `decision_nodes.py` và `persistence_nodes.py`:
  - Mặc định cho các giả thuyết thông thường: `max_experiments_per_hypothesis = 5`.
  - **Khi Giả thuyết chứa ít nhất 1 Alpha đạt chuẩn ELITE ($	ext{PnL} \ge \$1	ext{M}$ hoặc $	ext{Sharpe} \ge 1.25$)**:
    Tự động mở rộng hạn mức thử nghiệm tối đa của giả thuyết lên **12 thử nghiệm** (`dynamic_cap = 12`) để đảm bảo không bao giờ bị cắt ngắn giữa chừng.

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **AC-1 (Elite Depth Extension to 6)**: Unit test chứng minh Alpha Elite có thể tiếp tục tinh chỉnh đến thế hệ thứ 6 ($G=6$) nếu vẫn duy trì hiệu suất cao.
2. **AC-2 (Promising Depth Extension to 4)**: Unit test chứng minh Alpha Promising có thể tinh chỉnh đến thế hệ thứ 4 ($G=4$).
3. **AC-3 (Dynamic Cap Expansion)**: Giả thuyết chứa Alpha Elite không bị dừng ở mốc 5 experiments mà tiếp tục chạy đến khi hoàn tất lộ trình tinh chỉnh.
4. **AC-4 (Test Suite Pass Rate 100%)**: Toàn bộ unit tests và linter checks đạt 100% (`uv run pytest tests/unit -m "not slow" -q`, `uv run ruff check src tests main.py`).
