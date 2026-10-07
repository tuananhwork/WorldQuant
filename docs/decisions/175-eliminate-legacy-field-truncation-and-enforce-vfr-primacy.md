# Quyết định Kiến trúc 175: Xóa Bỏ Bẫy Cắt Cụt Trường Di Sản và Xác Lập Quyền Ưu Tiên Tuyệt Đối Cho Vector RAG (Eliminate Legacy Field Truncation & Enforce VFR Primacy)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Chấm dứt triệt để căn bệnh "lệch pha trường dữ liệu" (Datafields-Hypothesis Mismatch) phát hiện qua kiểm toán Trace `f9de9e0bd8284130f798ad5f4f3cd91e` (với 58/58 biểu thức bị loại); xóa bỏ bẫy trần cứng di sản `max_prompt_cap = 8`; tước quyền cướp chỗ của danh sách regex cũ (`FieldIntentMapper`); xác lập quyền ưu tiên hàng đầu (`Primacy`) cho các trường do Vector RAG (VFR) truy xuất theo từng ý niệm nguyên tử của giả thuyết; bảo đảm 100% các khái niệm kinh tế trong giả thuyết (như Option Skew, Cash Flow Yield, Illiquidity) đều có trường dữ liệu đại diện lọt vào prompt của LLM.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/165-catalog-first-grounding-and-structural-slot-datafield-selection.md`
- `docs/decisions/170-stratified-multi-intent-vfr-and-frequency-catalytic-pairing.md`
- `docs/decisions/171-atomic-variable-descriptions-and-vfr-query-atomizer.md`
- `docs/decisions/174-runtime-environment-transparency-and-quantitative-telemetry.md`
- Forensic trace audit `f9de9e0bd8284130f798ad5f4f3cd91e` / Run `run-973b02d0-b0c6-46eb-bf82-62eea8efe95d`
**Phạm vi tác động:**
- `src/brain_research/application/generation/generator.py`
- `src/brain_research/application/generation/formatting.py`
- `src/brain_research/application/context_compiler.py`
- `tests/unit/test_vfr_primacy_and_capacity_adr175.py`

---

## 1. Bối cảnh & Vấn đề Thực Tế (Context & Empirical Evidence)

### 1.1. Bằng chứng kiểm toán từ Trace thực nghiệm `f9de9e0bd8284130f798ad5f4f3cd91e`
Trong trace `f9de9e0bd8284130f798ad5f4f3cd91e` (run `run-973b02d0`), hệ thống đã thực hiện 58 simulations, sản sinh ra ứng viên Sharpe đỉnh 1.10 và 1.16, nhưng 100% simulations (58/58) đều trượt tiêu chuẩn nộp. Khi đào sâu vào nguyên nhân LLM liên tục sinh ra công thức kém hiệu quả quanh `volume / adv20`:

1. **Giả thuyết kinh tế của `HypothesisAgent`**:
   > *"In the US TOP3000 universe, equities exhibiting abnormally elevated share turnover paired with low price impact illiquidity and a downward contraction in 20-day put-call implied volatility skew systematically outperform over a 5-day horizon..."*
   > $ightarrow$ Yêu cầu bắt buộc phải có trường **Put-Call Implied Volatility Skew** và **Thanh khoản/Illiquidity**.
2. **Qdrant / VFR đã làm việc chuẩn xác**:
   VFR dựa trên các mô tả `target_data_descriptions` đã tìm ra đúng các trường:
   `vfr_fields = ['sharesout', 'cap', 'split', 'adjfactor', 'implied_volatility_mean_skew_20', 'implied_volatility_mean_skew_30', ...]`.
3. **Nhưng LLM nhận được gì trong Prompt?**:
   - `OPTION`: Chỉ có duy nhất trường **`parkinson_volatility_10`** *(Hoàn toàn không có Skew)*.
   - `PRICE VOLUME`: `adv20`, `cap`, `close`, `returns`, `volume`.

### 1.2. Cơ chế Điểm Gãy (The Guillotine Bottleneck Mechanism)
Tại dòng 548–560 trong `src/brain_research/application/generation/generator.py`:
```python
max_prompt_cap = 8 if (short_horizon or len(raw_selected_prompt_fields) <= 8) else 20
if prompt_contract_fields:
    contract_set = {str(f).lower() for f in prompt_contract_fields}
    combined_fields = list(prompt_contract_fields)  # Chiếm trước 5 slots từ FieldIntentMapper cũ!
    for f in prompt_fields:
        if str(f).lower() not in contract_set and len(combined_fields) < max_prompt_cap:  # Chỉ còn 3 slots trống!
            combined_fields.append(f)
```

