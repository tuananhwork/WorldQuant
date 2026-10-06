# Quyết định Kiến trúc 170: Truy Xuất Trường Dữ Liệu Phân Bổ Hạn Ngạch Đa Ý Niệm (Stratified Multi-Intent VFR) Và Ghép Cặp Tần Số Động (Dynamic Frequency Catalytic Pairing)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-06  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** 
1. Giải quyết triệt để lỗi "Cạnh tranh đơn nhất trong bộ chọn" (Single Flattened Ranking Trap) trong Vector Field Retrieval (VFR) phát hiện qua kiểm toán Trace `4908e290e55ac524b546c6a8c7723431`, nơi các trường Analyst chiếm trọn toàn bộ danh sách `[:6]`, đẩy rớt hoàn toàn các trường Option Skew dù giả thuyết đòi hỏi cả hai chân kiềng.
2. Xóa bỏ hiện tượng "Bằng điểm hàng loạt" (Tied Ranks Flatline) khi công thức chỉ kết hợp các trường tần số thấp (hàng tháng/hàng quý) mà thiếu biến động giá/khối lượng hàng ngày làm chất xúc tác kích hoạt thời điểm vào lệnh (Dynamic Frequency Catalytic Pairing).
3. Tuyệt đối tuân thủ `docs/dev_rules/LLM_PROMPT_RULES.md` và `docs/dev_rules/CLAUDE.md`: Không hardcode danh sách trường hay công thức mẫu, vận hành hoàn toàn dựa trên metadata động từ `BrainCatalog` và `ResearchHypothesis`.

**Nguồn tham chiếu:** ADR-158, ADR-160, ADR-165, ADR-168; Báo cáo kiểm toán Trace `4908e290e55ac524b546c6a8c7723431`; `src/brain_research/application/context_compiler.py`; `src/brain_research/application/generation/formatting.py`.  
**Phạm vi tác động:** `context_compiler.py`, `formatting.py`, `generator.py`, `tests/unit/`.

---

## 1. Bối cảnh & Vấn đề Thực Tế (Context & Empirical Evidence)

### 1.1. Bằng chứng thực nghiệm từ Trace `4908e290e55ac524b546c6a8c7723431`
Kiểm toán dữ liệu chuỗi 3 chặng từ Research $\rightarrow$ Hypothesis $\rightarrow$ VFR $\rightarrow$ Expression cho thấy:
- **Research & Hypothesis**: Giả thuyết kinh tế xây dựng mô hình 2 chân kiềng xuất sắc: *Analyst EPS Revisions* (Dự báo thu nhập) kết hợp *Option Implied Volatility Skew* (Độ lệch quyền chọn hedging rủi ro đuôi).
- **Hạn chế của VFR cũ**:
  - `target_data_descriptions` đưa vào 3 mô tả riêng biệt.
  - Tuy nhiên, hàm `retrieve_fields_by_vector_descriptions` gom toàn bộ kết quả tìm kiếm vào một danh sách phẳng và cắt cụt: `selected[:6]`.
  - Do các trường Analyst có số lượng lớn hơn và điểm similarity nhỉnh hơn đôi chút, **nhóm Analyst đã chiếm trọn cả 6 slots** (`anl4_eps_mean`, `actual_eps`, `eps_stddev`, `total_assets`, `sales_average`), **loại bỏ 100% các trường Option Skew** ra ngoài prompt!
- **Hậu quả trên biểu thức & metrics sàn**:
  - LLM nhìn vào prompt không thấy trường Option Skew đâu, buộc phải "quên" giả thuyết ban đầu và ghép bừa hai trường Analyst với nhau: `ts_delta(sales, 20) + ts_delta(eps, 20)`.
  - Cả hai trường này đều là dữ liệu quý (Quarterly), trong 20 ngày giao dịch có tới **95% số ngày biến động bằng 0** $\rightarrow$ tín hiệu bị bẹp dúm, sinh ra **Sharpe âm: -0.21 đến -0.31** (Sim #2, #3, #4)!

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### Trụ cột 1: Phân Bổ Hạn Ngạch Đa Ý Niệm Động (Stratified Multi-Intent VFR Allocation)
Thay vì gom tất cả mô tả vào một rổ chung, `retrieve_fields_by_vector_descriptions` thực hiện **phân bổ có bảo đảm theo từng mô tả / category**:
1. Với $N$ mô tả biến số mục tiêu (`target_data_descriptions` hoặc `target_categories` có trong hypothesis):
   - Mỗi mô tả được cấp một hạn ngạch (quota) tối thiểu $\ge 1$ và tối đa $\le 2$ trường.
   - Vector search truy xuất độc lập cho từng mô tả để chọn ra trường tinh hoa nhất ($Coverage \ge 0.65$, delay hợp lệ, đúng vùng địa lý).
2. Khi hợp nhất danh sách:
   - Bảo đảm **100% các chân kiềng ý niệm của giả thuyết đều có đại diện trong danh sách trường** (không có chuyện 1 danh mục nuốt trọn toàn bộ danh sách).
   - Bảo tồn tối thiểu 1 trường phân nhóm (`subindustry`, `industry`, `sector`).

### Trụ cột 2: Cơ Chế Ghép Cặp Tần Số Động (Dynamic Frequency Catalytic Pairing)
1. **Nhận diện tự động qua Metadata Catalog**:
   - Khi danh sách trường được chọn chứa các trường tần số thấp (`update_frequency in ("quarterly", "monthly", "low")` như BCTC hoặc Analyst Estimates):
   - Hệ thống tự động kiểm tra xem trong danh sách đã có **trường xúc tác tần số hàng ngày (Daily Catalytic Metric)** hay chưa (ví dụ: `returns`, `volume`, `vwap`, `adv20`, hoặc daily volatility).
2. **Tự Động Bổ Sung Trường Xúc Tác Hàng Ngày**:
   - Nếu chưa có, hệ thống tự động bổ sung 1 trường giao dịch hàng ngày có độ bao phủ cao nhất (ví dụ: `returns` hoặc `volume`).
   - Điều này cung cấp cho LLM Modeler "chất xúc tác thời gian" để kích hoạt tín hiệu vào lệnh (entry timing) thay vì bị kẹt trong chuỗi bậc thang bằng điểm.

### Trụ cột 3: Bảo Toàn Tính Generic & Không Hardcode (Zero Hardcoding Principle)
- Tuyệt đối không gắn chết các tên trường cụ thể.
- Mọi suy diễn tần số, vai trò và độ bao phủ đều dựa trên thuộc tính động của `BrainCatalog` (`field.coverage`, `field.update_frequency`, `field.data_type`, `field.category`).

---

## 3. Tiêu chí Nghiệm thu & Kiểm chứng (Acceptance Criteria & Verification)

1. Khi giả thuyết yêu cầu 2 danh mục độc lập (ví dụ Analyst + Option), danh sách trường VFR trả về **bắt buộc phải chứa đại diện của cả 2 danh mục**.
2. Khi danh sách có trường tần số thấp (Quarterly/Monthly), luôn có ít nhất 1 trường xúc tác hàng ngày (Daily) đi kèm.
3. Không làm ảnh hưởng đến tính parsimonious (tổng số trường trong prompt vẫn giữ gọn gàng: 6 đến 8 trường).
4. Toàn bộ test suite unit tests đạt 100% PASS (`exit code 0`).
