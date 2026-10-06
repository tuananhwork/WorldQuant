# Quyết định Kiến trúc 165: Cơ Chế Lựa Chọn Datafields Neo Thực Tế (Catalog-First Grounding) Và 4 Khe Cấu Trúc Chức Năng (Structural Slots)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-06  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Chấm dứt triệt để căn bệnh "ước gì có nấy" (unanchored wishful thinking) và lệch pha dữ liệu giữa giả thuyết và biểu thức sau khi phân tích hơn 15 ADR lịch sử và kết quả thực nghiệm Trace `7b2190b548b410cca7837cad7147eb58`; thiết lập kiến trúc đảo chiều Catalog-First Grounding, 4 khe vai trò cấu trúc chức năng (Signal, Scale Normalizer, Interaction, Grouping) và mở rộng pool vector retrieval top_k=5.  
**Nguồn tham chiếu:** ADR-02, ADR-14, ADR-36, ADR-39, ADR-44, ADR-56, ADR-57, ADR-61, ADR-158, ADR-160, ADR-162, ADR-164; Báo cáo kiểm toán Trace `7b2190b548b410cca7837cad7147eb58`; `src/brain_research/graph/nodes/hypothesis_nodes.py`; `src/brain_research/application/context_compiler.py`; `src/brain_research/application/generation/formatting.py`; `src/brain_research/application/generation/generator.py`.  
**Phạm vi tác động:** `hypothesis_nodes.py`, `context_compiler.py`, `formatting.py`, `generator.py`, `alpha/modeler.py`, `tests/unit/`.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

### 1.1. Bằng chứng kiểm toán từ Trace thực nghiệm `7b2190b548b410cca7837cad7147eb58`
Trong Trace `7b2190b548b410cca7837cad7147eb58` với 93+ observations và 10 Alphas được mô phỏng trực tiếp trên sàn WorldQuant Brain:
- **Batch 1 (Analyst Revisions & Volume)**: Khá khớp, sinh ra Candidate 2 đạt **PnL +$1,270,000**, Sharpe 0.31, Turnover 32%.
- **Batch 2 (Closing auction volume & Option skew)**: Giả thuyết yêu cầu "khối lượng phiên ATC" và "option skew". Nhưng Catalog sàn Brain **không có trường phiên ATC**. Vector search (VFR) buộc phải trả về các trường "gần nhất" là `exchange`, `open`, `sharesout`, `adv20`. LLM bị ép dùng trường không liên quan $\rightarrow$ Alpha sinh ra có **Drawdown lên tới 86.5% và 82.8%**, trượt toàn bộ kiểm tra sàn.
- **Batch 3 (Operating capital efficiency & Margin)**: Giả thuyết đòi hỏi ROIC và Operating Margin, nhưng VFR chỉ lấy được Doanh thu (`anl4_fs_actuals_basic_qf_nd_sales_value`) và Khối lượng (`adv20`). LLM bị ép lấy Doanh thu (USD) chia Khối lượng (Cổ phiếu) `divide(sales, adv20)` $\rightarrow$ sinh ra tỷ số quái thai vi phạm thứ nguyên nghiêm trọng.
- **Batch 4 (FCF / EV & Option Skew)**: VFR map nhầm sang `fn_accum_oth_income_loss` (Thu nhập toàn diện khác), thiếu trường FCF và Enterprise Value $\rightarrow$ Sharpe âm sâu từ -0.51 đến -0.68.

### 1.2. Phân tích nguyên nhân gốc rễ qua 15 ADR lịch sử
Qua rà soát ADR-02, 14, 36, 39, 44, 56, 57, 61, 158, 160, 162:
1. **The Unanchored Wishful Thinking Fallacy**: Cho phép `hypothesis_agent` tự do viết văn kinh tế học vĩ mô và vi mô mà không neo vào dữ liệu thực có của sàn. Khi LLM yêu cầu khái niệm không tồn tại trên sàn, thuật toán Nearest Neighbor của vector store luôn trả về một điểm "rác ít xa nhất".
2. **Kiến trúc Luồng Một Chiều "Mù Quáng" (Blind Feed-Forward Flow)**:
   $$\text{Research} \longrightarrow \text{Hypothesis (Chém gió)} \longrightarrow \text{Search Data (Tìm mò)} \longrightarrow \text{Generator (Ép làm)}$$
   Khâu sinh giả thuyết hoàn toàn "mù" về kho hàng dữ liệu thực tế của đề tài đó trên sàn WorldQuant Brain.
