# Báo Cáo Thẩm Định Hệ Thống Phân Tích Cú Pháp AST, Tỷ Lệ Bắt Nhầm / Lọt Lỗi Và Tính Toàn Vẹn Của Biểu Thức Alpha

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-24  
**Tác giả / Agent:** Subagent 3 - AST Integrity & Formula Probe Auditor  
**Mục tiêu:** Rà soát toàn diện trình phân tích cú pháp AST (`ExpressionCompiler`, `StrictAstPreflightValidator`), đo lường tỷ lệ bắt nhầm (False Positive) và lọt lỗi (False Negative) so với quy chuẩn FASTEXPR sàn WorldQuant Brain; kiểm toán toàn bộ các vị trí mã nguồn can thiệp/ghi đè biểu thức của LLM; và thiết lập kiến trúc bảo đảm 100% biểu thức Alpha do LLM tự quyết định thông qua cơ chế Phản Hồi Chẩn Đoán (Diagnostic Feedback).  
**Nguồn tham chiếu:**
- `src/brain_research/domain/alpha.py` (`ExpressionCompiler`, `_validate_cached`, `CatalogField`, `CatalogOperator`)
- `src/brain_research/domain/transformations.py` (`stabilize_unstable_denominators`, `SubUniverseStabilizer`, `ASTGeneticEngine`, `sanitize_ast_root_wrappers`, `parse_fast_expr`)
- `src/brain_research/application/ast_validator.py` (`StrictAstPreflightValidator`, `validate_densify_units`, `check_group_operator_unit_and_arity`)
- `src/brain_research/graph/nodes/expression_nodes.py` (`_static_validate`, `_expression_agent`)
- `src/brain_research/agents/evaluation_agent.py`, `src/brain_research/application/evaluator.py`
- `docs/decisions/64-eliminate-rulebased-remediation-and-enable-full-llm-formula-decisions.md` (ADR-64)
- `docs/decisions/93-llm-input-prompt-hardening-clean-truncation-and-catalog-metadata-repair.md` (ADR-93)
- `docs/decisions/95-alpha-evolution-pipeline-remediation-and-near-pass-optimization.md` (ADR-95)
- Snapshot danh mục toán tử WorldQuant Brain: `.local/artifacts/operators_snapshot.json`  
**Assumption:**
- Nền tảng WorldQuant Brain Direct API thực thi biểu thức theo ngữ pháp FASTEXPR với các ràng buộc về kiểu dữ liệu (Matrix vs Group), số lượng đối số vị trí (Positional Arity), và độ sâu AST $\le 10$.
- LLM (Foundation Models) là trung tâm suy luận duy nhất ("The Brain") chịu trách nhiệm về ý đồ kinh tế và cấu trúc toán học của Alpha; hệ thống mã nguồn ("The Guard") chỉ đóng vai trò thẩm định kỹ thuật, kiểm tra tính duy nhất và cung cấp phản hồi chẩn đoán khách quan, tuyệt đối không được tự ý can thiệp, biến đổi hoặc bọc khuôn mẫu tĩnh sau lưng LLM.  
**Câu hỏi mở:**
- Khi loại bỏ việc tự động bọc mẫu số `stabilize_unstable_denominators`, làm thế nào để đảm bảo 100% biểu thức gửi lên sàn không bị crash lỗi chia cho 0 trong khi vẫn giữ nguyên vẹn 100% quyết định của LLM?  
**Người/agent tạo:** Subagent 3 - AST Integrity & Formula Probe Auditor  
**Change log:**
- 2026-09-24: Hoàn thành rà soát toàn bộ AST Compiler, phát hiện 4 nhóm False Positive, 2 nhóm False Negative, 5 khu vực mã nguồn can thiệp biểu thức của LLM, và đề xuất kiến trúc Diagnostic Feedback thay thế hoàn toàn việc sửa chuỗi tự động.

---

## 1. Tổng Quan Kiểm Toán (Executive Summary)

Đợt kiểm toán độc lập này tiến hành giải phẫu chuyên sâu hệ thống phân tích cú pháp tĩnh AST và luồng xử lý biểu thức Alpha xuyên suốt nền tảng `brain_research`. Mục tiêu là đối chiếu độ chính xác giữa trình thẩm định AST nội bộ với môi trường vận hành thực tế của WorldQuant Brain, đồng thời bảo vệ nguyên tắc bất biến: **"100% công thức Alpha cuối cùng phải do LLM quyết định, hệ thống không được tự ý can thiệp làm thay đổi biểu thức"**.

