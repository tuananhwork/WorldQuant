# Quyết định Kiến trúc 101: Tự Động Chuẩn Hóa Arity Toán Tử Đơn Trị, Bổ Sung Ngữ Cảnh Chẩn Đoán Trọng Số Tập Trung & Cơ Chế Xoay Trục Đề Tài Thích Ứng (Single-Arity Operator Normalization, Concentration Diagnostic Context & Adaptive Theme Pivot)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-24  
**Tác giả / Agent:** Lead Quantitative Architect & Distributed Systems Team  
**Mục tiêu:** Khắc phục triệt để 3 nguyên nhân cốt lõi gây sụt giảm hiệu năng tạo alpha được phát hiện trong đợt kiểm toán Trace `dca8579d47a7872a7152ba7cafce662a` (Run `run-06f9819b`):
1. **Khôi phục cơ chế tự động chuẩn hóa (Override/Normalize) cho toán tử đơn trị (`winsorize`, `scale`):** Tự động cắt gọt tham số thừa thứ 2 trở đi trong `sanitize_ast_root_wrappers` và áp đặt `max_args=1` trong Catalog parser, chấm dứt hoàn toàn lỗi cú pháp sàn `SIMULATION_ERROR: Invalid number of inputs : 2, should be exactly 1 input(s)`.
2. **Bổ sung Ngữ cảnh Chẩn đoán Trọng số Tập trung Định lượng (Zero-bias Concentration Diagnostics):** Cung cấp chi tiết số lượng cổ phiếu nắm giữ thực tế (`long_count`, `short_count`, `active_count`) và nguyên lý đánh đổi toán học tổng quát trong `build_evaluation_reflection_feedback` mà tuyệt đối không vi phạm `LLM_PROMPT_RULES.md` (không mớm công thức hay chỉ định toán tử cụ thể).
3. **Cơ chế Xoay trục Đề tài Thích ứng (Adaptive Theme Pivot on Repeated Failures - Phương án B):** Khi một đề tài nhân tố gặp lỗi lặp lại (như `CONCENTRATED_WEIGHT` liên tiếp $\ge 3$ lần hoặc $\ge 2$ giả thuyết liên tiếp bị từ chối/bỏ rơi), `ResearchManager` tự động ngắt mạch đề tài hiện tại, xoay vòng sang `FactorTheme` khác có tiềm năng cao hơn, đồng thời cập nhật `research_topic` của run để thoát khỏi bẫy ngõ cụt.

**Nguồn tham chiếu:**
- Audit Report Trace `dca8579d47a7872a7152ba7cafce662a` (`.local/trace_dca8579d.json`)
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/decisions/97-reset-allocation-contract-and-manager-hypothesis-switching.md`
- `docs/decisions/98-ast-integrity-adaptive-rollback-and-topic-scaffolded-findings.md`
- `docs/decisions/100-comprehensive-batch-evaluation-scoring-and-simulation-cache-tracing.md`
- `src/brain_research/domain/transformations.py`
- `src/brain_research/adapters/direct_api.py`
- `src/brain_research/graph/nodes/evaluation_nodes.py`
- `src/brain_research/application/dynamic_diagnostic.py`
- `src/brain_research/application/manager.py`
- `src/brain_research/graph/nodes/research_nodes.py`

**Phạm vi tác động:** `src/brain_research/domain/`, `src/brain_research/adapters/`, `src/brain_research/application/`, `src/brain_research/graph/nodes/`, `tests/unit/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong đợt kiểm toán Trace `dca8579d47a7872a7152ba7cafce662a` (phiên chạy `run-06f9819b-3976-426f-b984-52d1b17bb7db`), hiệu năng tạo Alpha bị suy giảm nghiêm trọng so với các phiên chạy trước:
- Sharpe cao nhất chỉ đạt `0.66` (so với `1.76` ở Run 2 và `1.69` ở Run 1).
- PnL trung bình giảm hơn 30 lần (từ $2.3M xuống $70k).
- Tỷ lệ Alpha đạt chuẩn là `0%` và có tới 16.2% mô phỏng bị sàn WQ từ chối trực tiếp.

Kiểm toán mã nguồn và vết thực thi chỉ ra 3 nguyên nhân cấu thành:

