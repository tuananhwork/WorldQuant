# Quyết định Kiến trúc 72: Tối Đa Hóa Toàn Diện Ngân Sách Nghiên Cứu và Dỡ Bỏ Mọi Rào Chắn Giới Hạn Cứng (Comprehensive Budget Maximization & Cap Unbounding Architecture)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-22  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Dỡ bỏ toàn bộ các trần giới hạn cứng mang tính cản trở (Artificial Hard Caps) về số lượng thí nghiệm, chi phí token, số giả thuyết và thời gian chạy. Nâng trần ngân sách nghiên cứu lên mức tối đa trên toàn bộ hệ thống (`.env`, `config.py`, `state.py`, `models.py`, `manager.py`), trao không gian tối đa cho luồng tiến hóa Pure-LLM Dual-Agent hoàn thành các chu trình mài dũa alpha đạt chuẩn nộp thực tế mà không lo bị ngắt quãng giữa chừng.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/decisions/70-pure-llm-dual-agent-evolution-harness.md`
- `docs/decisions/71-eliminate-prompt-negative-constraints-and-delegate-dedup-to-harness.md`
- `src/brain_research/config.py`
- `src/brain_research/domain/manager.py`
- `src/brain_research/graph/state.py`
- `src/brain_research/domain/models.py`
**Phạm vi tác động:**
- `.env`
- `src/brain_research/config.py`
- `src/brain_research/domain/manager.py`
- `src/brain_research/domain/models.py`
- `src/brain_research/graph/state.py`
- `src/brain_research/graph/nodes/persistence_nodes.py`
- `docs/decisions/README.md`
- `tests/unit/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

1. **Nguy Cơ Bị Cắt Ngang Giữa Chừng Khi Alpha Đang Tiến Hóa Đạt Đỉnh**:
   - Ở các lượt chạy thực nghiệm gần đây (như `run-0f133adb...`), hệ thống tìm ra được Alpha đạt Sharpe **1.42**, Fitness **1.11**, PnL **+$3.78M**, và LLM Strategist đang tiến hành mài dũa để sửa nốt lỗi `SUB_UNIVERSE_SHARPE`.
   - Tuy nhiên, các giới hạn cứng mặc định (như `max_total_experiments = 20`, `max_iterations = 10`, `max_cost = 50`) đã khiến hệ thống tự động kết thúc với trạng thái `COMPLETED_WITHOUT_SUBMISSION` khi chưa kịp hoàn thành bản fix cuối cùng.
2. **Yêu Cầu Từ Người Dùng & Nhu Cầu Thực Tế**:
   - Người dùng đã xác nhận rõ ràng: *"Tăng tối đa ngân sách giới hạn đi, không lo thiếu quota LLM hoặc số lượng alpha sim trên WQ đâu, miễn hệ đạt hiệu quả là được"*.
   - Hệ thống cần được giải phóng hoàn toàn khỏi các rào cản ngân sách nhân tạo để tự do tiến hóa cho đến khi đạt chuẩn nộp thành công vào Out-of-Sample (OS) của WorldQuant Brain.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1 Bảng Cập Nhật Trần Ngân Sách Hệ Thống Toàn Diện

| Tham Số Ngân Sách / Giới Hạn | Mức Mặc Định Cũ | **Mức Tối Đa Mới Sau Nâng Cấp** | Ý Nghĩa Thực Tế |
| :--- | :---: | :---: | :--- |
| **`RESEARCH_MAX_ITERATIONS`** | 10 | **100** | Cho phép chạy sâu tới 100 chu kỳ lặp nếu cần thiết. |
| **`max_total_experiments`** | 20 | **200** | Cho phép thực thi tối đa 200 thí nghiệm mô phỏng trên 1 run. |
| **`max_hypotheses`** | 5 | **20** | Cho phép khai phá tới 20 giả thuyết kinh tế khác nhau. |
| **`max_experiments_per_hypothesis`** | 5 (hoặc 12) | **25** | Mỗi giả thuyết có thể chạy tối đa 25 thí nghiệm để mài dũa sâu. |
| **`RESEARCH_MAX_COST`** | $50.00 USD | **$500.00 USD** | Đảm bảo không bao giờ bị nghẽn ngân sách tài chính LLM. |
| **`RESEARCH_MAX_TOKENS`** | 200,000 | **10,000,000** | Ngân sách token khổng lồ (10 triệu tokens). |
| **`RESEARCH_MAX_DURATION_SECONDS`**| 86,400s (24h) | **604,800s (7 ngày)** | Hỗ trợ các lượt chạy dài hơi không bị gián đoạn timeout. |
| **`WQB_DAILY_SIMULATION_LIMIT`** | 10–500 | **2,000** | Tối đa hóa khả năng mô phỏng hàng ngày trên WQ Brain API. |
| **`WQB_DAILY_SUBMISSION_LIMIT`** | 10 | **50** | Sẵn sàng nộp mọi Alpha đạt chuẩn mà không lo chạm trần ngày. |
| **`WQB_MAX_CONCURRENT_SIMULATIONS`**| 5 | **10** | Tăng tốc độ mô phỏng song song theo lô (Batch Concurrency). |

### 2.2 Đồng Bộ Hóa Mức Mặc Định Trong Mã Nguồn
* Cập nhật đồng bộ các giá trị mặc định trong `config.py`, `domain/manager.py`, `domain/models.py`, `graph/state.py` và `.env`.
* Đảm bảo mọi lượt chạy tự hành mới khởi tạo đều tự động thừa hưởng bộ ngân sách tối đa này.

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **AC-1 (Config & Env Synchronization)**: Toàn bộ các biến môi trường trong `.env` và thuộc tính trong `Settings` phản ánh chính xác các trần ngân sách mới.
2. **AC-2 (Initial State Unbounding)**: Hàm `initial_state()` trong `graph/state.py` khởi tạo `ResearchBudget(max_total_experiments=200, max_hypotheses=20, per_hypothesis_budget=25)`.
3. **AC-3 (Test Suite Integrity)**: Toàn bộ 1,470 unit tests vượt qua 100% không bị lỗi hồi quy (`pytest`, `ruff`).