### Các Phát Hiện Trọng Yếu:
1. **Độ chính xác AST Compiler & Tỷ lệ Bắt Nhầm (False Positive Rate):**
   - **Unit Checking quá mức cho phép (Add/Subtract with Constants):** Compiler nội bộ áp đặt hệ thống kiểm tra thứ nguyên nhân tạo, từ chối các biểu thức như `close - 10`, `close + 5`, `volume - 1000` với lỗi `UNIT_INCOMPATIBLE`. Trên thực tế, FASTEXPR của WQ Brain cho phép cộng/trừ hằng số vô hướng với ma trận mà không gặp bất kỳ trở ngại nào.
   - **Chặn đứng toán tử `densify(bucket(...))`:** Toán tử `densify` sinh ra để nén các bucket nhóm rời rạc. Tuy nhiên, do `bucket` bị gán nhầm đơn vị trả về là `dimensionless` thay vì `Group`, compiler nội bộ từ chối `densify(bucket(rank(close), 5))` với lỗi `SEMANTIC_DENSIFY_UNIT_MISMATCH`.
   - **Không hỗ trợ chuỗi và cờ Boolean trong `bucket`:** Tokenizer nội bộ không nhận diện dấu nháy kép `"` và coi `false`/`True` là tên trường, làm chặn nhầm các biểu thức `bucket(x, "0, 1, 0.1")` hoặc `bucket(x, 5, false, false)` vốn được WQ Brain tài liệu hóa chính thức.
   - **Giới hạn độ sâu AST bị thắt chặt cục bộ ($\le 6$ hoặc $\le 8$):** Trong khi WQ Brain cho phép độ sâu AST tối đa là 10, nhiều module nội bộ (`SubUniverseStabilizer`, `generation.py`, `alpha_agent.py`) tự ý áp trần độ sâu 6 hoặc 8, loại bỏ oan uổng nhiều alpha đa tầng hợp lệ.
2. **Tỷ lệ Lọt Lỗi (False Negative Rate):**
   - **Lọt lỗi chia cho 0 dạng hàm `divide(close, 0)`:** Compiler chỉ bắt lỗi chia cho 0 tĩnh với toán tử trung tố (`/`), hoàn toàn bỏ qua hàm `divide(x, 0)`.
   - **Che giấu lỗi Arity của `winsorize` và `scale`:** Thay vì phát hiện và phản hồi lỗi cho LLM khi LLM sinh `winsorize(x, 3)` (Direct API chỉ nhận 1 tham số), compiler nội bộ âm thầm xóa tham số thứ hai (`arguments = [arguments[0]]`), che giấu sự sai lệch của LLM và tự ý sửa chuỗi công thức.
3. **Mã Nguồn Tự Ý Can Thiệp và Ghi Đè Biểu Thức Của LLM:**
   - Hàm `stabilize_unstable_denominators` được gọi tự động tại **7 vị trí** khác nhau trong pipeline (bao gồm cả `_static_validate`). Hàm này tự động chèn `max(abs(x), 0.0001)` hoặc `add(abs(x), 0.0001)` vào mẫu số, làm bóp méo dấu âm/dương và tỷ trọng kinh tế của mô hình ban đầu do LLM thiết kế.
   - Hàm `SubUniverseStabilizer` và `apply_metric_remediation` vẫn tồn tại và được gọi trong `evaluation_agent.py` và `evaluator.py`, tự động sinh 5 mẫu công thức gán cứng (`group_neutralize(multiply(...))`...) thay vì để LLM tự tối ưu.

---

## 2. Thẩm Định Chi Tiết AST Compiler (`src/brain_research/domain/alpha.py`)

### 2.1. Đánh Giá Kiến Trúc AST Compiler
Hệ thống phân tích cú pháp AST dựa trên hai tầng chính:
- **Tầng 1 - `ExpressionCompiler` (`domain/alpha.py`):** Phân tích token bằng Regex, đệ quy phân tích cú pháp toán tử FASTEXPR, kiểm tra Arity (số lượng tham số), kiểm tra đơn vị thứ nguyên (Unit Checking), phát hiện field hợp lệ trong Catalog, và tính toán dấu vân tay AST SHA-256 (`AST Fingerprint`).
- **Tầng 2 - `StrictAstPreflightValidator` (`application/ast_validator.py`):** Kiểm tra tính hợp lệ bổ sung trước khi gửi mô phỏng: kiểm tra bẫy tích lũy phép cộng (`check_add_accumulation`), kiểm tra độ an toàn của `ts_zscore` trên chuỗi vi phân thưa, kiểm tra arity của `normalize(x)`, và kiểm tra mẫu số không bị thả rông (`has_unconstrained_divide`).

