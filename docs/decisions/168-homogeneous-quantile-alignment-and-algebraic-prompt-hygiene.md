# Quyết định Kiến trúc 168: Kiểm Tra Đồng Nhất Không Gian Phân Vị (Homogeneous Quantile Alignment) Trong AST Preflight Và Hướng Dẫn Nguyên Lý Đại Số Trừu Tượng

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-06  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** 
1. Thiết lập chốt chặn tĩnh tiền kiểm định (Deterministic AST Preflight Guard) `check_homogeneous_quantile_alignment` trong `ast_validator.py` nhằm loại bỏ tận gốc các biểu thức lấy biến phân vị [0, 1] trừ trực tiếp cho tích số / biến liên tục thô chưa chuẩn hóa (như `rank(A) - multiply(returns, B)`) làm triệt tiêu tín hiệu kinh tế và gây sập Sharpe âm sâu (-0.50 đến -0.60).
2. Tinh chỉnh hướng dẫn trong System Prompt của Generator tuân thủ nghiêm ngặt `docs/dev_rules/LLM_PROMPT_RULES.md`: 100% tiếng Anh, generic, trừu tượng theo nguyên lý đại số (Algebraic Metric Space Consistency), tuyệt đối không mớm công thức mẫu cụ thể.

**Nguồn tham chiếu:** ADR-165, ADR-167; `docs/dev_rules/LLM_PROMPT_RULES.md`; `src/brain_research/application/ast_validator.py`; `src/brain_research/application/generation/generator.py`.  
**Phạm vi tác động:** `ast_validator.py`, `generator.py`, `tests/unit/`.

---

## 1. Bối cảnh & Phân tích Nguyên nhân (Context & Root Cause Analysis)

### 1.1. Hiện tượng thực tế từ Trace `d62cfa6cea0ef04c61414c7fd6598bac`
Trong Trace `d62cfa6cea0ef04c61414c7fd6598bac`, 4 Alphas đầu tiên đều bị Sharpe âm sâu (-0.47 đến -0.59):
```python
subtract(analyst_revision_rank_derivative, multiply(ts_sum(returns, 3), ts_zscore(...)))
```
- Vế trái là biến phân vị đã chuẩn hóa trong miền $[0, 1]$ (biên độ lớn quanh 0.5).
- Vế phải là tích số của chuỗi lợi nhuận 3 ngày với độ lệch chuẩn (biên độ rất nhỏ quanh $\pm 0.005$).
- Vì không đưa cả hai về cùng một không gian đo lường phân vị (Quantile Rank Space), vế phải bị vế trái nuốt chửng hoàn toàn, tạo ra tín hiệu nhiễu ngẫu nhiên dẫn đến Sharpe âm.
- Ngược lại, ở Sim #8, biểu thức đưa cả hai vế về cùng không gian phân vị ngành `subtract(group_rank(...), add(group_rank(...), group_rank(...)))` lập tức đạt **PnL +$2,391,922 và Sharpe 0.80**.

### 1.2. Bản chất: Lỗ hổng Chốt chặn Hệ thống kết hợp với Điểm mù LLM
- Cú pháp FASTEXPR cho phép thực hiện `subtract(A, B)` trên bất kỳ 2 ma trận số thực nào.
- Trình kiểm tra `StrictAstPreflightValidator` hiện tại chỉ kiểm tra cú pháp, số lượng đối số và chia cho 0, hoàn toàn thiếu chốt chặn về tính tương thích không gian phân phối (Metric Space Compatibility).
- LLM có điểm mù về biên độ số thực (Scale Blindness): Nó biết ghép hai ý niệm đối lập bằng phép trừ, nhưng không tự nhận thức được sự chênh lệch $100\times$ về biên độ giữa Rank và Raw Return Product.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### Trụ cột 1: Chốt Chặn Tiền Kiểm Tĩnh (Deterministic Guard trong `ast_validator.py`)
- Xây dựng hàm `check_homogeneous_quantile_alignment(expression: str) -> tuple[bool, str | None]`:
  - Phân tích cú pháp AST của các toán tử tổ hợp hai vế (`subtract`, `add`).
  - Nhận diện không gian phân phối của từng vế con:
    - *Quantile Space*: Các biểu thức được bao bọc bởi `rank`, `group_rank`, `ts_rank`, hoặc các trường rank phái sinh (`*_rank_derivative`).
    - *Raw Continuous Space*: Các phép tính tích số (`multiply`), chuỗi giá (`close, open, vwap`), tổng lợi nhuận (`returns, ts_sum(returns, ...)`), khối lượng (`volume, adv20`) mà chưa được bọc qua bất kỳ toán tử phân vị nào.
  - **Quy tắc chặn**: Nếu một vế nằm trong Quantile Space còn vế kia là Raw Continuous Metric mà không có toán tử chuẩn hóa không gian $\rightarrow$ **Đánh rớt ngay tại chỗ (Fail Preflight)** với mã lỗi:
    `HETEROGENEOUS_QUANTILE_ALIGNMENT: Cannot perform arithmetic addition/subtraction between cross-sectional quantile rank space and raw unranked continuous variables. Align both terms into homogeneous quantile space using group_rank/rank before combining.`
  - Đẩy lỗi này vào vòng lặp tự sửa lỗi (`SyntaxRepair / Modeler`) để LLM tự bọc `group_rank` hoặc `rank` đồng cấp trước khi mô phỏng.

### Trụ cột 2: Hướng Dẫn Nguyên Lý Đại Số Trừu Tượng (Tuân thủ 100% `LLM_PROMPT_RULES.md`)
- Theo Nguyên tắc 2 & 3 của `LLM_PROMPT_RULES.md`: Tuyệt đối không hardcode công thức ví dụ cụ thể dạng `subtract(group_rank(A, group), group_rank(B, group))` vì sẽ tạo Few-shot ngầm và bóp nghẹt tính sáng tạo.
- Thay vào đó, đưa vào mục `FASTEXPR SYNTAX AND SCHEMA CONSTRAINTS` nguyên lý toán học trừu tượng:
  ```
  - Homogeneous Metric Space Alignment: When combining or comparing two economic signals via addition or subtraction, ensure both terms operate within the same normalized mathematical space (e.g., both cross-sectionally ranked, both z-scored, or both standardized ratios). Never subtract raw unranked continuous products directly from bounded quantile rankings.
  ```

---

## 3. Tiêu chí Nghiệm thu & Kiểm chứng (Acceptance Criteria & Verification)

1. `check_homogeneous_quantile_alignment` bắt chính xác các biểu thức lệch không gian phân vị (`subtract(rank(...), multiply(returns, ...))`) và chấp thuận các biểu thức đồng nhất (`subtract(group_rank(...), group_rank(...))` hoặc `subtract(zscore(...), zscore(...))`).
2. Bộ kiểm tra linter prompt (`test_prompt_lint_comprehensive.py`) đạt 100% PASS (Zero sample alpha, 100% English, zero magic numbers).
3. Toàn bộ test suite unit tests đạt 100% PASS (`exit code 0`).
