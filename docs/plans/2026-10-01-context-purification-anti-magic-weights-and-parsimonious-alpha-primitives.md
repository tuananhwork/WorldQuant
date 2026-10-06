# Kế Hoạch Triển Khai: Làm Sạch Ngữ Cảnh Dữ Liệu Theo Đề Tài, Triệt Tiêu Trọng Số Ma Thuật và Chuẩn Hóa Mẫu Hình Toán Học Parsimonious (ADR-152)

**Ngày lập:** 2026-10-01  
**Trạng thái:** IN_PROGRESS  
**Tác giả:** Lead Quantitative Validation Engineer & System Architect  
**Quyết định kiến trúc tham chiếu:** [`docs/decisions/152-context-purification-anti-magic-weights-and-parsimonious-alpha-primitives.md`](../decisions/152-context-purification-anti-magic-weights-and-parsimonious-alpha-primitives.md)

---

## 1. Mục tiêu & Phạm vi

Khắc phục lỗi hợp thành 3 tầng (Compounding Failure) phát hiện qua kiểm toán Trace `c6c9d783b9dca49eecb6d39d3301e5bf`:
1. **Làm sạch bộ lọc trường theo đề tài & chân trời đầu tư trong `formatting.py`**: Loại bỏ dứt điểm các trường kỳ hạn 3 năm (`*1080*`, `*360*`, `*720*`) và trường kế toán tổng tài sản BCTC trễ khi đề tài nghiên cứu là thanh khoản/động lượng ngày (`VOLUME_LIQUIDITY`, `PRICE_MOMENTUM_REVERSAL`).
2. **Cấm tuyệt đối trọng số ma thuật (Anti-Magic Weights) trong System Prompt**: Cấm các hằng số nhân cứng như `multiply(0.7, ...)`, `0.3`, `0.67` trong `modeler.py`, `strategist.py`, `generator.py`.
3. **Cấm lồng ghép bậc thang phân mảnh `if_else` trên Returns**: Không cho phép tạo các tín hiệu phân mảnh gây mất phương sai xếp hạng cross-sectional.
4. **Cưỡng chế mẫu hình kinh tế tối giản (Parsimonious Factor Primitives)**: Định hướng LLM tập trung vào 3 mẫu hình chuẩn đã được kiểm chứng của WorldQuant Brain (Order Flow Imbalance, Price Impact Elasticity, Liquidity Shock).
5. **Gia cố AST Preflight Validator (`ast_validator.py`)**: Từ chối các biểu thức lồng ghép `if_else` trên returns > 1 tầng hoặc tự nhân số thực tùy tiện.

---

## 2. Các Bước Triển Khai Chi Tiết (TDD Cycle)

### Bước 1: Viết Test Suite `tests/unit/test_context_purification_adr152.py`
- Test 1: Lọc trường theo theme `VOLUME_LIQUIDITY` trong `_select_prompt_fields` loại bỏ 100% các trường kỳ hạn dài hạn `*1080*`, `*720*` và trường BCTC trễ.
- Test 2: AST Validator phát hiện và từ chối biểu thức lồng `if_else(returns)` nhiều tầng hoặc chứa trọng số ma thuật tùy tiện (`0.7`, `0.3`).
- Test 3: System Prompt của Modeler và Strategist chứa các điều khoản cấm đoán cụ thể và hướng dẫn mẫu hình Parsimonious.

### Bước 2: Tinh chỉnh Bộ lọc Trường trong `formatting.py`
- Bổ sung quy tắc lọc trường theo chân trời đầu tư trong `_select_prompt_fields`.

### Bước 3: Cập nhật System Prompt & Directives trong `modeler.py`, `strategist.py`, `generator.py`
- Cập nhật các chỉ thị `STRICTLY FORBIDDEN: Arbitrary magic weights` và `STRICTLY FORBIDDEN: Nested if_else on returns`.

### Bước 4: Gia cố `StrictAstPreflightValidator` trong `ast_validator.py`
- Bổ sung hàm kiểm tra `check_parsimonious_structure` chặn đứng các công thức quái thai trước khi gửi sàn.

### Bước 5: Chạy Kiểm Thử Toàn Diện & Linting
- Chạy toàn bộ test suites, `ruff check`, và `compileall`.
