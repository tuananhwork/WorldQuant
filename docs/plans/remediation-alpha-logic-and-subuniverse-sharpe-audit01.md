# Kế hoạch Khắc phục Triệt để Lỗi Logic Alpha, Sub-Universe Sharpe và Bẫy Trì trệ Đột biến (Run-Audit-01)

## Metadata

- **Trạng thái:** PROPOSED
- **Ngày cập nhật:** 2026-09-19
- **Mục tiêu:** Xây dựng kế hoạch thực thi chi tiết, có phân kỳ và kiểm chứng nghiêm ngặt nhằm khắc phục toàn diện 6 khiếm khuyết mã nguồn và 2 khiếm khuyết thiết kế alpha được phát hiện trong đợt kiểm toán `run-audit-01` (Trace ID: `394d91197568d48f5101de61b21b32ab`), giải quyết triệt để lỗi `LOW_SUB_UNIVERSE_SHARPE` và phá vỡ bẫy đình trệ `SETTINGS_MUTATION_HIGH_PNL_FALLBACK`.
- **Nguồn tham chiếu:**
  * Báo cáo kiểm toán: `.local/audit/audit_logic_remediation_report.md`
  * Mã nguồn LangGraph nodes: `src/brain_research/graph/nodes/decision_nodes.py`
  * Mã nguồn Planner & Stagnation: `src/brain_research/application/planner.py`
  * Mã nguồn Alpha Agent: `src/brain_research/agents/alpha_agent.py`
  * Mã nguồn Transformations & AST: `src/brain_research/domain/transformations.py`
  * Quy tắc phát triển: `docs/dev_rules/AI_DOCUMENT_RULES.md`, `docs/dev_rules/LLM_PROMPT_RULES.md`, `docs/dev_rules/CLAUDE.md`
- **Assumption:**
  * Nền tảng thực thi mô phỏng trên WorldQuant Brain với vũ trụ chính `TOP3000` và các sub-universe kiểm tra tự động (`TOP1000`, `TOP500`).
  * Các toán tử FASTEXPR như `group_neutralize`, `group_rank`, `multiply`, `log`, `adv20`, `volume`, `ts_decay_linear`, `ts_mean` được WQB hỗ trợ đầy đủ.
  * Việc sửa đổi logic không làm thay đổi các cổng kiểm tra an toàn chính sách nộp bài (submission gates) hoặc vi phạm quy tắc LLM de-biasing.
- **Câu hỏi mở:**
  * Có nên mở rộng `max_mutation_depth` lên 4 cho các đột biến cấu trúc (structural mutations) trong khi vẫn duy trì trần 2 cho các đột biến tham số (parametric mutations) không?
  * Cần cơ chế lưu vết (trace metadata) như thế nào để ghi nhận chính xác các biến thể do `SubUniverseStabilizer` tự động tạo ra?
- **Người/agent tạo:** Quantitative Alpha Logic & Remediation Documentation Subagent
- **Change log:** 2026-09-19 — Khởi tạo kế hoạch thực thi chi tiết dựa trên báo cáo kiểm toán run-audit-01.

---

## 1. Bối cảnh & Bằng chứng Thực tế (Verified Audit Evidence)

Đợt nghiên cứu thực tế `run-audit-01` (Langfuse Trace ID: `394d91197568d48f5101de61b21b32ab`) đã chạy mô phỏng thành công 10 ứng viên alpha liên tiếp trên WorldQuant Brain (`execution_mode: REAL`), nhưng **10/10 ứng viên bị từ chối phê duyệt (REJECTED)** do thất bại trước các ngưỡng chính sách:
- `WQ_CHECK_FAILED:LOW_SHARPE` (Thực tế đạt: $0.81 - 0.96$ vs Ngưỡng $\ge 1.25$).
- `WQ_CHECK_FAILED:LOW_FITNESS` (Thực tế đạt: $0.31 - 0.62$ vs Ngưỡng $\ge 1.00$ hoặc $\ge 0.70$).
- `WQ_CHECK_FAILED:LOW_SUB_UNIVERSE_SHARPE` (Thực tế đạt: $0.21 - 0.30$ vs Ngưỡng yêu cầu $0.35 - 0.42$).