### 2.2. Phân Tích Tỷ Lệ Bắt Nhầm (False Positive Rate) - Chặn Oan Công Thức Hợp Lệ

Thực nghiệm kiểm chứng chạy trên test battery với các biểu thức chuẩn đã chỉ ra các trường hợp False Positive nghiêm trọng:

```
┌────────────────────────────────────────────────────────┬──────────────────┬─────────────────┬────────────────────────────────────────────┐
│ Biểu Thức Thử Nghiệm                                    │ WQ Brain Thực Tế │ AST Nội Bộ      │ Chi Tiết Lỗi / Nguyên Nhân Bắt Nhầm        │
├────────────────────────────────────────────────────────┼──────────────────┼─────────────────┼────────────────────────────────────────────┤
│ close - 10                                             │ HỢP LỆ (PASS)    │ CHẶN OAN (FAIL) │ UNIT_INCOMPATIBLE: operand unit 'price'    │
│ close + 5                                              │ HỢP LỆ (PASS)    │ CHẶN OAN (FAIL) │ UNIT_INCOMPATIBLE: operand unit 'price'    │
│ volume - 1000                                          │ HỢP LỆ (PASS)    │ CHẶN OAN (FAIL) │ UNIT_INCOMPATIBLE: operand unit 'volume'   │
│ add(close, 10)                                         │ HỢP LỆ (PASS)    │ CHẶN OAN (FAIL) │ UNIT_INCOMPATIBLE: operand unit 'price'    │
│ subtract(close, 10)                                    │ HỢP LỆ (PASS)    │ CHẶN OAN (FAIL) │ UNIT_INCOMPATIBLE: operand unit 'price'    │
│ bucket(rank(close), "0, 1, 0.1")                       │ HỢP LỆ (PASS)    │ CHẶN OAN (FAIL) │ Regex Tokenizer không nhận diện dấu nháy " │
│ bucket(rank(close), 5, false, false)                   │ HỢP LỆ (PASS)    │ CHẶN OAN (FAIL) │ Tokenizer coi 'false' là data field        │
│ densify(bucket(rank(close), 5))                        │ HỢP LỆ (PASS)    │ CHẶN OAN (FAIL) │ SEMANTIC_DENSIFY_UNIT_MISMATCH: unit!=Group│
│ group_neutralize(rank(close), densify(bucket(...)))    │ HỢP LỆ (PASS)    │ CHẶN OAN (FAIL) │ Bị chặn gián tiếp do densify(bucket(...))  │
└────────────────────────────────────────────────────────┴──────────────────┴─────────────────┴────────────────────────────────────────────┘
```

#### Điểm Gãy 1: Hệ Thống Unit Checking Nhân Tạo Cho Phép Cộng / Trừ
- **Vị trí mã nguồn:** `src/brain_research/domain/alpha.py`, dòng 611–638 và dòng 940–960.
- **Cơ chế lỗi:** Khi gặp phép toán `+`, `-`, `add`, `subtract` giữa một ma trận dữ liệu và một hằng số vô hướng (numeric literal), compiler kiểm tra nếu ma trận có thứ nguyên khác `dimensionless` (ví dụ `close` có `unit='price'`, `volume` có `unit='volume'`), hệ thống ném ngoại lệ:
  `arithmetic expression cannot combine numeric literal with non-dimensionless operand unit: 'price'`
- **Tác động:** Trên sàn WorldQuant Brain, mọi trường ma trận đều là các số thực dấu phẩy động. Việc dịch chuyển mức giá cố định hoặc trừ ngưỡng khối lượng sàn là hoàn toàn hợp lệ. Compiler nội bộ chặn đứng các công thức này khiến LLM bị ép buộc phải chuẩn hóa vô hướng (`rank(close) - 0.5`) ngay cả khi chiến lược yêu cầu tính toán theo giá trị thực.

#### Điểm Gãy 2: Toán Tử `bucket` và `densify` Xung Đột Thứ Nguyên
- **Vị trí mã nguồn:** `src/brain_research/domain/alpha.py`, dòng 680–685 và dòng 640–675.
- **Cơ chế lỗi:**
  1. Trong tài liệu WorldQuant Brain, `bucket` là toán tử tạo nhóm tùy biến: *"The bucket operator creates custom groups by dividing data into buckets... These buckets can then be used with group operators like group_neutralize"*.
  2. Toán tử `densify` có nhiệm vụ: *"Converts a grouping field of many buckets into lesser number of only available buckets"*.
  3. Tuy nhiên, trong `alpha.py`, `bucket` không được gán `output_unit = 'Group'`. Khi biểu thức gọi `densify(bucket(rank(close), 5))`, hàm `validate_densify_units` kiểm tra thấy unit của `bucket(...)` là `None` hoặc `dimensionless`, lập tức kích hoạt ngoại lệ `SEMANTIC_DENSIFY_UNIT_MISMATCH`.
  4. Hậu quả là toàn bộ các mẫu gom nhóm nâng cao kết hợp giữa `bucket` và `densify` bị tê liệt.

