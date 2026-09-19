# Quy chuẩn Kỹ thuật: Khắc phục Logic Định lượng Alpha, Sub-Universe Sharpe và Chu trình Remediation (Run-Audit-01)

## Metadata

- **Trạng thái:** PROPOSED
- **Ngày cập nhật:** 2026-09-19
- **Mục tiêu:** Định nghĩa quy chuẩn kỹ thuật chi tiết (Technical Specification) về các hợp đồng dữ liệu, chữ ký hàm, cấu trúc biến đổi AST, cơ chế ổn định Sub-Universe Sharpe, xử lý dữ liệu thô, bộ lọc dữ liệu bế tắc `detect_stagnation`, và logic điều khiển đồ thị LangGraph nhằm giải quyết triệt để các phát hiện kiểm toán từ `run-audit-01`.
- **Nguồn tham chiếu:**
  * Kế hoạch hành động: `docs/plans/remediation-alpha-logic-and-subuniverse-sharpe-audit01.md`
  * Báo cáo kiểm toán: `.local/audit/audit_logic_remediation_report.md` (Trace ID: `394d91197568d48f5101de61b21b32ab`)
  * Mã nguồn LangGraph nodes: `src/brain_research/graph/nodes/decision_nodes.py`
  * Mã nguồn Planner: `src/brain_research/application/planner.py`
  * Mã nguồn Alpha Agent: `src/brain_research/agents/alpha_agent.py`
  * Mã nguồn Biến đổi AST: `src/brain_research/domain/transformations.py`
  * Mã nguồn Trình biên dịch Alpha: `src/brain_research/domain/alpha.py`
  * Quy tắc phát triển: `docs/dev_rules/AI_DOCUMENT_RULES.md`, `docs/dev_rules/LLM_PROMPT_RULES.md`
- **Assumption:**
  * Môi trường thực thi là Python 3.14 quản lý bởi `uv`, mô phỏng trên nền tảng WorldQuant Brain với vũ trụ `TOP3000`.
  * Các trường dữ liệu tài chính danh nghĩa (raw USD), dữ liệu tâm lý mạng xã hội và các trường thanh khoản (`volume`, `adv20`) có sẵn trong catalog.
  * Các quy tắc bảo vệ mẫu số và chuẩn hóa tỷ lệ tài chính hoàn toàn tương thích với cú pháp FASTEXPR của WQB.
- **Câu hỏi mở:**
  * Có nên cấu hình `min_generations` và `min_improvement` trong `detect_stagnation` thông qua `ResearchGoal` để linh hoạt theo từng chiến dịch nghiên cứu không?
  * Khi thực hiện zero-centering cho `snt_buzz_bfl`, có nên áp dụng thêm hàm nén logarit hoặc tanh để giảm tác động của outliers không?
- **Người/agent tạo:** Quantitative Alpha Logic & Remediation Documentation Subagent
- **Change log:** 2026-09-19 — Khởi tạo quy chuẩn kỹ thuật chi tiết theo báo cáo kiểm toán run-audit-01.

---

## 1. Phạm vi & Yêu cầu Kỹ thuật Tổng quan (Scope & Requirements)

Tài liệu này quy định chi tiết 4 nhóm cải tiến kỹ thuật cốt lõi:
1. **Quy chuẩn Bộ Ổn định Sub-Universe (`SubUniverseStabilizer`):** Tự động tạo các biến thể trung hòa phân ngành (`subindustry`, `sector`), áp dụng tỷ trọng thanh khoản (`volume`, `adv20`), và bảo vệ mẫu số an toàn chống chia cho 0.
2. **Quy chuẩn Xử lý & Chuẩn hóa Dữ liệu Thô:** Biến đổi các trường Fundamental danh nghĩa (`sales_estimate_average`) thành các tỷ số tài chính (Financial Ratios) hoặc tốc độ tăng trưởng; khử nhiễu bù khuyết (fill distortion) và đảo cực tính kinh tế cho `snt_buzz_bfl`.
3. **Quy chuẩn Phá vỡ Bẫy Đình trệ Remediation:** Sửa chữa lỗ hổng logic điều kiện Fallback, phân cấp độ sâu đột biến `max_mutation_depth`, bảo toàn hàng đợi `candidate_queue`, và sửa bộ đếm `completed_experiments`.
4. **Quy chuẩn Bộ phát hiện Bế tắc (`detect_stagnation`):** Khôi phục tính năng phát hiện đi ngang của Sharpe ratio thông qua bộ lọc thí nghiệm hoàn tất, kích hoạt `EXPLORATION_JUMP`.

