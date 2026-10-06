# Kế hoạch Triển khai: Truy Xuất Trường Dữ Liệu Phân Bổ Hạn Ngạch Đa Ý Niệm (Stratified Multi-Intent VFR) Và Ghép Cặp Tần Số Động (ADR-170)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-06  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Thực thi các quyết định kiến trúc tại ADR-170 nhằm giải quyết dứt điểm 2 lỗi nghiệp vụ phát hiện qua kiểm toán Trace `4908e290e55ac524b546c6a8c7723431`:
1. Phân bổ hạn ngạch độc lập cho từng mô tả/ý niệm trong `retrieve_fields_by_vector_descriptions` để ngăn chặn việc 1 nhóm dữ liệu nuốt trọn toàn bộ danh sách trường.
2. Tự động nhận diện và ghép cặp trường tần số hàng ngày (Daily Catalytic Metric) khi danh sách chứa dữ liệu tần số thấp (Quarterly/Monthly), chống hiện tượng bằng điểm hàng loạt (Tied Ranks Flatline).

**Nguồn tham chiếu:**
- Quyết định kiến trúc: [`docs/decisions/170-stratified-multi-intent-vfr-and-frequency-catalytic-pairing.md`](../decisions/170-stratified-multi-intent-vfr-and-frequency-catalytic-pairing.md)
- Trace thực nghiệm: `4908e290e55ac524b546c6a8c7723431`
- Quy tắc phát triển: `docs/dev_rules/LLM_PROMPT_RULES.md`, `docs/dev_rules/CLAUDE.md`, `docs/dev_rules/AI_DOCUMENT_RULES.md`

**Phạm vi tác động:** `src/brain_research/application/context_compiler.py`, `src/brain_research/application/generation/formatting.py`, `tests/unit/`.

---

## 1. Các Giai Đoạn Kỹ Thuật Chi Tiết

### Giai đoạn 1: Stratified Vector Retrieval Per Description
- **Tập tin**: `src/brain_research/application/context_compiler.py`
- **Hành vi mới**:
  - Không ném danh sách phẳng tất cả các descriptions vào 1 batch search duy nhất rồi làm phẳng.
  - Với mỗi description $D_i$ trong `target_data_descriptions` (hoặc `target_field_descriptions`):
    - Tìm kiếm Top-5 ứng viên vector riêng cho $D_i$.
    - Lọc qua các rào chắn kỹ thuật (Region, Delay, Universe, Coverage $\ge 0.65$, Horizon).
    - Cấp tối thiểu 1 trường tốt nhất cho $D_i$ vào tập kết quả đã phân bổ (`stratified_selected`).
  - Hợp nhất: Thu được tập hợp cân bằng đại diện cho tất cả các chân kiềng của giả thuyết.

### Giai đoạn 2: Dynamic Frequency Catalytic Pairing
- **Tập tin**: `src/brain_research/application/context_compiler.py`
- **Hành vi mới**:
  - Duyệt qua các trường trong `selected`:
    - Kiểm tra `infer_field_frequency(field_name)` hoặc metadata `field.update_frequency`.
    - Nếu có trường tần số thấp (e.g. `quarterly`, `monthly`, `semi_annual`, `annual`) và chưa có bất kỳ trường giao dịch hàng ngày nào (`daily_matrix`, `price_volume`, `returns`, `volume`, `vwap`, `adv20`):
    - Tự động bổ sung 1 trường thanh khoản/giá hàng ngày tiêu biểu nhất của universe đó (`returns` hoặc `volume` hoặc `adv20`).

### Giai đoạn 3: Kiểm Thử Đơn Vị & Kiểm Chứng TDD
- **Tập tin**: `tests/unit/test_stratified_multi_intent_vfr_adr170.py`
- **Các ca thử nghiệm**:
  1. Kiểm thử phân bổ hạn ngạch đa nguồn: Giả thuyết có 2 mô tả (Analyst + Option Skew), đảm bảo kết quả VFR trả về có cả trường Analyst và Option.
  2. Kiểm thử ghép cặp tần số động: Khi chỉ có trường quarterly, hệ thống tự động ghép trường daily catalytic metric.
  3. Kiểm tra hồi quy toàn bộ test suite.
