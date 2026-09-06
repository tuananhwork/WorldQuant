# Quyết định: Khử Thiên Kiến Sinh Alpha Toàn Diện & Bộ Lọc Cú Pháp Đệ Quy (Deep AST Sanitizer)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-06  
**Mục tiêu:** Xử lý dứt điểm 5 nguyên nhân thiên kiến cốt lõi trong pipeline nghiên cứu Alpha của WorldQuant BRAIN (Prompt Priming, Memory Feedback Loop, Base LLM Prior, Turnover Risk & Priority Function Bias, AST Root Sanitizer Limitation), chuẩn hóa pipeline hoàn toàn trừu tượng - generic, và mở rộng bộ lọc AST thành Deep Recursive Sanitizer.  
**Nguồn tham chiếu:**
- Báo cáo Audit 5 nguyên nhân cốt lõi gây thiên kiến trong WorldQuant BRAIN Pipeline.
- `docs/decisions/worldquant-brain-single-point-smoothing-and-neutralization-hygiene.md`.
- `docs/plans/worldquant-brain-comprehensive-alpha-debiasing-and-deep-ast-sanitizer.md`.
- `src/brain_research/application/generation.py`, `src/brain_research/domain/memory.py`, `src/brain_research/domain/transformations.py`.  
**Assumption:**
- WorldQuant BRAIN Simulator tự động xử lý neutralization theo setting (ví dụ `SUBINDUSTRY`) và decay vị thế theo setting (ví dụ `decay: 10`).
- Cú pháp FASTEXPR là bất biến theo quy chuẩn của WorldQuant Brain.  
**Câu hỏi mở:** TBD — Đo lường thực tế mức độ phân tán (entropy) của các họ toán tử sau 100 vòng lặp tự động.  
**Người/agent đề xuất:** AI Quant Architect & System Auditor  
**Change log:** 2026-09-06 — Khởi tạo quyết định kiến trúc sau đợt audit 5 nguyên nhân thiên kiến.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Issues)

Dù codebase đã dọn dẹp các mảng hằng số (hardcoded template arrays), pipeline sinh alpha vẫn bị khóa vào khuôn mẫu `ts_decay_linear(group_neutralize(...))` do sự cộng hưởng của 5 nguyên nhân:
1. **Prompt Priming:** System Prompt tại `generation.py` chỉ định cụ thể tên toán tử arity guard (`ts_regression`, `trade_when`, `group_rank`, `group_mean`) và hối thúc làm mịn chuỗi thời gian.
2. **Memory Feedback Loop:** 32 alpha OS trong quá khứ được nạp vào memory kèm nguyên văn chuỗi biểu thức, và `query_relevant_feedback` tự động sinh gợi ý chỉ định các toán tử làm mịn/nhóm. Khi chuyển vào `_build_prior_feedback`, LLM nhận các chuỗi này làm Few-shot và học vẹt.
3. **Base LLM Prior:** Pre-training prior của Gemini hướng mạnh về Kakushadze 101 Alphas (chứa dày đặc `rank`, `ts_rank`, `ts_decay_linear`, `close`, `open`).
4. **Hàm chấm điểm ưu tiên (`_expression_priority` & `estimate_turnover_risk`):** Quy chụp mọi biểu thức không có decay là `HIGH TURNOVER RISK` và trừ 10 điểm (chênh lệch 20 điểm so với alpha có decay), loại bỏ mọi sáng tạo dựa trên dữ liệu Fundamental hoặc toán tử lookback dài.
5. **Giới hạn của `sanitize_ast_root_wrappers`:** Chỉ bóc tách ở root node; các biểu thức dạng tích/tổng hai vế `A * group_neutralize(B, subindustry)` giữ nguyên 100% wrapper bên trong khi gửi sang WQB API.

---

## 2. Quyết định Kiến trúc Chốt (Final Architecture Decision)

1. **System Prompt & Feedback Neutrality:**
   - Xóa bỏ toàn bộ tên toán tử cụ thể trong System Prompt và Memory Feedback.
   - Arity & Signature Guards được diễn đạt ở mức trừu tượng dựa trên Catalog Metadata.
   - Few-shot examples chỉ hiển thị mục tiêu kinh tế trừu tượng (Economic Hypothesis Masking), không cung cấp nguyên văn cú pháp raw của các alpha passed.
2. **Turnover Risk & Priority Model Refactoring:**
   - Nâng cấp `estimate_turnover_risk`: Tự động nhận diện dữ liệu Fundamental (turnover tự nhiên < 0.05) và time-series lookback $\ge 20$. Xóa bỏ nhánh gán `HIGH` mặc định khi không có decay.
   - Tái cân bằng `_expression_priority`: Tăng trọng số AST Novelty và Family Entropy, giảm thiểu biên độ phạt turnover rủi ro không có căn cứ.
3. **Deep Recursive AST Sanitizer:**
   - Nâng cấp `sanitize_ast_root_wrappers` thành bộ duyệt đệ quy (Deep Recursive AST Sanitizer).
   - Bóc tách toàn diện `group_neutralize(X, G)` tại bất kỳ node nào nếu $G$ trùng với `simulation_settings['neutralization']`.
   - Thu thập và đồng bộ tham số `decay` lên tầng `simulation_settings`.

---

## 3. Kế hoạch Kiểm chứng & Tác động (Verification & Impact)

- **Unit tests:** Bổ sung test case kiểm tra Deep AST unwrapping cho biểu thức nhị phân; test System Prompt không chứa bất kỳ tên toán tử cụ thể nào; test `estimate_turnover_risk` với fundamental data.
- **Tác động:** `generation.py`, `memory.py`, `transformations.py`.