---

## 2. Quy chuẩn Bộ Ổn định Sub-Universe Sharpe & Dữ liệu Thô

### 2.1. Bản chất sự cố và Mục tiêu Kỹ thuật
Khi alpha được mô phỏng trên `TOP3000`, WQB tự động kiểm tra Sharpe trên các tập con thanh khoản cao (`TOP1000`, `TOP500`). Tiêu chuẩn vượt qua:
$$\text{Sub-Universe Sharpe} \ge 0.40 \times \text{Full-Universe Sharpe}$$
Trong đợt `run-audit-01`, toàn bộ 10 candidate đều chỉ đạt $0.21 - 0.30$ (ngưỡng yêu cầu $0.35 - 0.42$) do khai thác chênh lệch phi kinh tế ở cổ phiếu micro-cap.

### 2.2. Đặc tả Thuật toán & API của `SubUniverseStabilizer`
File: `src/brain_research/domain/transformations.py`

#### Chữ ký và Hành vi mới của hàm `generate_stabilized_variants`:
```python
class SubUniverseStabilizer:
    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)

    def generate_stabilized_variants(
        self,
        expr: str,
        explicit_candidates: list[str] | None = None,
        failure_reasons: list[str] | None = None,
    ) -> list[str]:
        # Tạo 3-5 biến thể biểu thức nhằm ổn định Sub-Universe Sharpe.
        # Nếu explicit_candidates được cung cấp, xác thực và trả về các biến thể hợp lệ.
        # Nếu explicit_candidates là None hoặc rỗng, tự động áp dụng các mẫu cấu trúc
        # ổn định hóa: Liquidity Weighting, Group Neutralization, và Double Neutralization.
```

#### Quy tắc Sinh biến thể Tự động (Transformation Patterns):
Khi `explicit_candidates` là None hoặc rỗng, hàm áp dụng 4 mẫu biến đổi theo thứ tự:

1. **Mẫu 1 — Liquidity Weighting (Tỷ trọng Thanh khoản):**
   Gắn tỷ trọng thanh khoản để làm suy giảm trọng số của các mã thanh khoản kém:
   - Dạng A (Log ADV): `group_neutralize(multiply({core_expr}, log(adv20)), subindustry)`
   - Dạng B (Rank Volume): `group_neutralize(multiply({core_expr}, rank(volume)), subindustry)`
   *Ghi chú:* Sử dụng `adv20` nếu trường tồn tại trong catalog; fallback sang `volume`.

2. **Mẫu 2 — Double Sector/Industry Neutralization (Trung hòa Cấp bậc Kép):**
   Loại bỏ rủi ro tập trung theo nhóm ngành lớn sau khi đã xếp hạng trong phân ngành:
   $$\text{group\_neutralize}(\text{group\_rank}(\{core\_expr\}, \text{subindustry}), \text{sector})$$

3. **Mẫu 3 — Truncation & Capped Neutralization:**
   Kết hợp xếp hạng phân ngành với trung hòa ngành:
   $$\text{group\_neutralize}(\text{group\_rank}(\{core\_expr\}, \text{industry}), \text{subindustry})$$

4. **Mẫu 4 — Time-Series Smoothing kết hợp Liquidity:**
   $$\text{ts\_decay\_linear}(\text{group\_neutralize}(\text{multiply}(\{core\_expr\}, \text{rank}(\text{volume})), \text{subindustry}), 5)$$

