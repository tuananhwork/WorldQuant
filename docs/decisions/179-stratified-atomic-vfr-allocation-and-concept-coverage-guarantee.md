# Quyết định Kiến trúc 179: Phân bổ Truy xuất Trường Vector Đơn nguyên tử Phân tầng và Bảo đảm Độ phủ Khái niệm Giả thuyết (Stratified Atomic VFR Allocation & Hypothesis Concept Coverage Guarantee)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Chấm dứt triệt để Điểm Gãy 1 (Datafields-Hypothesis Mismatch) phát hiện qua kiểm toán Trace `cf1ecd273b4d94390c4cbabe97dd4d09` (nơi Giả thuyết chứa 5 khái niệm kinh tế: Run-up, Skew, Abnormal Volume, Call Open Interest, Analyst Revisions nhưng Prompt ban đầu chỉ nhận được 2 trường của Options, hoàn toàn vắng bóng Volume, Open Interest và Analyst): (1) Phân rã mảng `target_data_descriptions` của Giả thuyết thành các truy vấn đơn nguyên tử độc lập (Atomic Concept Queries); (2) Thực hiện truy xuất phân tầng (Stratified Vector Retrieval) bảo đảm mỗi khái niệm kinh tế trong giả thuyết đều được cấp phát ít nhất 1-2 trường dữ liệu đại diện có điểm tương đồng vector cao nhất; (3) Hợp nhất trường dữ liệu đa khái niệm dưới Hạn ngạch Đa dạng Cấp Dataset (`dataset_id <= 4`) theo chuẩn `ADR-178`.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/170-stratified-multi-intent-vfr-and-frequency-catalytic-pairing.md`
- `docs/decisions/171-atomic-variable-descriptions-and-vfr-query-atomizer.md`
- `docs/decisions/175-eliminate-legacy-field-truncation-and-enforce-vfr-primacy.md`
- `docs/decisions/178-eliminate-keyword-priority-and-enforce-dataset-level-diversity-quota.md`
- Forensic trace audit `cf1ecd273b4d94390c4cbabe97dd4d09` / Run `run-612521ac-d763-4661-9e07-f2ea8fbcf924`
**Phạm vi tác động:**
- `src/brain_research/application/context_compiler.py`
- `src/brain_research/graph/nodes/expression_nodes.py`
- `tests/unit/test_stratified_atomic_vfr_adr179.py`

---

## 1. Bối cảnh & Vấn đề Thực Tế (Context & Empirical Evidence)

### 1.1. Bằng chứng kiểm toán từ Trace `cf1ecd273b4d94390c4cbabe97dd4d09`
Tại Generation #03 (`llm:GeneratedAlphaBatch`):
- **Giả thuyết kinh tế do `HypothesisAgent` đề ra**:
  > *"In the US TOP3000 universe, equities experiencing extreme short-term cumulative price run-ups accompanied by abnormal trading volume and surging call open interest, but marked by steep implied volatility skew and elevated analyst forecast dispersion without upward earnings revisions, systematically underperform over a 5-day horizon..."*
  > $ightarrow$ Chứa 5 khái niệm kinh tế bắt buộc:
  > 1. Đà tăng giá ngắn hạn (*Cumulative price run-up*)
  > 2. Biến động ngụ ý quyền chọn (*Implied volatility skew*)
  > 3. Khối lượng giao dịch đột biến (*Abnormal trading volume*)
  > 4. Vị thế mở quyền chọn mua (*Surging call open interest*)
  > 5. Phân tán dự báo và điều chỉnh của phân tích viên (*Analyst forecast dispersion & revisions*)
- **Dữ liệu thực tế gửi vào Prompt cho LLM**:
  - `OPTION`: `forward_price_20/60`, `implied_volatility_mean_skew_20/30/60`, `implied_volatility_put_20`.
  - `PRICE VOLUME`: `cap`, `sharesout`.
  - $ightarrow$ **Vắng bóng hoàn toàn Volume thực tế (`volume`, `adv20`), Open Interest (`pcr_oi`) và toàn bộ nhóm Analyst**.

### 1.2. Cơ chế Điểm Gãy trong `src/brain_research/application/context_compiler.py`
1. **Truy vấn gộp làm loãng điểm Vector (Monolithic Query Dilution)**:
   Khi ném toàn bộ đoạn văn giả thuyết dài 100 từ hoặc một cụm mô tả chung vào Qdrant, điểm số tương đồng ngữ nghĩa bị kéo lệch hoàn toàn về phía các trường Options do mật độ từ vựng kỹ thuật phái sinh áp đảo.
