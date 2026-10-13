# Kế Hoạch Triển Khai: Khắc Phục Toàn Diện 7 Điểm Gãy Hệ Thống Từ Trace 4e21340b

**Trạng thái:** PROPOSED  
**Ngày lập:** 2026-10-09  
**Tác giả:** Lead Quantitative Architect & Observability Specialist  
**Mục tiêu:** Khắc phục triệt để 7 điểm gãy kiến trúc, tắc nghẽn hiệu năng, ảo giác trường dữ liệu và bùng nổ chi phí LLM được phát hiện trong báo cáo kiểm toán `docs/reports/audit-trace-4e21340bb6c4a0ae73b841dfd12a96ff.md`.

---

## 1. Tóm Tắt Mục Tiêu & Phạm Vi (Scope)

1. **Fix 1 (Fatal Crash - Theme Contract Mismatch):** Cập nhật `_allocation_contract_mismatches` cho phép `selected_theme` là `None` khi chạy chế độ dataset-driven / v2 exploration (khớp hoàn toàn với ADR-200 và ADR-201).
2. **Fix 2 (Field Hallucination - Data Cartographer):** Bổ sung bộ lọc bắt buộc trong `DataCartographerAgent` và `cartography_nodes.py`: 100% trường dữ liệu trả về trong `DataCartographyContract` phải thuộc `catalog.field_names`.
3. **Fix 3 (Syntax Repair Avalanche - 82 Calls):** Tự động đơn giản hóa và gọt tỉa AST (AST flattening & depth pruning) trong `optimizer.py` và `AlphaRefinement` để đảm bảo độ sâu AST <= 9 trước khi đưa vào compiler validate.
4. **Fix 4 (Concentrated Weight Mitigation):** Bổ sung luật tự động bọc `rank()` hoặc `group_rank()` ở tầng ngoài cùng cho các biểu thức chứa `ts_zscore` hoặc phép chia phân tán (`divide`), chặn đứng tỷ lệ trượt 56.8% do `CONCENTRATED_WEIGHT`.
5. **Fix 5 (Orphaned Promoted Alphas):** Khi `autonomous_submit_enabled: false`, `submit_preflight` vẫn phải khởi tạo và lưu trữ bản ghi `SubmissionOperationRecord` với trạng thái `PENDING_APPROVAL` vào SQLite/Postgres để CLI `approve-submit` quản lý được.
6. **Fix 6 (Tracing Synchronization):** Phát sinh trace span chu kỳ nội bộ (`iteration_cycle`) mỗi khi `research_decision` lặp lại vòng tối ưu hóa bên trong LangGraph, chấm dứt việc treo span 5 giờ 21 phút.
7. **Fix 7 (Reflection Token Optimization):** Tinh gọn prompt của `finding_synthesis_reflection`, chuyển hóa kết quả thành các ràng buộc kỹ thuật có cấu trúc (`ReflectionDirectives`) thay vì đoạn văn xuôi dài hàng nghìn token.

---

## 2. Các Mẫu Thiết Kế Tuân Thủ (Patterns to Mirror)

| Thành phần | Đường dẫn tham chiếu | Quy chuẩn tuân thủ |
|---|---|---|
| **Contract Validation** | `src/brain_research/graph/nodes/hypothesis_contract.py:345` | `_materialize_allocation_contract`: Giữ nguyên dataset metadata |
| **Catalog Validation** | `src/brain_research/application/generation/generator.py:440` | `is_valid_catalog_field`: Lọc giao tập `catalog.field_names` |
| **AST Transformation** | `src/brain_research/domain/ast/transformers.py` | AST Visitor: Biến đổi bất biến (immutability), không mutate |
| **Submission Store** | `src/brain_research/persistence/submissions.py:140` | `SqlAlchemySubmissionStore.save`: Tạo bản ghi idempotency |
| **Tracing Context** | `src/brain_research/application/tracing.py:440` | `set_active_trace_context`: Quản lý span theo ContextVar |

---

## 3. Các Giai Đoạn Triển Khai (Phases)

### Giai Đoạn 1: Vá Điểm Gãy Nghiêm Trọng (P0 - Fix Crash & Data Integrity)
- **Task 1.1:** Cập nhật `src/brain_research/graph/nodes/hypothesis_contract.py`
  - Trong `_allocation_contract_mismatches`: Nếu `contract.get("target_datasets")` hoặc `contract.get("dataset_capabilities_brief")` tồn tại hoặc chế độ thám hiểm dataset được kích hoạt (ADR-200/201), không trả về lỗi `ALLOCATION_CONTRACT_THEME_MISSING` khi `raw_theme` là `None`.
  - Viết test unit kiểm chứng trong `tests/unit/test_dataset_driven_contract_mismatches.py`.
