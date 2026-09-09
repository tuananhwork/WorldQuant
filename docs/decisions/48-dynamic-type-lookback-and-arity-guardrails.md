# Quyết định Kiến trúc: Hệ thống Phòng vệ Động Ba Tầng cho Kiểu Dữ liệu Event, Ràng buộc Lookback và Arity Toán tử

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-09  
**Mục tiêu:** Loại bỏ triệt để 3 nhóm lỗi kỹ thuật gây thất bại mô phỏng hàng loạt trên WorldQuant Brain API thông qua kiểm tra tĩnh động theo Catalog Metadata, làm giàu Signature trong Prompt và tự động phản hồi lỗi vào vòng lặp suy luận.  
**Nguồn tham chiếu:** Trace audit `worldquant:autonomous_run: 7b3e0e965b0ff6618afd12dc997f08a6`, `docs/plans/48-dynamic-type-lookback-and-arity-guardrails.md`.  
**Assumption:** BrainCatalog lưu trữ đầy đủ kiểu dữ liệu và chữ ký toán tử; WQ Brain API trả về cấu trúc lỗi có thể parse được.  
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Lead System Architect  
**Change log:** 2026-09-09 — Phê duyệt quyết định kiến trúc và đưa vào vận hành.  

---

## 1. Bối cảnh & Vấn đề Thực tế

Trong phiên chạy tự động `7b3e0e965b0ff6618afd12dc997f08a6`, hệ thống đã gặp 37 lỗi liên tiếp khi gửi biểu thức lên WorldQuant Brain Direct API:
1. **Lỗi Type Mismatch với Event Data**: Trường dạng Event bị đưa trực tiếp vào toán tử Time-Series / Cross-Sectional.
2. **Lỗi Lookback = 0**: Tham số thứ 4 của `ts_regression(y, x, d, lag)` bị truyền giá trị 0 gây lỗi engine `Got invalid value "0" for attribute "lookback"`.
3. **Lỗi Arity Mismatch**: Toán tử `trade_when` bị truyền 2 đối số thay vì 3 đối số, do prompt thiếu signature rõ ràng.

## 2. Các Phương án Cân nhắc & Đánh giá (Trade-offs)

- **Phương án A: Rule-based viết tay (Hardcoding)**
  - *Ưu điểm*: Cực nhanh để sửa tạm thời.
  - *Nhược điểm*: Kém bền vững, không thể bao quát hàng nghìn trường dữ liệu mới hoặc các toán tử mới từ WQ Brain.
- **Phương án B: Kiến trúc Dynamic Catalog-driven + Pre-flight Local Guard + Reflection Loop (ĐƯỢC CHỌN)**
  - *Ưu điểm*: Khai thác trực tiếp metadata của Catalog (data_type, is_event, min_args, max_args, signature). Chặn đứng lỗi tại local AST trong 0.1ms trước khi gọi mạng, tiết kiệm quota API và token. Tự động chuyển đổi thông điệp lỗi API thành chỉ dẫn khách quan trong prompt.
  - *Nhược điểm*: Yêu cầu bổ sung logic Type Inference và Arity Checking trên AST Compiler.

## 3. Quyết định Chốt

1. **Dynamic Event & Type Inference**: Tích hợp kiểm tra kiểu động trong `ExpressionCompiler`. Cấm đưa trực tiếp các trường có `is_event=True` hoặc `data_type="event"` vào các toán tử TS/CS mà chưa qua toán tử chuyển đổi hợp lệ.
2. **Lookback Constraint Validator & Reflection**:
   - Chặn tại AST nếu tham số lookback/lag của toán tử TS có giá trị literal <= 0.
   - Thêm parser lỗi WQ Brain vào bộ `build_remediation_feedback` để phản hồi chỉ dẫn lookback >= 1 vào prompt.
3. **Operator Signature & Arity Enrichment**:
   - Cung cấp đầy đủ signature chính thức trong prompt gửi cho LLM.
   - Siết chặt kiểm tra arity `min_args <= count <= max_args` tại AST.

---

## 4. Tác động Kiến trúc & Kế hoạch Kiểm chứng

- **Tác động**: `src/brain_research/domain/alpha.py`, `src/brain_research/application/generation.py`, `src/brain_research/domain/catalog_data.py`.
- **Kiểm chứng**:
  - Viết bộ unit test chuyên biệt kiểm tra Event Type Incompatibility, Lookback Guard, Arity Mismatch và Reflection Directives.
  - Chạy full test suite và type check đảm bảo tính toàn vẹn hệ thống.
