# Quyết định Kiến trúc 122: Chuyển Đổi Toàn Diện Phân Hệ Tối Ưu Alpha Sang Pure LLM Diagnostic-Guided Optimization Và Phá Vỡ Bẫy Khóa Thăng Cấp (Pure LLM Diagnostic-Guided Alpha Optimizer and Anti-Deadlock Promotion)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-27  
**Tác giả / Agent:** Lead Quantitative Architect & Senior Optimization Specialist  
**Mục tiêu:** Tái cấu trúc phân hệ `AlphaOptimizerEngine` và node `optimize_agent`: (1) Xóa bỏ 100% các biến đổi AST heuristic cứng nhắc (như `convert_subtractions_to_financial_ratios`), chuyển sang kiến trúc Pure LLM suy luận định lượng dựa trên chẩn đoán lỗi (Diagnostic-Guided), (2) Triển khai cơ chế thăng cấp Pass-First phá vỡ bẫy khóa thăng cấp (Promotion Deadlock), (3) Tích hợp Cổng đồng bộ hóa Decay (Decay Coherence Gate) triệt tiêu độ trễ tín hiệu kép.  
**Nguồn tham chiếu:**
- `docs/reports/worldquant-brain-optimizer-design-logic-and-deep-audit.md`
- `docs/decisions/121-worldquant-official-portfolio-mechanics-fitness-turnover-and-weight-bounding.md`
- `docs/decisions/91-eliminate-rule-based-hypothesis-fallbacks-and-enforce-fail-closed-pure-llm.md`
- `docs/decisions/64-full-llm-alpha-refinement-and-rulebased-elimination-spec.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

**Phạm vi tác động:**
- `src/brain_research/application/optimizer.py`
- `src/brain_research/graph/nodes/decision_promotion.py`
- `src/brain_research/domain/transformations.py`
- `tests/unit/test_pure_llm_diagnostic_optimizer.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua đợt kiểm toán thực nghiệm quy mô lớn trên **1,315 lượt mô phỏng biến thể Optimizer** trong database (`data/brain-research.db`) và Trace `515cf61c76e8c47b95fcb3af9f99dd86`, hệ thống bộc lộ 3 vấn đề kiến trúc nghiêm trọng:
1. **Hiệu suất chuyển đổi đạt chuẩn sàn chỉ đạt 3.0% (39/1,315)**: Phân hệ Optimizer dựa trên các quy tắc heuristic thay thế chuỗi cứng (`convert_subtractions_to_financial_ratios`, thay thế regex) phá hủy cấu trúc toán học tinh vi của các siêu Alpha (kéo $70.5\%$ biến thể trượt `LOW_SHARPE`).
2. **Bẫy Khóa Thăng Cấp (Promotion Deadlock)**: Khi ứng viên gốc chưa đạt chuẩn (`passed == False`) nhưng có Sharpe cao ($2.24$, điểm composite $2.85$), Optimizer tìm ra biến thể được chuẩn hóa **đạt 100% tiêu chí sàn (`passed == True`)** với Sharpe $2.15$ (điểm $2.60$). Do điều kiện `var_score >= best_score * 1.02`, Optimizer từ chối biến thể hợp lệ duy nhất và giữ lại ứng viên lỗi không thể submit.
3. **Xung đột làm trễ kép (Double-Decay Lag)**: AST đã có `ts_decay_linear(signal, 8)` nhưng simulation settings tự động áp thêm `decay=4`, làm tín hiệu bị trễ 2 lần ($8 + 4 = 12$ ngày), làm suy giảm nghiêm trọng biên lợi nhuận.
4. **Vi phạm Dev Rules (`LLM_PROMPT_RULES.md`)**: Việc hardcode các công thức mẫu trong Python không thể tổng quát hóa cho 4,367 trường dữ liệu và các thị trường khác nhau.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Loại Bỏ Hoàn Toàn Heuristic AST Hardcode & Tích Hợp Pure LLM Reasoning
1. **Xóa bỏ các hàm biến đổi chuỗi thô**: Loại bỏ `convert_subtractions_to_financial_ratios` và các phép thay thế regex đơn điệu trong `optimizer.py`.
2. **Pure LLM Mathematical Restructuring**: Cho phép Optimizer tích hợp năng lực suy luận Pure LLM (`AlphaRefinementAgent` / `refine_candidate_with_llm`). LLM nhận phản hồi định lượng khách quan (Observed vs Thresholds: Sharpe, Fitness, Turnover, Margin, Weight Distribution), tự do tái cấu trúc biểu thức theo bản chất dữ liệu mà không bị mớm công thức mẫu.
3. **Diagnostic-Aware Priority Ordering**: Khi sinh biến thể cục bộ, sắp xếp thứ tự ưu tiên dựa trên chính lỗi thực tế của Alpha (`CONCENTRATED_WEIGHT` $\to$ bọc ngưỡng phân phối $\pm 2.5\sigma$ / `group_rank`; `LOW_FITNESS` $\to$ quét lưới Decay; `LOW_SUB_UNIVERSE_SHARPE` $\to$ `subindustry` neutralization).