#### Sửa đổi hàm `apply_metric_remediation`:
Tại dòng 855-867 của `src/brain_research/domain/transformations.py`:
```python
def apply_metric_remediation(
    expression: str,
    failure_reasons: list[str],
    catalog: BrainCatalog | None = None,
    explicit_candidates: list[str] | None = None,
) -> list[str]:
    "Khắc phục dựa trên nhãn thất bại số liệu. Nếu explicit_candidates là None, ủy quyền cho SubUniverseStabilizer tự sinh biến thể."
    if not expression or catalog is None:
        return []

    stabilizer = SubUniverseStabilizer(catalog)
    if not explicit_candidates:
        has_subuniv = any("SUB_UNIVERSE" in r or "LOW_SUB_UNIVERSE" in r for r in failure_reasons)
        has_conc = any("CONCENTRATED" in r or "WEIGHT_CONCENTRATION" in r for r in failure_reasons)
        if has_subuniv or has_conc:
            return stabilizer.generate_stabilized_variants(expression, explicit_candidates=None, failure_reasons=failure_reasons)
        return []

    compiler = ExpressionCompiler(catalog)
    return list(dict.fromkeys(
        validation.normalized_expression
        for candidate in explicit_candidates
        if (validation := compiler.validate(candidate)).valid
    ))
```

---

### 2.3. Chuẩn hóa Trường Fundamental Cấp độ Thô (`sales_estimate_average`)

#### Nhận diện Khiếm khuyết:
- `sales_estimate_average` là giá trị USD danh nghĩa (raw dollar amount). Khi sắp hạng `rank(sales_estimate_average)`, nó chỉ phản ánh quy mô doanh nghiệp (Size Factor), không phản ánh năng lực tạo giá trị hay bất ngờ doanh thu.
- Khi vào `TOP500`, toàn bộ doanh nghiệp đều lớn, tín hiệu mất tính phân hóa.

#### Đặc tả Quy tắc Biến đổi (Financial Ratio Transformation Rules):
Mọi trường kế toán/dự báo dạng giá trị danh nghĩa cấp độ (Level/Raw Dollar Fields) khi được chọn vào biểu thức bắt buộc phải trải qua một trong hai phép biến đổi chuẩn hóa:

1. **Chuẩn hóa theo Quy mô Vốn hóa / Tài sản (Size Neutralization Ratio):**
   - Tỷ số Doanh thu / Vốn hóa:
     $$\text{divide}(\text{sales\_estimate\_average}, \text{add}(\text{abs}(\text{market\_cap}), 0.0001))$$
   - Tỷ số Doanh thu / Tổng tài sản (Vòng quay tài sản dự phóng):
     $$\text{divide}(\text{sales\_estimate\_average}, \text{add}(\text{abs}(\text{assets}), 0.0001))$$

2. **Chuẩn hóa Biến thiên Thời gian (Relative Growth Rate):**
   - Tốc độ tăng trưởng dự báo so với cùng kỳ:
     $$\text{divide}(\text{ts\_delta}(\text{sales\_estimate\_average}, 60), \text{add}(\text{abs}(\text{ts\_delay}(\text{sales\_estimate\_average}, 60)), 0.0001))$$

---

### 2.4. Xử lý Dị tật Bù Khuyết (Missing Value Distortion) & Đảo Cực tính (`snt_buzz_bfl`)

#### Nhận diện Khiếm khuyết:
- `snt_buzz_bfl` có định nghĩa: *"Negative relative sentiment volume measure for current day, with missing values filled as 1"*.
- Cổ phiếu thanh khoản thấp/micro-cap không có tin tức mạng xã hội bị tự động điền `1.0`, tạo thành một lượng lớn cổ phiếu có cùng giá trị `1.0` giả tạo.
- Đây là chỉ báo **tâm lý tiêu cực** (negative sentiment), nhưng candidate 0 dùng `add(rank(sales), rank(snt_buzz_bfl))`, tương đương với việc Long các cổ phiếu bị lan truyền tin tiêu cực nhiều nhất.

#### Đặc tả Biến đổi Khử Nhiễu (Denoising & Neutralization Rules):
1. **Zero-Centering Denoising:**
   Trừ đi giá trị mặc định để các cổ phiếu không có tin trở về mức trung lập 0:
   $$\text{subtract}(\text{snt\_buzz\_bfl}, 1.0)$$
2. **Làm mượt Chuỗi Thời gian (Time-Series Smoothing):**
   $$\text{ts\_decay\_linear}(\text{subtract}(\text{snt\_buzz\_bfl}, 1.0), 10)$$
