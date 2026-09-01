# Kế Hoạch Triển Khai: Nâng Cấp Tự Học Giải Quyết Tương Quan (Self-Correlation Feedback & AST Decorrelation Engine)

**PRD tham chiếu:** [`docs/prds/worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md)  
**Tài liệu liên quan:** [`docs/specs/worldquant-brain-self-improving-decorrelation-spec.md`](../specs/worldquant-brain-self-improving-decorrelation-spec.md), [`docs/plans/worldquant-brain-self-improving-alpha-generation.md`](worldquant-brain-self-improving-alpha-generation.md)  
**Trạng thái:** PROPOSED / READY_FOR_IMPLEMENTATION  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-08-31  
**Tác giả:** DeepSeek Harness / Codex  
**Change log:** 2026-08-31 — Khởi tạo bản thiết kế kế hoạch tự cải thiện nâng cao xử lý SELF_CORRELATION dựa trên thực nghiệm submit thành công 3 Alpha OS (#11, #12, #13).

---

## 1. Mục Tiêu & Bối Cảnh (Objective & Context)

### Bối cảnh (Context)
Trong đợt tự động hóa vừa qua, hệ thống đã nộp thành công 3 Alpha mới sang giai đoạn Out-of-Sample (OS) với Sharpe cao (1.27 - 2.16). Tuy nhiên, rào cản lớn nhất gây ra nhiều vụ từ chối 403 Forbidden nhất trên máy chủ WorldQuant BRAIN chính là kiểm tra **`SELF_CORRELATION`** (tương quan giữa Alpha mới và portfolio OS hiện tại phải <= 0.70).

### Điểm nghẽn hiện tại (Current Bottlenecks)
1. **Thiếu bộ bóc tách log lỗi tương quan (Unparsed Self-Correlation Response)**: Response 403 Forbidden của WQ chứa thông tin rất giàu giá trị trong trường `selfCorrelated.records` (mã Alpha OS bị trùng và hệ số tương quan cụ thể, ví dụ `P07K2WdL: 0.743`), nhưng hệ thống chưa tự động lưu vết và phân tích các trường dữ liệu gây trùng (ví dụ: việc lặp lại mẫu số vốn hóa `/ cap`).
2. **Thiếu cơ chế Đột biến đổi Mẫu số & Cấu trúc (AST Decorrelation Mutator)**: Bộ đột biến hiện tại chủ yếu bọc các hàm mượt thời gian (`ts_decay_linear`) hoặc phân nhóm ngành (`group_rank`), chưa tự động hoán đổi họ biến tài chính (Financial Ratio Families: `/ cap` -> `/ equity`, `/ assets`, `/ liabilities`) hoặc chuyển đổi toán tử tích hợp (`multiply` -> `add`).
3. **Chưa có Tiền kiểm Tương quan Cục bộ (Local Pre-flight Correlation Proxy)**: Hệ thống phải gửi request `submit` thật lên WQ rồi đợi 30 giây mới phát hiện bị từ chối do tương quan, làm lãng phí thời gian và hạn ngạch (quota).

---

## 2. Phạm Vi & Kiến Trúc Kỹ Thuật (Scope & Architecture)

### 2.1. Phân tách Module Cần Nâng Cấp

```
[ WQ Submit Response (403) ]
           │
           ▼
┌───────────────────────────────┐
│ 1. CorrelationFeedbackParser  │ ──► Trích xuất Toxic Features (/cap) & OS Alphas
└──────────────┬────────────────┘
               │
               ▼
┌───────────────────────────────┐
│ 2. Experiment Ledger / DB     │ ──► Persistence thông tin Toxic Patterns
└──────────────┬────────────────┘
               │
               ▼
┌───────────────────────────────┐     ┌────────────────────────────────┐
│ 3. AST Decorrelation Mutator │ ◄─── │ Dynamic Prompting & Negative   │
└──────────────┬────────────────┘     │ Constraints cho Alpha Agent    │
               │                      └────────────────────────────────┘
               ▼
┌───────────────────────────────┐
│ 4. Local Correlation Proxy    │ ──► Kiểm tra PnL Pearson Correlation trước khi Submit
└───────────────────────────────┘
```

---

## 3. Các Bước Thực Hiện Chi Tiết (Step-by-Step Implementation Tasks)

### Task 1: Nâng cấp `CorrelationFeedbackParser` & Persistence
- **Mục tiêu**: Trích xuất chi tiết lý do từ chối tương quan từ response của WQ API.
- **Tệp chỉnh sửa**:
  - `src/brain_research/adapters/direct_api.py`
  - `src/brain_research/domain/models.py`
  - `src/brain_research/persistence/`
- **Chi tiết**:
  - Khi API submit trả về `status_code == 403`, parse JSON trích xuất `is.checks` lọc ra check `SELF_CORRELATION` và danh sách `selfCorrelated.records`.
  - Ghi nhận cặp `(alpha_id_gửi, target_os_alpha_id, correlation_value)`.
  - Phân tích cú pháp biểu thức để phát hiện biến/mẫu số dùng chung (ví dụ `/ cap`) và đánh dấu vào thuộc tính `toxic_features` của `Evaluation`.

### Task 2: Cập nhật Dynamic Prompting với Quy Tắc Cấm (Negative Constraints)
- **Mục tiêu**: Đưa thông tin bài học tương quan vào Prompt cho Alpha Agent / LLM.
- **Tệp chỉnh sửa**:
  - `src/brain_research/application/generation.py`
  - `src/brain_research/agents/alpha_agent.py`
- **Chi tiết**:
  - Bổ sung `negative_constraints` vào prompt nếu các thử nghiệm gần đây thất bại do `SELF_CORRELATION`.
  - Ví dụ prompt bổ sung:
    ```text
    CRITICAL CONSTRAINT: Do NOT divide fundamental features by market cap ('cap'). 
    Using 'cap' as denominator correlates strongly (>0.70) with active OS portfolio alphas (e.g. P07K2WdL).
    MUST use 'equity', 'assets', or 'liabilities' as fundamental scaling denominators instead.
    MUST consider additive combination 'add(group_rank(...), group_rank(...))' instead of purely multiplicative 'multiply(...)'.
    ```

### Task 3: Phát triển Bộ Đột Biến AST Decorrelation Mutator
- **Mục tiêu**: Tự động đột biến biểu thức Alpha bị nghẽn tương quan bằng cách hoán đổi mẫu số và toán tử.
- **Tệp chỉnh sửa**:
  - `src/brain_research/agents/alpha_agent.py`
- **Chi tiết**:
  - Thêm phương thức `mutate_decorrelate(expression: str) -> List[str]`:
    1. **Denominator Swapping**: Thay thế chuỗi/AST node `divide(X, cap)` -> `divide(X, equity)`, `divide(X, assets)`, `divide(X, liabilities)`.
    2. **Operator Swapping**: Thay thế `multiply(A, B)` -> `add(group_rank(A, industry), group_rank(B, industry))`.
    3. **Window Rescaling**: Thay đổi tham số cửa sổ `ts_std_dev(returns, 20)` -> `15` hoặc `25`, `ts_rank(volume, 5)` -> `20` hoặc `30`.

### Task 4: Bộ Lọc Tiền Kiểm Tương Quan Cục Bộ (Local Pre-flight Correlation Proxy)
- **Mục tiêu**: Tính tương quan chuỗi PnL lịch sử trước khi nộp WQ Submit.
- **Tệp chỉnh sửa**:
  - `src/brain_research/application/evaluator.py`
- **Chi tiết**:
  - Đọc dữ liệu PnL series của các Alpha đã ở stage OS trong tài khoản.
  - Khi một mô phỏng hoàn tất, tính hệ số tương quan Pearson giữa chuỗi PnL mô phỏng và chuỗi PnL OS.
  - Nếu `max_correlation > 0.68`: Đánh dấu `SELF_CORRELATION` = `FAIL` cục bộ và tự động kích hoạt `mutate_decorrelate` mà không thực hiện gọi API `/submit`.

---

## 4. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **Unit & Integration Tests**:
   - Viết unit tests cho `CorrelationFeedbackParser` kiểm tra việc parse chuẩn response 403 WQ.
   - Viết unit tests cho `ASTDecorrelator` kiểm tra việc thay thế mẫu số `/ cap` thành `/ equity` và toán tử `multiply` thành `add`.
   - Tất cả các test suite chạy qua `uv run pytest -q` phải pass 100%.

2. **Type Safety & Linting**:
   - `uv run mypy src/brain_research` đạt 0 lỗi.
   - `uv run ruff check src tests main.py` đạt 0 lỗi.

3. **Chỉ số Hiệu năng Autonomous (Performance Criteria)**:
   - Tỷ lệ bị từ chối 403 do `SELF_CORRELATION` trên WQ giảm ít nhất **70%**.
   - Tốc độ phát hiện tương quan nhanh gấp **10x** nhờ bộ lọc Pre-flight Proxy cục bộ.

---

## 5. Lệnh Kiểm Tra & Verification Commands

```bash
# 1. Sync venv & dependencies
uv sync --frozen --extra dev

# 2. Run unit tests
uv run pytest tests/unit/test_alpha_pipeline.py -q
uv run pytest tests/unit/test_self_correlation_decorrelation.py -q

# 3. Code formatting & typing
uv run mypy src/brain_research
uv run ruff check src tests main.py

# 4. Compile syntax check
uv run python -m compileall -q src tests main.py
```