#### Điểm Gãy 3: Tokenizer Không Hỗ Trợ Chuỗi Ký Tự và Cờ Boolean Của FASTEXPR
- **Vị trí mã nguồn:** `src/brain_research/domain/alpha.py`, dòng 1005–1012 (`_token = re.compile(...)`).
- **Cơ chế lỗi:** Regex tokenize chỉ chấp nhận `[A-Za-z_][A-Za-z0-9_.]*`, số thực, và các dấu phân tách `[(),+\-*/]`. Khi LLM sinh cú pháp range của bucket `bucket(rank(close), "0, 1, 0.1")` hoặc tham số boolean `bucket(rank(close), 5, false, false)`, trình phân tích báo lỗi cú pháp do không nhận diện được ký tự `"` và coi `false` là một field tên `false` chưa có trong catalog.

#### Điểm Gãy 4: Thắt Chặt Độ Sâu AST Bất Cân Xứng ($\le 6$ hoặc $\le 8$)
- **Vị trí mã nguồn:** `src/brain_research/domain/transformations.py` dòng 890 (`operator_depth <= 8`), `generation.py` dòng 3603 (`val.operator_depth > 6`), `alpha_agent.py` dòng 748, 1105 (`max_depth = 6`).
- **Thực tế nền tảng WQ Brain:** Nền tảng cho phép độ sâu AST lên tới 10 và số lượng toán tử tối đa 15. Việc các hàm sinh nội bộ tự động cắt trần ở mức 6 hoặc 8 làm triệt tiêu khả năng khám phá các biểu thức phân tích đa nhân tố (ví dụ: tín hiệu kết hợp giữa momentum chuỗi thời gian, chuẩn hóa ngành, và điều kiện giao dịch `trade_when`).

### 2.3. Phân Tích Tỷ Lệ Lọt Lỗi (False Negative Rate) - Lọt Lỗi Gây Crash Nền Tảng

```
┌────────────────────────────────────────────────────────┬──────────────────┬─────────────────┬────────────────────────────────────────────┐
│ Biểu Thức Thử Nghiệm                                    │ AST Nội Bộ      │ WQ Brain Thực Tế│ Chi Tiết Lỗi / Nguy Cơ Thực Tế             │
├────────────────────────────────────────────────────────┼──────────────────┼─────────────────┼────────────────────────────────────────────┤
│ divide(close, 0)                                       │ CHO QUA (PASS)   │ CRASH (FAIL)    │ Phép chia tĩnh cho 0 dạng hàm không bị bắt │
│ winsorize(pe, 3)                                       │ CHO QUA (PASS*)  │ CRASH (FAIL)    │ API chỉ nhận 1 đối số; code âm thầm xóa '3'│
│ scale(rank(close), 1)                                  │ CHO QUA (PASS*)  │ CRASH (FAIL)    │ API chỉ nhận 1 đối số; code âm thầm xóa '1'│
└────────────────────────────────────────────────────────┴──────────────────┴─────────────────┴────────────────────────────────────────────┘
* Ghi chú: "CHO QUA (PASS*)" nghĩa là compiler tự động sửa đổi chuỗi biểu thức để biến nó thành hợp lệ thay vì báo lỗi.
```

#### Điểm Gãy 1: Lọt Phép Chia Cho 0 Tĩnh Trong Hàm `divide`
- **Vị trí mã nguồn:** `src/brain_research/domain/alpha.py`, dòng 964–971 so với dòng 876–888.
- **Cơ chế lỗi:** Tại dòng 964, compiler kiểm tra:
  ```python
  if operator == "/":
      if _numeric_literal(rhs.text) == 0.0:
          raise ValueError("static division by zero detected")
  ```
  Tuy nhiên, khối xử lý hàm `divide` tại dòng 876 hoàn toàn không có kiểm tra này! Biểu thức `divide(close, 0)` được compiler đánh giá là `valid=True`, trong khi `close / 0` bị từ chối. Khi biểu thức `divide(close, 0)` được gửi lên WQ Brain, sàn lập tức trả về lỗi tính toán NaN hoặc rejected simulation.

