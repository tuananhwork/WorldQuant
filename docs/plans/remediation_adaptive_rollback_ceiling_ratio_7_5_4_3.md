# Kế hoạch Khắc phục: Trần Thoái Lui Đỉnh Thích Ứng (Adaptive Rollback Ceiling - Tỷ lệ 7-5-4-3)

## Metadata

- **Trạng thái:** PROPOSED
- **Ngày cập nhật:** 2026-09-24
- **Mục tiêu:** Thay thế trần ngắt mạch thoái lui đỉnh tĩnh (cố định 3 lần) bằng cơ chế Trần Thoái Lui Đỉnh Thích Ứng (Adaptive Rollback Ceiling - ARC) với tỷ lệ phân tầng động 7 - 5 - 4 - 3 dựa trên chất lượng tín hiệu (Peak Sharpe và PnL), tối đa hóa cơ hội hội tụ alpha đạt chuẩn WorldQuant Brain Out-of-Sample.
- **Nguồn tham chiếu:**
  - `docs/decisions/95-alpha-evolution-pipeline-remediation-and-near-pass-optimization.md`
  - `docs/decisions/74-iteration-progression-and-bounded-rollback.md`
  - `docs/dev_rules/AI_DOCUMENT_RULES.md`
  - `src/brain_research/config.py`
  - `src/brain_research/graph/nodes/decision_nodes.py`
  - `tests/unit/test_alpha_evolution_remediation.py`
  - `tests/unit/test_queue_pollution_and_decision_routing.py`
  - `tests/unit/test_iteration_progression.py`
- **Assumption:**
  - `CandidateExperiment.metrics` chứa các trường định lượng authoritative (`sharpe`, `pnl`, `fitness`, `turnover`) trích xuất từ `SimulationResult`.
  - Phân tầng thích ứng áp dụng cho việc thoái lui về ứng viên đỉnh (`peak candidate`) khi các biến thể con bị thoái hóa (`severely degraded`).
  - Cắt lỗ sớm (fail-fast) đối với candidate yếu vẫn được bảo toàn với trần 3 lần.
- **Câu hỏi mở:** Có nên cho phép cấu hình thêm ngưỡng PnL linh hoạt theo universe (ví dụ TOP3000 vs MINV) trong các giai đoạn sau hay giữ ngưỡng tuyệt đối $2M / $1M cho toàn bộ equity universes?
- **Người/agent tạo:** Quantitative Architecture & Alpha Research Planning Subagent
- **Change log:**
  - 2026-09-24: Khởi tạo kế hoạch khắc phục chi tiết theo chỉ đạo người dùng (Đề mục 4: Trần thoái lui đỉnh thích ứng ARC 7-5-4-3).

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong chu trình tiến hóa alpha (`alpha evolution loop`), khi một candidate con ở thế hệ sâu gặp suy giảm hiệu năng (Sharpe sụt giảm sâu so với ứng viên đỉnh trong dòng dõi), hệ thống kích hoạt cơ chế thoái lui (`peak candidate rollback`) để tái định hướng từ đỉnh tốt nhất thay vì tiếp tục lãng phí simulation trên các nhánh suy biến.

Tuy nhiên, kiến trúc hiện tại gặp phải điểm nghẽn nghiêm trọng:
1. **Ngưỡng cứng tĩnh 3 lần (Hardcoded Static Ceiling = 3):**
   Trong `src/brain_research/config.py` và `src/brain_research/graph/nodes/decision_nodes.py`, giới hạn số lần thoái lui được quy định cứng bởi `circuit_breaker_max_peak_rollback_attempts: int = 3`. Bất kể candidate đỉnh có chất lượng vượt trội đến đâu, hệ thống chỉ cho phép thoái lui tối đa 3 lần.
2. **Triệt tiêu cơ hội tối ưu của Alpha Near-Pass / High-Conviction:**
   Khi một alpha đạt Sharpe $\ge 1.20$ (hoặc PnL $> \$2,000,000$), đây là ứng viên vàng tiệm cận chuẩn Out-of-Sample của WorldQuant (yêu cầu Sharpe $\ge 1.25$, Fitness $\ge 1.00$). Không gian tham số lân cận của alpha này (lựa chọn toán tử decay, cửa sổ thời gian, kỹ thuật trung hòa theo ngành/nhóm) rất phong phú. Giới hạn 3 lần là quá ngắn, khiến chu trình ngắt mạch quá sớm khi hệ thống mới chỉ thử nghiệm một vài đột biến nhỏ chưa kịp tối ưu, làm mất đi ứng viên có xác suất nộp thành công cao nhất.
