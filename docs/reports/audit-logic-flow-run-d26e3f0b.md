# Báo Cáo Kiểm Toán Logic Tổng Thể Hệ Thống Alpha Research — Run d26e3f0b (39 Iterations, 236 Simulations)

**Trạng thái:** RESOLVED (Đã khắc phục hoàn toàn theo Quyết định 110)  
**Ngày cập nhật:** 2026-09-26  
**Mục tiêu:** Kiểm toán toàn diện luồng logic Research → Hypothesis → Generate → Validate → Simulate → Evaluate → Submit → Synthesis trên đợt chạy Run 3 (`run-d26e3f0b-7e23-4d46-8d5b-a6dd38e96215`), làm rõ nguyên nhân tại sao hệ thống chạy 39 iterations, thực hiện 236 simulations (224 simulations thành công trên WorldQuant BRAIN) trong nhiều giờ nhưng tỷ lệ đạt chuẩn nộp là 0% (0 passed, 0 submitted), và giải mã hiện tượng bế tắc trường dữ liệu (Datafield Stagnation).  
**Nguồn tham chiếu:**
- `docs/decisions/110-remediate-datafield-lockout-context-flow-and-thematic-rotation.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- Database `data/brain-research.db` (bảng `runs`, `iterations`, `audit_events`, `candidates`, `evaluations`, `simulations`, `submission_operations`, `experiments`)
- Mã nguồn: `src/brain_research/adapters/vector_store.py`, `src/brain_research/application/manager.py`, `src/brain_research/graph/workflow.py`, `src/brain_research/application/generation.py`, `src/brain_research/agents/evaluation_agent.py`
**Assumption:**
- Cơ sở dữ liệu ghi nhận 236 lượt mô phỏng thực tế và 231 lượt đánh giá là dữ liệu thực nghiệm chuẩn xác từ WorldQuant BRAIN API.
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Auditor 1 (Logic Specialist)  
**Change log:**
- 2026-09-26 — Khởi tạo báo cáo kiểm toán logic cho Run d26e3f0b.
- 2026-09-26 — Toàn bộ các phát hiện đã được khắc phục triệt để trong Quyết định Kiến trúc 110 (`docs/decisions/110-remediate-datafield-lockout-context-flow-and-thematic-rotation.md`).

---

## 1. Tóm tắt Thực trạng Lượt chạy Run 3 (Run d26e3f0b)

- **Thời gian chạy:** 39 iterations liên tục (`iteration-1` đến `iteration-39`).
- **Tổng số Candidate sinh ra:** 254 candidates.
- **Tổng số Lượt mô phỏng WorldQuant BRAIN API:** 236 simulations (`SUCCEEDED: 224`, `UNKNOWN_EXTERNAL_RESULT/TIMEOUT: 7`, `PENDING: 5`).
- **Tổng số Lượt đánh giá (Evaluations):** 231 evaluations.
- **Kết quả đánh giá:** 
  - `PASSED: 0` (0.0%).
  - `SUBMITTED: 0` (0.0%).
- **Phân bố các lỗi từ chối chính:**
  - `LOW_FITNESS` / `LOW_SHARPE`: 224/231 (97.0%).
  - `LOW_SUB_UNIVERSE_SHARPE`: 135/231 (58.4%).
  - `CONCENTRATED_WEIGHT`: 131/231 (56.7%).
  - `BROWSER_TIMEOUT`: 7/231 (3.0%).

---

## 2. Chi tiết Các Phát hiện Kiểm toán (Findings)

### Finding 1: Bộ Nhớ Vector RAG Bị Nghẽn Ở 101 Điểm Khiến 100% (254/254) Candidates Bị Khóa Vào Cùng 2 Trường Dữ Liệu
- **Evidence:**
  - Qua 254 candidates sinh ra trong Run 3, có đúng **254/254 (100%)** biểu thức bị ép sử dụng `earnings_per_share_minimum` hoặc `cashflow_efficiency_rank_derivative`.
  - Kiểm tra metadata vector store `wq_datafields`: Vector collection chỉ chứa **101 points** (thay vì 4,367 fields có trong catalog snapshot).
  - Hàm `search_vector_datafields` trong `src/brain_research/adapters/vector_store.py` truy vấn trực tiếp vào collection 101 points mà không tự động kiểm tra `min_points >= 4000`.
- **Issue:** Toàn bộ 4,367 trường dữ liệu phong phú của WorldQuant BRAIN (Option skews, News sentiment, Analyst revisions, Short interest, Microstructure) bị che khuất hoàn toàn, hệ thống chỉ lặp đi lặp lại 2-3 trường quen thuộc trong 101 points mẫu.
- **Root Cause:** Collection Qdrant được khởi tạo ban đầu ở trạng thái rút gọn (101 points) và không có cơ chế tự động đồng bộ đầy đủ catalog khi khởi động service.
- **Impact:** Gây ra hiện tượng "Datafield Stagnation" cực kỳ nghiêm trọng, làm sụt giảm hoàn toàn khả năng khám phá tín hiệu alpha mới lạ.
- **Recommended Fix:** 
  1. Đồng bộ toàn bộ 4,367 trường vào vector store `wq_datafields`.
  2. Bổ sung cơ chế tự kiểm tra `min_points >= 4000` ngay bên trong `ensure_catalog_indexed()` và `search_vector_datafields()` để luôn đảm bảo 100% catalog được index.

---

### Finding 2: Tỷ Lệ Lỗi `CONCENTRATED_WEIGHT` (56.7%) và `LOW_SUB_UNIVERSE_SHARPE` (58.4%) Do Phép Cộng/Nhân Các Rank Trực Tiếp Mà Thiếu Bước Chuẩn Hóa Nhóm Cuối
- **Evidence:**
  - Trong các biểu thức đạt Sharpe cao nhất của Run 3 (Sharpe 1.28, Fitness 0.75):
    `rank(group_neutralize(ts_decay_linear(add(multiply(group_rank(volume,subindustry),group_rank(unsystematic_risk_last_30_days,subindustry)),group_rank(ts_backfill(earnings_per_share_minimum,60),subindustry)),10),subindustry))`
    vẫn bị fail `CONCENTRATED_WEIGHT` và `LOW_FITNESS`.
  - Lý do: Phép nhân `multiply(group_rank(...), group_rank(...))` tạo ra phân phối siêu lệch (quadratic distribution) kết hợp với phép cộng `add` trực tiếp tạo ra các đỉnh nhọn trọng số ở top 5-10 cổ phiếu lớn.
- **Issue:** Cấu trúc biểu thức alpha chưa đảm bảo phân phối trọng số đồng đều (uniform weight distribution) qua các sub-universes (Top 200, Top 500, Top 1000).
- **Root Cause:** Thiếu bước chuẩn hóa cross-sectional ranking trên từng thành phần trước khi cộng và sau khi nhân.
- **Impact:** Ngay cả khi alpha có Sharpe > 1.25, nó vẫn bị trượt kiểm tra phân bổ vốn của WorldQuant.
- **Recommended Fix:** Trong `context_compiler.py` và `generation.py`: Hướng dẫn mô hình luôn bọc các tích nhân tố bằng `group_rank(...)` hoặc `rank(...)` trước khi cộng với nhân tố khác: `add(group_rank(multiply(...), subindustry), group_rank(..., subindustry))`.

---

### Finding 3: Khả Năng Luân Chuyển Chủ Đề Nghiên Cứu (Thematic Rotation) Bị Dao Động Quanh 2 Theme Cố Định
- **Evidence:**
  - Trong 79 packets của Run 3, 100% theme chỉ luân chuyển giữa `institutional_flow` và `fundamental_quality`.
  - Các theme quan trọng khác của BRAIN như `PRICE_MOMENTUM_REVERSAL`, `VOLATILITY_RISK`, `OPTIONS_SURFACE`, `ANALYST_ESTIMATES`, `SHORT_INTEREST` không được kích hoạt tự động.
- **Issue:** Luồng chọn theme trong `ResearchManager` và `opportunity_engine` bị thiên kiến vào 2 theme có điểm số mặc định cao nhất.
- **Root Cause:** Thiếu cơ chế phạt bão hòa chủ đề (Thematic Satiation Penalty) khi một theme đã thất bại liên tiếp qua nhiều iterations.
- **Impact:** Giảm tính đa dạng của không gian tìm kiếm.
- **Recommended Fix:** Tăng cường `Thematic Satiation Penalty` trong `opportunity_engine.py` để ép hệ thống đổi sang các theme hoàn toàn mới (Options, Volatility, Momentum, Analyst) sau mỗi 3-4 iterations không có alpha đạt chuẩn.

---

## 3. Kết luận và Khuyến nghị Triển khai
1. Khôi phục đầy đủ 4,367 điểm vector store cho `wq_datafields` và tự động kiểm tra trước mọi lượt tìm kiếm.
2. Tinh chỉnh cấu trúc biểu thức sinh ra để đảm bảo phân bổ trọng số đồng đều, triệt tiêu `CONCENTRATED_WEIGHT` và `LOW_SUB_UNIVERSE_SHARPE`.
3. Kích hoạt luân chuyển chủ đề cưỡng bức (Forced Thematic Rotation) đa dạng 6+ nhóm chủ đề.