#### Điểm Gãy 2: Tự Ý Cắt Bỏ Đối Số (Arity Truncation) Thay Vì Báo Lỗi
- **Vị trí mã nguồn:** `src/brain_research/domain/alpha.py`, dòng 467–471:
  ```python
  if token.value in {"scale", "winsorize"} and count > 1:
      # WorldQuant Brain Direct API only supports scale(x) and winsorize(x) with exactly 1 positional argument.
      # Automatically normalize scale/winsorize(x, ...) -> op(x).
      arguments = [arguments[0]]
      count = 1
  ```
- **Hệ quả tiêu cực:** Khi LLM sinh ra `winsorize(pe, 3)` (với ý định winsorize ở ngưỡng 3 độ lệch chuẩn), compiler âm thầm tước bỏ tham số `3` và biến thành `winsorize(pe)`. Hành vi này vừa che giấu lỗ hổng hiểu biết về arity của LLM, vừa vi phạm nguyên tắc toàn vẹn của biểu thức.

---

## 3. Kiểm Toán Toàn Diện Việc Can Thiệp / Ghi Đè Biểu Thức Của LLM

Rà soát toàn bộ cây mã nguồn `src/brain_research/` đã phát hiện **5 khu vực** hệ thống can thiệp, biến đổi hoặc sinh đè biểu thức mà không thông qua quyết định của LLM:

```
                                  CÁC VỊ TRÍ MÃ NGUỒN CAN THIỆP BIỂU THỨC
                                                     │
         ┌───────────────────┬───────────────────────┼───────────────────────┬───────────────────┐
         ▼                   ▼                       ▼                       ▼                   ▼
1. stabilize_unstable_   2. sanitize_ast_        3. Arity Auto-Strip     4. SubUniverse-     5. Legacy AST
   denominators             root_wrappers           (scale/winsorize)       Stabilizer          Mutations
 (7 vị trí trong code)   (Bóc tách neutralization (domain/alpha.py:      (5 hardcoded        (Crossover, delta,
                          & ts_decay settings)     dòng 467-471)          templates)          ratio converts)
```

### 3.1. Phân Tích Chuyên Sâu Hàm `stabilize_unstable_denominators`

#### Vị trí và Tần suất Xuất Hiện:
Hàm tọa lạc tại `src/brain_research/domain/transformations.py` (dòng 2638–2700) và bị nhúng vào quy trình thực thi tại 7 điểm xung yếu:
1. `src/brain_research/graph/nodes/expression_nodes.py`:
   - Dòng 211, 470: Bọc mẫu số cho các candidate lấy từ queue.
   - Dòng 722: Bọc mẫu số cho toàn bộ candidate sinh ra từ LLM structured generation.
   - Dòng 919: Bọc mẫu số cho candidate đơn lẻ từ direct expression.
   - Dòng 1021: Bọc mẫu số trước khi đưa qua Feasibility Gate.
   - Dòng 1113: Bọc mẫu số trước khi rebind candidate contract.
   - Dòng 1301: Bọc mẫu số ngay bên trong node `_static_validate`.
2. `src/brain_research/application/generation.py`:
   - Dòng 542, 2996, 3170: Bọc mẫu số ngay khi parse kết quả từ JSON của LLM.
3. `src/brain_research/agents/alpha_agent.py`:
   - Dòng 2673: Tự động bọc mẫu số trước khi mutate.

#### Cơ Chế Biến Đổi Toán Học:
```python
# Đoạn mã thực thi trong stabilize_unstable_denominators:
if val == "divide" and len(new_children) == 2:
    num, denom = new_children[0], new_children[1]
    if not _is_already_stabilized_denom(denom_str):
        abs_node = ASTNode(kind="function", value="abs", children=[denom])
        const_node = ASTNode(kind="number", value="0.0001")
        stabilized_denom = ASTNode(kind="function", value=wrap_fn, children=[abs_node, const_node])
        return ASTNode(kind="function", value="divide", children=[num, stabilized_denom])
```

#### Tác Động Gây Sai Lệch Ý Đồ Kinh Tế & Toán Học:
1. **Phá hủy thông tin về Dấu (Sign Distortion):**
   - Trong các chỉ số tài chính định lượng như `(close - vwap) / (high - low)` hoặc chênh lệch lợi nhuận `returns / ts_skewness(returns, 20)`, dấu âm/dương của mẫu số phản ánh trạng thái bất đối xứng của thị trường. Việc tự ý nhét hàm `abs()` vào mẫu số làm triệt tiêu hoàn toàn đặc tính định hướng (directional property) của nhân tố.
