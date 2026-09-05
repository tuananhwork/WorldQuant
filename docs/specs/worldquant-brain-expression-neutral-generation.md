# Đặc tả kỹ thuật — Expression-Neutral Generation và Exploration

**Trạng thái:** DRAFT  
**Ngày cập nhật:** 2026-09-04  
**Mục tiêu:** Định nghĩa contract kỹ thuật để các agent implement debias nhất quán.  
**Nguồn tham chiếu:** Báo cáo audit residual bias; Kế hoạch implement; BrainCatalog và ExpressionCompiler.  
**Assumption:** Catalog operator/field có thể khác default catalog trong test và runtime.  
**Câu hỏi mở:** Có cần lưu thêm metric diversity theo run trong persistence hay không.  
**Người/agent tạo:** Codex  
**Change log:** 2026-09-04 — định nghĩa prompt, fallback, diagnostics và selection contracts.

## 1. Definitions

- Catalog-valid: compiler validate thành công với active BrainCatalog.
- Expression-neutral: không có operator/field/parameter được chọn chỉ vì tên, vị trí hoặc prior legacy khi không có explicit evidence.
- Explicit: do caller, research packet, server feedback hoặc policy truyền vào.
- Unknown: không nhận diện được token; không được thay bằng token đại diện khác.

## 2. Prompt contract

- Được gửi allowed fields/operators để validation.
- Không được gửi recommended_operators như chỉ dẫn ưu tiên.
- Không được yêu cầu batch bao phủ danh sách archetype cố định.
- Có thể yêu cầu distinct AST/economic rationale ở mức trung lập.
- Research packet và server feedback explicit vẫn được giữ nguyên, nhưng không suy luận thêm theme từ token.

## 3. Fallback/remediation contract

- Fallback chỉ tạo candidate từ active catalog.
- Nếu nhiều candidate hợp lệ, thứ tự phải được seed bằng input explicit hoặc cơ chế không phụ thuộc tên family; không dùng first named operator làm policy.
- Không dùng fixed field/window/constant nếu không có contract explicit.
- Không có candidate hợp lệ thì trả empty/fail closed, không dùng close, rank hoặc field mặc định giả tạo.

## 4. Exploration contract

- extract_fields và extract_operators trả list rỗng khi không nhận diện được.
- API selection nên nhận catalog optional và dùng catalog đó trong similarity; nếu không có catalog thì behavior default phải được ghi rõ, không dùng như active catalog.
- Novelty/coverage không được coi unknown là field/operator cụ thể.

## 5. Mutation/evaluation contract

- Mutation map phải lấy candidate từ catalog hoặc explicit mutation set.
- Không cộng điểm cứng cho operator family chỉ vì tên xuất hiện.
- Auto-inversion chỉ được phép khi direction evidence hoặc policy explicit; nếu không thì giữ nguyên expression và ghi rejection/remediation reason.

## 6. Test contract

- Custom catalog không có các operator phổ biến phải vẫn test được.
- Prompt assertions kiểm tra absence của recommendation/archetype priors.
- Test unknown extraction kỳ vọng [].
- Test selection dùng operator/field chỉ có trong custom catalog.
- Test fallback limit=1 không khóa vào operator đầu danh sách.
- Test safety: invalid expression vẫn bị reject.