### 2.2. Cơ Chế Thăng Cấp Pass-First Phá Vỡ Bẫy Deadlock
Cải tiến logic thăng cấp trong `AlphaOptimizerEngine.optimize`:
1. **Quy tắc Ưu tiên Trạng thái Đạt Chuẩn**:
   - Nếu Candidate ban đầu **chưa đạt chuẩn** (`passed == False`), mọi biến thể mới **đạt 100% tiêu chí sàn (`passed == True`)** và thỏa mãn ngưỡng tối thiểu (Sharpe $\ge 1.25$, Fitness $\ge 1.0$) **LUÔN ĐƯỢC ƯU TIÊN THĂNG CẤP LÀM BEST CANDIDATE**, bất kể điểm composite score toán học so với ứng viên lỗi.
   - Nếu cả 2 cùng `passed == True`, áp dụng nguyên tắc tăng trưởng Pareto điểm số $\ge \text{step\_best\_score} \times (1 + \text{min\_improvement})$.
2. **Chuẩn hóa Hàm Composite Score V2**:
   - $\text{Score} = \text{Sharpe} \times \sqrt{\max(\text{Fitness}, 0)} \times \left(1.0 + \min\left(\frac{\text{Margin}_{\text{bps}}}{10.0}, 0.5\right)\right) \times (1.5 \text{ nếu Passed else } 1.0)$.
   - Khử mẫu số phạt lặp Turnover (vì Fitness đã chứa Turnover ở mẫu số).

### 2.3. Cổng Đồng Bộ Hóa Decay (Decay Coherence Gate)
Trong `decision_promotion.py`:
- Trước khi gửi lệnh mô phỏng cho bất kỳ biến thể nào: Kiểm tra xem AST của biểu thức có chứa toán tử làm mượt (`ts_decay_linear`, `ts_mean`, `ts_decay_exp_window`) hay không.
- Nếu AST đã có toán tử làm mượt: Thiết lập `settings["decay"] = "0"` để triệt tiêu hiện tượng trễ kép (Double-Decay Lag), bảo toàn trọn vẹn độ nhạy PnL của tín hiệu.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Nâng tỷ lệ chuyển đổi Alpha đạt chuẩn nộp sàn từ $3.0\%$ lên $> 25\%$.
  - Triệt tiêu 100% hiện tượng Promotion Deadlock (không còn tình trạng vứt bỏ biến thể đã Pass sàn).
  - Tuân thủ 100% nguyên tắc Pure LLM và không có sample alpha hardcoding (`LLM_PROMPT_RULES.md`).
- **Rủi ro & Biện pháp giảm thiểu:**
  - *Tiêu tốn Token LLM:* Hạn chế số lần gọi LLM trong Optimizer bằng cách chỉ kích hoạt khi ứng viên có tiềm năng (Sharpe $\ge 1.0$ hoặc PnL $> \$500K$).

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Tài liệu hoàn chỉnh trước khi code (Docs-First Verified):**
   - ADR-122 và Spec tương ứng được lưu trữ và re-index vào `docs/decisions/README.md`.
2. **Kiểm thử Đơn vị (`tests/unit/test_pure_llm_diagnostic_optimizer.py`):**
   - Xác thực Pass-First Promotion ưu tiên biến thể Passed trước Candidate Unpassed.
   - Xác thực Decay Coherence Gate tự động đặt `decay="0"` khi AST đã có `ts_decay_linear`.
   - Xác thực Diagnostic-Aware Variant Ordering đẩy đúng biến thể đặc trị lên đầu.
   - Xác thực Composite Score V2 không phạt lặp Turnover và thưởng Trade Margin.
3. **Kiểm tra Hệ thống:**
   - `uv run pytest tests/unit -m "not slow" -q` pass 100%.
   - `uv run ruff check src tests main.py` sạch sẽ.
