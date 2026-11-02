# Quyết định Kiến trúc 133: Loại Bỏ Trường Sự Kiện (`is_event`) Trong Tổng Hợp Nghiên Cứu và Cổng Kiểm Tra Hợp Đồng Phân Bổ (`Allocation Contract`)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-29  
**Tác giả / Agent:** Principal Quantitative Architect & System Engineer  
**Mục tiêu:** Giải quyết triệt để lỗi chặn mô phỏng `ALLOCATION_CONTRACT_ALLOCATION_FIELDS_MISSING` tại node `browser_simulate` phát hiện qua kiểm toán Trace `be0371f983c96b2d8aa28d7a7da269f3`. Lọc bỏ các trường `is_event = True` và dữ liệu chú thích `fundamental2` ngay từ bước tìm kiếm vector trong `research_synthesis.py`, đồng thời đồng bộ hóa `_allocation_contract_mismatches()` trong `hypothesis_contract.py` để miễn trừ các trường `is_event` và `unresolved_allocation_fields` đã bị `AlphaGenerator` loại bỏ hợp lệ.  
**Nguồn tham chiếu:**
- `docs/plans/2026-09-29-event-field-exclusion-in-research-synthesis-and-allocation-contract.md`
- `docs/decisions/132-fundamental6-canonical-coverage-calibration-and-footnote-exclusion.md`
- Kiểm toán thực nghiệm Trace: `be0371f983c96b2d8aa28d7a7da269f3`
**Phạm vi tác động:**
- `src/brain_research/application/research_synthesis.py`
- `src/brain_research/graph/nodes/hypothesis_contract.py`
- `tests/unit/test_event_field_allocation_contract.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong Trace `be0371f983c96b2d8aa28d7a7da269f3`:
- Toàn bộ 20 trường được chọn vào Prompt của `expression_agent` đều đạt chuẩn cao (8 chỉ tiêu BCTC chính của `fundamental6`, các trường `option9`, `model51`, `pv1` đạt độ phủ $97.5\% - 100\%$).
- Tuy nhiên, khi đi đến `browser_simulate`, ứng viên bị chặn (`status: BLOCKED`) bởi lỗi:
  `ALLOCATION_CONTRACT_ALLOCATION_FIELDS_MISSING:current_to_moving_volume_ratio_2_1555,stddev_of_trading_volume_filter,thirty_day_moving_average_volume,thirty_day_moving_average_volume_3,trading_volume_standard_deviation_2,vwap_post_session_2_1555`
- **Chuỗi nguyên nhân:**
  1. Tại `research_synthesis.py`, hàm `search_vector_datafields()` tìm kiếm trong Qdrant Vector DB và trả về 6 trường thuộc dataset `news12` có `is_event = True` (`data_type = vector`), rồi đưa thẳng vào `packet.target_field_keywords`.
  2. Tại `hypothesis_contract.py`, `_sync_allocation_contract_with_hypothesis()` gán `target_field_keywords` vào `allocation_contract["candidate_fields"]`.
  3. Tại `generation.py`, `AlphaGenerator` loại bỏ 6 trường `is_event = True` khỏi `allocation_candidate_fields` (vì biểu thức FASTEXPR thông thường không thể dùng trường event) và ghi chúng vào `unresolved_allocation_fields`.
  4. Tại `browser_simulate`, hàm `_allocation_contract_mismatches()` tính `expected_candidate_field_keys = allocation_hint_keys & catalog_field_keys` mà không trừ đi `unresolved_allocation_keys` và các trường `is_event`, dẫn đến báo lỗi thiếu 6 trường event này.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Lọc Sạch Kết Quả Vector Search Tại `research_synthesis.py`
- Trong `synthesize_research_packet_from_llm_idea()` (`src/brain_research/application/research_synthesis.py`):
  - Khi duyệt kết quả trả về từ `search_vector_datafields(q, top_k=10)`:
  - Kiểm tra đối chiếu với `catalog`:
    - Loại bỏ trường có `is_event == True`.
    - Loại bỏ trường thuộc `fundamental2` (`subcategory == "Footnotes"`, tiền tố `fn_`, `fnd2_`, `deferred_tax`).
    - Loại bỏ trường có độ phủ hiệu dụng `< 0.65`.

### 2.2. Đồng Bộ Hóa `_allocation_contract_mismatches()` Tại `hypothesis_contract.py`
- Trong `_allocation_contract_mismatches()` (`src/brain_research/graph/nodes/hypothesis_contract.py`):
  - Xác định tập `event_field_keys` từ `current.catalog.fields` (các trường có `is_event == True`).
  - Khi tính `expected_candidate_field_keys`:
    ```python
    expected_candidate_field_keys = (
        (allocation_hint_keys & catalog_field_keys)
        - unresolved_allocation_keys
        - event_field_keys
    )
    ```
  - Đảm bảo mọi trường `is_event` hoặc trường đã được phân loại vào `unresolved_allocation_fields` sẽ không bao giờ gây lỗi chặn giả tại `browser_simulate`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Giải phóng hoàn toàn `browser_simulate`:** Ngăn chặn 100% lỗi chặn giả do lệch pha giữa danh sách từ khóa vector search và bộ lọc `regular_inputs_only` của `AlphaGenerator`.
- **Làm sạch `ResearchPacket` từ gốc:** `packet.target_field_keywords` chỉ chứa các từ khóa kinh tế của LLM và các trường matrix/group hợp lệ, độ phủ cao.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria)

1. **Unit Test TDD (`tests/unit/test_event_field_allocation_contract.py`):**
   - Kiểm chứng `_allocation_contract_mismatches()` trả về `[]` (không lỗi) khi `candidate_fields` chứa các trường `is_event = True` đã bị loại khỏi `allocation_candidate_fields`.
   - Kiểm chứng `synthesize_research_packet_from_llm_idea()` lọc bỏ các trường `is_event = True` và `fnd2_*` khỏi `packet.target_field_keywords`.
2. **Linter & Syntax Check:** `uv run ruff check src tests main.py` và `uv run python -m compileall -q src tests main.py` exit code 0.

---

## Bổ sung 2026-10-30: field News kiểu MATRIX không phải field sự kiện

- **Bằng chứng.** Qua 51 run, nhóm News (996 field) chưa từng được dùng. Hàm `_is_event_like_metadata` gắn cờ sự kiện cho mọi field có category hoặc dataset chứa "news", kể cả 146 field MATRIX của `news12` và `news18`. Nhờ vậy bộ lọc `is_valid_alpha_matrix_field` loại chúng. Simulate live 3 field trong số đó (`mean_composite_sentiment_score`, `mean_equity_sentiment_score`, `news_atr_ratio`) đều chạy thành công, phủ khoảng 1,480 mã mỗi phía long và short, giống mọi field matrix theo ngày.
- **Quyết định.** Một field là sự kiện khi platform ghi kiểu event, hoặc khi nó là News kiểu VECTOR (cần toán tử `vec_*`). News MATRIX là dữ liệu cắt ngang bình thường và đi qua cùng bộ lọc độ phủ (≥ 0.65) như mọi field khác: 68 field đạt.
- **Thay đổi.** Sửa `adapters/direct_api/catalog._is_event_like_metadata`; bỏ cờ `is_event` của 146 field trong `data/fields/catalog_snapshot.json`; cập nhật payload `is_event` của chúng trong kho vector `wq_datafields` (kho này chỉ dựng lại khi thiếu điểm, nên phải sửa trực tiếp).
- **Không đổi.** Field VECTOR vẫn bị loại khỏi việc chọn field matrix, và phần lọc kết quả tìm kiếm vector ở mục 2.1 vẫn giữ nguyên.

## Bổ sung 2026-10-30: field nghi vấn sau thất bại chỉ là gợi ý mềm

- **Bằng chứng.** Bước phân tích (`graph/nodes/evaluation_analyze.py`) đưa field từ tag phản tư, thủ phạm chẩn đoán và token của công thức vào `excluded_field_names` sau mỗi đánh giá thất bại. Khoảng 97% thí nghiệm trượt ngưỡng, nên trong run52 mỗi giả thuyết mất 1–2 trong 6–9 field lõi của chính nó chỉ sau vài thí nghiệm (`cashflow_op`, `assets`, `operating_income`, `sales`…), có lúc cả tên universe `top3000`. Refinement thì vẫn đề xuất lại các field của cha.
- **Quyết định ([POLICY:SOFT_CULPRITS]).** Các field đó chỉ được ghi vào `diagnostic_culprits`, là gợi ý trong prompt. Danh sách loại trừ cứng không còn lớn thêm vì hiệu suất kém. Sharpe ≤ −0.5 không còn đánh dấu field của công thức, vì tín hiệu đó giờ được đảo dấu (ADR-219); chỉ `CONCENTRATED_WEIGHT` còn kích hoạt việc gom field từ công thức.
