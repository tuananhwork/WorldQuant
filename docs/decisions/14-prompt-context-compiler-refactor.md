# Quyết định Kiến trúc 14: Refactor Prompt/Context Compiler cho Alpha Generation

- **Trạng thái**: Accepted
- **Ngày quyết định**: 2025-03-31
- **Người đề xuất**: Claude Code Agent
- **Khu vực tác động**: `src/brain_research/application/generation.py`, `src/brain_research/application/context_compiler.py`

## Ngữ cảnh & Động lực
Qua kiểm tra dấu vết (traces) Langfuse và code hiện tại trong `generation.py`:
- Context bị ô nhiễm nghiêm trọng bởi raw webpage crawl HTML (`claim.text` lên tới 8.000 ký tự).
- Danh sách trường (`prompt_fields`) inject toàn bộ lên đến hơn 60 fields, bao gồm cả các field category `unknown` không có ý nghĩa kinh tế.
- Các chỉ dẫn tương quan bị nhân đôi giữa `system_prompt` và `user_prompt`, để lại section header rỗng (`NEGATIVE CONSTRAINTS & DECORRELATION RULES:`).
- Mục tiêu generation thiếu thứ bậc ưu tiên rõ rệt, dẫn đến việc exploration làm lu mờ cơ chế kinh tế của giả thuyết.
- Operator context thiếu metadata contract/arity súc tích.

## Quyết định Kiến trúc
1. **Evidence Compression**: Nén evidence về 3 thành phần: `mechanism` → `empirical claim` → `alpha implication`. Loại bỏ toàn bộ raw crawl/homepage boilerplate.
2. **Semantic Field Retrieval**: Thu hẹp không gian trường xuống Top-K (10–25 fields) dựa trên độ tương đồng ngữ nghĩa với giả thuyết và cơ chế kinh tế, loại trừ fields `unknown` nếu không có relevance rõ rệt, bảo lưu 1–2 trường phân nhóm (group classification).
3. **Operator Contract Context**: Cung cấp signature và arity cho các operators theo category, giúp LLM tuân thủ contract số lượng đối số mà không cần học vẹt.
4. **Self-Correlation Compression**: Chuyển các biểu thức tương quan thành structural fingerprints và negative patterns, tiêm duy nhất một lần vào user context, tuyệt đối không tạo header rỗng.
5. **Objective Hierarchy**: Thiết lập thứ tự ưu tiên bất biến:
   Hypothesis fidelity → FASTEXPR validity → decorrelation → diversity.
6. **Dynamic Exploration Guidance**: Chỉ gợi ý các khía cạnh dữ liệu thực tế tồn tại trong catalog/context hiện tại.

## Hệ quả & Đánh giá
- Giảm đáng kể token tiêu thụ trên mỗi lượt gọi LLM (~50-70% reduction).
- Tập trung LLM vào việc sinh FASTEXPR biểu đạt cơ chế kinh tế thay vì xử lý rác từ web crawl.
- Ngăn ngừa lỗi AST và lỗi arity sai số lượng tham số.