3. **Thiếu sự phân hóa theo tiềm năng kinh tế:**
   Ứng viên có Sharpe 1.36 và PnL $3.5M bị đối xử hệt như ứng viên có Sharpe 0.30 và PnL $50k. Cả hai đều bị dừng ở lần thứ 3. Điều này đi ngược lại nguyên lý phân bổ ngân sách nghiên cứu định lượng: dồn tài nguyên vào tín hiệu mạnh, cắt lỗ nhanh trên tín hiệu yếu.

---

## 2. Mục tiêu & Nguyên tắc Thiết kế (Goals & Design Principles)

### 2.1. Mục tiêu Cốt lõi
Xây dựng cơ chế **Trần Thoái Lui Đỉnh Thích Ứng (Adaptive Rollback Ceiling - ARC)** theo tỷ lệ phân tầng động **7 - 5 - 4 - 3**:
- **Nhóm 1 (Near-Pass / High-Conviction):** Peak Sharpe $\ge 1.20$ HOẶC PnL $> \$2,000,000 ightarrow$ Tối đa **7 lần** thoái lui. Cho phép khám phá sâu và triệt để không gian tối ưu.
- **Nhóm 2 (Moderate Potential):** $1.00 \le 	ext{Peak Sharpe} < 1.20$ HOẶC PnL $> \$1,000,000 ightarrow$ Tối đa **5 lần** thoái lui. Cung cấp thêm biên độ thử nghiệm để nâng cấp lên chuẩn Near-Pass.
- **Nhóm 3 (Standard Signal):** $0.80 \le 	ext{Peak Sharpe} < 1.00 ightarrow$ Tối đa **4 lần** thoái lui. Thử nghiệm trên mức tiêu chuẩn trước khi chuyển hướng.
- **Nhóm 4 (Degraded / Low Signal):** Peak Sharpe $< 0.80 ightarrow$ Tối đa **3 lần** thoái lui. Cắt lỗ sớm (fail-fast), bảo vệ hạn ngạch mô phỏng.

### 2.2. Nguyên tắc Thiết kế
1. **Khách quan và Định lượng (Objective Quantitative Gating):** Phân tầng hoàn toàn dựa trên dữ liệu mô phỏng thực tế (`sharpe`, `pnl`), không dựa trên heuristic cảm tính.
2. **Cấu hình hóa Toàn diện (Full Configurability):** Tất cả các trần phân tầng (7, 5, 4, 3) đều được khai báo trong `Settings`, cho phép điều chỉnh qua biến môi trường mà không cần sửa code.
3. **Bảo toàn Tương thích Ngược (Backwards Compatibility):** Duy trì `circuit_breaker_max_peak_rollback_attempts` làm fallback an toàn.
4. **Minh bạch Chẩn đoán (Transparent Diagnostic Reason):** Thông điệp kích hoạt ngắt mạch phải phản ánh rõ ràng trần động đã áp dụng (ví dụ: `ADAPTIVE_PEAK_ROLLBACK_CIRCUIT_BREAKER_TRIGGERED: ceiling=7`).
5. **Bảo vệ Hàng đợi Hợp lệ (Queue Preservation):** Kế thừa Decision 95: Khi ARC kích hoạt, nếu `candidate_queue` còn ứng viên hợp lệ, ưu tiên chuyển sang `EXPLORE_REMAINING_QUEUE_AFTER_PEAK_ROLLBACK` thay vì xóa sạch queue.

---

## 3. Phạm vi Thay đổi Chi tiết (Scope of Changes)