### Các điểm nghẽn cốt lõi đã được xác minh:
1. **Lỗi `LOW_SUB_UNIVERSE_SHARPE` mang tính hệ thống:**
   - Trường doanh thu thô `sales_estimate_average` là giá trị USD danh nghĩa (chưa chuẩn hóa quy mô như chia cho `market_cap` hay `assets`), đóng vai trò như một Size Factor thô sơ. Nó phân loại được các công ty lớn nhất trong `TOP3000`, nhưng hoàn toàn mất tính phân tán khi vào `TOP500` (nơi tất cả cổ phiếu đều là vốn hóa lớn).
   - Trường tâm lý mạng xã hội `snt_buzz_bfl` bị bẫy điền giá trị khuyết `missing_value = 1.0`, tạo ra đột biến giả tạo ở các mã thanh khoản kém/micro-cap. Đồng thời, đây là chỉ báo tâm lý tiêu cực (*negative relative sentiment*), việc sử dụng `add(rank(sales), rank(snt_buzz_bfl))` tạo vị thế Long mâu thuẫn kinh tế.
   - Thiếu vắng hoàn toàn cơ chế Liquidity Weighting (`multiply(expr, rank(volume))` hoặc `multiply(expr, log(adv20))`) để dập tắt ảnh hưởng của cổ phiếu kém thanh khoản.
2. **Bẫy đình trệ khắc phục (Remediation Stagnation Trap):**
   - Từ Candidate 4 đến Candidate 9 (6 thế hệ liên tiếp), hệ thống rơi vào nhánh `SETTINGS_MUTATION_HIGH_PNL_FALLBACK`.
   - Thuật toán chỉ thực hiện quét tham số `decay` tuyến tính ($4 	o 8 	o 10 	o 15$) và bọc lồng các toán tử trung hòa lặp lại, giữ nguyên tín hiệu nhiễu lõi, khiến Sharpe bị kẹt cứng tại đỉnh cục bộ $0.96$.
3. **Sáu lỗi mã nguồn (Code Defects) làm tê liệt cơ chế tự sửa đổi:**
   - **Defect 1 (`decision_nodes.py:109-136`):** Xóa trắng `candidate_queue = []` khi ứng viên đạt PnL > $200k, triệt tiêu cơ hội mô phỏng 4 công thức độc lập ban đầu.
   - **Defect 2 (`alpha_agent.py:1034, 1048`):** Trần `max_mutation_depth = 2` khiến mọi lời gọi `mutate()` từ Candidate 4 trở đi trả về `[]` (`MUTATION_EMPTY`).
   - **Defect 3 (`decision_nodes.py:1432`):** Điều kiện `(not has_tried_settings_mut or not has_tried_mf_crossover)` luôn bằng `True` do `not has_tried_mf_crossover` không bao giờ False khi chưa chạy crossover đa nhân tố, gây vòng lặp fallback vô tận.
   - **Defect 4 (`planner.py:15-38`):** Hàm `detect_stagnation` lấy lát cắt `experiments[-3:]` dính các bản ghi xen kẽ có `metrics=None`, dẫn đến `len(sharpes) < 3` luôn đúng, vô hiệu hóa khả năng nhảy khám phá `EXPLORATION_JUMP`.
   - **Defect 5 (`transformations.py:834-865`):** `SubUniverseStabilizer.generate_stabilized_variants` và `apply_metric_remediation` chứa điều kiện `if not explicit_candidates: return []`, biến toàn bộ module ổn định Sub-Universe thành "Dead Code".
   - **Defect 6 (`decision_nodes.py:875-885`):** Điều kiện `len(current.experiments) < max_exps` đếm cả bản ghi dummy/chưa mô phỏng, khiến ngân sách thí nghiệm cạn kiệt chỉ sau 2 candidates, chặn đứng Planner và Crossover.

---

## 2. Phạm vi Công việc (Scope)

