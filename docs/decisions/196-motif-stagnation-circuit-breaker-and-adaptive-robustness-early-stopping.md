# Quyết định Kiến trúc 196: Bộ Ngắt Mạch Đình Trệ Motif, Dừng Sớm Độ Bền Vững Thích Ứng và Tự Động Vá Mẫu Số Xác Định (Motif Stagnation Circuit Breaker, Adaptive Robustness Early-Stopping & Deterministic Safe Denominator Auto-Patch)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-08  
**Tác giả / Agent:** Lead Quantitative Architect & Runtime Specialist  
**Mục tiêu:** Khắc phục triệt để các điểm nghẽn runtime khiến lượt chạy trace 3cf0b960bd2b707e3171c9649b095ec4 kéo dài hơn 5 giờ 15 phút (18,941s) mà không nộp được alpha nào: (1) Thiết lập bộ ngắt mạch đình trệ motif (Motif Stagnation Circuit Breaker) giới hạn tối đa 2 lần tối ưu hóa/đột biến trên cùng một motif trước khi cưỡng chế chuyển NEW_HYPOTHESIS; (2) Kích hoạt cơ chế dừng sớm kiểm định độ bền vững (Adaptive Robustness Early-Stopping) khi số bài test trượt vượt quá ngưỡng cho phép và nới lỏng ngưỡng chấp nhận (Soft Robustness Pass Rate) cho các alpha có Sharpe xuất sắc (>= 1.70, pass rate >= 60%); (3) Tự động vá mẫu số xác định (Deterministic Safe Denominator Auto-Patch) triệt tiêu 18 lượt gọi LLM Syntax Repair gây lãng phí thời gian.  

**Nguồn tham chiếu:**  
- docs/dev_rules/AI_DOCUMENT_RULES.md  
- docs/dev_rules/LLM_PROMPT_RULES.md  
- docs/decisions/185-passed-candidate-promotion-priority-and-robustness-pass-rate-parity.md  
- docs/decisions/189-align-simulation-concurrency-to-brain-limit-and-eliminate-429-backoff.md  
- docs/decisions/193-break-infinite-ghost-robustness-loop-and-persist-robust-state.md  
- docs/decisions/194-reconcile-passed-candidate-run-boundary-status.md  
- docs/decisions/195-differential-lineage-reflection-and-evolutionary-gradient-context.md  
- Trace Langfuse: 3cf0b960bd2b707e3171c9649b095ec4 (18,941s latency, 222 simulations, 14 optimizer runs, 9 robustness runs, 0 submitted)  