### 3.1. Cấu hình Hệ thống: `src/brain_research/config.py`
Bổ sung 4 tham số cấu hình ARC vào phần `CIRCUIT BREAKER & RETRY LIMITS` của class `Settings`:
```python
# -------------------------------------------------------------------------
# 4. CIRCUIT BREAKER & RETRY LIMITS
# -------------------------------------------------------------------------
circuit_breaker_max_consecutive_jump_failures: int = Field(default=3, ge=1, le=20)
circuit_breaker_max_peak_rollback_attempts: int = Field(default=3, ge=1, le=20)

# Adaptive Rollback Ceiling (ARC) 7-5-4-3 Tiers
circuit_breaker_rollback_ceiling_near_pass: int = Field(default=7, ge=1, le=20)
circuit_breaker_rollback_ceiling_moderate: int = Field(default=5, ge=1, le=20)
circuit_breaker_rollback_ceiling_standard: int = Field(default=4, ge=1, le=20)
circuit_breaker_rollback_ceiling_low: int = Field(default=3, ge=1, le=20)

circuit_breaker_max_repair_attempts: int = Field(default=2, ge=0, le=10)
circuit_breaker_max_dedup_failures: int = Field(default=4, ge=1, le=20)
```

### 3.2. Logic Quyết định & Ngắt mạch: `src/brain_research/graph/nodes/decision_nodes.py`

#### A. Hàm tính trần thích ứng `compute_adaptive_rollback_ceiling`
Định nghĩa hàm chuyên biệt tính toán trần rollback động từ thông số của ứng viên đỉnh:
```python
def compute_adaptive_rollback_ceiling(
    peak_exp: CandidateExperiment | None,
    settings: Settings | None = None,
) -> int:
    """Compute dynamic rollback attempt ceiling based on peak candidate performance tier (7-5-4-3).

    Tiers:
    - Tier 1 (Near-Pass / High-Conviction): Peak Sharpe >= 1.20 OR PnL > $2,000,000 -> ceiling = 7
    - Tier 2 (Moderate Potential): 1.00 <= Peak Sharpe < 1.20 OR PnL > $1,000,000 -> ceiling = 5
    - Tier 3 (Standard Signal): 0.80 <= Peak Sharpe < 1.00 -> ceiling = 4
    - Tier 4 (Degraded / Low Signal): Peak Sharpe < 0.80 -> ceiling = 3
    """
    if settings is None:
        from brain_research.config import load_settings
        settings = load_settings()

    if peak_exp is None:
        return settings.circuit_breaker_rollback_ceiling_low

    metrics = dict(peak_exp.metrics or {})
    if not metrics and peak_exp.simulation is not None:
        metrics = dict(peak_exp.simulation.metrics or {})

    sharpe = float(metrics.get("sharpe", -999.0) or -999.0)
    pnl = float(metrics.get("pnl", 0.0) or 0.0)

    if sharpe >= 1.20 or pnl > 2_000_000.0:
        return settings.circuit_breaker_rollback_ceiling_near_pass
    if (1.00 <= sharpe < 1.20) or pnl > 1_000_000.0:
        return settings.circuit_breaker_rollback_ceiling_moderate
    if 0.80 <= sharpe < 1.00:
        return settings.circuit_breaker_rollback_ceiling_standard
    return settings.circuit_breaker_rollback_ceiling_low
```

#### B. Nâng cấp Kiểm tra Ngắt mạch trong `_inner_research_decision_impl`
Trong `decision_nodes.py`:
1. Trích xuất chính xác candidate experiment của đối tượng thoái lui (`target_cand`):
   ```python
   target_exp = None
   for exp in current.experiments:
       if exp.candidate and exp.candidate.candidate_id == target_cand.candidate_id:
           target_exp = exp
           break
   if target_exp is None and peak_exp and peak_exp.candidate and peak_exp.candidate.candidate_id == target_cand.candidate_id:
       target_exp = peak_exp
   ```
2. Tính trần động:
   ```python
   adaptive_ceiling = compute_adaptive_rollback_ceiling(target_exp or peak_exp, settings)
   ```
