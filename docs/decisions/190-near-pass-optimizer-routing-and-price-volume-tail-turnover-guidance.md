# Quyết định Kiến trúc 190: Sửa Lỗi Routing Cho Ứng Viên Gần Pass, Bổ Sung Simulation Settings Context và Chỉ Đạo Nén Đuôi Phân Vị Giảm Turnover Cho Price-Volume

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** Lead Quantitative Architect & Modeler Specialist  
**Mục tiêu:**  
1. Khắc phục triệt để lỗi phân luồng (Routing Disconnect) khiến ứng viên gần pass (Sharpe >= 1.25, Fitness >= 0.85 như 0.96) bị chặn không bao giờ vào `optimize_agent` do lệch `candidate_id` khi Modeler sinh biến thể mới.  
2. Bổ sung `simulation_settings` (`universe`, `delay`, `decay`, `neutralization`, `truncation`) vào prompt của LLM Modeler để loại bỏ điểm mù siêu tham số môi trường thực thi.  
3. Cập nhật chỉ đạo toán học khách quan trong LLM Modeler Prompt theo chuẩn `docs/dev_rules/LLM_PROMPT_RULES.md`: Hướng dẫn cơ chế nén tỷ trọng đuôi phân vị cực trị (Extreme Tail Conviction & Power Scaling) để hạ Turnover mà không gây suy thoái Returns và Sharpe đối với tín hiệu ngắn hạn Price-Volume.

**Nguồn tham chiếu:**  
- `docs/dev_rules/LLM_PROMPT_RULES.md`  
- `docs/decisions/180-eliminate-double-modeler-and-preserve-refined-candidates.md`  
- `docs/decisions/186-activate-alpha-optimizer-for-is-passed-candidates.md`  
- `docs/decisions/188-objective-fitness-turnover-tradeoff-and-safe-denominator-prompting.md`  
- Trace Langfuse: `2c2fa20cd3817f78037541057cbbd48f`  

**Phạm vi tác động:**  
- `src/brain_research/graph/nodes/decision_nodes.py`  
- `src/brain_research/graph/nodes/persistence_nodes.py`  
- `src/brain_research/agents/alpha/modeler.py`  
- `tests/unit/test_near_pass_optimizer_routing_adr190.py`  

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong đợt kiểm toán thực tế trace `2c2fa20cd3817f78037541057cbbd48f` (125 observations, 27 mô phỏng trên sàn WorldQuant Brain):
1. **Ứng viên đạt đỉnh Sharpe 1.59, Returns 15.62%, nhưng Fitness dừng ở 0.96** (`candidatepk-refine-ec743bde`). Ứng viên chỉ thiếu đúng **0.04** để vượt qua ngưỡng sàn Fitness 1.00 và Pass In-Sample (IS).
2. **Điểm gãy phân luồng (Routing Disconnect Bug)**:
   - Khi node `research_decision` phát hiện ứng viên gần pass (`is_candidate_viable_for_opt = True`), nó quyết định `NEAR_PASS_CANDIDATE_ROUTE_TO_OPTIMIZER`.
   - Tuy nhiên, mã nguồn gán `output["candidate"] = refined_candidates[0]` (biến thể mới do Modeler sinh ra, chưa mô phỏng).
   - Đến router `_route_after_research_decision` trong `persistence_nodes.py`, hệ thống đối chiếu `curr_cid` (của biến thể mới) với `eval_cid` (của ứng viên cũ vừa mô phỏng). Do không khớp, cờ `eval_belongs_to_candidate` trả về `False`.
   - Router lập tức bỏ qua `optimize_agent` và rơi thẳng xuống `persist_memory`! Toàn bộ 27 lượt mô phỏng **hoàn toàn không kích hoạt `optimize_agent` một lần nào**!
3. **Điểm mù siêu tham số mô phỏng (Missing Simulation Context)**:
   - LLM Modeler khi nhận yêu cầu tinh chỉnh biểu thức hoàn toàn không được biết sàn đang mô phỏng ở `universe` nào (TOP3000), `decay` bao nhiêu ngày (5), `truncation` bao nhiêu (0.08), hay `neutralization` gì (SUBINDUSTRY).
