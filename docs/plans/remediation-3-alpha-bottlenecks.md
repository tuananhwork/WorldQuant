# KẾ HOẠCH KHẮC PHỤC TRIỆT ĐỂ 3 ĐIỂM NGHẼN TỔNG HỢP ALPHA TỰ ĐỘNG

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-12  
**Mục tiêu:** Khắc phục triệt để 3 điểm nghẽn kiến trúc và prompt đã được audit xác thực:
1. Gỡ bỏ ép buộc "tất cả intent phải xuất hiện trong từng expression đơn lẻ", chuyển sang batch-level coverage và nới lỏng ExpressionFeasibilityGate.
2. Xóa bỏ hoàn toàn lệnh cấm cứng vi phạm quy chuẩn "maximum 2 rank calls per expression" khỏi System Prompt và bổ sung test chặn chèn lại.
3. Sửa thuật toán cấp phát dữ liệu trong `context_compiler.py`: luôn bảo lưu hạn ngạch Fundamental Anchor (>= 15%), ưu tiên trường Canonical khi trùng metric stem, chuẩn hóa tokenizer cho cụm từ tài chính (`cash flow` / `cashflow_op`), và phạt điểm các trường vendor prefix/footnote rời rạc.

---

## I. BỐI CẢNH VÀ BẰNG CHỨNG THỰC TẾ

Qua audit 3 subagent độc lập trên các trace `run-live-alpha-17`, `run-live-alpha-18`, `run-live-alpha-19`, `night-20260911-16`:
- **Điểm nghẽn 1:** Prompt tại `generation.py:1962-1970` ra lệnh cứng bắt buộc mọi expression phải chứa đủ 100% intent, kết hợp với gate `pipeline_contracts.py:610-618` chặn đứng biểu thức thanh thoát. Khi card có 8 intent, LLM bị ép buộc xâu chuỗi 8 field vào 1 biểu thức (kitchen-sink) gây triệt tiêu alpha (Sharpe âm hoặc < 0.30).
- **Điểm nghẽn 2:** Tại `generation.py:1837, 2119`, commit `c2897da` đã chèn lén lút lệnh cấm `maximum 2 rank calls per expression`, vi phạm Nguyên tắc 2 & 3 của `docs/dev_rules/LLM_PROMPT_RULES.md` và thoái lui Quyết định Kiến trúc 28. Lệnh cấm này chặn đứng cấu trúc đa nhân tố chuẩn tắc `rank(rank(f1) + rank(f2))`.
- **Điểm nghẽn 3:** Thuật toán `retrieve_semantic_fields` trong `context_compiler.py` ép quota Fundamental = 0% khi chạy theme Alternative, thiên lệch BM25 cho các trường tên dài, stem deduplication làm trường vendor estimate/footnote "ăn thịt" trường Canonical sạch (`sales`, `cashflow_op`), khiến LLM bị bỏ đói trường cơ bản liên tục.

---

## II. PHẠM VI CẢI TỔ (SCOPE)

### Gói 1: Parsimony & Batch-Level Intent Coverage (Điểm nghẽn 1)
- File: `src/brain_research/application/generation.py`, `src/brain_research/application/pipeline_contracts.py`
- Thay đổi:
  1. Trong prompt directive `SEMANTIC INTENT CONTRACT`: chuyển yêu cầu bao phủ intent thành cấp độ batch. Từng biểu thức cá lẻ khuyến khích thanh thoát (1–3 fields, depth <= 3, Occam's razor).
  2. Trong `ExpressionFeasibilityGate`: candidate hợp lệ khi bao phủ ít nhất 1 required intent (`len(covered_intents) >= 1`). Toàn bộ batch sẽ được tổng hợp để phủ các intent còn lại.

### Gói 2: Gỡ bỏ Cấm đoán Rank & Khôi phục Tuân thủ LLM_PROMPT_RULES (Điểm nghẽn 2)
- File: `src/brain_research/application/generation.py`, `tests/unit/test_prompt_debiasing_and_english_standardization.py`
- Thay đổi:
  1. Xóa bỏ dòng cấm `Do not nest or repeat rank(...) more than twice across an entire expression (maximum 2 rank calls per expression)` tại dòng 1837 và 2119.
  2. Cập nhật unit test kiểm tra System Prompt không bao giờ chứa cụm từ cấm đoán toán tử rank (sử dụng regex bao quát).

### Gói 3: Cải tiến Thuật toán Cấp phát Dữ liệu & Bảo toàn Fundamental (Điểm nghẽn 3)
- File: `src/brain_research/application/context_compiler.py`
- Thay đổi:
  1. Trong `is_alt_theme`: luôn giữ hạn ngạch tối thiểu 15% (2–3 slot) cho Fundamental Anchor, đồng thời bổ sung Fundamental vào `ordered_candidates`.
  2. Trong hàm `try_add` / stem deduplication: khi trùng stem giữa Canonical field (`sales`, `debt`, `capex`, `equity`, `cashflow_op`) và vendor field (`anl4_...sales_low`), luôn ưu tiên trường Canonical.
  3. Trong `_expand_concept_tokens` và `CONCEPT_SYNONYMS`: chuẩn hóa cụm từ tài chính tách ghép (`cashflow` <-> `cash flow`).
  4. Phạt điểm BM25 (-3.0) cho các trường footnote/vendor dài dòng, cộng điểm (+3.0) cho các trường matrix chuẩn mực có độ phủ cao.

---

## III. TIÊU CHÍ NGHIỆM THU (ACCEPTANCE CRITERIA)

1. Toàn bộ unit test liên quan (generation, pipeline_contracts, context_compiler, prompt_debiasing) chạy pass 100%.
2. Không còn bất kỳ chỉ thị cấm rank hay ép buộc 100% intent trên từng biểu thức trong System/User Prompt.
3. Test case context retrieval chứng minh `sales` và `cashflow_op` không bị loại bỏ khi có mặt trường vendor estimate, và hạn ngạch Fundamental luôn >= 2 trường trong mọi theme.
4. Chạy kiểm tra linting (`uv run ruff check`) và syntax check pass.