- **Task 1.2:** Cập nhật `src/brain_research/agents/data_cartographer/agent.py`
  - Sau khi LLM trả về `DataCartographyContract`, lọc:
    `verified_fields = [f for f in contract.final_selected_fields if f in catalog_field_set]`.
    Nếu thiếu trường, tự động bổ sung từ danh sách trường hợp lệ đã tìm thấy (`candidate_pool`).
  - Viết test unit kiểm chứng trong `tests/unit/test_cartographer_field_hallucination_filter.py`.

### Giai Đoạn 2: Tối Ưu Hóa Tỷ Lệ Đạt Chuẩn & Trọng Số (P1 - Performance & Accuracy)
- **Task 2.1:** Vá lỗi `CONCENTRATED_WEIGHT` trong bộ sinh & optimizer
  - Cập nhật prompt directives và logic hậu xử lý AST trong `src/brain_research/application/generation/generator.py` và `src/brain_research/application/optimizer.py`: Tự động áp dụng `rank()` hoặc chuẩn hóa phân phối nếu biểu thức dùng `ts_zscore` hoặc `divide` không có rank bọc ngoài.
  - Viết test unit kiểm chứng trong `tests/unit/test_concentrated_weight_mitigation.py`.
- **Task 2.2:** Ngăn chặn bùng nổ AST Depth & Syntax Repair
  - Bổ sung cơ chế `flatten_nested_wrappers` và `prune_ast_depth(max_depth=9)` trước khi chuyển giao candidate sang validator.
  - Viết test unit kiểm chứng trong `tests/unit/test_ast_depth_pruning_and_repair_reduction.py`.

### Giai Đoạn 3: Hoàn Thiện Quy Trình Phê Duyệt & Viễn Trắc (P2 - Lifecycle & Observability)
- **Task 3.1:** Lưu trữ Harvested Alphas trong `submit_preflight`
  - Cập nhật `src/brain_research/graph/nodes/decision_promotion.py`: Khi candidate đạt `PROMOTED` mà `autonomous_submit_enabled: false`, lưu `SubmissionOperationRecord` vào DB với status `PENDING_APPROVAL` và alpha ID tương ứng.
  - Viết test unit kiểm chứng trong `tests/unit/test_promoted_alpha_harvest_persistence.py`.
- **Task 3.2:** Tách span vòng lặp nội bộ trong Tracing & Tinh gọn Reflection
  - Cập nhật `tracing.py` để tạo `cycle_span` con cho mỗi vòng lặp `research_decision`.
  - Giảm thiểu prompt `finding_synthesis_reflection` và cô đọng output thành cấu trúc ngắn gọn.
  - Viết test unit kiểm chứng trong `tests/unit/test_tracing_cycle_spans.py`.

---

## 4. Kiểm Thử & Nghiệm Thu (Validation Plan)

```bash
# 1. Kiểm tra Unit Tests các module đã sửa
uv run pytest tests/unit/test_dataset_driven_contract_mismatches.py -q
uv run pytest tests/unit/test_cartographer_field_hallucination_filter.py -q
uv run pytest tests/unit/test_concentrated_weight_mitigation.py -q
uv run pytest tests/unit/test_ast_depth_pruning_and_repair_reduction.py -q
uv run pytest tests/unit/test_promoted_alpha_harvest_persistence.py -q

# 2. Chạy toàn bộ test suite nhanh
uv run pytest tests/unit -m "not slow" -q

# 3. Kiểm tra Linting và Type Checking toàn dự án
uv run ruff check src tests
uv run mypy src/brain_research main.py
```

---

## 5. Đánh Giá Rủi Ro (Risk Assessment)

| Rủi ro | Mức độ | Biện pháp giảm thiểu |
|---|---|---|
| Lọc bỏ trường ảo giác làm rỗng danh sách trường | Thấp | Tự động fallback nạp trường từ `candidate_pool` đã được kiểm chứng catalog. |
| Bọc `rank()` làm thay đổi ý nghĩa kinh tế của alpha | Trung bình | Chỉ áp dụng khi biểu thức có nguy cơ cao (chứa `ts_zscore`/`divide` không có rank bọc ngoài). |
| Ghi nhận `SubmissionOperationRecord` trùng lặp | Thấp | Sử dụng `operation_key` chuẩn hóa idempotency sẵn có trong hệ thống. |
