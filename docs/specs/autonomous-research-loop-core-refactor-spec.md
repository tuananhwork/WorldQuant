# Thiết kế Kỹ thuật: Tái cấu trúc Vòng lặp Nghiên cứu Alpha Tự động (Autonomous Research Loop Core Refactor)

- **Trạng thái**: In Progress
- **Ngày cập nhật**: 2026-09-08
- **Tác giả / Agent**: Lead Architecture Agent
- **Mục tiêu**: Giải quyết triệt để 3 khoảng trống (gaps) được phát hiện trong trace `d963982a8ae4acb50a581b6fedfba1f2`:
  1. Loại bỏ hiện tượng "Data Proxy Mismatch" bằng cơ chế **Data-Grounded Hypothesis Generation** và **Semantic Compatibility Gate** (không hardcode, không bias, thuần dynamic catalog).
  2. Khép kín vòng phản hồi (**Closed Feedback Loop**) từ `SynthesisReflection` (`next_actions`, `diagnostic_culprit`) sang `PlannerAgent` và `ExpressionAgent`.
  3. Bọc ràng buộc cấu trúc (**Structural Bounding & Validation**) ngăn chặn hiện tượng bùng nổ thẻ nhãn (**Tag Bloating**) trong `SynthesisReflection`.

---

## 1. Bối cảnh & Phân tích Nguyên nhân Gốc rễ từ Trace Audit

Trong trace `worldquant:autonomous_run: d963982a8ae4acb50a581b6fedfba1f2`:
1. **Gap 1 (Proxy Mismatch)**:
   - Khi chuyển sang chủ đề *Short Interest / Borrow Fee*, Catalog thực tế chỉ có các trường nợ doanh nghiệp (`debt_effective_interest_rate_pct`, `interest_expense`).
   - Catalog Resolver dùng tìm kiếm từ khóa/BM25 đã gán các trường nợ cho giả thuyết bán khống.
   - LLM sinh biểu thức bị ép vào danh mục trường này, dẫn đến việc dùng lãi suất nợ doanh nghiệp để dự báo short squeeze 15 ngày, gây thất bại toàn diện.
   - Khi LLM phản tư phát hiện ra proxy mismatch, các vòng sau hệ thống vẫn tiếp tục nạp lại chính các trường nợ doanh nghiệp đó!
2. **Gap 2 (Disconnected Feedback Loop)**:
   - LLM ở bước `SynthesisReflection` đưa ra các `next_actions` và `diagnostic_culprit` rất chính xác (như: thay phép chia luỹ thừa bằng `subtract`, áp dụng `winsorize` để chống nổ trọng số).
   - Tuy nhiên, `PlannerAgent` và `ExpressionAgent` không nhận được các chỉ dẫn cấu trúc này trong prompt hay state kế tiếp, khiến hệ thống lặp lại đột biến mù quáng.
3. **Gap 3 (Tag Bloating)**:
   - Model `SynthesisReflection` có trường `tags: list[str]` không có ràng buộc `max_length` hay validator giới hạn số lượng.
   - LLM ở Step 6 đã rơi vào bẫy token enumeration runaway, sinh ra 99 tags, gây phình to cơ sở dữ liệu, ô nhiễm RAG memory và tăng latency lên gấp 3 lần.

---

## 2. Thiết kế Kỹ thuật Chi tiết (Detailed Technical Specifications)

### 2.1. Gap 1: Data-Grounded Hypothesis Generation & Semantic Compatibility Gate

