# Kế Hoạch Triển Khai: Miễn Trừ Kiểm Tra Độ Phủ Đối Với Các Ý Niệm (Intents) Không Có Trường Dữ Liệu Trong Catalog (ADR-153)

**Ngày lập:** 2026-10-01  
**Trạng thái:** IN_PROGRESS  
**Tác giả:** Lead Quantitative Validation Engineer & System Architect  
**Quyết định kiến trúc tham chiếu:** [`docs/decisions/153-exempt-unsupported-intents-from-preflight-gate.md`](../decisions/153-exempt-unsupported-intents-from-preflight-gate.md)

---

## 1. Mục tiêu & Phạm vi

Khắc phục triệt để bẫy nghịch lý logic Catch-22 tại cổng tiền kiểm `ExpressionFeasibilityGate.check`:
1. Khi Catalog không có trường dữ liệu cho một intent (`mapping_kind == UNSUPPORTED`), cổng tiền kiểm không được yêu cầu biểu thức phải chứa intent đó.
2. Biểu thức chỉ cần bao phủ các ý niệm thực sự được Catalog hỗ trợ (`supported_required_intents`) là đủ điều kiện để mô phỏng trên sàn Brain.
3. Cho phép `is_transferable` khi `intent_map.status` là `PARTIAL` và có ít nhất một intent hợp lệ được bao phủ.

---

## 2. Kế Hoạch Triển Khai (TDD)

### Bước 1: Tạo Test Suite `tests/unit/test_unsupported_intents_exemption_adr153.py`
- Test 1: Khi một intent trong thẻ yêu cầu là unsupported (Catalog không có trường), biểu thức chứa trường hợp lệ của các intent còn lại vẫn đạt `simulation_allowed = True` và không bị chặn bởi `REQUIRED_INTENT_COVERAGE`.
- Test 2: Khi biểu thức thiếu cả intent mà Catalog CÓ hỗ trợ, `ExpressionFeasibilityGate` vẫn chặn chính xác với `REQUIRED_INTENT_COVERAGE`.

### Bước 2: Cập Nhật `ExpressionFeasibilityGate.check` Trong `pipeline_contracts.py`
- Tính toán `supported_required_intents` loại bỏ các intent `UNSUPPORTED`.
- Cập nhật điều kiện `is_transferable` cho `PARTIAL` maps có `covered_intents`.

### Bước 3: Kiểm Thử Toàn Diện & Linting
- Chạy toàn bộ test suites, `ruff check`, và `compileall`.
