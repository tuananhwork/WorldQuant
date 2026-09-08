# 43. Comprehensive Bottleneck Overhaul: Local Correlation Guard, Dynamic Universe Allocator, Proactive Rate Pacer, and Motif De-biasing

**Trạng thái:** ACCEPTED
**Ngày cập nhật:** 2026-09-08
**Tác giả:** Subagent
**Mục tiêu:** 

---

## Bối cảnh & Vấn đề

Qua quá trình chạy thực tế và đợt audit chuyên sâu từ 4 subagent trên hệ thống WorldQuant BRAIN, hệ thống bộc lộ 4 điểm nghẽn nghiêm trọng:

1. **Local Correlation Checking bị ngắt kết nối/stub**: `memory.is_known_correlated` bị dính stub `pass` ở dòng so sánh cấu trúc; check Jaccard token ở `_browser_submit` chỉ log warning (non-blocking); lệch tên trường `returns_series` vs `pnl_series` trong `submissions.py`.
2. **Universe allocation mặc định USA TOP3000**: `_expression_agent` chỉ đọc `research_goal.target_universe` (luôn default TOP3000) bỏ qua `experiment_plan` và `simulation_settings`; thiếu cơ chế tự động chọn universe ít alpha hơn để tránh tương quan.
3. **Rate limiting bị động (HTTP 429 penalties)**: Không có client-side pacing giữa các request; polling mô phỏng quá dày (1s); phân trang không nghỉ; thundering herd khi hết hạn phạt 429.
4. **Motif Bias lặp lại công thức cũ**: Stratified quota ép 70% trường PV & Fundamental cơ bản; `DYNAMIC_THEME_TEMPLATES` hardcode danh sách trường cũ; prompt feedback in nguyên xi công thức thất bại; `_catalog_fallback_expressions` sinh công thức cũ.

## Quyết định Thiết kế & Phạm vi Triển khai

### Module 1: Local Correlation Guard & Preflight Hard-Block

- Sửa `is_known_correlated` trong `src/brain_research/domain/memory.py`: Thay stub `pass` bằng thuật toán tính độ tương đồng cấu trúc AST Weisfeiler-Lehman Jaccard (`compute_ast_similarity >= 0.70`).
- Chuyển check Jaccard token trong `autonomous.py` (`_browser_submit`) thành **blocking gate**: nếu `max_allowed_jaccard >= 0.75` với alpha đã submit, từ chối nộp với lý do `CORRELATED_SUBMITTED_PORTFOLIO`.
- Sửa `rec.returns_series` thành `rec.pnl_series` trong `src/brain_research/persistence/submissions.py` và `browser.py`.
- Bổ sung bước kiểm tra AST similarity trước khi mô phỏng trong `_dedupe` hoặc `screening_simulate`.

### Module 2: Dynamic Saturation-Based Universe Allocator

- Thêm cấu hình `wqb_universe_routing_mode: Literal["least_crowded", "round_robin", "fixed"] = "least_crowded"` trong `config.py`.
- Xây dựng hàm `select_optimal_universe` trong `planner.py`: đếm số lượng alpha đã submit trong từng universe từ `SubmissionStore.list_submitted()`, tự động ưu tiên universe ít alpha nhất trước (`TOP200` -> `TOP500` -> `TOP1000` -> `TOP3000`).
- Sửa dòng 968 trong `autonomous.py` (`_expression_agent`): đọc universe theo thứ tự ưu tiên `experiment_plan.target_universe` -> `simulation_settings['universe']` -> `research_goal.target_universe`.
- Sửa dòng 201 trong `autonomous.py` (`_research_agent`): truyền `target_universe` từ `simulation_settings` vào `ResearchGoal`.
- Cập nhật `service.py` (`_run_once` và `run_loop`) để sử dụng `select_optimal_universe`.

### Module 3: Proactive Client-Side Rate Pacer (Leaky Bucket + Token Bucket)

- Tạo class `ApiRatePacer` trong `src/brain_research/adapters/direct_api.py`:
  - Enforce khoảng cách tối thiểu giữa 2 request HTTP bất kỳ: `wqb_api_min_request_interval_seconds = 0.4s`.
  - Giới hạn tốc độ duy trì: `wqb_api_hourly_rate_limit = 1800` req/giờ.
  - Hỗ trợ broadcast global pause kèm randomized jitter (+0.5s - 2.0s) khi gặp 429.
- Bọc `self._rate_pacer.acquire()` trong `_api_get` và `_api_post`.
- Thêm sleep 0.5s giữa các trang khi phân trang trong `fetch_submitted_alphas` và `_fetch_alpha_details`.
- Sửa polling mô phỏng: loại bỏ ép cứng `min(1.0, poll_interval)`, thêm initial delay 3.0s trước lần poll đầu tiên.
- Phân biệt `BrainRateLimitError` với `QuotaExceededError`.

### Module 4: De-biasing & 4,367 Catalog Expansion

- Trong `src/brain_research/application/manager.py`: bỏ `candidate_fields` hardcoded trong `DYNAMIC_THEME_TEMPLATES`, chuyển sang dynamic categories và keywords.
- Trong `src/brain_research/application/planner.py`: bỏ đoạn `(Utilizing key factors: ...)` tự động chèn vào câu hypothesis.
- Trong `src/brain_research/application/context_compiler.py`: loại bỏ ép cứng 35% PV và 35% Fundamental khi không có category; xoay vòng phân bổ qua 7 danh mục catalog (Analyst, News, Fundamental, Options, v.v.).
- Trong `src/brain_research/application/generation.py`:
  - Mask cú pháp công thức cũ trong prompt feedback (`_format_compact_experiment_feedback`), chỉ giữ lại mô tả lỗi kinh tế và thuộc tính cấu trúc để tránh LLM sao chép subtree.
  - Cải tiến `_catalog_fallback_expressions` để lấy mẫu ngẫu nhiên có kiểm soát từ catalog 4,367 trường thay vì sinh motif cố định `sales/equity` hay `open-close`.

## Hậu quả & Tiêu chí Nghiệm thu

1. Không có request mô phỏng hoặc submit nào bị sàn phạt 429 do spam burst.
2. Universe có số lượng alpha thấp hơn được tự động chọn trước khi chạy.
3. Candidate tương đồng cấu trúc $\ge 0.70$ với alpha đã submit bị chặn ngay tại local trước khi submit lên sàn.
4. LLM được cung cấp đa dạng các trường Analyst, News, Options, Cashflow thay vì chỉ tập trung vào `open - close` và `sales / equity`.
5. 100% test unit tiếp tục pass, mypy và ruff clean.