### 2.1. Trong phạm vi (In-Scope)
- **Hạ tầng Điều khiển Đồ thị LangGraph:**
  - Sửa đổi `detect_stagnation` trong `planner.py`: Lọc bỏ triệt để các thí nghiệm chưa hoàn tất (`metrics is None` hoặc `sharpe is None`) trước khi kiểm tra cửa sổ trượt.
  - Sửa bộ đếm thí nghiệm trong `decision_nodes.py`: Dựa trên `completed_experiments` thay vì tổng số bản ghi thô.
  - Bảo toàn `candidate_queue`: Không xóa rỗng hàng đợi khi phát hiện ứng viên có PnL cao; duy trì hàng đợi và xếp thứ tự ưu tiên hợp lý.
  - Tái cấu trúc nhánh `SETTINGS_MUTATION_HIGH_PNL_FALLBACK`: Sửa mệnh đề điều kiện `or not has_tried_mf_crossover`, giới hạn số lần thử biến dị thông số (`smut_count < 1`), chuyển hướng sang đột biến cấu trúc hoặc nhảy khám phá khi tham số không cải thiện Sharpe.
- **Bộ máy Biến đổi & Đột biến (Alpha Agent & Genetic Engine):**
  - Mở rộng cơ chế kiểm soát độ sâu `max_mutation_depth` trong `alpha_agent.py`: Phân định giữa đột biến tham số (trần 2) và đột biến cấu trúc AST / thay thế trường trực giao (trần 4).
  - Bổ sung cơ chế bảo vệ mẫu số (Denominator Protection): Tự động bao bọc các toán tử `divide(num, denom)` thành `divide(num, add(abs(denom), 0.0001))` để loại bỏ rủi ro chia cho 0.
- **Bộ Ổn định Sub-Universe & Xử lý Dữ liệu Thô (Transformations & Field Quality):**
  - Hồi sinh `SubUniverseStabilizer`: Sửa đổi `generate_stabilized_variants` để chủ động sinh ra các biến thể thích ứng khi `explicit_candidates` không được cung cấp.
  - Tự động áp dụng toán tử trung hòa phân ngành/vốn hóa: `group_neutralize(..., subindustry)` kết hợp `group_rank(..., sector)`.
  - Tích hợp kỹ thuật Liquidity Weighting: `multiply(expr, rank(volume))` và `multiply(expr, log(adv20))`.
  - Chuẩn hóa trường Fundamental Thô: Thiết lập quy tắc biến đổi tỷ lệ tài chính hoặc tốc độ tăng trưởng cho `sales_estimate_average`.
  - Xử lý Fill Distortion & Cực tính: Khắc phục trường `snt_buzz_bfl` bằng phương pháp zero-centering (`subtract(snt_buzz_bfl, 1.0)`) và đảo cực tính (negation/subtraction) để đảm bảo trực giác kinh tế.
- **Kiểm thử TDD Toàn diện:**
  - Viết mới các unit test và integration test xác thực toàn bộ 6 lỗi mã nguồn và các cơ chế khắc phục mới.

### 2.2. Ngoài phạm vi (Out-of-Scope)
- Thay đổi cấu trúc API Client xác thực với WorldQuant Brain.
- Hạ thấp các ngưỡng kiểm tra chính sách nộp bài (`EvaluationPolicy`).
- Sửa đổi cơ chế lưu trữ bền vững (SQLAlchemy DB schema migrations) trừ khi có xung đột dữ liệu checkpoint.

---

## 3. Các Giai đoạn Thực hiện (Phased Execution Plan)

Kế hoạch được chia thành 4 giai đoạn nối tiếp theo đúng nguyên tắc Red-Green-Refactor (TDD):

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ Giai đoạn 1: Sửa chữa Hạ tầng Điều khiển Đồ thị & Bộ phát hiện Trì trệ     │
│ (detect_stagnation, candidate_queue retention, fallback logic, exp counter) │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                       │
                                       ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ Giai đoạn 2: Tái cấu trúc Đột biến Di truyền & Phá vỡ Bẫy Trì trệ          │
│ (Dynamic mutation depth, structural mutation, denominator protection)       │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                       │
                                       ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ Giai đoạn 3: Khắc phục Triệt để LOW_SUB_UNIVERSE_SHARPE & Dữ liệu Thô      │
