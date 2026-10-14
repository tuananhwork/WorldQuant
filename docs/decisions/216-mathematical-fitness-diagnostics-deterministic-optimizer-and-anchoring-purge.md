# Quyết định Kiến trúc 216: Chẩn Đoán Toán Học Fitness, Deterministic AST Optimizer và Giải Phóng Bẫy Mỏ Neo (Mathematical Fitness Diagnostics, Deterministic AST Optimizer & Anchoring Purge)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-14  
**Tác giả / Agent:** Lead Quantitative Systems Architect & AI Agent  
**Mục tiêu:** Khắc phục 5 điểm nghẽn kỹ thuật được phát hiện qua kiểm toán trace `b6fdbfefb6214772297d66256747e33b`: (1) Phân vùng và giải phóng bẫy mỏ neo trong `research_synthesis.py`; (2) Thay thế chẩn đoán Turnover mơ hồ bằng công thức số học định lượng $R_{req}$ trong prompt Modeler; (3) Tinh gọn prompt Modeler và đưa rào chắn cú pháp cấm Infix/Keyword args lên hàng đầu; (4) Xây dựng Deterministic AST Grid Search trong `AlphaOptimizerEngine` thay vì đoán mò qua LLM; (5) Luân chuyển Category tự động trong loop khi chạy chế độ data-driven.

**Nguồn tham chiếu:**
- Trace Langfuse: `b6fdbfefb6214772297d66256747e33b`
- `docs/plans/fancy-petting-blanket.md`
- `docs/decisions/215-complete-eradication-of-thematic-framework-and-unification-of-dataset-driven-exploration.md`
- `docs/decisions/212-pure-llm-sovereignty-fail-closed-and-diagnostic-reprompt.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CODEBASE_DESIGN_RULES.md`

**Phạm vi tác động:**
- `src/brain_research/domain/diagnostics.py` (Mới)
- `src/brain_research/application/research_synthesis.py`
- `src/brain_research/agents/alpha/modeler.py`
- `src/brain_research/application/optimizer.py`
- `src/brain_research/application/service.py`
- `tests/unit/test_adr216_diagnostics_and_optimizer.py` (Mới)

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Kiểm toán trace `b6fdbfefb6214772297d66256747e33b` (23 iterations, 278 evaluations, 61 simulations thực) phát hiện:
1. **Bẫy Mỏ Neo (Anchoring Trap):** `compact_historical_experiments(top_k_sharpe=3)` đưa top Sharpe cũ (`anl4_eps`, `iv_skew`, `pcr_oi`) vào prompt sinh hypothesis mới, khiến LLM bị neo tâm lý và lặp lại 3 trường này suốt 23 iterations.
2. **Sai Lệch Chẩn Đoán Fitness:** Prompt Modeler cho rằng Fitness < 1.00 là do Turnover > 20% và bảo LLM tăng decay. Thực tế 10 alpha cận ngưỡng có Turnover rất đẹp (12-16%) nhưng Returns quá thấp (~6.5%). Tăng decay làm Returns sụt giảm nhanh hơn, kéo Fitness và Sharpe sụp đổ.
3. **Nợ Cú Pháp (Syntax Debt):** 73 lần kích hoạt `SyntaxRepairTask` do LLM dùng Infix (`-`, `+`), keyword args (`group=`), quantile mismatch (`rank - zscore`), và lồng group quá sâu (>2) vì prompt Modeler quá dài dòng, loãng chú ý.
4. **Optimizer Đoán Mò:** 119/119 biến thể của `AlphaOptimizerEngine` bị REJECTED vì chỉ gọi lại LLM đoán mò tham số thay vì chạy tìm kiếm số học có hệ thống.
5. **Mất Khả Năng Luân Chuyển Dataset:** Khi chạy `--loop` không có `--theme`, hệ thống dán nhãn tĩnh `AUTONOMOUS-DATA-DRIVEN-EXPLORATION` và không tự động xoay tua Category dữ liệu.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### A. Định Lượng Hóa Chẩn Đoán Toán Học Fitness
- Tạo module `src/brain_research/domain/diagnostics.py` đóng gói DTO `MathematicalDiagnosticContext(StrictContractModel)`.
- Áp dụng công thức giải tích chính xác từ cơ chế tính Fitness của WorldQuant:
  $$R_{req} = \frac{\text{Target\_Fitness}^2 \times \max(\text{Turnover}, 0.125)}{\text{Sharpe}^2}$$
- Phân loại rõ ràng:
  - Nếu $\text{Turnover} \le 18\%$: Gắn cờ `RETURN_DEFICIT`. Chỉ thị LLM **CẤM TĂNG DECAY**, tập trung khuếch đại độ phân tách đuôi phân phối (`signed_power(..., 1.25 - 1.50)` hoặc lọc thanh khoản) để nâng Returns lên $\ge R_{req}$.
  - Nếu $\text{Turnover} > 25\%$: Gắn cờ `TURNOVER_CHURN`. Chỉ thị LLM kéo dài cửa sổ lookback để nén Turnover.

### B. Phân Vùng Lịch Sử và Giải Phóng Bẫy Mỏ Neo
- Trong `research_synthesis.py`, hàm `compact_historical_experiments` bắt buộc phân vùng theo Category/Target Dataset của hypothesis hiện tại.
- Ngăn chặn triệt để việc lấy top Sharpe của Category cũ tiêm vào Category mới.

### C. Tinh Gọn Prompt Modeler và Tăng Cường Kỷ Luật Cú Pháp
- Tinh gọn prompt của Modeler, cắt giảm 40% văn bản lý thuyết thị trường rườm rà.
- Đặt các nguyên tắc cú pháp POSITIONAL-ONLY, CẤM INFIX (`-`, `+`, `*`), CẤM KEYWORD (`=`), và GIỚI HẠN GROUP DEPTH $\le 2$ ngay đầu prompt.

### D. Bổ Sung Deterministic AST Grid Search Cho Optimizer
- Nâng cấp `AlphaOptimizerEngine` trong `src/brain_research/application/optimizer.py`:
  - Xây dựng `deterministic_ast_grid_search()` sử dụng `TransformationLibrary`.
  - Quét có hệ thống trên lưới siêu tham số: `decay ∈ [4, 8, 12, 18, 25]`, `truncation ∈ [0.05, 0.08, 0.10]`, `neutralization ∈ [SUBINDUSTRY, INDUSTRY, SECTOR]`, `power ∈ [1.15, 1.30, 1.45]`.
  - Đảm bảo 100% biến thể grid sinh ra đúng cú pháp AST tuyệt đối.

### E. Tự Động Luân Chuyển Category Dữ Liệu Trong Loop
- Trong `service.py`, khi chạy chế độ data-driven (`theme=None`), kích hoạt cơ chế Round-Robin Category (`FUNDAMENTAL` $\to$ `ANALYST` $\to$ `OPTIONS` $\to$ `PRICE_VOLUME` $\to$ `SENTIMENT`) giữa các iterations để giải phóng triệt để không gian khám phá.