3. **Đảo Cực tính Ngữ nghĩa (Semantic Polarity Inversion):**
   Để xây dựng tín hiệu tích cực (Long tín hiệu tốt, Short tín hiệu xấu), thành phần tâm lý tiêu cực phải mang dấu âm hoặc bị trừ đi:
   - Dạng đúng (Subtractive Formulation):
     $$\text{subtract}(\text{rank}(\text{sales\_ratio}), \text{rank}(\text{ts\_decay\_linear}(\text{subtract}(\text{snt\_buzz\_bfl}, 1.0), 5)))$$
   - Hoặc đảo ngược thứ hạng bằng hệ số âm:
     $$\text{add}(\text{rank}(\text{sales\_ratio}), \text{rank}(\text{multiply}(\text{subtract}(\text{snt\_buzz\_bfl}, 1.0), -1.0)))$$

---

### 2.5. Cơ chế Bảo vệ Mẫu số (Denominator Protection Specification)

Mọi phép toán chia (`divide` hoặc toán tử `/`) trong `src/brain_research/agents/alpha_agent.py` và `transformations.py` bắt buộc phải áp dụng hàm `stabilize_unstable_denominators`:
- Đầu vào: `divide(A, B)`
- Đầu ra chuẩn hóa: `divide(A, add(abs(B), 0.0001))`

Cấm tuyệt đối việc sinh ra các mẫu số trần trụi như `divide(rank(expr), ts_std_dev(returns, 20))` vì sẽ gây ra lỗi `ZeroDivisionError` hoặc giá trị `NaN` khi chuỗi biến động bằng 0.

---

## 3. Quy chuẩn Phá vỡ Bẫy Đình trệ Remediation (Remediation Stagnation Trap)

### 3.1. Sửa đổi Điều kiện Fallback trong `decision_nodes.py`

#### Vấn đề hiện tại:
Tại dòng 1432 của `src/brain_research/graph/nodes/decision_nodes.py`:
```python
if target_cand is not None and is_high_pnl_empty and (not has_tried_settings_mut or not has_tried_mf_crossover):
```
Do `has_tried_mf_crossover` chưa bao giờ được chạy, `not has_tried_mf_crossover` luôn bằng `True`. Biểu thức này vô hiệu hóa hoàn toàn cờ `has_tried_settings_mut`, biến nhánh này thành vòng lặp quét tham số decay vô hạn.

#### Đặc tả Logic Mới:
```python
has_tried_settings_mut = target_cand is not None and any(
    isinstance(item, str) and ("settings_mutation" in item or "smut" in item)
    for item in getattr(target_cand, "lineage", [])
)

smut_count = sum(
    1
    for item in getattr(target_cand, "lineage", [])
    if isinstance(item, str) and ("settings_mutation" in item or "smut" in item)
)

# Chỉ cho phép settings mutation nếu chưa từng thử hoặc tối đa 1 lần duy nhất
can_try_settings_mut = smut_count < 1

if target_cand is not None and is_high_pnl_empty and can_try_settings_mut:
    # Thực hiện settings mutation duy nhất 1 lần (decay=4, universe=TOP3000, neutralization=SUBINDUSTRY)
    ...
else:
    # Nếu đã từng thử settings mutation mà vẫn không đạt ngưỡng Sharpe/SubUniverse:
    # BẮT BUỘC CHUYỂN HƯỚNG sang Crossover, Đột biến Cấu trúc AST, hoặc Exploration Jump
```

---

### 3.2. Bảo toàn Hàng đợi Khám phá (`candidate_queue` Retention Specification)

#### Vấn đề hiện tại:
Tại dòng 131 của `src/brain_research/graph/nodes/decision_nodes.py`:
```python
current = current.model_copy(
    update={
        "simulation_settings": new_settings,
        "candidate_queue": [],  # <--- XÓA TRẮNG HÀNG ĐỢI
        "parent_candidate": parent_cand,
    }
)
```
Khi Candidate 0 có PnL cao, toàn bộ các ứng viên độc lập còn lại trong hàng đợi bị xóa sổ, thu hẹp không gian tìm kiếm về duy nhất 1 nhánh.

#### Đặc tả Logic Mới:
- Tuyệt đối **không** gán `candidate_queue: []`.
- Nếu phát hiện ứng viên có PnL cao cần tối ưu gấp, giữ nguyên danh sách hiện tại của `candidate_queue`:
```python
current = current.model_copy(
    update={
        "simulation_settings": new_settings,
        "parent_candidate": parent_cand,
    }
)
```
- Khi sinh ra các ứng viên đột biến từ ứng viên PnL cao, chèn chúng vào đầu danh sách ưu tiên:
```python
updated_queue = [mutated_candidate] + [c for c in current.candidate_queue if c.candidate_id != mutated_candidate.candidate_id]
current = current.model_copy(update={"candidate_queue": updated_queue})
```