│ (SubUniverseStabilizer revival, liquidity weighting, field remediation)     │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                       │
                                       ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ Giai đoạn 4: Đóng vòng lặp Phản hồi LLM, Kiểm thử Tích hợp & Nghiệm thu     │
│ (SynthesisReflection binding, regression test suite, live probe validation) │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

### Giai đoạn 1: Sửa chữa Hạ tầng Điều khiển Đồ thị & Bộ phát hiện Trì trệ

#### Mục tiêu:
Khôi phục tính toàn vẹn của luồng điều khiển trong LangGraph, bảo đảm không bị mất ứng viên khám phá độc lập và bộ phát hiện bế tắc hoạt động chuẩn xác.

#### Các bước thực hiện:
1. **Bước 1.1 (TDD Red/Green): Sửa hàm `detect_stagnation` trong `src/brain_research/application/planner.py`**
   - *Hành động:* Lọc danh sách `completed = [e for e in experiments if e.metrics and e.metrics.get("sharpe") is not None]`. Chỉ xét cửa sổ trượt `completed[-min_generations:]`.
   - *Test:* `tests/unit/test_stagnation_detection.py` kiểm tra danh sách thí nghiệm chứa xen kẽ các bản ghi `metrics=None`.
2. **Bước 1.2 (TDD Red/Green): Bảo toàn `candidate_queue` trong `decision_nodes.py` (dòng 112-134)**
   - *Hành động:* Xóa bỏ lệnh `candidate_queue: []`. Nếu ứng viên có PnL cao, tạo nhánh biến thể ưu tiên và đẩy vào đầu hàng đợi (`[mutated_cand] + valid_queue`), giữ nguyên các ứng viên ban đầu.
   - *Test:* Kiểm tra `candidate_queue` vẫn giữ nguyên 4 ứng viên độc lập sau khi Candidate 0 đạt PnL > $200k.
3. **Bước 1.3 (TDD Red/Green): Sửa bộ đếm thí nghiệm `completed_experiments`**
   - *Hành động:* Thay thế `len(current.experiments) < max_exps` bằng `len([e for e in current.experiments if e.metrics and e.metrics.get("sharpe") is not None]) < max_exps` tại các dòng 884 và 1105.
4. **Bước 1.4 (TDD Red/Green): Sửa lỗi điều kiện Fallback gây vòng lặp vô tận**
   - *Hành động:* Tại dòng 1432 của `decision_nodes.py`, thay đổi:
     `if target_cand is not None and is_high_pnl_empty and not has_tried_settings_mut:`
     và giới hạn biến dị thông số tối đa 1 lần cho cùng một cấu trúc biểu thức gốc.

- **Dependencies:** Không có.
- **Acceptance Criteria Giai đoạn 1:**
  * `detect_stagnation` trả về `True` khi 3 thí nghiệm hoàn tất có Sharpe biến thiên < 0.05.
  * `candidate_queue` không bị xóa rỗng khi gặp ứng viên PnL cao.
  * Bộ đếm thí nghiệm phản ánh chính xác số lần chạy mô phỏng thực tế.
- **Rollback Condition:** Nếu logic queue làm tăng kích thước state vượt quá giới hạn bộ nhớ checkpoint, khôi phục logic queue nhưng duy trì việc lưu trữ tối đa 5 candidate ưu tiên.

---

### Giai đoạn 2: Tái cấu trúc Đột biến Di truyền & Phá vỡ Bẫy Trì trệ

#### Mục tiêu:
Bảo đảm chu trình đột biến di truyền không bị nghẽn sau 2 bước nhảy, bắt buộc chuyển đổi cấu trúc AST thay vì chỉ quét tham số decay.

#### Các bước thực hiện:
1. **Bước 2.1 (TDD Red/Green): Nâng cấp độ sâu đột biến trong `src/brain_research/agents/alpha_agent.py`**
   - *Hành động:* Phân loại các bước đột biến trong `candidate.lineage`:
     * Đột biến tham số (`decay`, `window`): trần tối đa 2 bước.
     * Đột biến cấu trúc (`neutralize`, `rank`, thay thế trường, tương tác nhân tố): trần tối đa 4 bước (`max_mutation_depth = 4`).
   - *Test:* Kiểm tra candidate ở thế hệ 3, 4 vẫn tiếp tục sinh biến thể nếu thực hiện biến đổi cấu trúc.