- **Di sản 1**: `FieldIntentMapper` (bộ regex cổ từ thời 94 trường) tự động tiêm 5 trường generic: `adv20`, `volume`, `parkinson_volatility_10`, `returns`, `sharesout`.
- **Di sản 2**: Vì horizon = 5 ngày, biến `short_horizon = True` khiến `max_prompt_cap` bị ép cứng xuống chỉ còn **8 trường**.
- **Hậu quả**: 5 trường regex cũ chiếm mất 5/8 chỗ. VFR chỉ còn được nhồi 3 trường đầu (`cap`, `close`, `common_shares_outstanding_total`). **Hai trường Skew cốt lõi (`implied_volatility_mean_skew_20`, `implied_volatility_mean_skew_30`) nằm ở vị trí thứ 7 và 8 của VFR bị cắt vứt thẳng ra ngoài!**
- LLM bị đẩy vào tình thế "không bột đố gột nên hồ", buộc phải bịa ra công thức `volume / adv20 - parkinson` làm Sharpe rơi xuống 0.1 - 0.3.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### Trụ cột 1: Xác Lập Quyền Ưu Tiên Tuyệt Đối Cho Vector RAG (VFR Primacy)
1. Trong `generator.py`, **trường do Vector RAG (VFR) truy xuất theo `target_data_descriptions` của Giả thuyết là Nguồn Dữ Liệu Ưu Tiên Số 1**.
2. Danh sách `prompt_contract_fields` từ regex cũ (`FieldIntentMapper`) **tuyệt đối không được phép chèn hàng hay cướp chỗ** của các trường VFR. Các trường regex cũ chỉ đóng vai trò thứ cấp (bổ trợ nếu còn dung lượng).

### Trụ cột 2: Dỡ Bỏ Bẫy Cắt Cụt `max_prompt_cap = 8` (Elevate Field Capacity to 18–24)
1. Bãi bỏ quy tắc ép `max_prompt_cap = 8` khi `short_horizon = True`.
2. Thiết lập trần dung lượng trường trong prompt linh hoạt từ **18 đến 24 trường** (đồng bộ với tham số `max_fields=20` của VFR).
3. Với cửa sổ ngữ cảnh của các LLM hiện đại (Gemini 3.8 Flash, Claude 3.5 Sonnet), danh sách 18-24 trường chỉ tốn ~400-500 tokens, hoàn toàn an toàn và cung cấp đủ không gian cho toàn bộ các chân kiềng dữ liệu.

### Trụ cột 3: Bảo Đảm Phân Bổ Đại Diện Từng Khái Niệm Giả Thuyết (Stratified Concept Guarantee)
1. Khi ghép danh sách trường cuối cùng vào prompt:
   - Hệ thống duyệt qua từng mô tả trong `target_data_descriptions` (hoặc từng category mục tiêu) và **bảo đảm tối thiểu 1–2 trường hàng đầu của mỗi ý niệm được giữ lại**.
   - Các trường phụ trợ quy mô (scale normalizers: `cap`, `sharesout`, `assets`) và phân nhóm (`subindustry`) được cấp khe riêng, không cạnh tranh tiêu diệt các trường tín hiệu cốt lõi (như `implied_volatility_mean_skew_20`).

---

## 3. Tác Động Hệ Thống & Rủi Ro (Impact & Risks)

### Tích cực:
- **100% Khớp ngữ nghĩa**: Khi giả thuyết đòi hỏi Put-Call Skew, FCF, hay Illiquidity, các trường tương ứng chắc chắn 100% xuất hiện trong prompt của LLM.
- **Kích hoạt toàn diện năng lực của LLM**: LLM có đúng dữ liệu cần thiết để hiện thực hóa giả thuyết, chấm dứt việc sinh các công thức generic `volume/adv20` bị bão hòa.

### Rủi ro & Kiểm soát:
- *Rủi ro*: Context token tăng thêm ~200-300 tokens do mở rộng từ 8 lên 18-20 trường.
- *Kiểm soát*: Vẫn nằm gọn trong ngưỡng an toàn 8,000 tokens của prompt, không ảnh hưởng đến latency hay chi phí.

---

## 4. Kế Hoạch Nghiệm Thu (Acceptance Criteria)

- [ ] Unit test `test_vfr_primacy_and_capacity_adr175.py` xác nhận các trường VFR (như `implied_volatility_mean_skew_20`) không bao giờ bị cắt cụt khỏi prompt khi horizon ngắn.
- [ ] Không còn cơ chế regex cũ `prompt_contract_fields` chiếm chỗ của VFR.
- [ ] Toàn bộ test suite liên quan không bị hồi quy (Zero Regressions).
