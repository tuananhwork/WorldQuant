# Quyết định Kiến trúc — Chiến lược Đa dạng hóa Toán tử và Xóa bỏ Định kiến Mẫu (De-biasing) trong Sinh Alpha

**Trạng thái:** APPROVED
**Ngày cập nhật:** 2026-09-04
**Mục tiêu:** Xóa bỏ triệt để hiện tượng thiên lệch hẹp (Prompt & Sampling Bias) đối với cụm toán tử `ts_decay_linear` / `group_neutralize` / `group_rank` / `multiply`, khai phóng toàn diện kho 66 toán tử WorldQuant BRAIN thông qua cơ chế Archetype Diversity, Roulette Grammar Exploration và cân bằng Novelty-Quality Scoring.
**Tài liệu liên quan:** [`worldquant-brain-operators-local-cache.md`](./worldquant-brain-operators-local-cache.md), [`worldquant-brain-self-improving-alpha-generation.md`](../plans/worldquant-brain-self-improving-alpha-generation.md), [`worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md).
**Assumption:** Kho 66 toán tử đã được tải và lưu trữ an toàn trong local snapshot `operators_snapshot.json`. Compiler và Static Validator chịu trách nhiệm kiểm tra hợp lệ arity/token; tầng sinh prompt có nhiệm vụ dẫn dắt LLM mở rộng không gian tìm kiếm đa chiều mà vẫn đảm bảo tính khả thi trên WorldQuant Platform.
**Câu hỏi mở:** Tỷ lệ phân bổ tối ưu giữa Exploration (thử nghiệm toán tử mới) và Exploitation (cấu trúc bền vững đã chứng minh) theo từng regime thị trường.
**Người/agent tạo:** Codex / Claude Code
**Change log:** 2026-09-04 — ban hành quyết định kiến trúc xóa bỏ thiên lệch mẫu (prompt bias) và đa dạng hóa thế hệ biểu thức alpha.

---

## 1. Bối cảnh & Điểm nghẽn Thực tế (Root Cause Analysis)

1. **Hiện trạng Thiên lệch Mẫu (Canonical Format Trap):**
   - Mặc dù hệ thống sở hữu đầy đủ catalog 66 toán tử của WorldQuant, khi LLM sinh biểu thức alpha, kết quả thực tế bị co cụm gần như 100% vào bộ khung:
     $$\text{group\_neutralize}(\text{ts\_decay\_linear}(\text{multiply}(\text{group\_rank}(A), \text{group\_rank}(B)), d), \text{subindustry})$$
   - Tình trạng này bắt nguồn từ:
     1. **Few-shot Prompt đơn điệu:** 5/5 ví dụ mẫu trong system prompt (`generation.py`) đều lặp lại cùng một cấu trúc AST giống hệt nhau.
     2. **Phản hồi sửa sai đóng khung:** Feedback khi gặp lỗi turnover cao hoặc concentrated weight luôn chỉ dẫn cứng: *"Fix: Use ts_decay_linear"* hoặc *"Fix: Use group_rank/group_neutralize"*.
     3. **Scoring ưu tiên cục bộ:** Hàm `_expression_priority` cộng thưởng điểm cứng (+15, +8) cho sự xuất hiện của chuỗi `ts_decay_linear` và `group_neutralize`, vô tình trừng phạt các biểu thức sáng tạo sử dụng toán tử thống kê bậc cao hoặc biến đổi logic.
     4. **Gợi ý toán tử theo trường bị nghẽn:** `recommended_operators` của hơn 80 fields trong catalog và `catalog_sync.py` chỉ gợi ý quanh quẩn `group_rank`, `ts_zscore`, `ts_decay_linear`.

---

## 2. Các phương án Cân nhắc (Tradeoffs)

| Phương án | Ưu điểm | Nhược điểm | Kết luận |
|---|---|---|---|
| **A. Loại bỏ toàn bộ ràng buộc, để LLM tự do 100%** | Tối đa hóa tính sáng tạo ngẫu nhiên. | Tỷ lệ trượt Static Validation và vi phạm Turnover (>0.70) hoặc Concentration tăng vọt, tiêu tốn quota simulation vô ích. | **BÁC BỎ** |
| **B. Ép buộc toán tử ngẫu nhiên không phân tầng (Random Operator Injection)** | Mọi toán tử đều có xác suất xuất hiện như nhau. | Nhiều toán tử không phù hợp kiểu dữ liệu (vd: ép `vec_avg` cho ma trận scalar), biểu thức sinh ra thiếu căn cứ kinh tế (economic intuition). | **BÁC BỎ** |
| **C. Đa dạng hóa Trường phái (Archetype Diversity) + Operator Roulette + Dynamic Category Recommendations** | Cân bằng hoàn hảo giữa tính sáng tạo và kiểm soát rủi ro; phân nhóm 66 toán tử thành các họ toán học rõ ràng; chia batch sinh theo từng trường phái; thưởng điểm Novelty theo AST shape. | Cần tái cấu trúc prompt few-shot, mở rộng ma trận hoán đổi toán tử và cập nhật hàm tính điểm ưu tiên. | **CHẤP THUẬN (SELECTED)** |

---

## 3. Quyết định Kiến trúc Chốt

1. **Chuẩn hóa 5 Trường phái Biểu thức Alpha (Alpha Archetypes):**
   Thay thế 5 ví dụ few-shot đơn điệu bằng 5 trường phái định lượng kinh điển của WorldQuant BRAIN:
   - **Archetype 1: Conditional Trigger & Regime Switching** (`trade_when`, `if_else`, `greater`, `less`).
   - **Archetype 2: Residual & Market Orthogonalization** (`ts_regression`, `ts_covariance`, `ts_corr`).
   - **Archetype 3: High-Order Statistical Moments** (`ts_skewness`, `ts_kurtosis`, `ts_av_diff`, `ts_std_dev`).
   - **Archetype 4: Robust Transform & Value Bounding** (`winsorize`, `bucket`, `clip`, `quantile`, `signed_power`).
   - **Archetype 5: Cross-Sectional Dispersion & Group Dynamics** (`group_zscore`, `group_scale`, `group_median`, `group_mean`, `scale`).

2. **Cơ chế Operator Roulette & Dynamic Grammar Quotas:**
   - Trong mỗi chu kỳ sinh (`AlphaGenerator.generate`), luân chuyển hoặc yêu cầu phân bổ tối thiểu giữa các họ toán tử:
     - Tối thiểu 1-2 ứng viên thuộc nhóm Logic/Trigger hoặc Thống kê bậc cao.
     - Tối thiểu 1 ứng viên biến đổi phi tuyến/Robust Transformation.
     - Duy trì nhóm Smoothing truyền thống nhưng đa dạng hóa cách làm mịn (`ts_decay_exp_window`, `ts_mean`, `ts_backfill` thay vì chỉ độc nhất `ts_decay_linear`).

3. **Tái cấu trúc Hàm Tính Điểm Ưu tiên (`_expression_priority`):**
   - Xóa bỏ điểm thưởng cộng cứng theo từ khóa chuỗi `"ts_decay_linear"` và `"group_neutralize"`.
   - Chuyển sang chấm điểm theo **Độ phong phú Họ Toán tử (Operator Family Entropy)** và độ mới lạ cấu trúc (**AST Novelty / Diversity**).

4. **Động hóa Gợi ý Toán tử theo Trường (`_map_recommended_operators`):**
   - Đọc trực tiếp từ kho 66 toán tử trong `operators_snapshot.json` để phân bổ toán tử phù hợp với kiểu dữ liệu:
     - Dữ liệu ma trận/time-series: Đề xuất luân phiên các họ `Time Series`, `Arithmetic`, `Transformational`.
     - Dữ liệu phân nhóm: Đề xuất `group_rank`, `group_zscore`, `group_scale`, `group_median`, `group_mean`.
     - Dữ liệu vector: Đề xuất `vec_sum`, `vec_avg`.

5. **Mở rộng Ma trận Hoán đổi Toán tử trong Genetic / MCTS Engine:**
   - Cập nhật `ASTGeneticEngine` và `MCTSMutationEngine` với không gian hoán đổi toán tử mở rộng, phá vỡ thế độc quyền của cặp đôi `ts_decay_linear` / `group_neutralize`.

---

## 4. Kế hoạch Kiểm chứng & Đo lường

1. **Chỉ số Đa dạng Cấu trúc (HHI Diversity Index):** Đo lường mức độ tập trung toán tử trước và sau khi áp dụng. Tỷ trọng của `ts_decay_linear` và `group_neutralize` giảm từ >90% xuống mức phân bổ lành mạnh (<40%).
2. **Tỷ lệ Duyệt hợp lệ (Static Validation Pass Rate):** Đảm bảo tỷ lệ biểu thức sinh ra hợp lệ cú pháp FASTEXPR duy trì >= 85%.
3. **Bộ Kiểm thử Đơn vị:**
   - Test kiểm chứng Prompt chứa đầy đủ 5 archetypes đa dạng.
   - Test kiểm chứng hàm `_expression_priority` không còn thiên vị thiên lệch theo chuỗi cứng.
   - Test ma trận hoán đổi toán tử trong MCTS/Genetic engine mở rộng trên 66 toán tử.