3. So sánh với trần động thay vì giá trị cứng 3:
   ```python
   if attempts >= adaptive_ceiling:
       compiler = ExpressionCompiler(current.catalog or default_catalog())
       valid_queue = [
           AlphaCandidate.model_validate(q) if isinstance(q, dict) else q
           for q in (current.candidate_queue or [])
           if compiler.validate((AlphaCandidate.model_validate(q) if isinstance(q, dict) else q).expression).valid
       ]
       if valid_queue:
           next_cand = valid_queue[0]
           output = _with_event(
               current,
               "research_decision",
               "DECISION_MADE",
               decision=ExperimentDecision.CONTINUE_HYPOTHESIS.value,
               reason="EXPLORE_REMAINING_QUEUE_AFTER_PEAK_ROLLBACK",
               candidate_id=next_cand.candidate_id,
               attempts=attempts,
               ceiling=adaptive_ceiling,
           )
           output.update(...)
           return output

       reason_str = f"ADAPTIVE_PEAK_ROLLBACK_CIRCUIT_BREAKER_TRIGGERED: ceiling={adaptive_ceiling}"
       output = _with_event(
           current,
           "research_decision",
           "DECISION_MADE",
           decision=ExperimentDecision.NEW_HYPOTHESIS.value,
           reason=reason_str,
           peak_candidate_id=peak_cand_id,
           attempts=attempts,
           ceiling=adaptive_ceiling,
       )
       output.update(
           {
               "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
               "research_decision_reason": reason_str,
               "candidate_batch": [],
               "candidate_queue": [],
               "next_candidate_queued": False,
               "simulation": cast(Any, None),
               "evaluation": cast(Any, None),
               "submission_request": cast(Any, None),
               "iteration_id": next_iteration_id(current.iteration_id),
               "peak_candidate_rollback_attempts": {**curr_rollback_attempts, peak_cand_id: attempts + 1},
               "status": RunStatus.RUNNING.value,
           }
       )
       return output
   ```

### 3.3. Kiểm thử & Đánh giá (Unit & Regression Tests)
- `tests/unit/test_alpha_evolution_remediation.py`:
  - Thêm test suite kiểm tra tính chính xác của hàm `compute_adaptive_rollback_ceiling` trên 4 phân tầng + edge cases (Sharpe cao, PnL cao, metrics rỗng).
  - Thêm 4 test cases kiểm thử chu trình ngắt mạch cho từng tầng (Peak Sharpe 1.36 $ightarrow$ 7 lần, Peak Sharpe 1.10 $ightarrow$ 5 lần, Peak Sharpe 0.85 $ightarrow$ 4 lần, Peak Sharpe 0.50 $ightarrow$ 3 lần).
  - Cập nhật test hiện hữu `test_circuit_breaker_preserves_remaining_valid_queue` để phù hợp với ngữ nghĩa ARC mới (với Peak Sharpe 1.25, đặt attempts = 7 để trigger circuit breaker).
- `tests/unit/test_queue_pollution_and_decision_routing.py`:
  - Thêm test kiểm tra định tuyến không bị ô nhiễm khi ARC kích hoạt và chuyển sang `EXPLORE_REMAINING_QUEUE_AFTER_PEAK_ROLLBACK` ở các mức trần khác nhau.
- `tests/unit/test_iteration_progression.py`:
  - Cập nhật `test_bounded_rollback_circuit_breaker` để đồng bộ ngữ nghĩa kiểm tra trần ngắt mạch.

---

## 4. Kế hoạch Triển khai Từng bước (Step-by-Step Implementation Plan)

### Bước 1: Mở rộng Cấu hình `Settings` (`src/brain_research/config.py`)
1. Thêm 4 trường `circuit_breaker_rollback_ceiling_near_pass`, `circuit_breaker_rollback_ceiling_moderate`, `circuit_breaker_rollback_ceiling_standard`, `circuit_breaker_rollback_ceiling_low` vào `Settings`.
2. Gán giá trị mặc định tương ứng: 7, 5, 4, 3 với ràng buộc `ge=1, le=20`.
3. Kiểm tra load settings qua CLI hoặc REPL để bảo đảm không có lỗi schema/pydantic.

### Bước 2: Viết Unit Test TDD (Red Phase)
1. Viết test trực tiếp cho hàm `compute_adaptive_rollback_ceiling` trong `tests/unit/test_alpha_evolution_remediation.py`:
   - Phân tầng Sharpe 1.36 $ightarrow$ 7
   - Phân tầng PnL \$2.5M (Sharpe 0.70) $ightarrow$ 7
   - Phân tầng Sharpe 1.10 $ightarrow$ 5
   - Phân tầng PnL \$1.2M (Sharpe 0.70) $ightarrow$ 5
   - Phân tầng Sharpe 0.85 $ightarrow$ 4
   - Phân tầng Sharpe 0.50 $ightarrow$ 3
   - Fallback (None exp / empty metrics) $ightarrow$ 3