---

### 3.3. Phân cấp Độ sâu Đột biến Linh hoạt (`Dynamic Mutation Depth`)

#### Vấn đề hiện tại:
Tại dòng 1042-1049 của `src/brain_research/agents/alpha_agent.py`:
```python
current_depth = sum(
    1
    for item in candidate.lineage
    if isinstance(item, str)
    and (item.startswith("mutation-hop-") or item == "mutation-v1")
)
if self.compiler is None or current_depth >= max_mutation_depth:
    return []
```
Trần cứng `max_mutation_depth = 2` khiến Candidate 4 chạm trần và trả về `[]`, phát sinh lỗi `MUTATION_EMPTY`.

#### Đặc tả Phân cấp Độ sâu Mới:
Tách biệt bộ đếm độ sâu theo bản chất đột biến:
1. **Parametric Depth (`param_depth`):** Đếm các bước chỉ thay đổi cửa sổ lookback hoặc hệ số decay (`ts_decay_linear`, `ts_mean`, `window=...`).
   - Trần tối đa: `max_param_depth = 2`.
2. **Structural Depth (`structural_depth`):** Đếm các bước thay đổi cấu trúc toán tử (`neutralize`, `rank`, `multiply`, thêm trường dữ liệu trực giao).
   - Trần tối đa: `max_structural_depth = 4`.
3. **Quy tắc chặn:**
   ```python
   is_structural_change = any(
       keyword in action_type 
       for keyword in ("neutralize", "orthogonal", "crossover", "stabilize", "ratio")
   )
   if is_structural_change:
       if current_structural_depth >= 4:
           return []
   else:
       if current_param_depth >= 2:
           return []
   ```

---

### 3.4. Sửa Bộ đếm Thí nghiệm Hoàn tất (`Completed Experiments Counter`)

Tại dòng 884 và 1105 của `src/brain_research/graph/nodes/decision_nodes.py`:
- Thay đổi điều kiện:
  ```python
  completed_experiments = [
      e for e in current.experiments 
      if e.metrics and e.metrics.get("sharpe") is not None
  ]
  if is_promising and current.current_hypothesis and len(completed_experiments) < max_exps:
  ```
- Đảm bảo rằng việc ghi nhận các bản ghi khởi tạo ban đầu (`metrics=None`) không làm tiêu hao ngân sách thí nghiệm của giả thuyết.

---

## 4. Quy chuẩn Bộ phát hiện Bế tắc (`detect_stagnation`)

### 4.1. Bản chất Sự cố
Trong `GraphState`, mỗi vòng lặp ứng viên tạo ra 2 bản ghi thí nghiệm: bản ghi khi tạo (`metrics = None` hoặc `{}`) và bản ghi sau khi mô phỏng hoàn tất (`metrics = {'sharpe': ...}`).
Khi lấy `experiments[-min_generations:]` với `min_generations = 3`:
- Lát cắt 3 phần tử luôn chứa ít nhất 1 hoặc 2 bản ghi có `metrics = None`.
- `len(sharpes)` luôn $\le 2 < 3$.
- Hàm **luôn luôn trả về `False`**, làm tê liệt toàn bộ cơ chế `EXPLORATION_JUMP`.

### 4.2. Đặc tả Hàm `detect_stagnation` Mới
File: `src/brain_research/application/planner.py`

