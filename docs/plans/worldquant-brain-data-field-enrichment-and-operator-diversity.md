# Kế hoạch Triển khai — Làm giàu Kho Trường Dữ liệu và Đa dạng hóa Toán tử FASTEXPR

**Trạng thái:** APPROVED — Chuẩn bị triển khai có kiểm chứng  
**Ngày cập nhật:** 2026-09-06  
**Mục tiêu:** Kế hoạch thực thi TDD Red-Green-Refactor chi tiết cho 4 giai đoạn: (1) Bổ sung 6 trường Options / Implied Volatility vào Catalog và Compiler, (2) Tích hợp nhóm Options vào Prompt Field Stratification, (3) Nâng cấp Hướng dẫn Khám phá Ghép cặp Chéo Dataset (Cross-Dataset Exploration Guidance) trung lập, và (4) Mở rộng Giám sát Đa dạng Cấu trúc AST & Đa dạng Trường Dữ liệu.  
**Nguồn tham chiếu:**
- Đặc tả kỹ thuật `docs/specs/worldquant-brain-data-field-enrichment-and-operator-diversity.md`
- Quyết định kiến trúc `docs/decisions/worldquant-brain-data-field-enrichment-and-operator-diversity.md`
- `src/brain_research/domain/catalog_data.py`
- `src/brain_research/domain/alpha.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/application/generation.py`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`

**Assumption:**
1. Tuân thủ chuẩn Python 3.14, quản lý bởi `uv`.
2. Giữ vững 100% nguyên tắc Immutability, TDD Red-Green-Refactor và Expression-Neutrality.
3. Không sửa các file trong thư mục vendor `.claude/`.

**Người/agent tạo:** Architect Agent & Claude Code  
**Change log:** 2026-09-06 — Khởi tạo kế hoạch triển khai TDD chi tiết.

---

## 1. Phân chia Cấu trúc Công việc (Work Breakdown Structure)

```
                                    +-------------------------------------------------------+
                                    | Giai đoạn 1: Chuẩn bị & TDD Red Suite                 |
                                    |  - Viết test kiểm tra Options trong catalog           |
                                    |  - Viết test ExpressionCompiler validate Options fields|
                                    |  - Viết test _select_prompt_fields bốc trường Options |
                                    |  - Viết test arity & syntax cho ts_regression,        |
                                    |    trade_when, bucket, signed_power                   |
                                    +---------------------------+---------------------------+
                                                                |
                                                                v
                                    +-------------------------------------------------------+
                                    | Giai đoạn 2: Bổ sung Options vào Data Catalog         |
                                    |  - Cập nhật DatasetCategory.OPTIONS (catalog_data.py) |
                                    |  - Thêm 6 fields Options vào BRAIN_FIELDS_CATALOG     |
                                    |  - Cập nhật EXTENDED_DATASET_FIELDS (alpha_agent.py)  |
                                    |  - Cập nhật CORE_PROMPT_FIELDS (generation.py)        |
                                    +---------------------------+---------------------------+
                                                                |
                                                                v
                                    +-------------------------------------------------------+
                                    | Giai đoạn 3: Tối ưu Cross-Dataset Pairing Guidance    |
                                    |  - Bổ sung hướng dẫn ghép cặp chéo trong Prompt       |
                                    |  - Đảm bảo prompt trung lập (không gán tên Archetype) |
                                    |  - Cập nhật example signatures chuẩn FASTEXPR         |
                                    +---------------------------+---------------------------+
                                                                |
                                                                v
                                    +-------------------------------------------------------+
                                    | Giai đoạn 4: Nâng cấp Giám sát Đa dạng Hóa sau Sinh   |
                                    |  - Cập nhật assess_expression_diversity()             |
                                    |  - Tính toán non_price_field_ratio & AST diversity    |
                                    +---------------------------+---------------------------+
                                                                |
                                                                v
                                    +-------------------------------------------------------+
                                    | Giai đoạn 5: Kiểm thử Tích hợp & Kiểm toán Hoàn tất   |
                                    |  - Chạy full unit test suite                          |
                                    |  - uv run ruff check src tests main.py                |
                                    |  - uv run mypy src/brain_research main.py             |
                                    |  - Báo cáo kết quả và dọn dẹp .local/                 |
                                    +-------------------------------------------------------+
