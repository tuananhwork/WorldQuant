# Kế hoạch Triển khai: Động cơ Khai phá Sáng tạo cho LLM (Creative Exploration Engine)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-06  
**Mục tiêu:** Khắc phục triệt để rào cản xác suất tiền huấn luyện (Base LLM Prior) và hiệu ứng "Lost in the Middle" trong quá trình nạp Data Fields và Operators vào Prompt; tối ưu hóa cấu trúc hiển thị danh mục trường dữ liệu và cung cấp chữ ký toán tử thu gọn (Compact Signatures) để giải phóng khả năng sáng tạo biểu thức của LLM.  
**Nguồn tham chiếu:**
- Báo cáo Audit & Nhận xét cơ chế Inject Data Fields và Operators vào Prompt.
- `src/brain_research/domain/catalog_data.py` (Catalog định nghĩa 85+ operators kèm chữ ký `signature`).
- `src/brain_research/domain/alpha.py` (`CatalogOperator`, `default_catalog`).
- `src/brain_research/application/generation.py` (`_format_prompt_fields`, `user_prompt`).  
**Assumption:**
- Siêu dữ liệu toán tử trong `BRAIN_OPERATORS_CATALOG` có sẵn trường `signature` chuẩn xác của WorldQuant BRAIN.
- Việc gom nhóm fields và operators theo Category Header trong prompt giúp cải thiện cơ chế Self-Attention của LLM mà không vi phạm cấu trúc JSON schema đầu ra.  
**Câu hỏi mở:** TBD — Đánh giá tỷ lệ sử dụng các toán tử bậc cao (`ts_regression`, `signed_power`, `trade_when`, `ts_skewness`) tăng lên bao nhiêu % sau khi có signature trong prompt.  
**Người/agent tạo:** AI Quant Architect & Prompt Engineer  
**Change log:** 2026-09-06 — Khởi tạo kế hoạch triển khai nâng cấp Creative Exploration Engine.

---

## 1. Bối cảnh & Vấn đề Cần Giải Quyết

Dù hệ thống đã đạt được tính trừu tượng - generic tuyệt đối (Zero Hardcoded Bias), pipeline vẫn gặp 3 rào cản lớn đối với việc khai phá sáng tạo:
1. **Operator Signature Obscurity & Pre-training Bias:**
   - 85+ toán tử được nạp dưới dạng danh sách phẳng xếp theo alphabet.
   - LLM không nắm được arity và signature của các toán tử phức tạp (`ts_regression`, `trade_when`, `signed_power`, `quantile`), dẫn đến tâm lý e ngại lỗi cú pháp và co cụm về `rank`, `ts_rank`.
2. **Hiệu ứng "Lost in the Middle" của Data Fields:**
   - 60 trường dữ liệu bị nối thành một chuỗi văn bản đơn điệu dài hơn 1.500 ký tự. Các trường nằm ở giữa (từ thứ 15 đến 45) bị suy giảm trọng số attention nghiêm trọng.
3. **Thiếu Chỉ thị Bắt buộc Kết hợp Đa Tầng (Cross-Dataset Synergy Mandate):**
   - Không có chỉ thị rõ ràng yêu cầu phối hợp giữa Alternative Data (Options, Sentiment, Analyst Estimates, Microstructure) và Core Economics (Fundamental, Price/Volume), khiến LLM thường sinh công thức đơn biến hoặc thuần kỹ thuật.

---

## 2. Giải pháp Kỹ thuật & Phạm vi Triển khai

### 2.1. Nạp và Bảo toàn Chữ ký Toán tử (`CatalogOperator.definition / signature`)
- Trong `src/brain_research/domain/alpha.py` (`_default_catalog_base`):
  - Kế thừa trường `signature` từ `BRAIN_OPERATORS_CATALOG` vào `definition` của `CatalogOperator`.

### 2.2. Trình bày Toán tử Phân nhóm Kèm Chữ ký (`_format_prompt_operators`)
- Trong `src/brain_research/application/generation.py`:
  - Thay thế chuỗi phẳng `Allowed operators: ...` bằng cấu trúc phân nhóm trực quan theo Category Header:
    - *Time Series*: `ts_rank(x, d)`, `ts_zscore(x, d)`, `ts_regression(y, x, d, lag)`, `ts_decay_exp_window(x, d, factor)`, `ts_theilsen(x, y, d)`...
    - *Cross Sectional*: `rank(x)`, `zscore(x)`, `scale(x, [factor])`, `quantile(x, buckets)`...
    - *Group*: `group_rank(x, group)`, `group_zscore(x, group)`, `group_neutralize(x, group)`, `group_mean(x, group)`...
    - *Math & Transforms*: `signed_power(x, exp)`, `bucket(x, buckets)`, `clip(x, low, high)`, `winsorize(x, std)`...
    - *Logical & Conditional*: `trade_when(cond, val, exit)`, `if_else(cond, x, y)`...

### 2.3. Trình bày Data Fields Gom nhóm theo Category Header (`_format_prompt_fields_grouped`)
- Thay thế chuỗi đơn điệu bằng cấu trúc phân cấp:
  `- <CATEGORY_NAME>: field1 [unit/type: desc], field2 [...]`
- Đưa các trường `CLASSIFICATION` lên nhóm riêng rõ ràng để LLM dễ nhận diện khi dùng group operators.

### 2.4. Chỉ thị Bắt buộc Phối hợp Dữ liệu Đa tầng (Cross-Dataset Synergy Mandate)
- Trong `user_prompt`, bổ sung mandate rõ ràng:
  `"CROSS-DATASET & EXPLORATION MANDATE: Combine at least one alternative dataset field (Options, News Sentiment, Analyst Estimates, Microstructure Short) with a core economic driver (Fundamental or Price/Volume). Formulate diverse signals across the batch exploring statistical moments, regressions, non-linear transforms, and conditional triggers."`

---

## 3. Kế hoạch Kiểm thử & Tiêu chí Nghiệm thu (Acceptance Criteria)

1. **Unit Tests:**
   - Cập nhật và bổ sung test cases trong `tests/unit/test_debiasing_generation.py` để xác nhận:
     - Prompt chứa các signature chuẩn hóa (`ts_regression(y, x, d, lag)`, `trade_when(cond, val, exit)`).
     - Prompt gom nhóm Data Fields theo từng Category Header.
     - Không có bất kỳ hardcoded template nào bị tái đưa vào.
2. **Hồi quy & Tương thích:**
   - Toàn bộ test suite `uv run pytest tests/unit/test_debiasing_generation.py tests/unit/test_ast_hygiene.py tests/unit/test_submitted_memory_hydration.py tests/unit/test_research_memory.py tests/unit/test_mutate_expression_debiasing.py -q` pass 100%.
   - `uv run ruff check src tests main.py` sạch 0 lỗi.
   - `uv run mypy src/brain_research main.py` sạch type errors.

---

## 4. Rủi ro & Phương án Rollback

- **Rủi ro:** Gia tăng độ dài token của User Prompt nếu signature quá dài.
  - *Giảm thiểu:* Chỉ hiển thị signature ngắn gọn (compact) dạng `op(arg1, arg2)`, không đưa ví dụ hay diễn giải dài dòng.
- **Rollback:** Hoàn nguyên commit qua git nếu có bất kỳ bài kiểm tra cú pháp FASTEXPR nào bị ảnh hưởng.
