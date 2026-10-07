# Kế hoạch Triển khai: Chuẩn Hóa Chiều Dấu Kinh Tế Lượng & Bảo Toàn Không Gian Phân Vị Đa Nhân Tố (ADR-184)

**Trạng thái:** DRAFT  
**Ngày tạo:** 2026-10-07  
**Tác giả:** Lead Quantitative Systems Architect  
**Mục tiêu:** Nâng cao chất lượng biểu thức toán học do LLM sinh ra tại `ExpressionAgent` mà tuyệt đối không mớm bài hay can thiệp code Python: (1) Bổ sung quy ước thực thi danh mục của Simulator (Long top score, Short bottom score) để LLM giữ chiều PnL dương; (2) Bổ sung nguyên lý đại số bảo toàn không gian phân vị (Quantile Algebra) cảnh báo hiện tượng nhân dồn nhiều rank làm bẹp dúm danh mục; (3) Hướng dẫn LLM bảo toàn tính đối xứng Long/Short và sub-universe Sharpe.  
**Tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/184-direction-polarity-parity-and-anti-multiplicative-rank-collapse.md`
**Phạm vi tác động:**
- `src/brain_research/application/generation/generator.py`
- `src/brain_research/application/generation/taxonomy.py`
- `tests/unit/test_polarity_and_rank_multiplication_adr184.py`

---

## 1. Các Giai đoạn Thực hiện (Phased Execution)

### Giai đoạn 1: Chuẩn hóa Quy ước Chiều Dấu Simulator trong System Prompt
- Bổ sung khối nguyên lý `SIMULATOR PORTFOLIO EXECUTION & POLARITY CONVENTION` vào System Prompt của `AlphaGenerator` tại `src/brain_research/application/generation/generator.py`:
  - Giải thích rõ: Simulator phân bổ vốn Long cho cổ phiếu có điểm số đại số cao nhất, Short cho cổ phiếu có điểm số thấp nhất.
  - Hướng dẫn chiều dấu: Nếu giả thuyết cho rằng cổ phiếu có nhân tố X sẽ underperform, công thức phải đưa cổ phiếu X về điểm số thấp, không bọc đảo dấu kép `reverse`.

### Giai đoạn 2: Bổ sung Nguyên lý Đại số Phân vị Đa nhân tố
- Bổ sung khối nguyên lý `QUANTILE SPACE CONSERVATION & ANTI-DEGENERACY` vào `ABSTRACT_MATH_PRIMITIVES` tại `src/brain_research/application/generation/taxonomy.py`:
  - Cảnh báo hiện tượng tích nhiều phân vị (`Rank_A * Rank_B * Rank_C`) dồn 80% khối lượng xác suất về 0, làm vỡ tính đối xứng Long/Short.
  - Hướng dẫn phối hợp bảo toàn phân vị: Sử dụng cộng chuẩn hóa (`add(rank_A, rank_B)`) hoặc điều kiện chế độ (`if_else`, `trade_when`).

### Giai đoạn 3: Viết Unit Tests TDD Kiểm Chứng
- Viết bộ kiểm thử `tests/unit/test_polarity_and_rank_multiplication_adr184.py`:
  - Kiểm tra 100% tiếng Anh chuẩn, không có diacritic tiếng Việt.
  - Kiểm tra không chứa sample alpha hay tên biến cứng nhắc.
  - Kiểm tra sự hiện diện của 2 khối nguyên lý đại số mới.

### Giai đoạn 4: Kiểm toán Linting & Thực Nghiệm Bằng Chứng
- Chạy linter `uv run ruff check src tests main.py` đạt 100% clean.
- Chạy kiểm thử pytest `uv run pytest tests/unit/test_polarity_and_rank_multiplication_adr184.py`.
- Commit Git chuẩn Conventional Commits.

---

## 2. Tiêu chí Nghiệm thu (Acceptance Criteria)

- [ ] Cả 2 khối nguyên lý được tích hợp hài hòa vào System Prompt của `AlphaGenerator`.
- [ ] Tuân thủ nghiêm ngặt `LLM_PROMPT_RULES.md`: Không có công thức mẫu, không mớm bài.
- [ ] 100% unit tests liên quan đạt PASSED.
- [ ] Linter ruff: 0 lỗi, 0 cảnh báo.
