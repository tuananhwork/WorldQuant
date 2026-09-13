# Kế hoạch Sửa lỗi các LLM Nodes (Borrow Fee Mismatch, Discrete Noise & Proxy Remediation)

- **Trạng thái**: Đang thực hiện (In Progress)
- **Ngày cập nhật**: 2026-09-13
- **Mục tiêu**: Khắc phục 4 vấn đề chính được phát hiện qua audit 3 LLM Nodes:
  1. Loại bỏ mâu thuẫn Borrow Fee / Securities Lending trong `theme_diversification.py` & `autonomous.py`, ngăn chặn việc ánh xạ sai sang `debt_stated_interest_rate_pct`.
  2. Thêm chỉ thị rào chắn chống hàm rời rạc (`if_else` / `and`) gây đứt gãy tín hiệu và lỗi `CONCENTRATED_WEIGHT` trong `generation.py` & `context_compiler.py`.
  3. Xử lý trùng lặp tiêu đề mặc định (`Large Language Model-Driven...`) khi fallback packet được sử dụng trong `autonomous.py`.
  4. Cải tiến truyền dẫn `excluded_field_names` và `remediation_directives` trong `dynamic_diagnostic.py` để sửa dứt điểm lỗi proxy mismatch ngay trong vòng lặp kế tiếp.

## Phạm vi Thay đổi (Scope)
- `src/brain_research/application/theme_diversification.py`
- `src/brain_research/domain/catalog_data.py`
- `src/brain_research/graph/autonomous.py`
- `src/brain_research/application/generation.py`
- `src/brain_research/application/context_compiler.py`
- `src/brain_research/application/dynamic_diagnostic.py`
- Unit tests mới trong `tests/unit/test_llm_nodes_remediation.py`

## Tiêu chí Nghiệm thu (Acceptance Criteria)
1. Unit tests kiểm tra `ThemeBanditEngine` và catalog intent filtering không chứa `borrow_fee` hay securities lending fields.
2. Unit tests kiểm tra prompt generation chứa cảnh báo chống `if_else` rời rạc.
3. Unit tests kiểm tra `_sanitize_fallback_hypothesis_statement` tạo tiêu đề độc nhất và sạch sẽ từ fallback packet.
4. Unit tests kiểm tra `excluded_field_names` được truyền chính xác tới prompt khi xảy ra proxy mismatch.
5. Tất cả unit tests (`uv run pytest tests/unit -m "not slow" -q`) và ruff check (`uv run ruff check src tests main.py`) vượt qua 100%.
