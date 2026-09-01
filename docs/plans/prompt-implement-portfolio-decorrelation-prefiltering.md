# Kế Hoạch & Instruction Prompt: Tối Ưu Tốc Độ Tính Tương Quan Portfolio & AST Pre-filtering

**PRD/Spec tham chiếu:** [`docs/prds/worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md), [`docs/specs/worldquant-brain-submission-enhancements-spec.md`](../specs/worldquant-brain-submission-enhancements-spec.md)  
**Trạng thái:** READY_FOR_IMPLEMENTATION  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-08-27  
**Mục tiêu:** Tối ưu hóa hiệu năng bài toán tính tương quan danh mục từ O(N^2) xuống O(N) bằng cách kết hợp lọc sơ bộ theo đặc trưng AST (AST Pre-filtering) trước khi tính ma trận tương quan chuỗi thời gian thực.  
**Assumptions:** Các Alpha có cấu trúc AST khác biệt lớn sẽ có xác suất tương quan thấp; chuỗi return của Alpha đã nộp được lưu sẵn trong DB hoặc memory store.  
**Câu hỏi mở:** Ngưỡng tương quan tối đa cho phép (Correlation Threshold) nên đặt là 0.70 hay 0.50 đối với tập WorldQuant Submit?  
**Tác giả:** AI Assistant  
**Change log:** 2026-08-27 — Khởi tạo Prompt hướng dẫn agent triển khai Decorrelation Pre-filtering.

---

## 📌 Prompt Dành Cho Agent Lập Trình (Copy nguyên văn phần dưới đây cho Agent tiếp theo)

```markdown
Bạn là một Agent lập trình Python chuyên nghiệp. Hãy tối ưu hóa mô-đun quản lý Tương quan Portfolio (Portfolio Decorrelation Engine) theo các yêu cầu chi tiết dưới đây:

### 1. Phạm vi & Tệp Cần Thay Đổi
- `src/brain_research/application/portfolio.py`
- `src/brain_research/domain/portfolio.py`
- `src/brain_research/domain/models.py`
- `tests/unit/test_portfolio_decorrelation_prefilter.py` (Tạo mới)

### 2. Yêu cầu Chi tiết
1. **Phát triển Tần Lọc AST Pre-filtering (`domain/portfolio.py`):**
   - Định nghĩa hàm `compute_ast_similarity(expr1: str, expr2: str) -> float` dựa trên độ tương đồng giữa 2 cây cú pháp AST (Node Tree Matching / Jaccard similarity trên tập toán tử & operand).
   - Trong `PortfolioManager.is_decorrelated(candidate, portfolio)`:
     - **Bước 1 (Fast Pass):** So sánh `ast_similarity` của candidate với toàn bộ Alpha trong Portfolio. Nếu `ast_similarity > 0.85`, loại ngay candidate vì quá giống về mặt công thức (không cần tính time-series correlation).
     - **Bước 2 (Detailed Pass):** Chỉ thực hiện tính toán ma trận tương quan chuỗi thời gian (Time-series Correlation) đối với các Alpha vượt qua Bước 1.

2. **Tối ưu Hóa Tính Toán Chuỗi Thời Gian (`application/portfolio.py`):**
   - Lưu cache sẵn Vector Returns đại diện cho từng Alpha đã phê duyệt.
   - Sử dụng NumPy / Polars vectorization để tính Pearson Correlation Coefficient siêu tốc thay vì duyệt vòng lặp Python thuần.
   - Đảm bảo kiểm tra ngưỡng tương quan tối đa `max_correlation_threshold = 0.70` (hoặc cấu hình từ `OperatingPolicy`).

3. **Bổ sung Unit Tests (`tests/unit/test_portfolio_decorrelation_prefilter.py`):**
   - Test case 1: Cho 2 biểu thức `ts_rank(close, 10)` và `ts_rank(close, 10)` -> Fast Pass loại ngay lập tức nhờ AST similarity.
   - Test case 2: Cho 1 candidate mới và danh mục 100 Alphas -> Thời gian kiểm tra decorrelation giảm ít nhất 50% so với phương pháp tính toán toàn bộ.
   - Test case 3: Đảm bảo kết quả lọc tương quan không bỏ sót Alpha bị vi phạm thật.

### 3. Lệnh Kiểm Trả Độc Lập Sau Khi Hoàn Thành (Verification Commands)
Chạy chính xác các lệnh sau từ thư mục gốc repository:
```bash
uv run pytest tests/unit/test_portfolio_decorrelation_prefilter.py -q
uv run pytest -q
uv run mypy src/brain_research
uv run ruff check src tests main.py
```
```