#### Chữ ký & Logic Thực thi:
```python
def detect_stagnation(
    experiments: list[Experiment],
    min_generations: int = 3,
    min_improvement: float = 0.05,
) -> bool:
    """Xác định xem quá trình tối ưu alpha có bị rơi vào bế tắc cục bộ hay không.

    Hàm thực hiện lọc bỏ toàn bộ các bản ghi thí nghiệm chưa có số liệu (dummy/in-flight)
    trước khi đánh giá cửa sổ trượt.

    Tham số:
        experiments: Danh sách tất cả các bản ghi thí nghiệm trong state.
        min_generations: Số lượng thế hệ hoàn tất tối thiểu cần đánh giá (mặc định: 3).
        min_improvement: Mức tăng trưởng Sharpe tối thiểu yêu cầu (mặc định: 0.05).

    Trả về:
        True nếu đã có ít nhất min_generations thí nghiệm hoàn tất và mức tăng Sharpe
        hoặc độ phân tán Sharpe nhỏ hơn min_improvement; ngược lại False.
    """
    if not experiments:
        return False

    # 1. Lọc các thí nghiệm đã hoàn tất mô phỏng và có số liệu Sharpe hợp lệ
    completed: list[float] = []
    for exp in experiments:
        if exp.metrics and exp.metrics.get("sharpe") is not None:
            try:
                completed.append(float(exp.metrics["sharpe"]))
            except (ValueError, TypeError):
                continue

    # 2. Kiểm tra số lượng thí nghiệm hoàn tất có đủ kích thước cửa sổ không
    if len(completed) < min_generations:
        return False

    # 3. Lấy cửa sổ min_generations thí nghiệm hoàn tất gần nhất
    recent_sharpes = completed[-min_generations:]

    # 4. Tính toán độ cải thiện ròng và biên độ biến thiên
    net_gain = recent_sharpes[-1] - recent_sharpes[0]
    total_spread = max(recent_sharpes) - min(recent_sharpes)

    # 5. Xác định bế tắc nếu không có tiến triển thực chất
    is_stagnated = (net_gain < min_improvement) or (total_spread < min_improvement)
    return is_stagnated
```

### 4.3. Định tuyến Đồ thị khi Phát hiện Bế tắc (Graph Routing Contract)
Tại `src/brain_research/graph/nodes/decision_nodes.py` (dòng 667):
- Khi `detect_stagnation(current.experiments, min_generations=3, min_improvement=0.05)` trả về `True`:
  1. Hủy bỏ mọi biến dị cục bộ (`decay`, `window`, `settings_mutation`).
  2. Kích hoạt quyết định: `decision = ExperimentDecision.EXPLORATION_JUMP`.
  3. Tìm kiếm một trường dữ liệu trực giao hoàn toàn mới từ `BrainCatalog` (thuộc Category chưa từng sử dụng trong lineage) và bơm vào biểu thức bằng `exploration_jump`.

---

## 5. Đặc tả Kiểm thử TDD (Unit & Integration Test Specifications)

File kiểm thử mới: `tests/unit/test_alpha_logic_remediation_audit01.py`

### Test Case 1: Xác thực `detect_stagnation` với danh sách thí nghiệm xen kẽ
- **Mục tiêu:** Chứng minh `detect_stagnation` phát hiện chính xác bế tắc ngay cả khi có các bản ghi `metrics=None` xen kẽ.
- **Dữ liệu đầu vào:**
  ```python
  exps = [
      Experiment(candidate_id="c1", metrics=None),
      Experiment(candidate_id="c1", metrics={"sharpe": 0.82}),
      Experiment(candidate_id="c2", metrics={}),
      Experiment(candidate_id="c2", metrics={"sharpe": 0.83}),
      Experiment(candidate_id="c3", metrics=None),
      Experiment(candidate_id="c3", metrics={"sharpe": 0.84}),
  ]
  ```
- **Kết quả kỳ vọng:** `detect_stagnation(exps, min_generations=3, min_improvement=0.05)` trả về `True` (vì $0.84 - 0.82 = 0.02 < 0.05$).

### Test Case 2: Xác thực `candidate_queue` không bị xóa rỗng khi PnL cao
- **Mục tiêu:** Đảm bảo 4 ứng viên độc lập trong hàng đợi được bảo toàn.
- **Kịch bản:** Chạy node quyết định với candidate có PnL = $3,896,072.
- **Kết quả kỳ vọng:** `state.candidate_queue` có độ dài giữ nguyên, không bị reset về `[]`.

### Test Case 3: Xác thực nhánh Fallback không lặp vô hạn
- **Mục tiêu:** Đảm bảo sau 1 lần `settings_mutation`, hệ thống không tiếp tục rơi vào nhánh quét decay.
- **Kịch bản:** Target candidate có lineage chứa `"settings_mutation"`.
- **Kết quả kỳ vọng:** Quyết định không kích hoạt `SETTINGS_MUTATION_HIGH_PNL_FALLBACK`, mà kích hoạt `CROSSOVER` hoặc `EXPLORATION_JUMP`.