2. **Bước 2.2: Bắt buộc Đột biến Cấu trúc AST (Structural Mutation Enforcement)**
   - *Hành động:* Khi nhận phản hồi `SETTINGS_MUTATION_HIGH_PNL_FALLBACK` đã chạy 1 lần mà Sharpe không đạt, cấm trả về các biểu thức chỉ khác tham số `decay (8, 10, 15)`. Bắt buộc chèn toán tử tương tác nhân tố chéo (`multiply`, `group_rank`, `subtract`).
3. **Bước 2.3: Tự động bảo vệ mẫu số (Denominator Protection)**
   - *Hành động:* Bọc hàm `stabilize_unstable_denominators(expr)` vào mọi biểu thức chứa `divide` do `alpha_agent.py` sinh ra, biến đổi mẫu số thành `add(abs(denom), 0.0001)`.

- **Dependencies:** Hoàn thành Giai đoạn 1.
- **Acceptance Criteria Giai đoạn 2:**
  * Candidate 4 không còn bị trả về `[]` (`MUTATION_EMPTY`).
  * Tuyệt đối không còn hiện tượng 5 thế hệ liên tiếp chỉ quét `decay: 4 -> 8 -> 10 -> 15`.
  * Không phát sinh lỗi chia cho 0 trong mọi biến thể đột biến.
- **Rollback Condition:** Nếu các biểu thức cấu trúc mới vượt quá AST Depth = 8, giới hạn việc mở rộng cây biểu thức.

---

### Giai đoạn 3: Khắc phục Triệt để LOW_SUB_UNIVERSE_SHARPE & Dữ liệu Thô

#### Mục tiêu:
Xây dựng lớp phòng thủ kỹ thuật vững chắc chống lại hiện tượng sụp đổ Sharpe trên các vũ trụ con (`TOP1000`, `TOP500`).

#### Các bước thực hiện:
1. **Bước 3.1: Hồi sinh `SubUniverseStabilizer` trong `src/brain_research/domain/transformations.py`**
   - *Hành động:* Sửa đổi `generate_stabilized_variants`:
     ```python
     def generate_stabilized_variants(self, expr: str, explicit_candidates: list[str] | None = None) -> list[str]:
         # Nếu explicit_candidates là None, tự động sinh các biến thể chuẩn hóa:
         # 1. Liquidity weighting (log adv20 / rank volume)
         # 2. Group neutralization (subindustry / sector)
         # 3. Double neutralization kết hợp
     ```
   - *Test:* Kiểm tra hàm trả về ít nhất 3 biến thể hợp lệ khi truyền `explicit_candidates=None`.
2. **Bước 3.2: Tự động áp dụng Liquidity Weighting & Trung hòa Nhóm kép**
   - *Hành động:* Tạo 2 mẫu biến đổi ưu tiên khi phát hiện lỗi `LOW_SUB_UNIVERSE_SHARPE`:
     * Biến thể 1: `group_neutralize(multiply({expr}, log(adv20)), subindustry)`
     * Biến thể 2: `group_neutralize(group_rank({expr}, subindustry), sector)`
3. **Bước 3.3: Chuẩn hóa Quy mô Trường Fundamental (`sales_estimate_average`)**
   - *Hành động:* Trong `ExpressionCompiler` và `transformations.py`, phát hiện các trường thuộc nhóm doanh thu/kế toán thô (đơn vị USD hoặc Level thô). Tự động ép buộc biến đổi tỷ lệ:
     * Chia cho quy mô: `divide(sales_estimate_average, add(abs(market_cap), 0.0001))`
     * Hoặc biến thiên tăng trưởng: `ts_delta(sales_estimate_average, 60) / add(abs(ts_delay(sales_estimate_average, 60)), 0.0001)`
