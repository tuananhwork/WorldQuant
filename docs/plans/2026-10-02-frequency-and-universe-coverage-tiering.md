# Kế Hoạch Triển Khai: Phân Tầng Tần Số & Độ Phủ Dữ Liệu Toàn Cục (Frequency & Coverage Tiering)

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-10-02  
**Tác giả:** Lead Quantitative Validation Engineer & System Architect  
**Mục tiêu:** Thiết lập cơ chế phân tầng dữ liệu tài chính theo Tần số cập nhật (Frequency) và Độ phủ không gian (Universe Coverage); triệt tiêu hoàn toàn sự lệch pha giữa đề tài nghiên cứu ngắn hạn và dữ liệu dài hạn; giải quyết tận gốc nguyên nhân trượt bài kiểm tra `LOW_SUB_UNIVERSE_SHARPE` và cảnh báo thứ nguyên `UNITS` trên sàn WorldQuant Brain.  
**Nguồn tham chiếu:** ADR-158, ADR-160, Báo cáo kiểm toán Trace `b496d88a0b3a7ebf5f48382e9d54b806`.  
**Phạm vi tác động:** `src/brain_research/application/context_compiler.py`, `src/brain_research/application/generation/generator.py`, `src/brain_research/application/generation/formatting.py`, `tests/unit/test_context_compiler.py`, `tests/unit/test_frequency_and_universe_coverage_tiering.py`.

---

## 1. Bối cảnh & Điểm Nghẽn Kỹ Thuật

Kiểm toán Trace `b496d88a0b3a7ebf5f48382e9d54b806` chỉ ra rằng:
1. **Lệch pha Tần số dữ liệu (Frequency Mismatch)**:
   - Đề tài nghiên cứu là `VOLUME_LIQUIDITY` với horizon 1-15 ngày (Intraday Liquidity Shock & Order Overhang).
   - Tuy nhiên, danh sách Top-20 trường nạp vào Prompt lại chứa 8 trường báo cáo tài chính quý (`inventory_turnover`, `cashflow_op`, `working_capital`, `sales`...) và các trường quyền chọn kỳ hạn 3 năm (`1080` ngày).
   - Bản vá trước đó (ADR-152) chỉ dùng câu lệnh `if "1080" in name: continue` ngây thơ ở một nhánh, nhưng các trường này vẫn lọt vào prompt qua nhánh `allocation_contract.candidate_fields`.
2. **Sụp đổ phương sai trên vũ trụ con (`LOW_SUB_UNIVERSE_SHARPE`)**:
   - Trường `implied_volatility_mean_skew_1080` chỉ có thanh khoản và độ phủ thực tế ở khoảng 500-1000 cổ phiếu lớn (Large-Cap).
   - Hơn 1,500 cổ phiếu vốn hóa nhỏ trong vũ trụ `TOP3000` bị trống dữ liệu. Khi sàn Brain kiểm tra hiệu năng trên các lát cắt sub-universe con (nhóm Small-Cap), tín hiệu alpha bị sụp đổ, Sharpe rơi từ 1.63 xuống 0.33 (không đạt ngưỡng 0.70).
3. **Cảnh báo xung đột đơn vị (`UNITS Warning`)**:
   - Biểu thức dùng mẫu số an toàn: `divide(ts_mean(volume, 10), max(adv20, 100))`.
   - Nền tảng WorldQuant cảnh báo do `adv20` mang đơn vị dollar-volume (`CSPrice * CSShare`) trong khi `100` là hằng số vô hướng (`Unit[]`).

---

## 2. Phạm vi Công việc (Scope of Work)

1. **Phân tầng Tần số Cứng theo Horizon (Hard Frequency Alignment)**:
   - Trong `src/brain_research/application/context_compiler.py`:
     - Khi `target_horizon_days <= 15` (hoặc các chủ đề `VOLUME_LIQUIDITY`, `PRICE_MOMENTUM_REVERSAL`, `INTRADAY`):
       - CẤM TUYỆT ĐỐI các trường có chu kỳ cập nhật quý (`update_frequency == 'quarterly'` hoặc `category == 'Fundamental'`).
       - CẤM TUYỆT ĐỐI các trường quyền chọn kỳ hạn dài (`tenor > 60 days`, bao gồm tất cả các trường có đuôi `_90`, `_120`, `_150`, `_180`, `_270`, `_360`, `_720`, `_1080`).
       - Áp dụng bộ lọc này lên TOÀN BỘ các nguồn nạp trường (bao gồm cả `allocation_contract`, `candidate_fields`, và `retrieved_fields`), không để lọt qua bất kỳ nhánh nào.
2. **Bảo vệ Độ phủ Vũ trụ (Universe Coverage & Sparsity Safeguard)**:
   - Đối với các trường thuộc nhóm Quyền chọn (Options):
     - Xác định độ phủ không gian thực tế: nếu trường có nguy cơ thưa thớt ở nhóm vốn hóa nhỏ, bắt buộc Context Compiler phải gán cờ yêu cầu kết hợp với biến khối lượng/thanh khoản toàn thị trường (`volume`, `adv20`) hoặc bọc `ts_backfill`.
3. **Chuẩn hóa Thứ nguyên Mẫu số An toàn (Units Consistency)**:
   - Trong `generator.py` và các hướng dẫn toán học:
     - Nghiêm cấm dùng `max(dollar_volume_field, constant)`.
     - Chuẩn hóa thành các mẫu số đồng nhất thứ nguyên:
       - `max(adv20, ts_mean(adv20, 20))`
       - hoặc chuẩn hóa rank trước khi chia: `divide(rank(volume), max(rank(adv20), 0.01))`.
4. **Kiểm thử Toàn diện**:
   - Viết unit tests kiểm tra:
     - Khi chạy topic `VOLUME_LIQUIDITY`, assert 0% trường BCTC và 0% trường kỳ hạn > 60 ngày xuất hiện trong danh sách `prompt_fields`.
     - Assert các biểu thức sinh ra không còn vi phạm xung đột đơn vị `UNITS`.

---

## 3. Tiêu chí Nghiệm thu (Acceptance Criteria)

- [x] Toàn bộ các đề tài thanh khoản ngắn hạn (<= 15 ngày) 100% sạch bóng các trường BCTC quý và Option kỳ hạn dài.
- [x] Mẫu số an toàn trong các công thức không còn bị sàn WorldQuant Brain cảnh báo `UNITS`.
- [x] Unit tests cho `context_compiler.py` đạt 100% pass với độ bao phủ > 85% (đạt 86%).