2. Chạy pytest để xác nhận test thất bại (Red) vì hàm chưa được định nghĩa.

### Bước 3: Hiện thực Hàm & Tích hợp ARC trong `decision_nodes.py` (Green Phase)
1. Cài đặt hàm `compute_adaptive_rollback_ceiling(peak_exp, settings)` trong `src/brain_research/graph/nodes/decision_nodes.py`.
2. Cập nhật khối kiểm tra ngắt mạch:
   - Truy xuất `target_exp` từ `current.experiments`.
   - Tính toán `adaptive_ceiling = compute_adaptive_rollback_ceiling(target_exp or peak_exp, settings)`.
   - So sánh `attempts >= adaptive_ceiling`.
   - Cập nhật reason string: `f"ADAPTIVE_PEAK_ROLLBACK_CIRCUIT_BREAKER_TRIGGERED: ceiling={adaptive_ceiling}"`.
3. Chạy lại pytest để xác nhận các test ở Bước 2 chuyển sang xanh (Green).

### Bước 4: Viết và Đồng bộ các Unit Test Tích hợp Phân tầng (TDD Refinement)
1. Thêm test chu trình đầy đủ trong `test_alpha_evolution_remediation.py`:
   - Xác nhận với candidate Sharpe 1.36, lần thoái lui 1..6 thành công (`MUTATE_CANDIDATE`), lần 7 ngắt mạch.
   - Xác nhận với candidate Sharpe 1.10, lần thoái lui 1..4 thành công, lần 5 ngắt mạch.
   - Xác nhận với candidate Sharpe 0.85, lần thoái lui 1..3 thành công, lần 4 ngắt mạch.
   - Xác nhận với candidate Sharpe 0.50, lần thoái lui 1..2 thành công, lần 3 ngắt mạch.
2. Kiểm tra `test_queue_pollution_and_decision_routing.py` để bảo đảm không có xung đột trạng thái hay ô nhiễm hàng đợi.
3. Đồng bộ lại test hiện hữu `test_circuit_breaker_preserves_remaining_valid_queue` và `test_iteration_progression.py` để tương thích hoàn toàn với ARC.

### Bước 5: Kiểm định Chất lượng & Kiểm tra Hồi quy (Verification & Regression Check)
1. Chạy toàn bộ unit test suite: `uv run pytest tests/unit -m "not slow" -q`.
2. Chạy linter: `uv run ruff check src tests main.py`.
3. Chạy static type check: `uv run mypy src/brain_research main.py`.
4. Chạy syntax check: `uv run python -m compileall -q src tests main.py`.

---

## 5. Thiết kế Ca Kiểm thử (Test Cases Specification)