### Test Case 4: Xác thực `SubUniverseStabilizer` tự sinh biến thể
- **Mục tiêu:** Chứng minh hàm trả về các biến thể có chứa `group_neutralize` và `log(adv20)` / `rank(volume)` khi truyền `explicit_candidates=None`.
- **Kết quả kỳ vọng:** Danh sách trả về có độ dài từ 3 đến 4 biểu thức hợp lệ về mặt cú pháp AST.

### Test Case 5: Xác thực Mẫu số An toàn (Denominator Protection)
- **Mục tiêu:** Mọi biểu thức chia sinh ra đều có dạng `add(abs(denom), 0.0001)`.
- **Đầu vào:** `divide(rank(sales), ts_std_dev(returns, 20))`.
- **Kết quả kỳ vọng:** `divide(rank(sales), add(abs(ts_std_dev(returns, 20)), 0.0001))`.

---

## 6. Tiêu chí Nghiệm thu Kỹ thuật (Technical Acceptance Criteria)

| Thành phần | Tiêu chuẩn Nghiệm thu | Phương pháp Kiểm chứng |
|---|---|---|
| `planner.py` | `detect_stagnation` xử lý chính xác danh sách có bản ghi `metrics=None`. | Unit test với fixture xen kẽ. |
| `decision_nodes.py` | `candidate_queue` giữ nguyên danh sách khi gặp PnL > $200k. | Unit test kiểm tra độ dài queue. |
| `decision_nodes.py` | Ngừng quét tham số `decay (8, 10, 15)` khi đã thử 1 lần thất bại. | Unit test kiểm tra nhánh fallback. |
| `decision_nodes.py` | `len(completed_experiments) < max_exps` không tính bản ghi dummy. | Kiểm tra bộ đếm thí nghiệm. |
| `alpha_agent.py` | Candidate thế hệ thứ 3, 4 tiếp tục sinh đột biến cấu trúc. | Unit test kiểm tra `AlphaAgent.mutate`. |
| `transformations.py` | `SubUniverseStabilizer` sinh các biến thể trung hòa nhóm và tỷ trọng thanh khoản khi `explicit_candidates=None`. | Unit test kiểm tra `generate_stabilized_variants`. |
| AST Compiler | Không cho phép mẫu số trần trụi trong các biểu thức chia mới. | Unit test kiểm tra cú pháp AST. |

---

## 7. Rủi ro Kỹ thuật & Biện pháp Phòng vệ (Technical Risks)

1. **Rủi ro Cú pháp WorldQuant Brain (Syntax Errors):**
   - Biểu thức lồng ghép quá sâu có thể gặp lỗi bộ nhớ của bộ phân tích cú pháp WQB.
   - *Phòng vệ:* Thiết lập ngưỡng chặn `compiler.validate(expr).ast_depth <= 8`. Nếu vượt quá, tự động unwrapping các lớp trung hòa thừa thãi qua `unwrap_outer_groups`.
2. **Rủi ro Thiếu hụt Dữ liệu Trường Thanh khoản (`adv20` Missing):**
   - Trong một số vũ trụ hẹp, trường `adv20` có thể không được tính toán sẵn.
   - *Phòng vệ:* Fallback tự động sang `rank(volume)` hoặc `ts_mean(volume, 20)` nếu `adv20` không nằm trong danh mục catalog hợp lệ.
3. **Tương thích Ngược (Backward Compatibility):**
   - Các checkpoint SQLite cũ có thể chứa cấu trúc lineage không có cờ phân loại đột biến.
   - *Phòng vệ:* Sử dụng kiểm tra an toàn với fallback mặc định (`getattr(candidate, "lineage", [])`).
---
## 8. Điều kiện Dừng & Hoàn tác (Stop & Rollback Conditions)

- Nếu sau khi áp dụng các mẫu ổn định Sub-Universe, tỷ lệ vi phạm `SYNTAX_ERROR` trên WQB tăng quá 0%, lập tức dừng và chuyển về cấu trúc chuẩn ban đầu.
- Nếu thời gian thực thi tính toán AST vượt quá 500ms mỗi ứng viên, tạm thời ngắt nhánh double neutralization để tối ưu hiệu năng.
