# Đặc tả kỹ thuật — Cơ chế Lọc Trực Giao Danh Mục Động (Orthogonal Portfolio Selection)

**Trạng thái:** DRAFT  
**Ngày cập nhật:** 2026-09-05  
**Mục tiêu:** Xây dựng cơ chế lọc và sàng lọc trực giao đa tầng (Two-stage Generation & Selection, Local PnL Correlation Screening) mà KHÔNG hardcode các câu lệnh cấm tiêu cực vào Prompt, tránh tạo bias mới khi nâng cấp tài khoản hoặc thay đổi thị trường.  
**Nguồn tham chiếu:** `src/brain_research/application/exploration.py`; `src/brain_research/application/evaluator.py`; `src/brain_research/graph/autonomous.py`; Báo cáo kiểm định 31 OS alphas.  
**Assumption:** Danh mục OS hiện có được lưu trong database (`submission_operations` / `submissions`), có thể truy xuất danh sách biểu thức và chuỗi PnL lịch sử.  
**Câu hỏi mở:** Ngưỡng tương quan PnL cục bộ tối ưu nên là 0.65 hay 0.68 để cân bằng giữa việc lọc nhiễu và tránh loại bỏ nhầm candidate tốt.  
**Người/agent tạo:** DeepSeek Harness Supervisor  
**Change log:** 2026-09-05 — Khởi tạo đặc tả kỹ thuật lọc trực giao danh mục động.

---

## 1. Vấn đề và Triết lý Thiết kế

### 1.1. Tại sao không cấm trực tiếp trong Prompt?
* Nếu inject các câu cấm như *"DO NOT use (open - close)"*, *"DO NOT use sales/equity"*, prompt sẽ bị **Negative Hardcoded Bias**.
* Khi tài khoản được nâng cấp (ví dụ lên Consultant) hoặc mở rộng sang Region mới (chưa có alpha OS nào), các câu cấm này sẽ cản trở hệ thống khai thác các mẫu hình kinh điển vốn rất hiệu quả ở thị trường mới.
* Mô hình ngôn ngữ cần được tự do suy luận kinh tế dựa trên giả thuyết và dữ liệu, không nên bị trói buộc bởi các lệnh cấm cố định.

### 1.2. Triết lý Hai tầng (Two-Stage Architecture)
* **Stage 1 (Generation)**: LLM sinh candidate tự do dựa trên Research Hypothesis và Catalog hiện hành. Có thể cung cấp thông tin bối cảnh khách quan về "khoảng trống danh mục" (Portfolio Gap Context) nhưng không dùng mệnh lệnh cấm.
* **Stage 2 (Selection & Screening)**: Tầng hạ nguồn (Downstream Filtering) đảm nhiệm việc đo lường độ trực giao cấu trúc (AST/Feature Distance) và độ tương quan PnL thực tế trước khi gửi lên nền tảng WQB.

---

## 2. Các Thành phần Kỹ thuật

### 2.1. Dynamic Contextual Portfolio Gap Guidance (Không dùng mệnh lệnh cấm)
Thay vì cấm đoán, hệ thống tự động tóm tắt phân bổ họ tín hiệu trong danh mục OS hiện có và chuyển thành bối cảnh danh mục động (Dynamic Portfolio State):
> *"Current portfolio density: High concentration in price reversal (80%) and balance-sheet solvency ratios (70%). The portfolio objective prioritizes incremental diversification into unexplored dimensions: analyst earnings revisions, volume distribution skewness, or capital deployment efficiency."*
Khi danh mục trống hoặc ở region mới, đoạn mô tả này tự động điều chỉnh tương ứng.

### 2.2. Portfolio Structural Distance & Pareto Selection
Tại hàm chọn candidate (`select_cost_aware_candidates` trong `exploration.py`):
* Tính chỉ số **Portfolio Distance**:
  $$	ext{Distance}(c, 	ext{Portfolio}) = 1.0 - max_{p in 	ext{OS}} 	ext{AST_Similarity}(c, p)$$
* Trong đó `AST_Similarity` dựa trên cây cú pháp chuẩn hóa (Normalized AST Token / Operator-Operand graph overlap).
* **Pareto Selection**: Chọn các candidate nằm trên biên Pareto giữa:
  1. `Quality / Confidence Score` (chất lượng tín hiệu kỳ vọng).
  2. `Portfolio Distance` (độ trực giao với danh mục hiện hữu).
* Các candidate có `AST_Similarity > 0.80` với bất kỳ alpha OS nào sẽ bị loại ngay từ vòng chọn, không đưa vào mô phỏng.

### 2.3. Local PnL Correlation Screening (`LocalCorrelationProxy`)
* Mô-đun `LocalCorrelationProxy` trong `evaluator.py` nạp chuỗi PnL In-Sample của các alpha OS đã lưu trong database.
* Sau khi candidate hoàn thành mô phỏng In-Sample và đạt các tiêu chí cơ bản (Sharpe $ge 1.25$, Fitness $ge 1.0$):
  * Trích xuất chuỗi PnL theo ngày của candidate từ kết quả mô phỏng.
  * Tính hệ số tương quan Pearson $ho$ với từng chuỗi PnL của các alpha OS.
* **Quy tắc cổng chặn Submission (`submit_preflight`)**:
  * Nếu $max(ho) ge 0.68$: Gắn cờ `REJECTED_LOCAL_CORRELATION`, ghi nhận chi tiết alpha tương quan vào nhật ký và từ chối submit.
  * Nếu $max(ho) < 0.68$: Cho phép chuyển sang tiến trình submit thực sự lên WQB.

---

## 3. Hợp đồng Giao diện (Contract)

```python
class PortfolioOrthogonalityFilter:
    """Evaluates candidates against existing OS portfolio without prompt-level bans."""

    def filter_structural_duplicates(
        self,
        candidates: list[AlphaCandidate],
        os_expressions: list[str],
        max_similarity_threshold: float = 0.80,
    ) -> list[AlphaCandidate]:
        """Drop candidates whose AST/feature structure is too close to any OS alpha."""

    def verify_pnl_correlation(
        self,
        candidate_pnl: list[float],
        os_pnl_matrix: dict[str, list[float]],
        max_correlation_threshold: float = 0.68,
    ) -> tuple[bool, float, str | None]:
        """Return (passed, max_correlation, correlated_alpha_id)."""
```

---

## 4. Tiêu chí Chấp nhận (Acceptance Criteria) & Kiểm thử
1. **No Negative Bans in Prompt**: Prompt text không chứa bất kỳ từ khóa cấm nào dạng `DO NOT`, `NEVER USE`, `FORBIDDEN` nhắm vào các trường hoặc toán tử hợp lệ của catalog.
2. **Structural Deduplication**: Candidate có cấu trúc giống > 80% với một alpha OS bị loại bỏ ở tầng selection cục bộ.
3. **PnL Pre-screening Guard**: Candidate có tương quan PnL $ge 0.68$ với alpha OS bị chặn trước khi gọi WQB submit API, bảo vệ quota submit.
4. **Dynamic State Adaptability**: Khi danh mục OS rỗng (hoặc chưa có alpha nào trong vùng tương ứng), bộ lọc cho phép mọi candidate hợp lệ đi qua.