2. **Thiếu cơ chế Bảo đảm Độ phủ Khái niệm (Concept Coverage Guarantee)**:
   Hàm `_retrieve_top_vector_fields()` chỉ đơn thuần lấy top $K$ trường có điểm vector cao nhất trên toàn bộ câu hỏi. Nếu 10 trường đầu tiên đều thuộc về Options Skew, nó sẽ nuốt trọn toàn bộ hạn ngạch và loại bỏ hoàn toàn các trường Volume hay Analyst, khiến LLM rơi vào cảnh "nấu cơm không có gạo".

---

## 2. Quyết định Kiến trúc (Architectural Decision)

Tuyệt đối tuân thủ **`LLM_PROMPT_RULES.md`** và **`docs/dev_rules/CLAUDE.md`**:
- 100% tiếng Anh kỹ thuật định lượng chuẩn.
- Zero Sample Alpha / Không mớm công thức / Không can thiệp AST.
- Cung cấp đầy đủ các khối trường dữ liệu nền tảng tương ứng với từng góc nhìn kinh tế của Giả thuyết để LLM tự do sáng tạo.

### Cấu trúc 3 Trụ Cột Triển Khai:

#### 2.1. Phân tách Đơn nguyên tử Đa Ý niệm (Atomic Description Decomposition)
- Bóc tách mảng `target_data_descriptions` thành danh sách các mô tả đơn nguyên tử độc lập (mỗi mục đại diện cho đúng 1 khái niệm tài chính đơn lẻ).
- Nếu `target_data_descriptions` chỉ có 1 mô tả gộp, kích hoạt bộ tách truy vấn đa khái niệm (`_atomize_data_descriptions`).

#### 2.2. Phân tầng Truy xuất Vector (Stratified Concept-by-Concept Retrieval)
- Đối với **mỗi mô tả đơn nguyên tử**:
  - Chạy truy vấn vector search riêng biệt với `top_k = 3` trường có điểm tương đồng cao nhất.
  - Phân bổ **1 đến 2 trường tốt nhất** của khái niệm đó vào danh sách ứng viên, bảo đảm mọi khái niệm kinh tế đều có đại diện.
- Cơ chế bảo vệ Fallback: Nếu một khái niệm trong giả thuyết không tìm thấy trường vector trực tiếp, sử dụng trường cơ sở của Category tương ứng từ Hợp đồng Cấp phát (`AllocationContract.target_categories`).

#### 2.3. Hợp nhất Dưới Hạn Ngạch Đa Dạng Cấp Dataset (`ADR-178`)
- Danh sách trường hợp nhất từ tất cả các khái niệm đơn nguyên tử được chuẩn hóa qua bộ lọc `dataset_id <= 4` của ADR-178.
- Đảm bảo tập trường cuối cùng (tối đa 20 trường) vừa bao phủ 100% các khái niệm kinh tế của Giả thuyết, vừa cân bằng tỷ trọng qua các dataset độc bản.

---

## 3. Tác động Hệ thống & Lợi ích (Impact & Benefits)

1. **Khớp 100% Ngữ nghĩa Giả thuyết**: Khi giả thuyết đòi hỏi Volume, Options Skew, và Analyst Revisions, LLM sẽ nhận được đầy đủ cả 3 nhóm trường này ngay từ lượt sinh đầu tiên.
2. **Đột phá Biến số Alpha**: Triệt tiêu tình trạng LLM buộc phải sinh công thức generic đơn điệu `A - B` do thiếu trường dữ liệu.
3. **Mở rộng Vô hạn (Scalable Architecture)**: Hoàn toàn độc lập với tên gọi trường, tương thích tuyệt đối khi nạp thêm hàng trăm dataset mới trong tương lai.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

- [ ] **Stratified Coverage**: Mỗi khái niệm đơn nguyên tử trong `target_data_descriptions` đóng góp ít nhất 1 trường vào danh sách chọn lọc.
- [ ] **Concept Preservation**: Với giả thuyết đa miền (Volume + Option + Analyst), danh sách `selected_prompt_fields` phải chứa đại diện của cả 3 nhóm khái niệm.
- [ ] **Zero Regression**: 100% unit tests hiện hữu và các tests mới trong `tests/unit/test_stratified_atomic_vfr_adr179.py` đều PASSED.
- [ ] **Clean Lint**: `uv run ruff check src tests main.py` đạt 100% clean, 0 lỗi.