4. **Bẫy suy thoái tín hiệu ngắn hạn khi tăng decay**:
   - Đối với tín hiệu đảo chiều khối lượng (Volume-conditioned Reversal), hiện tượng mean-reversion diễn ra tập trung trong 1-3 ngày.
   - Khi Modeler cố gắng giảm Turnover bằng cách tăng `decay` từ 5 lên 7-8 ngày hoặc chia cho biến động `systematic_risk`, PnL/Returns sụt giảm từ 15.6% xuống 8.5% và Sharpe sụt từ 1.59 xuống 1.10 nhanh hơn mức giảm của Turnover, khiến Fitness tụt từ 0.96 xuống 0.60!
   - Modeler thiếu hướng dẫn toán học: Với Price-Volume ngắn hạn, hạ Turnover hiệu quả nhất là **lọc tập trung tỷ trọng vào các cú shock cực trị (Extreme Tail Conviction via sub-linear/super-linear power scaling hoặc rank thresholding)** thay vì dàn trải 3,000 mã và kéo dài decay.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### A. Sửa Lỗi Routing trong `decision_nodes.py` & `persistence_nodes.py`
1. **Bảo tồn đúng ứng viên gần pass cho Optimizer**:
   - Khi `is_candidate_viable_for_opt` là `True` (`reason="NEAR_PASS_CANDIDATE_ROUTE_TO_OPTIMIZER"`), `output["candidate"]` và `output["candidate_id"]` được giữ nguyên là ứng viên gần pass đã mô phỏng (`current.candidate`).
   - Các biến thể `refined_candidates` từ Modeler được nạp đầy đủ vào `candidate_batch` và `candidate_queue` để Optimizer thừa hưởng làm `initial_variants`.
2. **Khắc phục router `_route_after_research_decision`**:
   - Cho phép định tuyến sang `"optimize_agent"` khi `decision_reason == "NEAR_PASS_CANDIDATE_ROUTE_TO_OPTIMIZER"` hoặc khi ứng viên hiện tại thỏa mãn tiêu chí Near-Pass, bảo đảm không bị chặn bởi điều kiện lệch ID biến thể mới.

### B. Bổ sung `simulation_settings` vào Prompt của Modeler
- Trong `AlphaModeler._build_refinement_prompt` và `AlphaModeler.refine_with_strategic_directive`:
  - Trích xuất `current_simulation_settings` từ `simulation.settings` hoặc `current.simulation_settings` (gồm `universe`, `delay`, `decay`, `neutralization`, `truncation`).
  - Đưa trường `"simulation_settings"` vào đối tượng JSON `user_payload` truyền cho LLM.

### C. Cập nhật Hướng dẫn Giảm Turnover cho Price-Volume Tuân thủ LLM Rules
- Bổ sung nguyên tắc toán học khách quan (100% tiếng Anh kỹ thuật, zero sample alphas, zero hardcoded magic metrics):
  - *"High-Frequency & Price-Volume Turnover Mechanics: For short-term price-volume signals where alpha horizons are tight (1-5 days), indiscriminately extending temporal decay lookbacks risks decaying signal predictive power and depressing annualized returns faster than turnover compresses. To effectively reduce turnover without eroding Sharpe and Returns, concentrate conviction onto extreme distributional tails (e.g. non-linear continuous power transformations or selective rank thresholds) to eliminate noisy micro-churn in low-conviction regimes while maintaining high exposure during acute dislocation events."*

---

## 3. Tiêu chí Nghiệm thu & Kiểm chứng (Acceptance Criteria & Verification)

1. **Unit Test TDD**:
   - Viết test case chứng minh ứng viên Sharpe >= 1.25, Fitness >= 0.85 khi đi kèm `refined_candidates` vẫn giữ đúng `candidate_id` gốc và được `_route_after_research_decision` chuyển hướng thành công sang `"optimize_agent"`.
   - Viết test case chứng minh prompt của Modeler chứa đầy đủ `simulation_settings` và hướng dẫn giảm turnover đuôi phân vị Price-Volume.
2. **Linter & Type Checker**:
   - `uv run ruff check src tests` không có lỗi.
   - Toàn bộ test suite liên quan chạy PASSED 100%.
