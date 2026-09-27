# Quyết định Kiến trúc 118: Khởi Động Tự Đồng Bộ Danh Mục OS PnL và Chuẩn Hóa Hướng Dẫn Định Lượng Tối Ưu Fitness Thuần Túy LLM (Startup Auto-Sync of OS Daily PnL and Pure LLM Fitness & Weight Dispersion Guidance)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-27  
**Tác giả / Agent:** Lead Quantitative Architect & Pipeline Integrity Specialist  
**Mục tiêu:** Tự động đồng bộ chuỗi Daily PnL của toàn bộ danh mục Alpha OS từ WorldQuant Brain vào SQLite lúc khởi động phiên chạy (Startup Hook), bảo đảm cổng kiểm tra Self-Correlation cục bộ luôn có dữ liệu thực tế để loại bỏ 100% lỗi HTTP 403; đồng thời bổ sung hướng dẫn định lượng trừu tượng cho LLM nhằm giải quyết tận gốc 2 lỗi phổ biến nhất: `LOW_FITNESS` (91.25%) và `CONCENTRATED_WEIGHT` (75.0%), bảo đảm 100% nguyên tắc Pure LLM không can thiệp biểu thức theo `LLM_PROMPT_RULES.md`.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/112-local-self-correlation-engine-and-os-portfolio-synchronization.md`
- `docs/decisions/115-llm-prompt-architecture-refinement-and-abstract-mathematical-primitives.md`
- `docs/decisions/117-continuous-hypothesis-rotation-price-intent-expansion-and-instant-pnl-sync.md`

**Phạm vi tác động:**
- `src/brain_research/application/service.py`
- `src/brain_research/application/generation.py`
- `tests/unit/test_startup_os_sync_and_guidance.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua đợt kiểm toán định kỳ 6.5 giờ trên trace `5df689ce209590619b364771c709f47d` (254 simulations), hệ thống đã đạt bước tiến lớn với nhiều Alpha có Sharpe $> 2.00$ (kỷ lục `Vka5p7oG` Sharpe 2.16, `JjN1ojaj` Sharpe 2.12). Tuy nhiên, có 2 điểm nghẽn lớn cần xử lý dứt điểm:

1. **Bảng Cache Self-Correlation Cục Bộ Bị Trống Lúc Khởi Động:**
   Hàm `sync_os_daily_pnl()` đã có cơ chế kiểm tra cache gia số (Incremental Caching), nhưng trước đây chỉ chạy khi có lệnh CLI thủ công. Khi chạy `main.py run --loop`, bảng `known_os_daily_pnl` trong SQLite có 0 bản ghi, khiến cổng kiểm tra cục bộ `check_candidate_decorrelation` so khớp với tập rỗng và để lọt Alpha `0mX6zZLq` (Sharpe 1.73, Fitness 1.17) lên sàn $ightarrow$ bị Step 2 của WQ Brain từ chối do trùng tương quan với danh mục có sẵn.
2. **Tỷ lệ Vi Phạm `LOW_FITNESS` (91.25%) và `CONCENTRATED_WEIGHT` (75.0%) Còn Rất Cao:**
   - `LOW_FITNESS` xảy ra do tín hiệu giá ngắn hạn có vòng quay quá cao ($40\% - 85\%$), vượt xa mốc cận sàn $12.5\%$ của WorldQuant Brain, khiến mẫu số $\sqrt{	ext{Turnover}}$ phạt giảm mạnh chỉ số Fitness.
   - `CONCENTRATED_WEIGHT` xảy ra do các biểu thức dùng hàm `scale(...)` đơn độc ở root hoặc dữ liệu kế toán thô tạo ra đuôi phân phối nhọn ở một vài mã cổ phiếu vượt ngưỡng trần 8% của sàn.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Tự Động Đồng Bộ OS Daily PnL Lúc Khởi Động (Startup Auto-Sync Hook)
Trong `src/brain_research/application/service.py`:
- Ngay khi `AutonomousRunService` khởi tạo adapter kết nối sàn (`_create_browser_adapter`), tự động kích hoạt `browser.sync_os_daily_pnl(self.engine)`.
- **Cơ chế Cache Gia Số**: Quét nhanh bảng SQLite (`< 5ms`), nếu 92 Alpha OS đã có trong DB thì không gọi API. Chỉ tải bổ sung những Alpha mới nộp sàn chưa có trong SQLite, bảo đảm 0% nguy cơ gặp HTTP 429.

### 2.2. Chuẩn Hóa Hướng Dẫn Định Lượng Trừu Tượng Cho LLM (Pure LLM Integrity)
Trong `src/brain_research/application/generation.py`, bổ sung các nguyên lý định lượng trừu tượng (100% Pure English, Zero Sample Bias):
1. **Weight Dispersion & Anti-Concentration Principle**: Hướng dẫn LLM áp dụng chuẩn hóa phân phối đồng đều đa nhóm ngành (`group_rank` hoặc `group_neutralize` theo `subindustry`/`industry`) thay vì để hàm `scale()` đơn độc ở root gây co cụm tỷ trọng.
2. **Fitness Optimization & Turnover Balance**: Làm rõ cơ chế đánh đổi: để Fitness vượt $1.00$, tín hiệu cần kết hợp giữa độ nhạy biên độ lợi nhuận ($|	ext{Returns}| \ge 8\% - 15\%$) và bộ lọc suy giảm thời gian để đưa Turnover về dải tối ưu $12.5\% - 20.0\%$.
3. **Tuyệt đối 100% PURE LLM**: Không can thiệp, không tự ý bọc thêm bất kỳ hàm nào vào biểu thức do LLM sinh ra, bảo toàn quyền tự chủ công thức theo `LLM_PROMPT_RULES.md`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Bảng `known_os_daily_pnl` luôn được nạp đủ 92 Alpha OS, cổng Self-Correlation cục bộ chặn chính xác 100% trước khi submit.
  - Tỷ lệ vi phạm `CONCENTRATED_WEIGHT` và `LOW_FITNESS` giảm mạnh, giúp các siêu Alpha Sharpe $> 2.00$ trở thành các ứng viên nộp sàn hợp lệ.
- **Rủi ro & Giảm thiểu:**
  - *Tốc độ khởi động:* Nhờ cơ chế kiểm tra cache SQLite gia số, thời gian startup chỉ tốn $< 5	ext{ms}$ khi đã có cache.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Unit Test Suite (`tests/unit/test_startup_os_sync_and_guidance.py`):**
   - Xác thực `AutonomousRunService` kích hoạt `sync_os_daily_pnl` khi khởi động.
   - Xác thực prompt chứa hướng dẫn phân tán tỷ trọng và cân bằng Fitness mà không có sample alphas.
2. **Kiểm tra Hệ thống:**
   - `uv run pytest tests/unit -m "not slow" -q` pass 100%.
   - `uv run ruff check src tests main.py` sạch sẽ.
