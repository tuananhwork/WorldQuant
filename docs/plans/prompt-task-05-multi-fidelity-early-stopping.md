# Kế Hoạch & Prompt Triển Khai: Multi-Fidelity Testing & Early-Stopping Filter Cho Alpha Pipeline

**PRD/Spec tham chiếu:** [`docs/prds/worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md), [`docs/specs/worldquant-brain-configurable-evaluation-and-sim-settings-spec.md`](../specs/worldquant-brain-configurable-evaluation-and-sim-settings-spec.md)  
**Trạng thái:** READY_FOR_IMPLEMENTATION  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-08-27  
**Mục tiêu (Target):** Tái cấu trúc cơ chế kiểm định từ "Dồn toàn bộ test nặng vào chốt chặn cuối" thành "Phễu lọc kiểm định đa tầng (Multi-Fidelity Testing Pipeline)" kết hợp cơ chế dừng sớm (Early-Stopping). Giúp loại bỏ 70% các Alpha kém chất lượng ngay từ các bài test nhanh, rẻ tiền, chỉ dành tài nguyên tính toán và quota backtest đắt giá cho các Alpha thực sự tiềm năng.  
**Assumptions:** WorldQuant BRAIN cho phép cấu hình phạm vi backtest: thời gian ngắn hơn (ví dụ: 2 năm thay vì 5 năm) và universe nhỏ hơn (Top500/Top1000 thay vì Top3000) với tốc độ mô phỏng nhanh hơn đáng kể.  
**Câu hỏi mở:** Ngưỡng Sharpe tối thiểu ở giai đoạn Fast Test (Screening phase) nên là bao nhiêu để không bỏ sót các alpha tốt (False Negative)?  
**Tác giả:** AI Architecture Agent  
**Change log:** 2026-08-27 — Khởi tạo task specification chi tiết để bàn giao agent triển khai độc lập.

---

## 📌 Hướng Dẫn & Prompt Cho Agent Lập Trình (Copy phần dưới cho Agent thực hiện)

Bạn là một Quantitative Pipeline Architect. Hãy thiết kế và triển khai cơ chế **Multi-Fidelity Testing & Early-Stopping Filter** cho hệ thống nghiên cứu Alpha theo các yêu cầu chi tiết dưới đây:

### 1. Mục Tiêu Cụ Thể (Task Target)
- Hiện tại, mọi alpha đều được đưa thẳng vào mô phỏng đầy đủ (Full Backtest: 5 năm, Top3000, nhiều checks phức tạp). Sau đó, chỉ các alpha đạt chuẩn mới được đưa vào `robustness_agent` ở cuối pipeline để chạy một loạt các test biến thể. Nếu trượt ở bước này, toàn bộ chi phí mô phỏng đắt đỏ trước đó bị lãng phí hoàn toàn.
- **Mục tiêu:** Xây dựng phễu kiểm định 3 tầng (3-Stage Multi-Fidelity Funnel):
  - **Tầng 1 - Screening Test (Fast & Cheap):** Mô phỏng trên khung thời gian ngắn (ví dụ: 2 năm gần nhất) và Universe nhỏ hơn (Top1000). Chạy cực nhanh, phát hiện và loại bỏ ngay các alpha rác có Sharpe < 0.8 hoặc Turnover > 0.9.
  - **Tầng 2 - Full Simulation (Standard):** Chỉ những alpha qua Tầng 1 mới được chạy Full Backtest (5 năm, Top3000 đầy đủ).
  - **Tầng 3 - Progressive Robustness (Deep):** Kiểm định độ bền vững theo từng bậc (Incremental Robustness): Nếu trượt ngay bài test Universe cơ bản thì dừng ngay lập tức, không chạy tiếp các bài test Decay/Neutralization tốn kém.

### 2. Phạm Vi & Các Tệp Cần Thay Đổi
- `src/brain_research/domain/models.py` (Thêm cấu hình `FidelityStage`: `SCREENING`, `STANDARD`, `ROBUSTNESS`)
- `src/brain_research/application/robustness.py` (Nâng cấp `RobustnessService` hỗ trợ `early_stop_on_first_failure=True`)
- `src/brain_research/domain/evaluation.py` (Bổ sung `ScreeningEvaluationPolicy` với tiêu chuẩn nới lỏng cho Tầng 1)
- `src/brain_research/graph/autonomous.py` (Tái cấu trúc luồng đồ thị giữa `static_validate` -> `screening_simulate` -> `browser_simulate` -> `robustness_agent`)
- `tests/unit/test_multi_fidelity_early_stopping.py` (Tạo mới bộ test bao phủ)

### 3. Yêu Cầu Kỹ Thuật Chi Tiết
1. **Định Nghĩa Cấu Hình Multi-Fidelity Settings (`domain/models.py`):**
   - Thiết lập các profile mô phỏng:
     ```python
     SCREENING_SIMULATION_SETTINGS = {
         "universe": "TOP1000",
         "delay": 1,
         "decay": 4,
         "neutralization": "SUBINDUSTRY",
         "truncation": 0.08,
         "lookback_years": 2,  # Rẻ hơn, nhanh hơn 60%
     }
     ```

2. **Thiết Lập Cơ Chế Early-Stopping Trong `RobustnessService` (`application/robustness.py`):**
   - Thay vì chạy trọn gói 6-10 bài test robustness một cách mù quáng:
     - Chạy bài kiểm tra độ nhạy Universe trước (Top3000 -> Top1000).
     - **Ngắt sớm (Early-stop):** Nếu Sharpe sụt giảm quá 50% hoặc chuyển sang âm, kết luận ngay là `OVERFITTED_UNIVERSE` và dừng ngay lập tức, không tốn quota chạy tiếp Decay sweep hay Parameter perturbation.
     - Trả về báo cáo nguyên nhân dừng sớm để tiết kiệm thời gian.

3. **Tái Cấu Trúc Các Tuyến Định Tuyến Trong LangGraph (`autonomous.py`):**
   - Tạo node `screening_evaluate`:
     - Nếu candidate có tín hiệu quá yếu ở Screening -> Gắn nhãn `CandidateStatus.REJECTED_EARLY` -> Đi thẳng về `persist_memory` (bỏ qua Full Simulation).
     - Nếu candidate đạt chuẩn sàng lọc -> Tiếp tục đẩy sang `browser_simulate` chạy bản Full.

4. **Kiểm Thử (Unit Tests - `tests/unit/test_multi_fidelity_early_stopping.py`):**
   - Test phễu lọc Tầng 1: Đưa vào 1 alpha có Sharpe 0.3 ở Screening, kiểm tra hệ thống dừng ngay và không gọi Full simulation.
   - Test Early-stopping của Robustness: Khi bài test đầu tiên thất bại, kiểm tra các test suite phía sau không bị kích hoạt.
   - Test tiết kiệm quota: Đếm số lượng request mô phỏng thực tế phát sinh, đảm bảo giảm thiểu tối thiểu 50% số request so với cơ chế chạy full truyền thống.

### 4. Lệnh Kiểm Tra Bắt Buộc (Verification Commands)
```bash
uv run pytest tests/unit/test_multi_fidelity_early_stopping.py -q
uv run pytest tests/unit -m "not slow" -q
uv run mypy src/brain_research
uv run ruff check src tests main.py
```