- **Mục tiêu**: Tuyệt đối không hardcode tên theme hoặc tên field. Xây dựng 2 cơ chế trừu tượng:
  1. **Dynamic Catalog Grounding trong Hypothesis Formulation**:
     - Khi gọi `_hypothesis_agent` (cả lần đầu và pivot), trích xuất tóm tắt trừu tượng các Category và Data Domains hiện diện trong `catalog` (ví dụ: `ANALYST_ESTIMATES (3 fields)`, `FUNDAMENTAL_BASIC (12 fields)`, `PRICE_VOLUME (8 fields)`).
     - Bơm vào System/User prompt phần `AVAILABLE CATALOG CAPABILITIES SUMMARY`, yêu cầu mô hình neo (ground) giả thuyết vào các nhóm dữ liệu có mật độ trường khả dụng, không đặt giả thuyết vào các miền dữ liệu hoàn toàn vắng bóng.
  2. **Semantic Compatibility Gate**:
     - Trong `retrieve_semantic_fields` (`src/brain_research/application/context_compiler.py`) hoặc sau khi truy xuất field:
     - Tính toán điểm tương thích ngữ nghĩa (`semantic_compatibility_score`) giữa tập hợp khái niệm mục tiêu (`target_field_keywords`, `target_proxies`, `hypothesis`) và mô tả/danh mục của các trường được chọn.
     - Nếu điểm tương thích hoặc độ phủ từ khóa mục tiêu dưới ngưỡng tối thiểu ($T < 0.2$), hệ thống đánh dấu trạng thái `UNSUPPORTED_DATA_DOMAIN` hoặc hạ cờ tương thích.
     - Tại `_hypothesis_agent` (khi pivot hoặc retry), nếu gặp phản hồi `UNSUPPORTED_DATA_DOMAIN`, hệ thống tự động đổi hướng sang các chủ đề/miền dữ liệu có độ sẵn sàng cao trong catalog.

### 2.2. Gap 2: Khép kín Vòng lặp Phản hồi (Closed Feedback Loop)

- **Mục tiêu**: Biến tri thức từ `SynthesisReflection` thành chỉ thị thực thi cho `Planner` và `ExpressionAgent`.
- **Cơ chế thực thi**:
  1. **Lưu trữ Reflection Directives trong GraphState**:
     - Bổ sung trường `reflection_directives: list[str]` và `diagnostic_culprits: list[str]` vào `GraphStateModel` (hoặc trích xuất từ `current.findings` mới nhất).
     - Khi node `_analyze` hoàn thành, lấy `reflection.next_actions` và `diag_report.fault_culprit` đưa vào state.
  2. **Tích hợp vào Planner**:
     - `ExperimentPlanner.plan_next_experiment` đọc các `next_actions` để ưu tiên các loại thử nghiệm phù hợp (ví dụ: nếu có chỉ thị về scale/winsorize thì ưu tiên `NEUTRALIZATION` hoặc `TRANSFORMATION` thay vì lặp lại toán tử cũ).
  3. **Tích hợp vào Prompt của ExpressionAgent**:
     - Trong `src/brain_research/application/generation.py`, thêm một section trong prompt tạo Alpha:
       ```text
       STRUCTURAL REMEDIATION DIRECTIVES FROM PRIOR EXPERIMENTS:
       - Actionable Insights: [danh sách next_actions từ reflection gần nhất]
       - Diagnostic Culprits to Avoid/Mitigate: [danh sách diagnostic_culprits]
       ```
     - Mô hình buộc phải điều chỉnh cấu trúc toán học theo chỉ dẫn này (ví dụ: bọc winsorize cho mẫu số hoặc chuyển sang vi phân thay vì luỹ thừa dấu).

### 2.3. Gap 3: Bọc ràng buộc Cấu trúc chống Tag Bloating

- **Mục tiêu**: Giới hạn triệt để số lượng tags, chuẩn hoá chữ thường, khử trùng lặp và chặn token runaway.
- **Cơ chế thực thi**:
  1. **Schema & Validator trong `SynthesisReflection`**:
     - Trong `src/brain_research/application/analysis.py`:
       - Đặt `tags: list[str] = Field(default_factory=list, max_length=8)`.
       - Thêm `@field_validator("tags")` (hoặc model validator):
         - Làm sạch từng tag: strip whitespace, lowercase, loại bỏ ký tự đặc biệt thừa.
         - Loại bỏ trùng lặp (giữ thứ tự).
         - Giới hạn tối đa 6 phần tử (`tags[:6]`).
  2. **Prompt Instruction Guard**:
     - Cập nhật prompt trong `_build_reflection_prompt`:
       `"tags": ["concise_tag_1", "concise_tag_2"] (Maximum 3 to 6 concise lowercase semantic tags. NEVER enumerate generic keywords or exceed 6 items).`

---

