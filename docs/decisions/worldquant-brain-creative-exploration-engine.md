# Quyết định: Nâng Cấp Động Cơ Khai Phá Sáng Tạo cho LLM (Creative Exploration Engine)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-06  
**Mục tiêu:** Tối ưu hóa kiến trúc nạp Data Fields và Operators vào Prompt: Chuyển đổi danh sách phẳng 85+ toán tử thành cấu trúc phân nhóm kèm Chữ ký thu gọn (Compact Signatures), tái cấu trúc Data Fields theo Category Header để giải quyết triệt để hiệu ứng "Lost in the Middle", và thiết lập Chỉ thị Phối hợp Dữ liệu Đa tầng (Cross-Dataset Synergy Mandate).  
**Nguồn tham chiếu:**
- `docs/plans/worldquant-brain-creative-exploration-engine.md`.
- `src/brain_research/domain/catalog_data.py`.
- `src/brain_research/domain/alpha.py`.
- `src/brain_research/application/generation.py`.  
**Assumption:**
- Siêu dữ liệu toán tử có sẵn trường `signature` trong catalog chuẩn của hệ thống.
- Cấu trúc phân nhóm trực quan giúp LLM khai thác toàn diện các toán tử bậc cao mà không làm giảm tốc độ sinh biểu thức.  
**Câu hỏi mở:** TBD — Đánh giá tỷ lệ alpha độc đáo vượt qua bài kiểm tra tương quan danh mục (Self-Correlation < 0.70).  
**Người/agent đề xuất:** AI Quant Architect & Prompt Engineer  
**Change log:** 2026-09-06 — Khởi tạo quyết định kiến trúc Creative Exploration Engine.

---

## 1. Bối cảnh & Quyết định Chốt

### 1.1. Bối cảnh
Sau khi hoàn thành việc khử toàn bộ thiên kiến áp đặt (Zero Hardcoded Bias), hệ thống cần giải quyết bước tiếp theo: **Vượt qua thiên kiến xác suất nội tại của Base LLM (Foundation Model Prior)**. Do tập pre-training thiên vị các công thức 101 Alphas kinh điển, LLM có xu hướng né tránh các toán tử phức tạp vì không biết rõ chữ ký tham số (signature), đồng thời danh sách 60 trường dạng text phẳng bị giảm hiệu quả chú ý ở giữa danh sách.

### 1.2. Quyết định Chốt (Final Decision)
1. **Bảo toàn và Truyền dẫn Chữ ký Toán tử:**
   - Bổ sung `definition=op.get("signature") or op.get("definition")` vào `CatalogOperator` trong `_default_catalog_base()`.
2. **Trình bày Toán tử Phân nhóm Kèm Chữ ký (Thematic Compact Signatures):**
   - Thay thế chuỗi phẳng `Allowed operators: abs, add, ...` bằng danh sách gom nhóm theo danh mục (`Time Series`, `Cross Sectional`, `Group`, `Math`, `Transformational`, `Logical`) kèm chữ ký thu gọn dạng `ts_regression(y, x, d, [lag])`, `trade_when(cond, val, exit)`, `signed_power(x, exp)`.
3. **Trình bày Data Fields Gom nhóm theo Category (Visual Chunking):**
   - Định dạng Data Fields theo Category Headers (`FUNDAMENTAL_BASIC`, `OPTIONS`, `ANALYST_ESTIMATES`, `NEWS_SENTIMENT`, `MICROSTRUCTURE_SHORT`, `PRICE_VOLUME`, `CLASSIFICATION`) giúp LLM dễ dàng định vị và kết hợp trường dữ liệu.
4. **Thiết lập Cross-Dataset Synergy Mandate:**
   - Yêu cầu bắt buộc kết hợp trường Alternative Data với trường Core Economics trong mỗi mẻ sinh.

---

## 2. Kế hoạch Triển khai & Tác động

- **File tác động:** `src/brain_research/domain/alpha.py`, `src/brain_research/application/generation.py`, `tests/unit/test_debiasing_generation.py`.
- **Đảm bảo không suy thoái:** Duy trì 100% tỷ lệ pass của toàn bộ test suite hiện hành.