| Mã Test | File | Mục tiêu Kiểm thử | Dữ liệu Đầu vào | Kỳ vọng Đầu ra |
|---|---|---|---|---|
| `TC-ARC-01` | `test_alpha_evolution_remediation.py` | Kiểm tra trần Tier 1 (Sharpe $\ge 1.20$) | Peak Sharpe = 1.36, PnL = \$500k | `compute_adaptive_rollback_ceiling` trả về 7 |
| `TC-ARC-02` | `test_alpha_evolution_remediation.py` | Kiểm tra trần Tier 1 (PnL $> \$2M$) | Peak Sharpe = 0.70, PnL = \$2.5M | `compute_adaptive_rollback_ceiling` trả về 7 |
| `TC-ARC-03` | `test_alpha_evolution_remediation.py` | Kiểm tra trần Tier 2 ($1.00 \le 	ext{Sharpe} < 1.20$) | Peak Sharpe = 1.10, PnL = \$500k | `compute_adaptive_rollback_ceiling` trả về 5 |
| `TC-ARC-04` | `test_alpha_evolution_remediation.py` | Kiểm tra trần Tier 2 (PnL $> \$1M$) | Peak Sharpe = 0.70, PnL = \$1.2M | `compute_adaptive_rollback_ceiling` trả về 5 |
| `TC-ARC-05` | `test_alpha_evolution_remediation.py` | Kiểm tra trần Tier 3 ($0.80 \le 	ext{Sharpe} < 1.00$) | Peak Sharpe = 0.85, PnL = \$400k | `compute_adaptive_rollback_ceiling` trả về 4 |
| `TC-ARC-06` | `test_alpha_evolution_remediation.py` | Kiểm tra trần Tier 4 (Sharpe $< 0.80$) | Peak Sharpe = 0.50, PnL = \$100k | `compute_adaptive_rollback_ceiling` trả về 3 |
| `TC-ARC-07` | `test_alpha_evolution_remediation.py` | Kiểm tra fallback khi exp rỗng / None | `peak_exp = None` | `compute_adaptive_rollback_ceiling` trả về 3 |
| `TC-ARC-08` | `test_alpha_evolution_remediation.py` | Kích hoạt Circuit Breaker Tier 1 tại lần 7 | Peak Sharpe = 1.36, `attempts = 7`, queue rỗng | Quyết định `NEW_HYPOTHESIS`, reason chứa `ADAPTIVE_PEAK_ROLLBACK_CIRCUIT_BREAKER_TRIGGERED: ceiling=7` |
| `TC-ARC-09` | `test_alpha_evolution_remediation.py` | Cho phép tiếp tục thoái lui Tier 1 tại lần 6 | Peak Sharpe = 1.36, `attempts = 6` | Quyết định `MUTATE_CANDIDATE`, attempts tăng lên 7 |
| `TC-ARC-10` | `test_alpha_evolution_remediation.py` | Kích hoạt Circuit Breaker Tier 2 tại lần 5 | Peak Sharpe = 1.10, `attempts = 5` | Quyết định `NEW_HYPOTHESIS`, reason chứa `ceiling=5` |
| `TC-ARC-11` | `test_alpha_evolution_remediation.py` | Kích hoạt Circuit Breaker Tier 3 tại lần 4 | Peak Sharpe = 0.85, `attempts = 4` | Quyết định `NEW_HYPOTHESIS`, reason chứa `ceiling=4` |
| `TC-ARC-12` | `test_alpha_evolution_remediation.py` | Kích hoạt Circuit Breaker Tier 4 tại lần 3 | Peak Sharpe = 0.50, `attempts = 3` | Quyết định `NEW_HYPOTHESIS`, reason chứa `ceiling=3` |
| `TC-ARC-13` | `test_alpha_evolution_remediation.py` | Khai thác queue còn lại sau khi chạm trần | Peak Sharpe = 1.25, `attempts = 7`, `candidate_queue = [q2]` | Quyết định `CONTINUE_HYPOTHESIS`, reason `EXPLORE_REMAINING_QUEUE_AFTER_PEAK_ROLLBACK` |
| `TC-ARC-14` | `test_queue_pollution_and_decision_routing.py` | Ngăn ngừa queue pollution khi ARC ngắt mạch | `candidate_queue` chứa candidate cũ của hypothesis khác | Candidate cũ bị loại bỏ sạch sẽ, không kế thừa vào state mới |

---

## 6. Phân tích Rủi ro & Phương án Thoái lui (Risk Management & Rollback Plan)

### 6.1. Ma trận Rủi ro & Biện pháp Giảm thiểu

| Rủi ro Kỹ thuật | Xác suất | Mức độ | Biện pháp Phòng ngừa & Giảm thiểu |
|---|---|---|---|
| **Lãng phí Iteration Budget:** Tăng trần lên 7 lần cho Tier 1 có thể tiêu hao nhiều vòng lặp nếu LLM sinh ra các biến dị lặp lại không hiệu quả. | Thấp | Vừa | Hệ thống đã có cơ chế AST Canonical Deduplication (`circuit_breaker_max_dedup_failures`) và Momentum Preservation Guard chặn các biến dị lặp lại hoặc xóa bỏ toán tử cốt lõi. |
| **Bất đồng bộ Metrics giữa Experiment và Simulation:** `exp.metrics` có thể trống nếu candidate chưa được gắn metrics đầy đủ. | Rất thấp | Thấp | Hàm `compute_adaptive_rollback_ceiling` thực hiện tra cứu an toàn qua `exp.metrics`, sau đó fallback sang `exp.simulation.metrics`, và cuối cùng mặc định an toàn về Tier 4 (3 lần). |
| **Gãy các Unit Test Cũ Giả định Trần = 3:** Các test giả định mọi candidate đều ngắt mạch ở attempt 3 sẽ thất bại nếu candidate thử nghiệm có Sharpe cao. | Cao | Thấp | Rà soát toàn bộ test suite, cập nhật dữ liệu fixture của test cũ hoặc cập nhật mong muốn kiểm thử phù hợp với trần thích ứng động. |