1. **Lỗi Xung đột Arity Toán tử `winsorize` và `scale`:**
   - Sàn WorldQuant Direct API tại endpoint `/operators` trả về metadata `min_args: 1, max_args: 2` cho `winsorize` (kèm ví dụ `winsorize(pe, 3)`). Tuy nhiên, simulation engine của sàn chỉ chấp nhận duy nhất 1 tham số positional: `winsorize(x)`.
   - Sau khi commit `15da245` bãi bỏ đoạn code cắt tham số thừa để bảo vệ "chủ quyền LLM", các biểu thức như `winsorize(..., 3)` được cục bộ thông qua là `Valid: True`, nhưng khi gửi lên WQ API thì bị sàn quẳng lỗi `SIMULATION_ERROR: Invalid number of inputs : 2, should be exactly 1 input(s)`.
2. **Thiếu Ngữ cảnh Định lượng về Lỗi Trọng số Tập trung (`CONCENTRATED_WEIGHT`):**
   - Khi đề tài `VOLATILITY_RISK` sử dụng các trường dữ liệu phái sinh/quyền chọn rất thưa (chỉ có dữ liệu trên 6% - 8% cổ phiếu rổ TOP3000), 100% alpha sinh ra bị lỗi `CONCENTRATED_WEIGHT`.
   - Tuy nhiên, phản hồi `reflection_feedback` gửi cho LLM chỉ nói chung chung: `"Candidate evaluation identified portfolio weight concentration (CONCENTRATED_WEIGHT)."` mà không có số liệu thực tế về số lượng cổ phiếu nắm giữ (`long_count`, `short_count`) hay độ thưa của trường dữ liệu, khiến LLM hoàn toàn mù mờ và tiếp tục lặp lại các phép thử-sai vô ích.
3. **Kẹt Đề tài Bên trong Một Run (Intra-run Theme Stagnation):**
   - Biến `current.research_topic` bị giữ nguyên cho toàn bộ phiên chạy. Trong `ResearchManager.allocate()`, tham số `preferred_theme` ép buộc `ranked_opps` chỉ được chọn các cơ hội thuộc đề tài cũ (ví dụ `VOLATILITY_RISK`).
   - Ngay cả khi 4 giả thuyết liên tiếp đều thất bại vì `CONCENTRATED_WEIGHT`, hệ thống vẫn tiếp tục sinh ra các giả thuyết con trong cùng một đề tài (tạo ra 3 giả thuyết giống hệt nhau về put-call ratio), làm lãng phí 100% quota nghiên cứu.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Chuẩn hóa & Override An toàn cho `winsorize` và `scale` (Câu 1)
1. **Lớp Kiểm tra & Đồng bộ Catalog (`direct_api.py`):**
   - Trong hàm `_operator_specs` và `enrich_catalog_operator`: Dù API metadata của WQ trả về `max_args=2` cho `winsorize` hay `max_args=4` cho `scale`, hệ thống áp đặt ghi đè ràng buộc thực thi sàn:
     - `winsorize`: `min_args = 1, max_args = 1`
     - `scale`: `min_args = 1, max_args = 1`
   - Điều này đảm bảo bộ thẩm định cú pháp `ExpressionCompiler` ngay lập tức cảnh báo `ARITY_MISMATCH` cho LLM nếu tạo biểu thức có 2 tham số.
2. **Lớp Làm sạch AST Trước Mô phỏng (`transformations.py`):**
   - Trong `sanitize_ast_root_wrappers`: Bổ sung cơ chế duyệt đệ quy cây AST. Nếu phát hiện bất kỳ node `winsorize` hoặc `scale` nào có $> 1$ tham số con, tự động cắt gọt giữ lại duy nhất tham số đầu tiên `arguments[0]`.
   - Điều này hoạt động như một lớp phòng vệ thứ hai (Defense-in-Depth), bảo đảm 100% không bao giờ để lọt biểu thức chứa `winsorize(x, std)` lên API mô phỏng của sàn.

### 2.2. Bổ sung Ngữ cảnh Chẩn đoán Trọng số Tập trung Không Thiên kiến (Câu 2)
1. **Báo cáo Phân bổ Thực tế trong `build_evaluation_reflection_feedback` (`evaluation_nodes.py`):**
   - Trích xuất định lượng: `long_count`, `short_count`, `active_count = long_count + short_count`, và `max_weight`.
   - Khi có `CONCENTRATED_WEIGHT`, thông báo rõ:
     `"Active stock holdings: {active_count} instruments (long: {long_count}, short: {short_count}). Extreme capital concentration on a narrow subset of assets."`
