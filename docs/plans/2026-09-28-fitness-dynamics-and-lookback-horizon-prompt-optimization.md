# KẾ HOẠCH HÀNH ĐỘNG: TIÊM BỐI CẢNH ĐỘNG LỰC HỌC CHỈ SỐ FITNESS VÀ TỐI ƯU HÓA CỬA SỔ LOOKBACK TRONG PROMPT LLM

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-28  
**Tác giả / Agent:** Principal Quantitative Architect & Research Engineer  
**Mục tiêu:** Nâng cấp cấu trúc Prompt của `AlphaGenerator` và `AlphaRefiner` để cung cấp bối cảnh toán học nội tại về chỉ số Fitness ($	ext{Fitness} \propto 	ext{Sharpe} 	imes \sqrt{|	ext{Returns}| / 	ext{Turnover}}$) và định hướng đồng bộ cửa sổ lookback/decay theo chu kỳ cập nhật dữ liệu kế toán/dự báo (10–30 ngày), giúp hạ Turnover xuống $\le 10\%-15\%$ và bứt phá Fitness $\ge 1.00$ để đạt chuẩn Submittable Alpha trên WorldQuant Brain.

**Tài liệu tham chiếu:**
- `docs/reports/2026-09-28-audit-datafields-theme-selection-and-refinement-bottlenecks.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `src/brain_research/application/generation.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/application/context_compiler.py`

**Giả định (Assumptions):**
- 100% nội dung prompt đưa vào LLM sử dụng tiếng Anh kỹ thuật định lượng chuẩn (Standard Technical English).
- Tuyệt đối không hardcode công thức mẫu hoặc code FASTEXPR cố định trong prompt (tuân thủ Nguyên tắc 2 của `LLM_PROMPT_RULES.md`).
- Hướng dẫn mang tính toán học trực giác tổng quát (Generic Mathematical & Economic Dynamics).

**Câu hỏi mở (Open Questions):**
- Việc mở rộng cửa sổ lookback có làm giảm độ nhạy của tín hiệu ở các nhóm Price/Volume không? (Không, vì prompt hướng dẫn phân hóa: 1-5 ngày cho Price/Volume microstructure, 10-30 ngày cho Fundamental & Consensus Estimate Revisions).

**Lịch sử thay đổi (Changelog):**
- 2026-09-28: Khởi tạo kế hoạch hành động tối ưu hóa prompt động lực Fitness và horizon lookback.

---

## I. BỐI CẢNH VÀ NGUYÊN NHÂN KỸ THUẬT

Qua kiểm toán thực nghiệm 106+ simulations trên WorldQuant Brain trong run `run-9e3b65e1`:
1. **Sharpe ratio đã đạt đỉnh cao**: Đạt **`1.30 – 1.48`** (với PnL lên tới **+$4.96M**, Drawdown **3.67% – 8.57%**), vượt xa ngưỡng `Sharpe >= 1.25`.
2. **Điểm nghẽn duy nhất là Fitness**: Fitness dao động trong khoảng **`0.56 – 0.81`** (chưa chạm ngưỡng $\ge 1.00$).
3. **Nguyên nhân toán học**:
   $$	ext{Fitness} pprox 	ext{Sharpe} 	imes \sqrt{rac{	ext{Annualized Returns}}{	ext{Turnover}}}$$
   Do prompt hiện tại không giải thích cơ chế nội tại của Fitness, Modeler LLM có xu hướng dùng các lookback quá ngắn (`ts_delta(cfps, 4)`, `ts_delta(cfps, 5)`) trên dữ liệu dòng tiền kế toán/dự báo vốn có tính chu kỳ trung hạn. Việc này đẩy Turnover lên **25% – 35%**, khiến tỷ số $\sqrt{	ext{Returns}/	ext{Turnover}}$ chỉ còn **$0.43 - 0.55$**, làm ghìm Fitness lại.
4. **Giải pháp**:
   Cung cấp hướng dẫn toán học rõ ràng để LLM tự cân đối:
   - Dùng lookback trung hạn (**10 – 30 ngày**) cho các trường kế toán và dự báo phân tích (`cfps`, `cfo`, `fcf`, `eps`, `ebitda`).
   - Tăng cường phân rã thời gian (**Decay 12 – 20 ngày**) để đưa Turnover về vùng **`5% – 15%`**, qua đó nâng $\sqrt{	ext{Returns}/	ext{Turnover}} \ge 0.85$ và đẩy $	ext{Fitness} \ge 1.10 - 1.50$.

---

## II. THIẾT KẾ CÁC THAY ĐỔI CỐT LÕI

### 1. Bổ sung Khối Trực giác Toán học Động lực Fitness vào System Prompt của `AlphaGenerator`
* **File mục tiêu**: `src/brain_research/application/generation.py`
* **Nội dung tiêm (100% Standard Technical English, Zero Sample Hardcoding)**:
  ```text
  FITNESS DYNAMICS & MULTI-DAY HORIZON BALANCING:
  - Metric Coupling: Fitness is mathematically proportional to Sharpe scaled by the square root of return-to-turnover ratio:
    Fitness ~ Sharpe * sqrt(|Annualized_Returns| / Turnover).
  - Horizon Alignment for Accounting & Estimates: Quarterly/monthly fundamental reports and analyst consensus revisions change at medium-to-long horizons. Applying ultra-short time-series lookbacks (e.g. 1-5 days) on forecast metrics introduces unnecessary noise, sharp turnover spikes (>25%), and suppresses Fitness.
  - Turnover Reduction Directives: For fundamental, analyst estimate, and balance sheet metrics, prefer medium lookback windows (10-30 days) and controlled portfolio decay (10-20 days). Lower turnover (5% - 15%) preserves Return/Turnover efficiency, elevating Fitness >= 1.00.
  ```

### 2. Cập nhật Hướng dẫn Tinh chỉnh trong `AlphaAgent` (Modeler & Strategist)
* **File mục tiêu**: `src/brain_research/agents/alpha_agent.py`
* **Nội dung**: Bổ sung hướng dẫn vào system prompt của `refine_with_strategic_directive` và `refine_candidate_with_llm` để khi LLM gặp bài toán `LOW_FITNESS` hoặc `HIGH_TURNOVER`, Modeler chủ động tăng lookback và nâng decay horizon để triệt tiêu turnover dư thừa.

---

## III. KẾ HOẠCH TRIỂN KHAI TDD (RED – GREEN – REFACTOR)

### Bước 1: Red Phase (Viết Unit Test)
* Tạo `tests/unit/test_fitness_dynamics_prompt_guidance.py`:
  - Test 1: Kiểm tra prompt của `AlphaGenerator` chứa đầy đủ từ khóa và nguyên lý `Fitness ~ Sharpe * sqrt(|Returns| / Turnover)` cùng hướng dẫn horizon 10-30 ngày.
  - Test 2: Kiểm tra prompt của `AlphaAgent` (Modeler Refiner) chứa hướng dẫn tối ưu hóa turnover và fitness dynamics.
  - Test 3: Đảm bảo không chứa bất kỳ sample alpha formula hardcode nào.
* Chạy test và xác nhận trạng thái FAIL.

### Bước 2: Green Phase (Cập nhật Code)
* Cập nhật `src/brain_research/application/generation.py` và `src/brain_research/agents/alpha_agent.py`.
* Chạy test và xác nhận trạng thái PASS.

### Bước 3: Refactor Phase (Kiểm tra Toàn vẹn)
* Chạy toàn bộ test suite: `uv run pytest tests/unit -m "not slow" -q`.
* Kiểm tra linting: `uv run ruff check src tests main.py`.

---

## IV. TIÊU CHÍ NGHIỆM THU (ACCEPTANCE CRITERIA)

1. **Tuân thủ quy chuẩn**: 100% prompt bằng tiếng Anh kỹ thuật, không chứa bất kỳ sample formula nào.
2. **Độ phủ bối cảnh**: Cả Generator và Refiner đều nhận được chỉ dẫn toán học về Fitness và hướng dẫn horizon lookback.
3. **Độ ổn định**: 100% test pass, coverage $\ge 80\%$, ruff & mypy hoàn toàn sạch lỗi.