### 6.2. Kế hoạch Thoái lui Nhanh (Operational Rollback Plan)
Nếu phát hiện hành vi bất thường trong môi trường thực nghiệm:
1. **Thoái lui qua Cấu hình (Không cần Deploy Code):**  
   Thiết lập các biến môi trường cấu hình trần về lại 3:
   ```bash
   export CIRCUIT_BREAKER_ROLLBACK_CEILING_NEAR_PASS=3
   export CIRCUIT_BREAKER_ROLLBACK_CEILING_MODERATE=3
   export CIRCUIT_BREAKER_ROLLBACK_CEILING_STANDARD=3
   export CIRCUIT_BREAKER_ROLLBACK_CEILING_LOW=3
   ```
   Hệ thống sẽ ngay lập tức quay lại hành vi trần cứng tĩnh 3 lần mà không ảnh hưởng tới tính liên tục của hệ thống.
2. **Thoái lui Mã nguồn (Git Revert):**  
   Toàn bộ thay đổi được cô lập trong 2 file core (`config.py`, `decision_nodes.py`) và test files, cho phép revert sạch sẽ qua git cherry-pick / revert nếu cần.

---

## 7. Tiêu chí Nghiệm thu (Acceptance Criteria)

- **AC-1 (Cấu hình Hợp lệ):** `Settings` trong `src/brain_research/config.py` chứa đủ 4 tham số ARC:
  - `circuit_breaker_rollback_ceiling_near_pass == 7`
  - `circuit_breaker_rollback_ceiling_moderate == 5`
  - `circuit_breaker_rollback_ceiling_standard == 4`
  - `circuit_breaker_rollback_ceiling_low == 3`
  với validator `ge=1, le=20`.
- **AC-2 (Thuật toán Phân tầng Động):** Hàm `compute_adaptive_rollback_ceiling` định vị chính xác tỷ lệ 7-5-4-3 theo đúng điều kiện phân tầng của Sharpe và PnL, xử lý an toàn các trường hợp `None` và thiếu metrics.
- **AC-3 (Ngắt mạch Thích ứng):** Trong `_research_decision` / `_inner_research_decision_impl`:
  - Ứng viên đỉnh chỉ bị ngắt mạch khi `attempts >= adaptive_ceiling`.
  - Nếu `candidate_queue` còn ứng viên hợp lệ, hệ thống chuyển sang `CONTINUE_HYPOTHESIS` và lý do `EXPLORE_REMAINING_QUEUE_AFTER_PEAK_ROLLBACK`.
  - Nếu `candidate_queue` rỗng, hệ thống chuyển sang `NEW_HYPOTHESIS` và lý do `ADAPTIVE_PEAK_ROLLBACK_CIRCUIT_BREAKER_TRIGGERED: ceiling={adaptive_ceiling}`.
- **AC-4 (Chẩn đoán & Telemetry Rõ ràng):** Thông điệp chẩn đoán thể hiện rõ ràng giá trị ceiling động được áp dụng; các event telemetry ghi nhận đầy đủ `attempts` và `ceiling`.
- **AC-5 (Bảo vệ Hàng đợi & Không Ô nhiễm):** Không có sự ô nhiễm hàng đợi (`candidate_queue`) từ các hypothesis cũ khi chuyển trạng thái ngắt mạch.
- **AC-6 (Bao phủ Kiểm thử Tối đa):** Tất cả các ca kiểm thử mới và hồi quy trong `tests/unit/test_alpha_evolution_remediation.py`, `tests/unit/test_queue_pollution_and_decision_routing.py`, và `tests/unit/test_iteration_progression.py` đều pass 100%.
- **AC-7 (Chất lượng Mã nguồn Toàn diện):**
  - `uv run ruff check src tests main.py` vượt qua với 0 lỗi.
  - `uv run mypy src/brain_research main.py` vượt qua với 0 lỗi.
  - `uv run python -m compileall -q src tests main.py` vượt qua không có lỗi cú pháp.
