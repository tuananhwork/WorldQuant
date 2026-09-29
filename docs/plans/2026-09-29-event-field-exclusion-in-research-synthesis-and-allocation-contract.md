# Kế hoạch Triển khai: Loại Bỏ Trường Sự Kiện (`is_event`) Trong Tổng Hợp Nghiên Cứu và Cổng Kiểm Tra Hợp Đồng Phân Bổ (`Allocation Contract`)

**Trạng thái:** APPROVED  
**Ngày tạo:** 2026-09-29  
**Tác giả / Role:** Principal Quantitative Architect & System Engineer  
**Mục tiêu:** Khắc phục triệt để lỗi `ALLOCATION_CONTRACT_ALLOCATION_FIELDS_MISSING` tại node `browser_simulate` phát hiện qua Trace `be0371f983c96b2d8aa28d7a7da269f3`:
1. Chặn rò rỉ các trường `is_event = True`, `fundamental2` (`fnd2_*`, `fn_*`), và trường độ phủ thấp ngay từ lúc tìm kiếm Vector DB trong `research_synthesis.py`.
2. Đồng bộ hóa hàm `_allocation_contract_mismatches()` trong `hypothesis_contract.py` để loại trừ các trường `is_event = True` và `unresolved_allocation_fields` khỏi danh sách trường bắt buộc (`expected_candidate_field_keys`), đồng nhất với logic lọc của `AlphaGenerator`.

---

## 1. Phạm vi & Giả định

- **File tác động:**
  - `src/brain_research/application/research_synthesis.py`
  - `src/brain_research/graph/nodes/hypothesis_contract.py`
  - `tests/unit/test_event_field_allocation_contract.py`
  - `docs/decisions/133-event-field-exclusion-in-research-synthesis-and-allocation-contract.md`
  - `docs/decisions/README.md`

---

## 2. Kế hoạch Thực hiện (TDD Red-Green-Refactor)

### Bước 1: Docs-First & TDD (Pha Red)
- Tạo ADR-133 và cập nhật `docs/decisions/README.md`.
- Viết unit test `tests/unit/test_event_field_allocation_contract.py` kiểm tra:
  - Khi `allocation_contract["candidate_fields"]` chứa các trường `is_event = True` (như `current_to_moving_volume_ratio_2_1555`) đã bị `AlphaGenerator` loại khỏi `allocation_candidate_fields` và đưa vào `unresolved_allocation_fields`, hàm `_allocation_contract_mismatches()` không được báo lỗi `ALLOCATION_CONTRACT_ALLOCATION_FIELDS_MISSING`.
  - Khi `research_synthesis.py` nhận kết quả từ `search_vector_datafields` có chứa trường `is_event = True` hoặc `fnd2_*`, các trường đó phải bị lọc bỏ khỏi `packet.target_field_keywords`.

### Bước 2: Triển khai Mã Nguồn (Pha Green)
- Cập nhật `src/brain_research/application/research_synthesis.py` và `src/brain_research/graph/nodes/hypothesis_contract.py`.

### Bước 3: Kiểm chứng & Commit
- Chạy pytest, ruff, compileall và commit sạch worktree.