3. **Thiếu Khái Niệm "Vai Trò Cấu Trúc Biến Số" (Structural Slots)**: Ném một rổ 4–6 trường phẳng vào prompt mà không định danh đâu là Tử số tín hiệu, đâu là Mẫu số quy mô (USD) để chuẩn hóa, đâu là biến tương tác khối lượng, khiến LLM chia nhầm Doanh thu cho Số cổ phiếu.
4. **Cổ chai `top_k=1` trong VFR**: Mỗi mô tả chỉ lấy 1 trường duy nhất, khi trường đó bị bộ lọc loại bỏ thì nhánh đó mất trắng, ép hệ thống co cụm về các trường cơ bản (`open`, `sharesout`, `adv20`).

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### Trụ cột 1: Đảo Chiều Luồng – "Catalog-First Grounding"
Thay đổi luồng điều phối trước khi sinh Giả thuyết:
1. Khi `research_manager` chọn đề tài (ví dụ: `FUNDAMENTAL_VALUATION`, `ANALYST_REVISION`, `VOLUME_LIQUIDITY`):
2. Node `hypothesis_agent` gọi trước `discover_theme_catalog_anchors(catalog, theme)`: Trích xuất Top 12–15 thực thể dữ liệu thực tế có độ phủ cao nhất ($Coverage \ge 0.65$, delay hợp lệ) cho theme đó trong Brain Catalog.
3. Tiêm danh mục này vào Prompt của Hypothesis:
   > *"The following verified data entities exist in the Brain Catalog for this research theme: {anchors}. Formulate your quantitative economic hypothesis strictly grounded in these available financial primitives. Do not hallucinate external non-catalog datasets."*

### Trụ cột 2: Phân Tầng Theo 4 Khe Vai Trò Cấu Trúc (4 Structural Functional Slots)
Thay vì trả về danh sách phẳng `[f1, f2, f3, f4]`, cơ chế chọn trường đóng gói theo 4 khe cấu trúc rõ ràng:
```python
class StructuralFieldSlots:
    signal_fields: list[str]       # Slot 1: Tử số tín hiệu (e.g. eps_mean, cashflow_op, short_interest)
    scale_normalizers: list[str]   # Slot 2: Mẫu số quy mô USD (e.g. enterprise_value, cap, assets, sales)
    interaction_fields: list[str]  # Slot 3: Biến tương tác/xác nhận (e.g. volume, adv20, volatility)
    grouping_fields: list[str]     # Slot 4: Phân nhóm trung hòa (e.g. subindustry, industry)
```
Ràng buộc toán học trong Prompt Generator:
- Mọi biến kế toán/định giá ở Slot 1 **bắt buộc** phải chia cho mẫu số quy mô ở Slot 2 trước khi xếp hạng hoặc lấy delta.
- Biến khối lượng ở Slot 3 chỉ được chia cho `sharesout` hoặc đo lường qua `ts_zscore`. Tuyệt đối cấm chia Slot 1 cho Slot 3.

### Trụ cột 3: Mở Rộng Pool Ứng Viên VFR (`top_k=5` Multi-Candidate Pooling)
Trong `context_compiler.py:retrieve_fields_by_vector_descriptions`:
- Nâng `top_k=5` cho mỗi mô tả trong `batch_search_field_descriptions`.
- Áp dụng các bộ lọc cứng (Universe, Delay, Region, Coverage $\ge 0.65$, Horizon $\le 30$) trên tập pool 20–25 trường tiềm năng.
- Chọn trường có điểm tương đồng vector cao nhất trong số các trường sống sót cho từng mô tả, bảo đảm luôn có trường tinh hoa và không bao giờ bị "cháy kho".

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực**:
  - Triệt tiêu 100% hiện tượng giả thuyết một đằng data một nẻo.
  - Chấm dứt hoàn toàn lỗi vi phạm thứ nguyên (Units Mismatch) và sập Drawdown 86% do lấy nhầm trường rác.
  - Tối ưu hóa tối đa chi phí mô phỏng sàn, bảo vệ hạn ngạch submit.
- **Rủi ro & Kiểm soát**:
  - *Rủi ro*: Giảm bớt sự tự do văn học của LLM Hypothesis.
  - *Kiểm soát*: LLM vẫn hoàn toàn tự do sáng tạo cơ chế kinh tế, hướng kỳ vọng và logic tương tác, chỉ bị giới hạn trong việc sử dụng các viên gạch dữ liệu thực sự tồn tại trên sàn.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. `discover_theme_catalog_anchors` trả về danh sách 10–15 trường thực tế cho mọi theme trong catalog.
2. `hypothesis_agent` sinh giả thuyết chứa các thực thể dữ liệu khớp với danh sách anchors.
3. `StructuralFieldSlots` phân định rõ ràng 4 vai trò của các trường và đưa vào prompt generator.
4. Không còn công thức vi phạm thứ nguyên `sales / adv20`.
5. Toàn bộ test suite unit test đạt 100% PASS.