2. **Sai lệch thứ nguyên và độ lớn (Magnitude Distortion):**
   - Hằng số `0.0001` là hoàn toàn tùy tiện. Nếu mẫu số có giá trị trung bình là `0.00001` (ví dụ: các biến động vi mô Microstructure Spread hoặc tỷ lệ phái sinh), việc cộng thêm `0.0001` làm giá trị mẫu số tăng gấp 10 lần, bóp méo 90% biên độ tín hiệu. Ngược lại, nếu mẫu số là `volume` (hàng triệu cổ phiếu), `0.0001` là vô nghĩa nhưng lại tiêu tốn thêm 2 bậc độ sâu AST (`add`, `abs`).
3. **Vi phạm nguyên tắc truy xuất nguồn gốc (Provenance Violation):**
   - Candidate được lưu trữ trong database với nhãn do LLM sinh ra, nhưng chuỗi biểu thức thực tế gửi lên sàn mô phỏng đã bị mã Python âm thầm sửa đổi. Khi alpha thành công hoặc thất bại, LLM không thể học được bài học xác thực vì chuỗi công thức bị can thiệp ngoài tầm kiểm soát của nó.

### 3.2. Phân Tích Khuôn Mẫu Gán Cứng Trong `SubUniverseStabilizer`

Tại `src/brain_research/domain/transformations.py` (dòng 870–895), `SubUniverseStabilizer` vẫn lưu giữ 5 khuôn mẫu công thức gán cứng:
```python
candidate_patterns = [
    f"group_neutralize(multiply({core_expr}, log({liq_field})), subindustry)",
    f"group_neutralize(multiply({core_expr}, rank(volume)), subindustry)",
    f"group_neutralize(group_rank({core_expr}, subindustry), sector)",
    f"group_neutralize(group_rank({core_expr}, industry), subindustry)",
    f"ts_decay_linear(group_neutralize(multiply({core_expr}, rank(volume)), subindustry), 5)",
]
```
Mặc dù Quyết định Kiến trúc 64 (ADR-64) đã tuyên bố xóa bỏ Rule-Based Remediation, module này vẫn đang được gọi trực tiếp trong `evaluation_agent.py` (dòng 141) và `evaluator.py` (dòng 500) khi candidate gặp lỗi `LOW_SUB_UNIVERSE_SHARPE`. Điều này chứng minh tàn dư của cơ chế template-based chưa được dọn dẹp triệt để.

### 3.3. Phân Tích `sanitize_ast_root_wrappers`

Tại `transformations.py` (dòng 1202) và `simulation_nodes.py` (dòng 153, 356):
- Hàm tự động lột bỏ toán tử ngoài cùng `group_neutralize(x, subindustry)` và chuyển thành cấu hình mô phỏng `neutralization: "SUBINDUSTRY"`.
- Tự động lột bỏ `ts_decay_linear(x, 5)` và chuyển thành `decay: 5`.
- **Đánh giá:** Mặc dù mục đích ban đầu là tránh áp dụng trùng lặp (tránh vừa neutralize trong công thức vừa neutralize trên settings của sàn), việc âm thầm bóc tách cây AST làm biến dạng chuỗi biểu thức gốc của LLM trước khi dispatch.

---

## 4. Đánh Giá Sự Vi Phạm Nguyên Tắc Tối Thượng và Đề Xuất Giải Pháp Kiến Trúc

### 4.1. Kết Luận Kiểm Toán Về Tính Toàn Vẹn
> **KẾT LUẬN:** Hệ thống hiện tại **VI PHẠM TRỰC TIẾP** nguyên tắc tối thượng: *"100% công thức Alpha cuối cùng phải do LLM quyết định, hệ thống không được tự ý can thiệp làm thay đổi biểu thức"*.

Mã nguồn hiện đang đóng vai trò "đồng tác giả bất đắc dĩ" (unintended co-author), liên tục bọc lót, cắt gọt và vá víu biểu thức của LLM trước khi đưa vào mô phỏng.

### 4.2. Đề Xuất Kiến Trúc Mới: "LLM as Decider, AST as Guard & Diagnostic Provider"

Để loại bỏ hoàn toàn việc can thiệp biểu thức trong khi vẫn ngăn chặn tuyệt đối lỗi crash chia cho 0 và lỗi syntax trên sàn WQ Brain, hệ thống cần chuyển đổi sang mô hình **Phản Hồi Chẩn Đoán Khách Quan (Diagnostic Feedback / Remediation Loop)**:

