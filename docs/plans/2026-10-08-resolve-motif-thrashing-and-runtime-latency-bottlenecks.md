# Kế Hoạch Thực Hiện: Giải Quyết Triệt Để Bế Tắc Tối Ưu Hóa Motif, Nghẽn Kiểm Định Độ Bền Vững và Chi Phí Vá Cú Pháp (ADR-196)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-08  
**Mục tiêu:** Kế hoạch hành động chi tiết theo phương pháp Test-Driven Development (TDD) để triển khai các quyết định kiến trúc tại ADR-196, triệt tiêu các điểm nghẽn runtime kéo dài 5+ giờ được kiểm toán từ trace 3cf0b960bd2b707e3171c9649b095ec4.  
**Nguồn tham chiếu:**  
- docs/dev_rules/AI_DOCUMENT_RULES.md  
- docs/dev_rules/CLAUDE.md  
- docs/dev_rules/LLM_PROMPT_RULES.md  
- docs/decisions/196-motif-stagnation-circuit-breaker-and-adaptive-robustness-early-stopping.md  
- docs/decisions/195-differential-lineage-reflection-and-evolutionary-gradient-context.md  
- Trace Langfuse: 3cf0b960bd2b707e3171c9649b095ec4  

**Assumption:**  
- Trần đồng thời mô phỏng WorldQuant Brain là 2 simulations in-flight (theo ADR-189).  
- Việc ngắt mạch sau 2 lần tối ưu hóa/robustness thất bại trên cùng một motif không làm mất ứng viên tiềm năng vì 2 thế hệ đã đủ để chứng minh khả năng cải thiện của motif.  
- Ngưỡng mềm độ bền vững (pass rate >= 60%) chỉ áp dụng cho alpha có Sharpe gốc >= 1.70 và không có drawdown cliff.  

**Câu hỏi mở:** Có cần phân biệt motif structural fingerprint ở cấp AST Depth 3 hay chuẩn hóa toàn bộ tên trường dữ liệu về họ dữ liệu (DataCategory) không? (Hiện tại dùng AST structural signature bỏ qua số hằng lookback).  
**Người/agent tạo:** Lead Quantitative Architect & Runtime Specialist  
**Change log:** 2026-10-08 — Khởi tạo kế hoạch thực hiện giải quyết 3 điểm nghẽn runtime tồn đọng sau ADR-195.  

**Phạm vi tác động:**  
- `src/brain_research/graph/nodes/decision_nodes.py`  
- `src/brain_research/application/manager.py`  
- `src/brain_research/domain/robustness.py`  
- `src/brain_research/ast/pre_validator.py` (hoặc module xử lý chuẩn hóa AST)  
- `tests/unit/test_motif_circuit_breaker_and_robustness_adr196.py`  

---

## 1. Phân Tách Nhiệm Vụ Kỹ Thuật (Work Breakdown Structure)

Kế hoạch được chia thành 3 giai đoạn độc lập có thể kiểm chứng riêng biệt:

### Giai đoạn 1: Bộ Ngắt Mạch Đình Trệ Motif (Motif Stagnation Circuit Breaker)
- **Mục tiêu:** Ngăn chặn việc gọi `optimize_agent` 14 lần và `robustness_agent` 9 lần trên cùng một motif công thức.
- **Contract:**
  - Hàm trích xuất chữ ký motif: `compute_motif_signature(expression: str) -> str`: chuẩn hóa AST loại bỏ các hằng số tham số nguyên (lookback, decay, power).
  - State của iteration theo dõi `motif_attempts: dict[str, int]`.
  - Khi `motif_attempts[sig] >= 2` và candidate gần nhất tiếp tục fail robustness hoặc fail IS:
    - Ép buộc quyết định: `decision = ResearchDecisionType.NEW_HYPOTHESIS`.
    - Lý do: `MOTIF_STAGNATION_CIRCUIT_BREAKER_TRIGGERED`.
    - Cập nhật blacklist / exhausted_motifs vào context để Strategist chuyển đề tài mới.

### Giai đoạn 2: Cơ Chế Dừng Sớm Độ Bền Vững Thích Ứng & Ngưỡng Mềm (Adaptive Robustness Early-Stopping & Soft Threshold)
- **Mục tiêu:** Tiết kiệm 50% số lượng simulations trong kiểm định độ bền và cứu các Alpha có Sharpe xuất sắc (>= 1.70) đạt 4/6 test.
- **Contract:**
  - Trong `evaluate_robustness` (`src/brain_research/domain/robustness.py`):
    - Đặt `required_pass_rate = 0.60` (cần tối thiểu 4/6 bài test đạt).
    - Ngay khi `failed_count > 6 - 4 = 2` (nghĩa là đã fail 3 bài test):
      - Ngắt vòng lặp kiểm tra ngay lập tức, không gửi thêm request mô phỏng lên sàn.
      - Đánh dấu `early_stopped = True`, `passed = False`, `status = 'FRAGILE'`.
    - Khi kết thúc 6 bài test: Nếu candidate có `base_sharpe >= 1.70`, `base_fitness >= 1.00` và `passed_count >= 4` (pass rate >= 66.7%), và không có test nào bị âm PnL hay Drawdown sụt quá 20%:
      - Đánh dấu `passed = True`, `status = 'ROBUST'` (hoặc `ROBUST_MARGINAL`).
      - Cho phép chuyển tiếp sang `submit_preflight`.

