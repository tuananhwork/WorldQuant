# Kế hoạch Refactor Prompt/Context Compiler cho Alpha Generation

- **Trạng thái**: Draft / In-Progress
- **Ngày cập nhật**: 2025-03-31
- **Mục tiêu**: Giảm context pollution và chuyển Generation Agent về đúng vai trò tạo FASTEXPR, không biến LLM thành retrieval engine hoặc static validator. Dựa trên phân tích Langfuse traces và prompt assembly hiện tại.
- **Tác giả**: Claude Code Agent
- **Tham chiếu**:
  - `src/brain_research/application/generation.py`
  - `src/brain_research/application/research.py`
  - `src/brain_research/domain/alpha.py`
  - `src/brain_research/agents/alpha_agent.py`

## 1. Phạm vi & Giả định (Scope & Assumptions)
- **Phạm vi**:
  - Chỉ tập trung vào pipeline prompt assembly / generation context compiler.
  - Không thay đổi Production Research Graph ngoài phần cần thiết để tích hợp context mới.
  - Đảm bảo tương thích ngược với output schema `GeneratedAlphaBatch(hypothesis: str, expressions: list[str])`.
- **Giả định**:
  - Catalog hiện tại có thể cung cấp metadata trường (category, data_type, description) và toán tử (signature, min_args, max_args, category).
  - Nghiên cứu từ ResearchPacket có thể được nén thành cấu trúc `mechanism` → `empirical claim` → `alpha implication`.

## 2. Các điểm nghẽn hiện tại (Audit Findings)
1. **Evidence Pollution**: `claim.text` chứa tới 6.000–8.000 ký tự raw crawled HTML, bao gồm menu điều hướng, boilerplate homepage và thông báo bản quyền, bị inject trực tiếp vào prompt của LLM.
2. **Field Context Overload**: `_select_prompt_fields` trả về tới 60+ fields, bao gồm cả các fields thuộc nhóm `unknown` không có thông tin hay liên quan ngữ nghĩa rõ ràng.
3. **Operator Signature & Arity Incomplete**: Danh sách operator được truyền vào prompt quá dài hoặc thiếu ràng buộc arity rõ ràng ở cấp contract thực thi.
4. **Duplicated Correlation Directives & Dangling Headers**: `_build_correlation_feedback` được gọi cả ở `system_prompt` lẫn trong `cartography_section` của `user_prompt`. Header `NEGATIVE CONSTRAINTS & DECORRELATION RULES:` bị treo lơ lửng khi không có saturated denominators. Biểu thức tương quan bị dump thô thay vì chuyển thành structural fingerprints.
5. **Thiếu Hierarchy rõ ràng**: Chỉ dẫn exploration dễ làm lệch hướng kinh tế (economic mechanism) ban đầu của giả thuyết.
6. **Hardcoded Exploration Guidance**: Tự động gợi ý Options, News Sentiment, Short Interest ngay cả khi catalog đang dùng không hề có các category này.

## 3. Kiến trúc mới & Kế hoạch Thực hiện
1. **Module `context_compiler.py`**:
   - `compress_research_evidence(packet)`: Nén research evidence thành cấu trúc `mechanism` → `empirical claim` → `alpha implication`, lọc bỏ URL/homepage noise.
   - `retrieve_semantic_fields(catalog, packet, topic, max_fields=20)`: Chọn Top-K (khoảng 10–25) fields liên quan ngữ nghĩa nhất, ưu tiên fields có metadata rõ ràng, loại bỏ unknown fields không liên quan.
   - `compile_operator_contracts(catalog, selected_operators)`: Inject signature/arity metadata súc tích, phân loại theo category, đảm bảo LLM hiểu rõ arity contract.
   - `compress_correlation_feedback(known_correlations)`: Chuyển biểu thức tương quan thành structural fingerprints + semantic factor patterns, chỉ render khi có dữ liệu (loại bỏ dangling header), không lặp giữa system và user prompt.
   - `build_objective_hierarchy()`: Thiết lập thứ tự ưu tiên: Hypothesis fidelity → FASTEXPR validity → decorrelation → diversity.
   - `build_dynamic_exploration_guidance(injected_fields, catalog)`: Gợi ý mở rộng dựa trên các category thực tế có trong context/catalog.
2. **Tích hợp vào `AlphaGenerator`**:
   - Tái cấu trúc `AlphaGenerator.generate()` để sử dụng context compiler mới.
   - Giữ nguyên contract output `GeneratedAlphaBatch`.
3. **Kiểm thử (Tests)**:
   - Thêm unit test kiểm tra Context Compiler: nén evidence, semantic field filter (10-25 fields), arity/signature contract, correlation compression, không dangling header, objective hierarchy, dynamic exploration.
   - Đảm bảo tất cả tests hiện tại tiếp tục pass.

## 4. Tiêu chí Chấp thuận (Acceptance Criteria)
- Context token size giảm đáng kể.
- Không còn raw webpage crawl trong prompt.
- Không duplicate correlation feedback giữa system và user prompt.
- Không còn section headings rỗng / dangling.
- Field context được lọc semantic (10–25 fields).
- Operator context có contract arity rõ ràng.
- Output vẫn tuân thủ strict JSON schema `GeneratedAlphaBatch`.

## 5. Rủi ro & Phương án Giảm thiểu (Risks & Mitigation)
- **Rủi ro**: Lọc field quá chặt làm thiếu classification field (như subindustry, sector) khiến group operators lỗi AST.
  - **Giảm thiểu**: Đảm bảo luôn giữ 1-2 classification/group fields thiết yếu trong bộ fields được chọn.
- **Rủi ro**: Các tests cũ kiểm tra regex prompt cụ thể bị fail.
  - **Giảm thiểu**: Duy trì các marker ngữ nghĩa bắt buộc mà các test hiện tại mong đợi.