```

---

## 2. Chi tiết Từng Giai đoạn và Task Triển khai

### Giai đoạn 1: Chuẩn bị & TDD Red Suite (Viết Unit Tests trước)
- **Mục tiêu:** Tạo bộ kiểm thử độc lập mô tả chính xác yêu cầu mới trước khi chỉnh sửa mã nguồn.
- **Task 1.1:** Tạo file test mới `tests/unit/test_options_catalog_and_diversity.py`:
  - `test_options_fields_in_catalog`: Kiểm tra `default_catalog()` có chứa đầy đủ 6 trường Options (`iv_skew`, `implied_volatility_call_30`, `implied_volatility_put_30`, `call_breakeven`, `put_call_ratio`, `option_volume`).
  - `test_options_expression_compilation`: Kiểm tra `ExpressionCompiler(default_catalog()).validate(...)` trả về `valid=True` đối với biểu thức:
    - `group_rank(iv_skew)`
    - `signed_power(ts_zscore(put_call_ratio, 20), 0.5)`
    - `ts_regression(returns, group_mean(returns, 1, market), 60, 0)`
    - `trade_when(greater(option_volume, adv20), group_rank(returns), -1)`
  - `test_select_prompt_fields_includes_options`: Kiểm tra `_select_prompt_fields()` chọn được ít nhất 1 trường Options khi đưa packet nghiên cứu tổng quát.
  - `test_prompt_expression_neutrality`: Kiểm tra Prompt được tạo ra không chứa danh xưng cố định ("Archetype 1", "Archetype 2", v.v.) và tuân thủ Spec `worldquant-brain-expression-neutral-generation.md`.

### Giai đoạn 2: Bổ sung Options vào Data Catalog & Compiler
- **Mục tiêu:** Mở rộng không gian trường dữ liệu hợp lệ cho toàn bộ pipeline.
- **Task 2.1:** Sửa `src/brain_research/domain/catalog_data.py`:
  - Thêm `OPTIONS = "OPTIONS"` vào `DatasetCategory`.
  - Khai báo 6 trường Options vào `BRAIN_FIELDS_CATALOG` với metadata đầy đủ (`category`, `data_type="matrix"`, `unit`, `recommended_operators`).
- **Task 2.2:** Sửa `src/brain_research/agents/alpha_agent.py`:
  - Thêm 6 trường vào `EXTENDED_DATASET_FIELDS`.
- **Task 2.3:** Sửa `src/brain_research/application/generation.py`:
  - Thêm 6 trường vào `CORE_PROMPT_FIELDS`.
  - Đảm bảo `_select_prompt_fields()` xử lý danh mục `options` một cách tự nhiên trong vòng lặp round-robin.

### Giai đoạn 3: Cập nhật Cross-Dataset Pairing Guidance trong Prompt
- **Mục tiêu:** Định hướng LLM kết hợp dữ liệu thay thế với giá/khối lượng mà không ép khuôn mẫu.
- **Task 3.1:** Cập nhật `system_prompt` trong `src/brain_research/application/generation.py`:
  - Thêm đoạn hướng dẫn trung lập về việc kết hợp chéo đa nhóm dữ liệu (`ANALYST_ESTIMATES`, `NEWS_SENTIMENT`, `MICROSTRUCTURE_SHORT`, `OPTIONS`) với tín hiệu kỹ thuật.
  - Nhắc nhở về cú pháp chuẩn: `ts_regression` cần 3-4 tham số và dùng `group_mean(returns, 1, market)` làm thị trường thay vì các biến không tồn tại.

### Giai đoạn 4: Nâng cấp Giám sát Đa dạng Hóa sau Sinh
- **Mục tiêu:** Cung cấp số liệu phân tích đa dạng hóa chi tiết để feedback cho memory loop.
- **Task 4.1:** Sửa `assess_expression_diversity()` trong `src/brain_research/agents/alpha_agent.py`:
  - Đếm số lượng category xuất hiện, tỷ lệ non-price fields, và số cấu trúc AST khác nhau.

### Giai đoạn 5: Kiểm thử Tích hợp & Kiểm toán Hoàn tất
- **Mục tiêu:** Xác minh tính toàn vẹn của mã nguồn, kiểm tra lint, type check và xuất báo cáo.
- **Task 5.1:** Chạy `uv run pytest tests/unit/test_options_catalog_and_diversity.py -q`.
- **Task 5.2:** Chạy toàn bộ unit test suite: `uv run pytest tests/unit -m "not slow" -q`.
- **Task 5.3:** Chạy static check: `uv run ruff check src tests main.py` và `uv run mypy src/brain_research main.py`.

---

## 3. Tiêu chí Nghiệm thu (Acceptance Criteria)

| Tiêu chí | Điều kiện đạt | Phương pháp kiểm chứng |
|---|---|---|
| **Catalog Options** | 6 trường Options có mặt trong catalog và được load bởi `default_catalog()`. | Test `test_options_fields_in_catalog` PASS |
| **Compiler Validity** | `ExpressionCompiler` validate thành công các biểu thức chứa `iv_skew`, `put_call_ratio`, `trade_when`, `ts_regression`. | Test `test_options_expression_compilation` PASS |
| **Prompt Inclusion** | `_select_prompt_fields` đưa trường Options vào danh sách `Allowed fields`. | Test `test_select_prompt_fields_includes_options` PASS |
| **Prompt Neutrality** | Prompt không vi phạm Spec (không chứa danh sách 4 archetype ép buộc). | Test `test_prompt_expression_neutrality` PASS |
| **Chất lượng Code** | Ruff 0 lỗi, Mypy 0 lỗi, toàn bộ test suite pass. | CLI checks chuẩn |

---

## 4. Kế hoạch Rollback và Điều kiện Dừng (Stop Conditions)

- **Điều kiện dừng khẩn cấp:**
  - Nếu việc thêm trường Options làm thay đổi snapshot hoặc làm gãy các test fixture serialization trong database/alembic.
  - Nếu unit test nào của pipeline LLM phụ thuộc vào số lượng trường chính xác bị lệch ngoài dung sai `max_fields`.
- **Cơ chế Rollback:**
  - Git revert các thay đổi trong `catalog_data.py`, `alpha_agent.py`, `generation.py`.
  - Giữ lại tài liệu đặc tả và quyết định kiến trúc để hoàn thiện thêm trước khi thử lại.