### Giai đoạn 3: Tự Động Vá Mẫu Số An Toàn Xác Định (Deterministic Safe Denominator Auto-Patch)
- **Mục tiêu:** Triệt tiêu 18 lượt gọi LLM Syntax Repair (tiết kiệm 517 giây).
- **Contract:**
  - Tạo hàm thuần túy `auto_patch_safe_denominators(expression: str) -> str`:
    - Sử dụng AST parser phân tích các node `divide(numerator, denominator)`.
    - Nếu `denominator` là biến số thô (identifier hoặc expression không có hằng số bảo vệ cộng/trừ với hằng số dương):
      - Tự động chuyển đổi thành `divide(numerator, add(abs(denominator), 0.001))` hoặc `divide(numerator, add(denominator, 1000))` nếu là trường khối lượng.
    - Áp dụng ngay tại `_pre_validate_or_repair_expression` trước khi gọi LLM repair.
    - Chỉ fallback sang LLM khi biểu thức bị lỗi cú pháp không thể parse được bằng AST parser.

---

## 2. Kế Hoạch Thực Hiện Chi Tiết Theo Các Bước (Execution Steps)

### Bước 1: Viết Unit Tests TDD Kiểm Chứng (Red Phase)
- **Phụ thuộc (Dependencies):** Không có.
- **Hành động:**
  - Tạo file `tests/unit/test_motif_circuit_breaker_and_robustness_adr196.py`.
  - Viết 4 test cases:
    1. `test_motif_stagnation_circuit_breaker_forces_new_hypothesis`: Kiểm chứng khi cùng một motif được tối ưu 2 lần mà không pass, quyết định chuyển sang `NEW_HYPOTHESIS`.
    2. `test_adaptive_robustness_early_stopping_on_third_failure`: Kiểm chứng vòng lặp dừng ngay ở bài test thứ 3 nếu 3 bài test đầu đều fail, tổng số test thực tế chỉ là 3 thay vì 6.
    3. `test_soft_robustness_passes_for_elite_alpha`: Kiểm chứng alpha có Sharpe 1.80, Fitness 1.00 đạt 4/6 test được công nhận `passed = True`.
    4. `test_deterministic_safe_denominator_patch`: Kiểm chứng biểu thức `divide(close, open)` và `divide(volume, adv20)` được tự động vá mẫu số thành công mà không gọi LLM.
- **Tiêu chí nghiệm thu (Acceptance):** Chạy `uv run pytest tests/unit/test_motif_circuit_breaker_and_robustness_adr196.py -q` và các test fail với lỗi mong đợi.
- **Điều kiện dừng / Rollback:** Nếu test không fail đúng lý do, sửa lại contract của test trước khi code.

### Bước 2: Triển Khai Bộ Ngắt Mạch Motif (Green Phase 1)
- **Phụ thuộc:** Bước 1.
- **Hành động:**
  - Bổ sung hàm `compute_motif_signature` và quản lý `motif_attempts` trong `decision_nodes.py` / `manager.py`.
  - Cập nhật logic `decide_next_step` / `research_decision`.
- **Tiêu chí nghiệm thu:** Test 1 trong Bước 1 chuyển sang xanh (PASS).
- **Rollback:** Khôi phục file nếu làm vỡ luồng ra quyết định cũ.

### Bước 3: Triển Khai Dừng Sớm Robustness Thích Ứng & Ngưỡng Mềm (Green Phase 2)
- **Phụ thuộc:** Bước 1.
- **Hành động:**
  - Cập nhật vòng lặp chạy test trong `src/brain_research/domain/robustness.py`.
  - Thêm điều kiện ngắt sớm: `if failed_count > max_allowed_failures: early_stopped = True; break`.
  - Thêm logic đánh giá mềm cho candidate đạt Sharpe >= 1.70 và pass rate >= 60%.
- **Tiêu chí nghiệm thu:** Test 2 và Test 3 trong Bước 1 chuyển sang xanh (PASS).
- **Rollback:** Khôi phục logic robustness nếu phát sinh sai lệch kết quả đánh giá.

### Bước 4: Triển Khai Vá Mẫu Số Xác Định (Green Phase 3)
- **Phụ thuộc:** Bước 1.
- **Hành động:**
  - Triển khai `auto_patch_safe_denominators` trong module AST pre-validator.
  - Tích hợp vào pipeline trước khi ném lỗi `UNCONSTRAINED_DIVIDE`.
- **Tiêu chí nghiệm thu:** Test 4 trong Bước 1 chuyển sang xanh (PASS).
- **Rollback:** Khôi phục validator nếu regex/AST patch làm biến dạng biểu thức hợp lệ.

### Bước 5: Chạy Kiểm Thử Toàn Diện, Lint và Type Check (Verification Phase)
- **Phụ thuộc:** Bước 2, Bước 3, Bước 4.
- **Hành động:**
  - Chạy full unit test suite: `uv run pytest tests/unit/test_motif_circuit_breaker_and_robustness_adr196.py -q`.
  - Chạy ruff check: `uv run ruff check src tests main.py`.
  - Chạy mypy: `uv run mypy src/brain_research main.py`.
- **Tiêu chí nghiệm thu:** Toàn bộ test suite pass, 0 lỗi lint, 0 lỗi type check.
- **Rollback / Stop:** Dừng lại và khắc phục mọi lỗi trước khi kết luận.
