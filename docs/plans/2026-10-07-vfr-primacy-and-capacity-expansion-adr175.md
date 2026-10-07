# Kế Hoạch Triển Khai: Xác Lập Quyền Ưu Tiên Vector RAG (VFR Primacy) Và Mở Rộng Dung Lượng Trường Trong Prompt (ADR-175)

**Trạng thái:** DRAFT  
**Ngày tạo:** 2026-10-07  
**Tác giả:** AI Agent  
**Mục tiêu:** Khắc phục triệt để lỗi "lệch pha trường dữ liệu" khiến 58/58 alphas bị loại trong trace `f9de9e0b`; xóa bỏ bẫy `max_prompt_cap = 8` khi horizon ngắn; ưu tiên 100% các trường do Vector RAG (VFR) tìm kiếm theo đúng từng ý niệm của giả thuyết kinh tế; bảo đảm các trường cốt lõi như `implied_volatility_mean_skew_20`, `anl4_cfps`, `cashflow_op` không bao giờ bị cắt cụt khỏi prompt.  
**Tham chiếu:** ADR-165, ADR-170, ADR-171, ADR-174, ADR-175; `docs/dev_rules/LLM_PROMPT_RULES.md`.  
**Phạm vi thay đổi:**
- `src/brain_research/application/generation/generator.py`
- `src/brain_research/application/generation/formatting.py`
- `src/brain_research/application/context_compiler.py`
- `tests/unit/test_vfr_primacy_and_capacity_adr175.py`

---

## 1. Phân Tích Điểm Gãy Cần Sửa Đổi

| Vị trí | Đoạn code hiện tại | Hậu quả thực tế | Giải pháp sửa đổi |
|---|---|---|---|
| `generator.py` (L549) | `max_prompt_cap = 8 if short_horizon else 20` | Cắt cụt danh sách trường xuống còn 8 trường khi horizon $le 5$ ngày | Nâng trần cho phép linh hoạt **18 đến 24 trường** (`max_prompt_cap = 20`). Không phân biệt đối xử horizon ngắn. |
| `generator.py` (L550-556) | Ghép `prompt_contract_fields` (từ regex cũ) lên trước `prompt_fields` (từ VFR) | Regex cũ chiếm 5/8 slots, VFR chỉ còn 3 slots $ightarrow$ gạt bay trường Option Skew | **Đảo ngược thứ tự**: Đặt trường VFR làm ưu tiên số 1 (`primary`). Regex cũ chỉ là thứ cấp. |
| `generator.py` (L564-573) | `is_field_incompatible_with_short_horizon` lọc bỏ trường | Gạt nhầm các trường option skew và fundamental ra khỏi short horizon | Giữ lại các trường có trong `target_data_descriptions` của hypothesis. |
| `context_compiler.py` (L1638) | Gom cụm và cắt danh sách phẳng | Các trường phụ của Price Volume lấn át trường chuyên biệt Option | Bảo đảm mỗi ý niệm nguyên tử trong `target_data_descriptions` có ít nhất 1-2 trường đại diện. |

---

## 2. Các Bước Triển Khai Tuần Tự (Phase Breakdown)

### Phase 1: Viết Unit Tests TDD (RED)
- Tạo `tests/unit/test_vfr_primacy_and_capacity_adr175.py`:
  1. `test_vfr_fields_never_truncated_by_short_horizon`: Kiểm chứng khi horizon = 5 ngày, các trường VFR như `implied_volatility_mean_skew_20` vẫn lọt trọn vẹn vào prompt.
  2. `test_vfr_primacy_over_legacy_intent_mapper`: Kiểm chứng trường VFR được xếp trước, regex cũ không được cướp chỗ.
  3. `test_prompt_field_capacity_expanded_to_20`: Kiểm chứng dung lượng trường trong prompt đạt 18-20 trường.

### Phase 2: Nâng Cấp `generator.py` (GREEN)
- Sửa hàm `generate()` trong `src/brain_research/application/generation/generator.py`:
  - Đặt `max_prompt_cap = 20` (bỏ trần 8).
  - Ưu tiên `prompt_fields` (từ VFR) trước `prompt_contract_fields`.
  - Bảo tồn toàn vẹn các trường do VFR trả về.

### Phase 3: Hoàn Thiện Cơ Chế Bảo Lưu Phân Tầng Trong `context_compiler.py`
- Đảm bảo `retrieve_fields_by_vector_descriptions` trả về đủ trường đại diện cho từng mô tả nguyên tử (`target_data_descriptions`).

### Phase 4: Kiểm Thử Toàn Diện & Chạy Lượt Mới
- Chạy unit tests: `uv run pytest tests/unit/test_vfr_primacy_and_capacity_adr175.py -v`.
- Chạy suite kiểm tra hồi quy: `uv run pytest tests/unit/ -k "adr1" -q`.
- Khởi chạy lượt nghiên cứu mới và audit trace.