```
                     MÔ HÌNH PHẢN HỒI CHẨN ĐOÁN KHÁCH QUAN (DIAGNOSTIC FEEDBACK)
                     
   ┌────────────────────────────────────────────────────────────────────────────────────────┐
   │                                   LLM ALPHA GENERATOR                                  │
   │           Chịu trách nhiệm 100% về cấu trúc toán học, toán tử và ý đồ kinh tế           │
   └───────────────────────────────────────────┬────────────────────────────────────────────┘
                                               │ Sinh raw_expression
                                               ▼
   ┌────────────────────────────────────────────────────────────────────────────────────────┐
   │                                  STRICT AST COMPILER                                   │
   │  - Thẩm định 100% cú pháp FASTEXPR, Arity, Unit & Phép chia an toàn                   │
   │  - TUYỆT ĐỐI KHÔNG tự sửa chuỗi, KHÔNG bọc max/abs, KHÔNG cắt bỏ đối số                 │
   └───────────────────────┬────────────────────────────────────────┬───────────────────────┘
                           │                                        │
           [HỢP LỆ VÀ AN TOÀN 100%]                      [PHÁT HIỆN LỖI HOẶC NGUY CƠ]
                           │                                        │
                           ▼                                        ▼
   ┌────────────────────────────────┐       ┌──────────────────────────────────────────────┐
   │   DISPATCH TO SIMULATION API   │       │         DIAGNOSTIC FEEDBACK COMPILER         │
   │  Biểu thức nguyên vẹn của LLM  │       │ Tạo chỉ dẫn kỹ thuật định lượng (English)    │
   └────────────────────────────────┘       └───────────────────────┬──────────────────────┘
                                                                    │
                                                                    ▼ Quay lại LLM tái cấu trúc
                                            ┌──────────────────────────────────────────────┐
                                            │              LLM REFLECTION LOOP             │
                                            │ LLM tự sửa biểu thức dựa trên chẩn đoán      │
                                            └──────────────────────────────────────────────┘
```

### 4.3. Đặc Tả Chi Tiết Các Mẫu Phản Hồi Chẩn Đoán (Diagnostic Feedback Specifications)

Thay vì can thiệp ngầm, compiler sẽ từ chối candidate (`valid=False`) và trả về `error_details` chứa thông điệp chẩn đoán có cấu trúc:

#### 1. Chẩn Đoán Mẫu Số Không Được Bảo Vệ (`UNCONSTRAINED_DIVIDE`):
- **Phát hiện:** Biểu thức chứa `divide(x, y)` hoặc `x / y` mà mẫu số `y` chưa được chặn tiệm cận 0.
- **Hành vi cũ (Vi phạm):** Tự động bọc `add(abs(y), 0.0001)`.
- **Hành vi mới (Chuẩn mực):** Đánh dấu `valid=False` và gửi chẩn đoán:
  ```json
  {
    "rule_code": "SEMANTIC_UNCONSTRAINED_DENOMINATOR",
    "message": "Division operator detected with raw unconstrained denominator 'y'. On WorldQuant Brain, unconstrained denominators risk division-by-zero simulation crashes and heavy-tail weight concentration.",
    "remediation": "Rewrite the expression to safeguard the denominator. Options: (1) Add a bounded positive epsilon guard such as divide(x, add(abs(y), 0.001)), (2) Use rank/quantile normalization on denominator, or (3) Formulate an economic spread/difference instead of a raw ratio."
  }
  ```

#### 2. Chẩn Đoán Lỗi Arity Của Toán Tử (`scale`, `winsorize`):
- **Phát hiện:** LLM gọi `winsorize(x, 3)` hoặc `scale(x, 1)`.
- **Hành vi cũ (Vi phạm):** Âm thầm xóa tham số thứ hai.
- **Hành vi mới (Chuẩn mực):**
  ```json
  {
    "rule_code": "OPERATOR_ARITY_MISMATCH",
    "message": "Operator 'winsorize' on WorldQuant Brain Direct API strictly accepts exactly 1 positional argument: winsorize(x). Received 2 arguments.",
    "remediation": "Rewrite as winsorize(x) without secondary parameters. For custom percentile clipping, use clip(x, low, high) or quantile(x, bins)."
  }
  ```

#### 3. Chẩn Đoán Thất Bại Sub-Universe Sharpe hoặc Weight Concentration:
- **Phát hiện:** Candidate đạt Sharpe tổng thể tốt nhưng trượt `LOW_SUB_UNIVERSE_SHARPE` hoặc `CONCENTRATED_WEIGHT`.
- **Hành vi cũ (Vi phạm):** `SubUniverseStabilizer` tự tạo 5 template công thức cứng.
- **Hành vi mới (Chuẩn mực):** Bơm toàn bộ thông số định lượng vào `reflection_directives` của Alpha Refiner (theo chuẩn ADR-64), chỉ ra trường nào đang làm lệch tỷ trọng và yêu cầu LLM tự đề xuất cấu trúc phân tầng mới.

