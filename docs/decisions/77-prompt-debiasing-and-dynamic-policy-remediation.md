# Quyết định Kiến trúc 77: Khử Thiên Kiến Tham Số Cứng và Hoàn Thiện Tiêm Động Policy trong Toàn Bộ Prompt LLM

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-22  
**Tác giả / Agent:** Subagent 2 (LLM Prompt & Nodes Auditor)  
**Mục tiêu:** Khắc phục triệt để các vi phạm quy chuẩn `LLM_PROMPT_RULES.md` được phát hiện trong đợt kiểm toán hệ thống: loại bỏ tham số cứng (5-15 day lookback, fitness 1.0) trong `generation.py`, xóa bỏ tiêm trực tiếp `formula_patterns` thô từ bài báo trong `context_compiler.py`, động hóa ngưỡng phân loại Alpha tầng cao trong `alpha_agent.py` từ `EvaluationPolicy`.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/decisions/29-prompt-debiasing-and-english-standardization.md`
- `docs/decisions/38-pure-english-prompt-debiasing-and-creative-exploration.md`
**Phạm vi tác động:** `src/brain_research/application/generation.py`, `src/brain_research/application/context_compiler.py`, `src/brain_research/agents/alpha_agent.py`, `src/brain_research/application/dynamic_diagnostic.py`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong đợt kiểm toán mã nguồn và phân tích trace `worldquant:autonomous_run: b427fbba0a62cd53c272fd46ed39ac66`, hệ thống phát hiện 3 điểm rò rỉ thiên kiến và cứng nhắc trong prompt LLM:

1. **Chỉ định tham số cứng (Prescriptive Parameterization & Magic Numbers):**
   Trong `src/brain_research/application/generation.py` (dòng 2234, 2805), chuỗi prompt chứa chỉ thị áp dụng cửa sổ tham số cứng: `(5 to 15 day lookback)` và mục tiêu `Fitness above 1.0`. Điều này vi phạm trực tiếp Quy tắc 2 (Prescriptive Remediation) và Quy tắc 4 (Magic Numbers) trong `LLM_PROMPT_RULES.md`, khiến LLM bị gò bó vào khoảng lookback ngắn ngày ngay cả khi nghiên cứu các hiện tượng kinh tế trung và dài hạn (fundamental drift).
2. **Tiêm trực tiếp công thức thô từ bài báo (Raw Formula Injection):**
   Trong `src/brain_research/application/context_compiler.py` (dòng 219-275: `extract_academic_math_context`), hệ thống vẫn trích xuất danh sách `formula_patterns` thô và đưa vào prompt dưới tiêu đề `ACADEMIC QUANTITATIVE MECHANISMS & OPERATOR PATTERNS`. Việc này gây hiệu ứng "Pink Elephant bias", khiến LLM sao chép hoặc biến thể cục bộ quanh công thức mẫu thay vì tự tổng hợp biểu thức toán học từ trực giác kinh tế.
3. **Hardcode ngưỡng phân loại Alpha tầng cao trong Agent:**
   Trong `src/brain_research/agents/alpha_agent.py` (dòng 827-830), logic phân loại `is_elite_alpha` và `is_promising_alpha` sử dụng các hằng số tĩnh `1.25`, `0.80`, `0.40` thay vì đọc từ thực thể `EvaluationPolicy` đang kích hoạt.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Động hóa Hướng dẫn Dynamic Smoothing trong `generation.py`
- Bãi bỏ hoàn toàn các chuỗi chỉ định cửa sổ lookback cứng `5 to 15 day lookback` và giá trị `Fitness above 1.0`.
- Thay thế bằng hướng dẫn tổng quát, yêu cầu mô hình cân chỉnh cửa sổ làm mượt theo chu kỳ nắm giữ của giả thuyết kinh tế (economic holding horizon) và đạt ngưỡng `policy.min_fitness` động.

### 2.2. Khử Formula Injection trong `context_compiler.py`
- Thay đổi hàm `extract_academic_math_context`: Chuyển đổi từ việc trích xuất `formula_patterns` thô sang việc trích xuất các cơ chế kinh tế định tính (economic mechanisms, market conditioning, economic intuition).
- Loại bỏ hoàn toàn các chuỗi biểu thức FASTEXPR thô khỏi prompt evidence để bảo vệ tính tự do khám phá và de-biasing của LLM.

### 2.3. Động hóa Ngưỡng Phân loại trong `alpha_agent.py`
- Đọc `min_sharpe` và `min_fitness` trực tiếp từ `policy` (với fallback an toàn).
- Thiết lập tỷ lệ phần trăm động dựa trên yêu cầu của sàn (ví dụ `is_promising_alpha` yêu cầu Sharpe >= 65% của `policy.min_sharpe`).

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:** Khôi phục 100% tính tuân thủ `LLM_PROMPT_RULES.md`, giảm thiểu nguy cơ lặp lại công thức mẫu từ bài báo, cho phép mô hình tự do điều chỉnh lookback phù hợp với từng nhóm dữ liệu và từng chiến lược (từ intraday tới quarterly).
- **Rủi ro kiểm soát:** Các bài unit test kiểm tra prompt cần được cập nhật để phù hợp với mẫu prompt động mới mà không làm suy giảm chất lượng sinh Alpha.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Unit Tests Passing:** Toàn bộ test suite unit test `uv run pytest tests/unit -m "not slow" -q` vượt qua 100%.
2. **Zero Magic Numbers in Prompts:** Kiểm tra bằng regex xác nhận không còn `5 to 15 day` hay `Fitness above 1.0` tĩnh trong prompt template.
3. **Zero Formula Injection:** Kiểm tra `extract_academic_math_context` không đưa chuỗi công thức thô vào prompt.
4. **Static Type & Lint Check:** `uv run ruff check src tests` và `uv run python -m compileall -q src tests` đạt 0 lỗi.
