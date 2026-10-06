# Quyết định Kiến trúc 164: Đồng Bộ Hợp Đồng catalog_supported Giữa Vector Field Retrieval (VFR) Và Generator

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-06  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Khắc phục triệt để lỗi đứt gãy hợp đồng dữ liệu giữa `formatting.py` và `generator.py` phát hiện qua kiểm toán Trace `e245d5c14f074492b5b19dfcde5ccbb1` (Run `run-245b00b8-495e-43a1-8902-8b45c2609ce6`), loại bỏ rào cản `CatalogContextUnsupportedError` vô lý khiến `expression_agent` bị `BLOCKED` và không sinh bất kỳ biểu thức/mô phỏng nào.  
**Nguồn tham chiếu:** ADR-158, ADR-162; Báo cáo kiểm toán Trace `e245d5c14f074492b5b19dfcde5ccbb1`; `src/brain_research/application/generation/formatting.py`; `src/brain_research/application/generation/generator.py`.  
**Phạm vi tác động:** `src/brain_research/application/generation/formatting.py`, `src/brain_research/application/generation/generator.py`, `tests/unit/`.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong đợt chạy tự trị với Trace `e245d5c14f074492b5b19dfcde5ccbb1` (3 iterations), toàn bộ 3 iterations đều kết thúc ngay tại `expression_agent` với trạng thái `BLOCKED` và ứng viên `PENDING_GENERATION`. Không có bất kỳ biểu thức nào được sinh ra, 0 mô phỏng sàn và 0 lượt đánh giá (tỷ lệ mô phỏng 0%).

Kiểm toán truy vết sâu cho thấy:
1. Động cơ tìm kiếm trường theo vector ngữ nghĩa (VFR - Pure Vector-Semantic Field Retrieval) tại `formatting.py:419` hoạt động chính xác và đã trả về 6 trường dữ liệu hợp lệ (`fn_accrued_liab_curr_a`, `fn_op_lease_rent_exp_a`, `implied_volatility_mean_skew_20`, `analyst_revision_rank_derivative`, `cap`, `subindustry`).
2. Tuy nhiên, khi trả về `CompatibleFieldList`, từ điển `compatibility` tại `formatting.py:444` chỉ gán `"is_supported": True`, `"compatibility_score": 1.0` mà bỏ sót cờ `"catalog_supported": True`.
3. Tại `generator.py:994-1002`, logic kiểm tra hợp đồng phân bổ cơ hội:
   ```python
   if has_missing_mandatory or (
       allocation_contract_data and not compat_dict.get("catalog_supported", False)
   ):
       raise CatalogContextUnsupportedError(...)
   ```
   Vì đây là phiên chạy tự trị có `allocation_contract_data`, và `catalog_supported` bị thiếu nên mặc định là `False`, `generator.py` đã ném ngoại lệ `CatalogContextUnsupportedError` trước khi kịp gọi LLM sinh biểu thức.
4. Node `expression_agent` bắt ngoại lệ này, chuyển trạng thái sang `BLOCKED`, khiến router LangGraph điều hướng thẳng sang `persist_memory` và ngắt iteration.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Bổ sung `"catalog_supported": True` trong nhánh VFR (`formatting.py`)**:
   Khi `retrieve_fields_by_vector_descriptions` trả về đủ $\ge 4$ trường dữ liệu đạt chuẩn catalog, từ điển `compatibility` bắt buộc phải khai báo tường minh `"catalog_supported": True`.
2. **Đồng bộ hóa điều kiện kiểm tra `is_catalog_supported` (`generator.py`)**:
   Cho phép công nhận `is_supported = True` làm căn cứ hợp lệ cho `catalog_supported`:
   ```python
   is_catalog_supported = bool(
       compat_dict.get("catalog_supported", False)
       or compat_dict.get("is_supported", False)
   )
   compat_dict["catalog_supported"] = is_catalog_supported
   if has_missing_mandatory or (
       allocation_contract_data and not is_catalog_supported
   ):
       raise CatalogContextUnsupportedError(...)
   ```

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực**: Thông suốt 100% dòng dữ liệu từ VFR sang LLM Alpha Generator; chấm dứt tình trạng `expression_agent` bị `BLOCKED` do lỗi thiếu cờ hợp đồng nội bộ.
- **Rủi ro**: Không có rủi ro về độ an toàn thuật toán, vì các trường VFR đã qua bộ lọc nghiêm ngặt về scope, coverage, delay, universe và blacklist.

---

## 4. Tiêu chí Nghiệm thu (Acceptance Criteria)

1. `_select_prompt_fields` khi kích hoạt VFR trả về `CompatibleFieldList` với `compatibility["catalog_supported"] is True`.
2. `AlphaGenerator.generate_batch` tiếp nhận `CompatibleFieldList` có `is_supported=True` cùng `allocation_contract_data` mà không ném `CatalogContextUnsupportedError`.
3. Toàn bộ unit tests mới và cũ đạt 100% PASS.