---

## 5. Kế Hoạch Khắc Phục Kỹ Thuật (Remediation Roadmap)

Dưới đây là kế hoạch hành động 4 giai đoạn nhằm tái lập 100% tính toàn vẹn của biểu thức và chuẩn hóa AST Compiler:

| Giai Đoạn | Mục Tiêu & Hành Động Kỹ Thuật | Tệp Mã Nguồn Tác Động | Tiêu Chí Kiểm Chứng |
|---|---|---|---|
| **Phase 1: Sửa False Positives & Negatives trong AST Compiler** | 1. Cho phép ma trận cộng/trừ hằng số vô hướng (`close - 10`, `volume - 1000`).<br>2. Cập nhật `bucket` trả về `output_unit = 'Group'` để `densify(bucket(...))` hợp lệ.<br>3. Mở rộng Regex Tokenizer hỗ trợ dấu nháy `"` và keyword boolean `false`/`True`.<br>4. Bắt lỗi chia cho 0 tĩnh trong hàm `divide(x, 0)`. | `src/brain_research/domain/alpha.py`<br>`src/brain_research/application/ast_validator.py` | Toàn bộ các ca kiểm thử trong Battery Test đạt kết quả chuẩn xác 100% so với sàn WQ Brain. |
| **Phase 2: Xóa Bỏ Arity Truncation Ngầm** | Gỡ bỏ khối mã `if token.value in {"scale", "winsorize"} and count > 1` tự xóa tham số; thay bằng việc ném lỗi arity rõ ràng kèm chỉ dẫn sửa đổi. | `src/brain_research/domain/alpha.py` | Kiểm tra unit test arity ném đúng `ARITY_MISMATCH` khi gọi `winsorize(x, 3)`. |
| **Phase 3: Chuyển Đổi Denominator Stabilization Sang Diagnostic Feedback** | 1. Ngừng gọi `stabilize_unstable_denominators` tại 7 vị trí trong `expression_nodes.py`, `generation.py`, `alpha_agent.py`.<br>2. Nếu phát hiện mẫu số thả rông, trả về `SEMANTIC_UNCONSTRAINED_DENOMINATOR` để LLM tự viết lại biểu thức.<br>3. Cập nhật các unit test kỳ vọng auto-stabilization chuyển sang kiểm tra diagnostic feedback. | `src/brain_research/graph/nodes/expression_nodes.py`<br>`src/brain_research/application/generation.py`<br>`src/brain_research/domain/transformations.py` | Không còn bất kỳ hàm nào tự động chèn chuỗi `max(abs(...))` vào candidate.expression. |
| **Phase 4: Xóa Bỏ Hoàn Toàn SubUniverseStabilizer Templates** | Xóa bỏ 5 mẫu công thức tĩnh trong `SubUniverseStabilizer`, chuyển hoàn toàn luồng xử lý sub-universe sang Pure-LLM Alpha Refiner. | `src/brain_research/domain/transformations.py`<br>`src/brain_research/agents/evaluation_agent.py`<br>`src/brain_research/application/evaluator.py` | Hệ thống không sinh ra bất kỳ công thức hardcode template nào trong suốt quá trình chạy tự hành. |

---

## 6. Kết Luận (Conclusion)

Báo cáo thẩm định này khẳng định rằng để đạt được sự xuất sắc trong nghiên cứu Alpha định lượng tự hành trên WorldQuant Brain:
1. **Trình biên dịch AST phải là một trọng tài công minh, chuẩn xác:** Loại bỏ hoàn toàn các quy tắc kiểm tra thứ nguyên giả tạo (chặn nhầm `close - 10`, `densify(bucket(...))`), đồng thời bịt kín các kẽ hở cú pháp (`divide(x, 0)`).
2. **LLM phải nắm 100% quyền quyết định biểu thức:** Hệ thống phần mềm tuyệt đối không được tự ý can thiệp, biến đổi, bọc mẫu số hay chắp vá template sau lưng mô hình. Mọi yêu cầu điều chỉnh kỹ thuật phải được truyền đạt qua lăng kính **Phản Hồi Chẩn Đoán Khách Quan (Objective Diagnostic Feedback)** để LLM tự rèn giũa và nâng cao chất lượng công thức Alpha.
