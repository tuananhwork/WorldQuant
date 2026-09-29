# Kế hoạch Triển khai: Lọc Sạch Từ Khóa Môi Trường Mô Phỏng Khỏi Truy Vấn Ngữ Nghĩa (IR Scaffolding Cleansing) và Tách Rời Tuyệt Đối Cấu Trúc Phân Ngành (Structural Taxonomy Separation)

**Trạng thái:** APPROVED  
**Ngày tạo:** 2026-09-29  
**Tác giả / Role:** Principal Quantitative Architect & Information Retrieval Specialist  
**Mục tiêu:** Khắc phục triệt để và chuẩn mực hiện tượng thiên lệch từ vựng (Lexical False Match) dẫn đến việc trường phân cụm Revere (`pv13_h_min10_top3000_sector`) chiếm đoạt vị trí của các phân loại chuẩn (`subindustry`, `industry`, `sector`) phát hiện qua Observation `3602a440432ae195` (Trace `c3eadcbab9a649b42ca2f1391ac381aa`).
1. **Lọc sạch Stopwords Môi trường Mô phỏng (`DOMAIN_SCAFFOLDING_STOPWORDS`):** Loại bỏ các từ khóa thực thi (`top3000`, `universe`, `equities`, `us`, `holding`, `horizon`...) khỏi câu truy vấn ngữ nghĩa BM25 để triệt tiêu hiện tượng ăn điểm ảo do trùng tên cấu hình.
2. **Ưu tiên Tuyệt đối Phân tầng Phân loại Chuẩn GICS (`_group_tier` First):** Đặt phân tầng chuẩn hóa (`subindustry` Tier 1, `industry` Tier 2, `sector` Tier 3, `market` Tier 4) làm tiêu chí sắp xếp hàng đầu trong `all_group_fields`, ngăn các cụm thực nghiệm của vendor (`pv13`) vượt mặt chuẩn GICS.
3. **Cố định Phân tầng Phân nhóm Chuẩn trong Cấu trúc Slot (`Functional Structural Slots`):** Khe `Grouping Classification` trong Prompt luôn được neo giữ bởi bộ phân tầng chuẩn GICS (`subindustry, industry, sector, market`), đảm bảo LLM luôn có khóa phân vùng tối ưu cho `group_neutralize` và `group_rank`.

---

## 1. Phạm vi & Tác động (Scope)

- `src/brain_research/application/context_compiler.py`:
  - Định nghĩa tập `DOMAIN_SCAFFOLDING_STOPWORDS`.
  - Làm sạch `query` trong `retrieve_semantic_fields()`.
  - Sắp xếp `all_group_fields` theo `_group_tier` trước `score_field` và token matching.
- `src/brain_research/application/generation.py`:
  - Chuẩn hóa khe `Grouping Classification` trong `_format_prompt_fields()`.
- `tests/unit/test_taxonomy_and_scaffolding_cleansing.py`:
  - Bộ kiểm thử TDD xác minh các hành vi chuẩn mực mới.

---

## 2. Kế hoạch TDD (Red - Green - Refactor)

### Pha 1: Viết Test TDD (Pha Red)
- Viết test mô phỏng câu giả thuyết chứa `"Within the US TOP3000 universe, equities..."`.
- Kiểm chứng:
  1. `DOMAIN_SCAFFOLDING_STOPWORDS` loại bỏ các từ `top3000`, `universe`, `equities`, `us`.
  2. Trường `subindustry` và `industry` luôn được chọn đứng đầu nhóm Grouping, `pv13_h_min10_top3000_sector` không thể vượt mặt `subindustry`.
  3. Khe `Grouping Classification` trong prompt hiển thị `subindustry, industry, sector, market`.

### Pha 2: Triển khai Mã Nguồn (Pha Green)
- Sửa `context_compiler.py` và `generation.py`.
- Chạy test xác nhận Green.

### Pha 3: Tinh gọn & Kiểm tra Toàn diện (Refactor)
- Chạy linter, compileall, toàn bộ test suite.
- Commit chuẩn Conventional Commits.