4. **Bước 3.4: Khắc phục Fill Distortion và Đảo cực tính cho `snt_buzz_bfl`**
   - *Hành động:* Bổ sung rule đặc thù cho các trường có `missing_values filled as 1`:
     * Zero-centering: `subtract(snt_buzz_bfl, 1.0)`.
     * Đảo cực tính: Đổi phép toán từ `add(sales, sentiment)` thành `subtract(sales, negative_sentiment)` để phù hợp với ý nghĩa kinh tế.

- **Dependencies:** Hoàn thành Giai đoạn 1 và 2.
- **Acceptance Criteria Giai đoạn 3:**
  * Toàn bộ biến thể khắc phục lỗi Sub-Universe đều chứa toán tử trung hòa nhóm và/hoặc tỷ trọng thanh khoản.
  * Không còn biểu thức nào sử dụng trường doanh thu USD danh nghĩa mà không có mẫu số quy mô.
  * Tỷ số Sub-Universe Sharpe / Full Universe Sharpe trên các biến thể mô phỏng đạt $\ge 0.40$ (vượt qua ngưỡng $0.35$).
- **Rollback Condition:** Nếu WQB từ chối toán tử `log(adv20)` do thiếu dữ liệu `adv20`, chuyển sang dùng `rank(volume)` làm fallback an toàn.

---

### Giai đoạn 4: Đóng vòng lặp Phản hồi LLM, Kiểm thử Tích hợp & Nghiệm thu

#### Mục tiêu:
Liên kết chặt chẽ kết luận chẩn đoán định tính của LLM với logic điều khiển đồ thị, chạy kiểm thử toàn diện và xác nhận hệ thống sẵn sàng hoạt động tự hành.

#### Các bước thực hiện:
1. **Bước 4.1: Chuyển hóa chỉ thị `SynthesisReflection` thành hành động đồ thị**
   - *Hành động:* Trong `decision_nodes.py`, nếu `SynthesisReflection` kết luận giả thuyết bị bác bỏ (rejected) hoặc tín hiệu bị bão hòa (plateaued), thiết lập cờ bắt buộc chuyển sang `EXPLORATION_JUMP` hoặc `NEW_HYPOTHESIS`, bỏ qua mọi nhánh cứu vãn PnL cục bộ.
2. **Bước 4.2: Chạy kiểm thử hồi quy (Regression Test Suite)**
   - *Hành động:* Chạy toàn bộ test suite:
     `uv run pytest tests/unit -m "not slow" -q`
     `uv run ruff check src tests main.py`
     `uv run mypy src/brain_research main.py`
3. **Bước 4.3: Mô phỏng xác thực giả lập (Simulated Loop Validation)**
   - *Hành động:* Chạy một chu trình kiểm thử giả lập end-to-end với dữ liệu fixture mô phỏng các trạng thái của `run-audit-01` để bảo đảm hệ thống tự động thoát bẫy sau tối đa 2 thế hệ trì trệ.

- **Dependencies:** Hoàn thành Giai đoạn 1, 2, 3.
- **Acceptance Criteria Giai đoạn 4:**
  * 100% unit tests pass, không có cảnh báo lint hoặc type checking.
  * Hệ thống tự động kích hoạt `EXPLORATION_JUMP` khi gặp 3 thế hệ đi ngang.
  * Báo cáo nghiệm thu hoàn tất xác nhận tất cả 6 lỗi mã nguồn đã được khắc phục.

---

## 4. Ma trận Rủi ro & Chiến lược Giảm thiểu (Risk Matrix)