## 3. Tiêu chí Chấp nhận (Acceptance Criteria)

1. **Kiểm tra Tĩnh & Unit Test**:
   - `uv run ruff check src tests main.py` không phát sinh lỗi.
   - `uv run mypy src/brain_research main.py` pass nghiêm ngặt.
   - `uv run pytest tests/unit/ -m "not slow" -q` pass 100%.
   - Bổ sung unit test kiểm chứng:
     - `SynthesisReflection` chặn tag > 6 phần tử.
     - `_expression_agent` và `generation.py` nhận đúng `reflection_directives`.
     - `retrieve_semantic_fields` / `catalog_grounding` có tính toán điểm tương thích ngữ nghĩa và cảnh báo nếu data domain không hỗ trợ.
2. **Kiểm chứng Vận hành Thực tế (Real Autonomous Run)**:
   - Khởi chạy một phiên chạy thực tế bằng `main.py`.
   - Để hệ thống chạy ít nhất 15-20 phút tương tác với WorldQuant Brain Direct API.
   - Trích xuất trace Langfuse mới:
     - Xác nhận không còn hiện tượng tag bloating (số tags $le 6$).
     - Xác nhận các bước sinh biểu thức nhận được `remediation directives` từ bước phản tư trước đó.
     - Xác nhận các giả thuyết sinh ra được neo trên catalog capabilities và không bị ép dùng proxy sai lệch.

---

## 4. Kế hoạch Phân công Subagents

- **Subagent 1**: Xử lý Gap 1 (Catalog Grounding & Semantic Compatibility Gate) trong `autonomous.py` và `context_compiler.py`.
- **Subagent 2**: Xử lý Gap 2 (Closed Feedback Loop) trong `autonomous.py`, `generation.py`, `planner.py`, `state.py`.
- **Subagent 3**: Xử lý Gap 3 (Anti-Tag Bloating) trong `analysis.py`, prompt và schema validation.
- **Subagent QC**: Chạy lint, typecheck, unit test và chuẩn bị script theo dõi real run.
---

## 5. Cập nhật Refinement & Đánh giá Live Trace

### 5.1 Gap 1 Refinement: Siết chặt Gate Lọc Proxy
- **Vấn đề phát hiện từ trace thực tế 79351292bdb59171e2ebbbdf33bf3692**: Khi giả thuyết định nghĩa target_keywords đặc thù (như borrow fee, loan utilization) nhưng catalog hoàn toàn không có trường tương ứng (matched_proxies = []), sự hiện diện của category chung (như PRICE_VOLUME) vẫn kéo compatibility_score lên ~0.18 (> ngưỡng cũ 0.15), dẫn tới is_supported = True.
- **Giải pháp**: Trong compute_semantic_compatibility, nếu target_keywords được khai báo và len(matched_proxies) == 0, bắt buộc đặt is_supported = False bất kể category overlap có điểm số ra sao; nâng ngưỡng điểm tương thích tối thiểu lên 0.20.
- **Unit test xác minh**: test_semantic_compatibility_unsupported_when_zero_matched_proxies_despite_category_overlap trong tests/unit/test_semantic_compatibility_gate.py.

### 5.2 Kết quả Đánh giá Trace Live sau Refactor
- **Trace đối chứng worldquant:autonomous_run: f37bc135bc012d91f073f7359a881760**:
  - **Gap 1**: 100% LLM batch generations ghi nhận telemetry compatibility_score, is_supported, matched_proxies.
  - **Gap 2**: Chỉ thị khắc phục STRUCTURAL REMEDIATION DIRECTIVES được inject chuẩn xác vào các prompt sinh alpha sau reflection.
  - **Gap 3**: 8 lượt gọi SynthesisReflection liên tiếp đều giữ số lượng tags <= 6, độ trễ giảm từ 26.8s xuống ~5s.
- **Trace worldquant:autonomous_run: 79351292bdb59171e2ebbbdf33bf3692**:
  - Phát hiện thêm vấn đề ngoại vi: PlannerConfig tự ý xoay vòng sang region = "EUR" dẫn tới WQ Brain API trả về lỗi HTTP 400 và làm ngắt sớm pipeline trước node evaluate.