2. **Nguyên lý Đánh đổi Toán học Tổng quát (Zero-bias Trade-off Cue):**
   - Cung cấp hướng dẫn kinh tế/toán học khách quan:
     `"[MATHEMATICAL DIVERSITY TRADE-OFF]: Unconditioned signals or signals derived from sparse/fat-tailed inputs concentrate capital into a narrow subset of assets, breaching portfolio weight limits. Broad cross-sectional distribution bounding, ranking, or liquidity-weighted normalization distributes capital uniformly across the active investment universe to mitigate concentrated positions."`
   - Tuyệt đối không nêu tên công thức mẫu hay áp đặt toán tử cụ thể, tuân thủ 100% `LLM_PROMPT_RULES.md`.

### 2.3. Cơ chế Xoay trục Đề tài Thích ứng (Phương án B - Câu 3)
1. **Phát hiện Bế tắc Đề tài (`ResearchManager.should_pivot_theme` trong `manager.py`):**
   - Kích hoạt xoay trục khi đề tài hiện tại trong phiên chạy thỏa mãn một trong các điều kiện:
     - Có $\ge 3$ thí nghiệm thất bại do lỗi cấu trúc hệ thống (`CONCENTRATED_WEIGHT` hoặc `SUB_UNIVERSE`).
     - Có $\ge 2$ giả thuyết liên tiếp trong đề tài này bị `REJECTED`, `ABANDONED` hoặc không tạo ra bất kỳ Alpha đạt chuẩn nào.
     - Tỷ lệ thất bại lịch sử của đề tài trong cartography $\ge 85\%$ với $\ge 4$ lần thử.
2. **Thực thi Xoay trục Đề tài (`manager.py` & `research_nodes.py`):**
   - Khi `should_pivot_theme` trả về `True`, `ResearchManager.allocate()` giải phóng ràng buộc `preferred_theme`, lọc bỏ đề tài bế tắc và chọn cơ hội có điểm UCB1 cao nhất trong các `FactorTheme` còn lại.
   - Ghi nhận `alloc.selected_theme` là đề tài mới (ví dụ `FUNDAMENTAL_VALUATION`).
   - Trong `research_nodes.py`: Cập nhật `current.research_topic = alloc.selected_theme`, kích hoạt `research_agent` tạo gói nghiên cứu mới và khởi động hợp đồng cấp phát mới cho đề tài mới.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Loại bỏ hoàn toàn 100% lỗi từ chối mô phỏng do arity của `winsorize` và `scale`.
  - LLM nhận được dữ liệu chẩn đoán định lượng chân thực về danh mục, chủ động điều chỉnh biểu thức để vượt qua cổng kiểm tra `CONCENTRATED_WEIGHT`.
  - Các phiên chạy tự động không còn bị kẹt trong ngõ cụt 1 đề tài duy nhất; khi gặp bế tắc, hệ thống tự động xoay trục sang đề tài khác có tỷ lệ thành công cao hơn.
- **Rủi ro & Giảm thiểu:**
  - Việc xoay trục đề tài cần khởi tạo lại gói nghiên cứu (`research_packet`) và hợp đồng cấp phát (`allocation_contract`). Điều này đã được bảo vệ bởi cơ chế tái hiện thực hóa hợp đồng của ADR-97.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Unit Test AST Sanitization (`test_ast_integrity_and_llm_sovereignty.py`):**
   - Khẳng định `sanitize_ast_root_wrappers("winsorize(close, 3)")` trả về `winsorize(close)`.
   - Khẳng định `sanitize_ast_root_wrappers("scale(close, 1)")` trả về `scale(close)`.
2. **Unit Test Catalog Arity Enforcement (`test_ast_compiler_sovereignty.py`):**
   - Khẳng định `_operator_specs` và `enrich_catalog_operator` trả về `max_args=1` cho `winsorize` và `scale`.
3. **Unit Test Concentration Feedback (`test_dynamic_diagnostic.py` / `test_evaluation.py`):**
   - Khẳng định `build_evaluation_reflection_feedback` sinh chuỗi chẩn đoán chứa thông tin số lượng cổ phiếu hoạt động (`long_count`, `short_count`) và không chứa công thức mẫu vi phạm prompt rules.
4. **Unit Test Adaptive Theme Pivot (`test_research_manager.py` / `test_adaptive_theme_pivot.py`):**
   - Khẳng định khi một đề tài có $\ge 3$ thí nghiệm liên tiếp dính `CONCENTRATED_WEIGHT`, `allocate()` tự động chọn một `FactorTheme` khác thay vì ép buộc theo `preferred_theme`.