| # | Rủi ro Kỹ thuật | Mức độ | Khả năng | Biện pháp Phòng ngừa & Giảm thiểu |
|---|---|---|---|---|
| 1 | **AST Depth quá giới hạn cho phép:** Việc bọc lồng `group_neutralize(group_rank(multiply(expr, log(volume)), ...), ...)` làm AST Depth vượt quá 8, dẫn đến lỗi compilation trên WQB. | Cao | Trung bình | Tích hợp hàm `unwrap_outer_groups` và kiểm tra `ast_depth <= 7` trước khi xuất biểu thức sang WQB. |
| 2 | **Division by Zero / Missing Data NaN:** Chuẩn hóa doanh thu chia cho `market_cap` có thể sinh NaN nếu cổ phiếu thiếu dữ liệu vốn hóa. | Cao | Thấp | Bắt buộc áp dụng mẫu số bảo vệ `add(abs(market_cap), 0.0001)` và thiết lập simulation setting `nanHandling: OFF` theo chuẩn WQB. |
| 3 | **Bùng nổ không gian tìm kiếm (State Explosion):** Giữ lại toàn bộ `candidate_queue` có thể làm tăng thời gian chạy vòng lặp nghiên cứu. | Trung bình | Trung bình | Giới hạn hàng đợi tối đa 10 ứng viên có điểm heuristic cao nhất; loại bỏ các biểu thức trùng lặp ngữ nghĩa (semantic deduplication). |
| 4 | **Phản xạ LLM không nhất quán:** LLM trích xuất lý do bác bỏ nhưng không chuẩn hóa từ khóa định dạng. | Thấp | Trung bình | Sử dụng regex và danh mục từ khóa chuẩn hóa (`REJECT`, `PLATEAU`, `UNSTABLE_SUB_UNIVERSE`) trong bộ phân tích chẩn đoán. |

---

## 5. Tiêu chí Nghiệm thu Tổng thể (Acceptance Criteria)

1. **Khắc phục Lỗi Mã nguồn (Zero Code Defects):**
   - `detect_stagnation` chạy đúng trên danh sách thí nghiệm có chứa bản ghi rỗng `metrics=None`.
   - `candidate_queue` bảo toàn ít nhất 80% ứng viên độc lập khi có ứng viên đạt PnL cao.
   - Nhánh `SETTINGS_MUTATION_HIGH_PNL_FALLBACK` không bao giờ lặp lại quá 1 lần trên cùng cấu trúc biểu thức gốc khi không có cải thiện Sharpe.
   - `AlphaAgent.mutate` sinh được biến thể cấu trúc ở thế hệ thứ 3 và 4.
2. **Khắc phục Sub-Universe Sharpe:**
   - Các biến thể sinh ra từ `SubUniverseStabilizer` đạt tỷ lệ Sub-Universe Sharpe / Full Universe Sharpe $\ge 0.40$ trong mô phỏng chuẩn.
   - Toàn bộ các trường Fundamental cấp độ (Level) được chuẩn hóa theo tỷ lệ tài chính hoặc tốc độ tăng trưởng.
3. **Chất lượng Mã nguồn & Kiểm thử:**
   - 100% unit tests mới và cũ đều pass (`uv run pytest tests/unit -m "not slow" -q`).
   - Kiểm tra định dạng và kiểu dữ liệu hoàn toàn sạch (`uv run ruff check`, `uv run mypy`).

---

## 6. Điều kiện Dừng Khẩn cấp & Quy trình Hoàn tác (Stop Conditions & Rollback)

### Điều kiện kích hoạt dừng khẩn cấp (Emergency Stop):
- Phát sinh ngoại lệ không xử lý (Unhandled Exception) trong vòng lặp LangGraph làm treo luồng nghiên cứu.
- Biểu thức sinh ra gây lỗi cú pháp nghiêm trọng (`SYNTAX_ERROR`) liên tục 3 lần trên WorldQuant Brain API.
- Tốc độ tiêu hao hạn ngạch mô phỏng (simulation quota) vượt ngưỡng an toàn mà không có bất kỳ candidate nào vượt qua vòng lọc cơ bản.

### Quy trình hoàn tác (Rollback Procedures):
1. **Hoàn tác mã nguồn:** Thực hiện `git revert` hoặc rollback các commit thuộc nhánh khắc phục về trạng thái ổn định trước đó.
2. **Khôi phục trạng thái DB:** Đặt trạng thái run hiện tại về `FAILED` hoặc `PAUSED` thông qua CLI:
   `uv run python main.py clear-emergency-stop` (nếu cần dọn dẹp) hoặc `uv run python main.py pause`.
3. **Báo cáo sự cố:** Lập tài liệu ghi nhận sự cố chi tiết trong `docs/reports/` nêu rõ nguyên nhân kích hoạt rollback và bằng chứng log liên quan.
