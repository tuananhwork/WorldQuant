# Kế Hoạch Triển Khai: Nâng Cấp Hệ Thống Tự Cải Thiện (Self-Improving) & Tối Ưu Hóa Sinh Alpha

**PRD tham chiếu:** [`docs/prds/worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md)  
**Tài liệu liên quan:** [`docs/specs/worldquant-brain-system-architecture.md`](../specs/worldquant-brain-system-architecture.md), [`docs/reports/worldquant-brain-system-evaluation-and-roadmap.md`](../reports/worldquant-brain-system-evaluation-and-roadmap.md)  
**Trạng thái:** COMPLETED / IMPLEMENTED  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-08-28  
**Tác giả:** AI Assistant  
**Mục tiêu:** Nâng cấp hệ thống sinh Alpha thành một chu trình **Self-Improving khép kín**: đưa metrics và bài học từ các lượt mô phỏng trước vào prompt của LLM, xây dựng bộ đột biến thích ứng (Dynamic Metric-Driven Mutation) theo từng loại lỗi thực tế (High Turnover, Low Sharpe, Concentrated Weight), tối ưu hóa danh mục trường dữ liệu (Catalog Subsetting) để giảm >95% chi phí token prompt, và tinh chỉnh cấu hình decay mặc định.

---

## 1. Bối cảnh & Vấn đề Cần Giải Quyết

Qua thực nghiệm chạy thực tế với Direct API (`BrainDirectApiAdapter`), hệ thống đã chứng minh khả năng mô phỏng nhanh chóng và tạo ra Alpha có tiềm năng sinh lời cao (Sharpe 1.82, PnL $4.4M). Tuy nhiên, 3 nút thắt cốt lõi được nhận diện:
1. **Feedback Loop AI bị ngắt quãng:** LLM không nhận được phản hồi từ các Alpha trước đó (Sharpe, Turnover, mã lỗi từ chối), dẫn đến việc lặp lại sai lầm ở các vòng lặp sau.
2. **Nghẽn Token Prompt nghiêm trọng:** Nạp toàn bộ 4.545 fields từ catalog vào prompt khiến mỗi request LLM tiêu tốn **~44.000 tokens** (làm chậm thời gian phản hồi và tăng nguy cơ vượt budget).
3. **Turnover Alpha vượt ngưỡng cho phép (> 0.70):** Các công thức sinh ra thiếu toán tử làm mượt thời gian (`ts_decay_linear`, `ts_mean`), trong khi mutation chỉ bọc thô (`rank`, `zscore`, `abs`).

---

## 2. Chi Tiết Các Giải Pháp Đã Triển Khai

### 2.1. Lọc Danh Mục Trường Dữ Liệu Thông Minh (Catalog Subsetting)
**Tệp chỉnh sửa:** [`src/brain_research/application/generation.py`](../../src/brain_research/application/generation.py)
- **Cơ chế:**
  - Định nghĩa tập trường dữ liệu cốt lõi chuẩn định lượng (`CORE_PROMPT_FIELDS` gồm ~36 trường: `close`, `open`, `volume`, `returns`, `vwap`, `subindustry`, `ebitda`, `roe`,...).
  - Kết hợp với các trường dữ liệu được trích xuất động từ giả thuyết nghiên cứu (`ResearchPacket`).
  - Giới hạn danh mục nạp vào Prompt cho LLM chỉ từ **30–64 trường dữ liệu quan trọng nhất**.
  - **Kết quả:** Giảm lượng Prompt Token từ **~44.000 tokens xuống còn ~600 tokens/request (giảm hơn 98%)**, thời gian sinh Alpha từ LLM giảm xuống còn **~9 giây**.

### 2.2. Khép Kín Vòng Lặp Phản Hồi Thực Nghiệm (Closed-Loop Feedback Injection)
**Tệp chỉnh sửa:** [`src/brain_research/application/generation.py`](../../src/brain_research/application/generation.py), [`src/brain_research/graph/autonomous.py`](../../src/brain_research/graph/autonomous.py)
- **Cơ chế:**
  - Node `_expression_agent` truyền toàn bộ lịch sử thử nghiệm `prior_experiments=current.experiments` vào `AlphaGenerator.generate()`.
  - Hàm `_build_prior_feedback()` tổng hợp tối đa 4 thử nghiệm gần nhất với đầy đủ các chỉ số: `Sharpe`, `Turnover`, `Fitness`, `Rejection Reasons`.
  - **Prompt Guidance thích ứng:**
    - Khi Alpha trước có Turnover > 0.70: Tự động bổ sung chỉ dẫn yêu cầu LLM phải áp dụng toán tử làm mượt (`ts_decay_linear`, `ts_mean`).
    - Khi Alpha trước có Sharpe thấp (< 1.0): Tự động hướng dẫn kết hợp phân nhóm ngành (`group_rank(..., subindustry)`) hoặc chuẩn hóa khối lượng.

### 2.3. Bộ Đột Biến Thích Ứng Định Hướng Theo Lỗi (Dynamic Metric-Driven Mutation)
**Tệp chỉnh sửa:** [`src/brain_research/agents/alpha_agent.py`](../../src/brain_research/agents/alpha_agent.py)
- **Cơ chế:**
  - Nâng cấp `AlphaAgent.mutate` phân tích trực tiếp lý do từ chối (`rejection_reasons`):
    - **Lỗi `HIGH_TURNOVER`:** Sinh các biến thể làm mượt thời gian: `ts_decay_linear(expr, 5)`, `ts_decay_linear(rank(expr), 10)`, `ts_mean(expr, 10)`.
    - **Lỗi `CONCENTRATED_WEIGHT` / `SUB_UNIVERSE`:** Sinh các biến thể trung hòa và xếp hạng theo ngành: `group_rank(expr, subindustry)`, `group_neutralize(rank(expr), subindustry)`, `group_zscore(expr, subindustry)`.
    - **Lỗi `LOW_SHARPE` / `LOW_FITNESS`:** Sinh các biến thể kết hợp momentum hoặc lọc thanh khoản: `multiply(rank(expr), rank(volume))`, `ts_rank(expr, 22)`.
    - **Fallback:** Áp dụng các toán tử chuẩn (`rank`, `zscore`, `abs`).

### 2.4. Tinh Chỉnh Cấu Hình Mô Phỏng (Default Decay Smoothing)
**Tệp chỉnh sửa:** [`src/brain_research/adapters/direct_api.py`](../../src/brain_research/adapters/direct_api.py), [`src/brain_research/domain/alpha.py`](../../src/brain_research/domain/alpha.py)
- Cập nhật `DEFAULT_WQB_SETTINGS` với `decay: 4`, giúp WorldQuant server tự động áp dụng trọng số làm mượt theo cấp số nhân trong quá trình backtest, giảm thiểu tỷ lệ turnover vượt ngưỡng 0.70.
- Bổ sung `ts_decay_linear`, `ts_delta`, `group_neutralize` vào `default_catalog()` phục vụ việc validate cục bộ.

---

## 3. Kết Quả Kiểm Thử & Nghiệm Thu

| Hạng mục kiểm tra | Lệnh thực hiện | Kết quả nghiệm thu |
| :--- | :--- | :--- |
| **Unit & Integration Tests** | `uv run pytest -q` | **86 passed** (100% tests đạt) |
| **Type Safety** | `uv run mypy src/brain_research` | **Success: 41 files clean** |
| **Code Quality & Linting** | `uv run ruff check src tests main.py` | **All checks passed!** |
| **LLM Token Benchmark** | Direct Generator Benchmark | Prompt token giảm từ **~44.000 xuống 589 tokens** |
| **Simulation Compatibility** | Direct API Simulation | Hỗ trợ đầy đủ toán tử làm mượt (`ts_decay_linear`, `ts_delta`, `group_neutralize`) |

---

## 4. Tóm Tắt Thay Đổi Files

1. **`src/brain_research/application/generation.py`**: Bổ sung Catalog Subsetting và Feedback Prompting.
2. **`src/brain_research/agents/alpha_agent.py`**: Cập nhật Dynamic Mutation Engine theo mã lỗi.
3. **`src/brain_research/domain/alpha.py`**: Cập nhật default catalog với toán tử `ts_decay_linear`, `ts_delta`, `group_neutralize`.
4. **`src/brain_research/adapters/direct_api.py`**: Cập nhật `DEFAULT_WQB_SETTINGS` với `decay: 4`.
5. **`src/brain_research/graph/autonomous.py`**: Nối dây `current.experiments` vào `_expression_agent`.
6. **`tests/unit/test_alpha_pipeline.py`**: Thêm unit tests cho Catalog Subsetting, Feedback Prompting và Dynamic Mutations.