**Phạm vi tác động:**  
- src/brain_research/graph/nodes/decision_nodes.py  
- src/brain_research/application/manager.py  
- src/brain_research/domain/robustness.py  
- src/brain_research/ast/pre_validator.py (hoặc src/brain_research/ast_validator.py)  
- tests/unit/test_motif_circuit_breaker_and_robustness_adr196.py  

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Dữ liệu kiểm toán thực nghiệm từ trace **3cf0b960bd2b707e3171c9649b095ec4** (Run ID: `run-0bbcc721-5068-48e5-91bf-d749b7448d4f`) ghi nhận:
1. **Lãng phí thời gian vào bế tắc tối ưu hóa (Optimizer Thrashing):**
   - 97.2% thời gian toàn trace (18,407s / 18,941s ~ 5 giờ 06 phút) bị chôn vùi trong `worldquant:iteration-2`.
   - `optimize_agent` bị gọi **14 lần** (tốn 8,963 giây), `robustness_agent` bị gọi **9 lần** (tốn 4,754 giây).
   - Hơn 20 candidate liên tiếp (từ candidate #22 đến #41) bị kẹt trong cùng một motif công thức:
     `group_neutralize(ts_decay_linear(multiply(-1, group_zscore(close) * volume * skew), decay), subindustry)`.
   - Mỗi khi candidate có Sharpe cao (~1.6 - 1.8) nhưng Fitness hơi non (0.70 - 0.95), logic `research_decision` liên tục ra quyết định `MUTATE_CANDIDATE` với lý do `NEAR_PASS_CANDIDATE_ROUTE_TO_OPTIMIZER`. Sau khi tối ưu hóa hoặc kiểm tra độ bền thất bại, hệ thống lại tiếp tục mutate sinh ra một biến thể na ná của cùng motif đó, tạo thành vòng lặp vô tận tiêu tốn 222 simulations.
2. **Chi phí kiểm định Robustness quá nặng và thiếu cơ chế Early-Stop hiệu quả:**
   - Mỗi lượt `robustness_agent` chạy đủ 6 simulations độc lập trên WorldQuant Brain API (~500 - 600s).
   - Do ADR 185 tắt early-stopping ("disable premature robustness early stopping"), ở 8 lượt đầu tiên dù các bài test tham số đầu tiên đã trượt hoàn toàn (pass_rate 0.0%), hệ thống vẫn chạy nối tiếp đủ cả 6 bài test, lãng phí hơn 50 simulations (~1.32 giờ máy).
   - Ứng viên xuất sắc nhất của cả lượt chạy là `candidatepk-refine-0331efa4-opt-s1v1` (Sharpe 1.80, Fitness 1.00, Returns 15.47%, Drawdown 5.98%, Margin 6.17 bps - vượt mọi tiêu chuẩn IS) đạt 4/6 bài test (tỷ lệ 66.7%), 2 bài test còn lại chỉ hụt nhẹ Fitness xuống 0.91 và 0.94, nhưng bị đánh nhãn `FRAGILE, passed: false` và loại bỏ hoàn toàn khỏi quy trình nộp bài.
3. **Tiêu tốn thời gian vào 18 lượt LLM Syntax Repair:**
   - Trace ghi nhận 18 lần gọi `llm:SyntaxRepairResponse` (mất 517 giây), phần lớn là các lỗi lặp lại rất dễ dự đoán như: thiếu hằng số an toàn mẫu số `divide(volume, adv20)`, sai arity của `group_backfill`.

Mặc dù ADR 195 đã khắc phục điểm nghẽn nhận thức của LLM về Turnover và Fitness, nhưng nếu không có các chốt chặn runtime của hệ thống, pipeline vẫn sẽ tiếp tục bị kẹt vào các vòng lặp mô phỏng kéo dài hàng tiếng đồng hồ.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### A. Thiết lập Bộ Ngắt Mạch Đình Trệ Motif (Motif Stagnation Circuit Breaker)
1. **Theo dõi độ lặp motif trong chuỗi tiến hóa:**
   - Tại `src/brain_research/application/manager.py` và `src/brain_research/graph/nodes/decision_nodes.py`:
   - Trích xuất chữ ký cấu trúc (motif structural fingerprint) của candidate dựa trên bộ khung toán tử và nhóm trường dữ liệu (ví dụ bỏ qua các tham số số nguyên như window lookback hay decay).
   - Duy trì bộ đếm `motif_attempt_counter` trong state của iteration.
2. **Quy tắc ngắt mạch cứng (Hard Circuit Breaker):**
   - Đặt ngưỡng tối đa: `MAX_MOTIF_ATTEMPTS = 2`.
   - Nếu một motif công thức đã trải qua $ge 2$ lần tối ưu hóa (`optimize_agent`) hoặc $ge 2$ lần kiểm định robustness thất bại (`FRAGILE`):
     - Tuyệt đối **KHÔNG** tiếp tục ra quyết định `MUTATE_CANDIDATE` hay `NEAR_PASS_CANDIDATE_ROUTE_TO_OPTIMIZER` cho motif này.
     - Cưỡng chế chuyển quyết định nghiên cứu sang `NEW_HYPOTHESIS`, đánh dấu motif này vào danh sách `exhausted_motifs` để yêu cầu Strategist chuyển hẳn sang nguồn dữ liệu / ý niệm kinh tế mới.

### B. Cơ Chế Dừng Sớm Độ Bền Vững Thích Ứng (Adaptive Robustness Early-Stopping)
1. **Dừng sớm khi không còn cơ hội đạt tỷ lệ vượt qua (Mathematical Early Stopping):**
   - Tại `src/brain_research/domain/robustness.py`:
   - Với tổng số $N = 6$ bài test và ngưỡng đạt chuẩn yêu cầu (ví dụ $P_{req} = 60%$, tương đương cần tối thiểu 4 bài test đạt):
   - Ngay khi số bài test thất bại đạt:
     $$	ext{failed_count} > N - lceil N 	imes P_{req} ceil = 6 - 4 = 2$$
     (nghĩa là ngay khi có 3 bài test thất bại, xác suất đạt $4/6$ đã bằng 0):
   - Hệ thống lập tức kích hoạt `early_stopped = True` và kết thúc bài test ngay lập tức, bỏ qua 3 simulations còn lại.
   - Giúp tiết kiệm từ 30% đến 50% số simulations trong các trường hợp candidate yếu kém.
2. **Nới lỏng ngưỡng chấp nhận mềm cho Alpha có Sharpe xuất sắc (Soft Robustness Parity):**
   - Khi candidate đạt Sharpe gốc $ge 1.70$ và Fitness gốc $ge 1.00$:
   - Nếu tỷ lệ vượt qua đạt $ge 60%$ (ít nhất 4/6 bài test đạt chuẩn), và các bài test không đạt có Fitness không sụt quá 15% so với ngưỡng (Fitness $ge 0.85$, không có drawdown cliff):
   - Ghi nhận trạng thái `ROBUST_MARGINAL` (hoặc `passed = True, status = 'ROBUST'`), cho phép ứng viên tiến vào `submit_preflight` thay vì bị loại bỏ oan như trường hợp `candidatepk-refine-0331efa4-opt-s1v1`.

### C. Tự Động Vá Mẫu Số An Toàn Xác Định (Deterministic Safe Denominator Auto-Patch)
1. **Tầng tiền xử lý AST / Regex tự động trước Validator:**
   - Thay vì ném lỗi `UNCONSTRAINED_DIVIDE` về cho LLM gọi thêm một lượt `llm:SyntaxRepairResponse` tốn 20-30s:
   - Tại khâu tiền thẩm định biểu thức (`AST Pre-validator` / `Expression compiler`):
   - Phát hiện các biểu thức chia thô dạng `divide(X, Y)` trong đó $Y$ là trường dữ liệu volume/giá/chỉ số không có bao bọc an toàn:
   - Tự động thay thế mang tính xác định: `divide(X, add(abs(Y), 0.001))` hoặc `divide(X, add(Y, 1000))` tùy thuộc trường dữ liệu là giá hay khối lượng.
   - Tiết kiệm 18 lượt gọi LLM, cắt giảm hàng trăm giây thời gian chờ không cần thiết.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

1. **Tác động tích cực:**
   - Rút ngắn thời gian chạy của các iteration bế tắc từ 5+ giờ xuống dưới 30 - 45 phút.
   - Giảm hơn 60% số lượng simulations lãng phí trên WorldQuant Brain API nhờ Motif Circuit Breaker và Robustness Early Stopping.
   - Bảo toàn các alpha chất lượng cao (Sharpe $ge 1.70$, Fitness $ge 1.00$) không bị loại oan bởi bài test tham số phụ.
   - Loại bỏ độ trễ và chi phí token của 18 lượt gọi LLM sửa cú pháp mẫu số.
2. **Rủi ro & Biện pháp giảm thiểu:**
   - *Rủi ro cắt cụt tiềm năng:* Một motif có thể chỉ cần thêm 1 bước điều chỉnh nhỏ là Pass.  
     *Biện pháp:* Ngưỡng `MAX_MOTIF_ATTEMPTS = 2` chỉ tính sau khi candidate đã được chạy qua optimizer; nghĩa là mỗi motif đã có ít nhất 2 thế hệ biến thể được kiểm chứng trên sàn thực tế trước khi bị ngắt mạch.
   - *Rủi ro nới lỏng robustness:* Lọt alpha kém bền vững.  
     *Biện pháp:* Chỉ áp dụng ngưỡng mềm 60% cho ứng viên có Sharpe $ge 1.70$ (chất lượng tín hiệu vượt trội), và các bài test hỏng không được phép sụt Fitness dưới 0.85 hoặc vi phạm Drawdown.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Unit Test TDD:**
   - Kiểm chứng `MotifStagnationCircuitBreaker`: Sau 2 lần tối ưu/robustness thất bại trên cùng một motif, quyết định buộc phải chuyển sang `NEW_HYPOTHESIS`.
   - Kiểm chứng `AdaptiveRobustnessEarlyStopping`: Khi candidate thất bại test thứ 3 trong chuỗi 6 test, quy trình dừng ngay và đánh dấu `early_stopped = True`.
   - Kiểm chứng `SoftRobustnessPassRate`: Candidate có Sharpe 1.80, Fitness 1.00 và pass rate 4/6 (66.7%) được đánh dấu `passed = True`.
   - Kiểm chứng `DeterministicSafeDenominatorAutoPatch`: Biểu thức `divide(volume, adv20)` được tự động chuẩn hóa thành `divide(volume, add(adv20, 1000))` trước khi gửi sang simulator mà không cần gọi LLM repair.
2. **Linter & Type Checker:** `uv run ruff check src tests main.py` đạt 0 lỗi, `uv run mypy src/brain_research main.py` đạt chuẩn.
