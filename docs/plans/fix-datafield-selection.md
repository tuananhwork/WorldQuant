# Kế hoạch sửa lựa chọn datafield theo hypothesis

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-12  
**Mục tiêu:** Bảo đảm các datafield được truy hồi từ BrainCatalog thực sự bao phủ cơ chế kinh tế của hypothesis trước khi lắp prompt sinh expression, đồng thời giữ lại khả năng fallback an toàn và quan sát được.

## Nguồn tham chiếu

- `src/brain_research/application/context_compiler.py`
- `src/brain_research/application/generation.py`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- Audit Langfuse các trace `75e79efb...`, `a46bd699...`, `1a3e45a3...`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`

## Bối cảnh và vấn đề

Audit cho thấy retrieval hiện dùng catalog động và scoring lai, nhưng quota group/price và fallback rộng có thể đưa các field không liên quan vào prompt. Có trường hợp hypothesis short-squeeze không nhận `short_interest`/`days_to_cover`; hypothesis analyst revision không nhận đủ analyst/EPS/target-price fields. Vì vậy `STATIC_VALID` mới chỉ chứng minh cú pháp, chưa chứng minh hypothesis fidelity.

## Phạm vi

### Trong phạm vi

1. Thêm concept/synonym expansion dựa trên tên và mô tả catalog cho các concept: target price, analyst revision, EPS surprise, days-to-cover, short volume, borrow/utilization, option gamma và call-flow.
2. Tính matched/unmatched proxies, coverage score và per-field relevance score trong retrieval.
3. Chặn hoặc đánh dấu repair khi hypothesis có proxy keywords nhưng không có core concept nào được bao phủ.
4. Chuyển group/price quota thành quota có điều kiện theo hypothesis categories/keywords/query.
5. Chọn số field thích ứng theo số concept và độ mạnh tín hiệu thay vì luôn hướng tới 20 field.
6. Gắn telemetry vào kết quả selection: scoring, category counts, fallback path, coverage và proxy matching.
7. Phối hợp SA3 ở expression-level core-field coverage và loại `formula_patterns` khỏi prompt assembly; không sửa trùng phần prompt/generation của SA3.
8. Phối hợp SA2 để mở rộng structured research handoff gồm claim IDs, evidence, mechanism, direction, horizon, categories, proxy concepts và alignment score.

### Ngoài phạm vi

- Không sửa prompt assembly hoặc expression generation của SA3.
- Không thay đổi schema persistence của ResearchPacket trong slice này.
- Không khẳng định semantic embedding/vector retrieval; slice này chỉ cải thiện hybrid token/description retrieval hiện có.

## Giả định và phụ thuộc

- Catalog field metadata có thể chứa `name`, `description`, `category` và có thể thiếu một số metadata.
- `target_field_keywords` và `target_categories` là nguồn intent hiện tại; SA2 sẽ bổ sung proxy concepts có cấu trúc ở handoff sau.
- SA3 sẽ tiêu thụ compatibility/telemetry và thực hiện expression-level gate ở boundary generation.
- Các thay đổi phải giữ tương thích với callers đang mong đợi `list[str]`.

## Thiết kế và contract

### Retrieval contract

- Field có điểm relevance thấp và không match bất kỳ target concept/category nào không được ưu tiên trong quota.
- Nếu có explicit target keywords nhưng không match được concept nào, selection trả telemetry `is_supported=false`, `unmatched_proxies` đầy đủ và đánh dấu fallback/repair; caller có thể block prompt.
- Coverage score nằm trong [0, 1], phân biệt keyword coverage, category coverage và field relevance.
- Kết quả list vẫn tương thích với API cũ, telemetry đi kèm qua thuộc tính của selection result hoặc output diagnostic không làm thay đổi expression generation contract.

### Coordination points

- **SA2:** Khi structured research handoff có proxy concepts/alignment score, retrieval ưu tiên các concept này và không tự suy diễn evidence mới.
- **SA3:** Expression generation phải yêu cầu core-field coverage theo telemetry; SA3 sở hữu prompt assembly và xóa `formula_patterns` khỏi prompt paths.

## Tiêu chí nghiệm thu

1. Hypothesis có keywords như `target_price`, `analyst_revision` hoặc `days_to_cover` được mở rộng synonym/description và telemetry ghi rõ matched/unmatched proxies.
2. Khi không có field nào match explicit core proxies, telemetry có `is_supported=false`, `coverage_score` thấp và fallback path được ghi; không âm thầm coi selection là relevant.
3. Group fields chỉ được quota bắt buộc khi query/category cần grouping; price fields chỉ được quota bắt buộc khi hypothesis có price/volume/flow intent.
4. Target count thay đổi theo số concept/coverage và không mặc định cứng 20 field.
5. Telemetry có per-field score, category distribution, fallback path, matched/unmatched proxies và coverage score.
6. Không làm hỏng callers cũ: các bài kiểm tra hiện hành và type/runtime contract của `retrieve_semantic_fields` vẫn hoạt động.
7. Chạy thành công:
   - `uv run ruff check src/brain_research/application/context_compiler.py`
   - `uv run python -m compileall -q src/brain_research/application/context_compiler.py`

## Rủi ro

- Synonym quá rộng có thể làm tăng false positive giữa các category; cần giữ score riêng cho exact/name/description match.
- Adaptive count có thể làm prompt ngắn hơn và giảm diversity; fallback chỉ bổ sung khi pool không đủ concept-relevant fields.
- Một số catalog field thiếu description khiến concept coverage thấp dù field có tên phù hợp; telemetry phải phân biệt thiếu metadata với không hỗ trợ.
- SA2/SA3 thay đổi contract sau slice này có thể yêu cầu adapter tương thích.

## Rollback / stop conditions

- Rollback thay đổi retrieval nếu test hiện hành hoặc compile/lint fail, hoặc selection trả field ngoài catalog.
- Dừng rollout nếu coverage gate chặn trên 30% hypothesis hợp lệ trong probe thực tế do thiếu metadata thay vì thiếu field; chuyển sang telemetry-only và điều chỉnh ngưỡng.
- Không tự động fallback sang static field list khi core concept thiếu; phải báo `unmatched_proxies` để SA3/SA2 xử lý.

## Kế hoạch thực hiện

1. Cập nhật context compiler: synonym expansion, scoring, adaptive target count, conditional quotas và telemetry.
2. Bổ sung/điều chỉnh unit tests cho concept coverage, conditional quota và adaptive count.
3. Chạy lint/compile bắt buộc; báo rõ exit code.
4. Gửi handoff cho parent/SA2/SA3 về contract, assumptions và files đã chạm.

## Change log

- 2026-09-12 — Tạo plan cho coverage gate và relevance-first catalog retrieval sau audit Langfuse.

## Câu hỏi mở

- SA2 sẽ cung cấp proxy concepts ở field nào của ResearchPacket và alignment score dùng ngưỡng policy nào? TBD — cần chốt trước khi mở rộng persistence.
- SA3 sẽ đọc telemetry qua thuộc tính selection hay qua GraphState event? TBD — slice này giữ cả hai hướng tương thích.
