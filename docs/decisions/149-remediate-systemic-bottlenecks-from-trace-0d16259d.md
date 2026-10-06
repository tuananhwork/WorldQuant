# Quyết định Kiến trúc 149: Khắc Phục Triệt Để 5 Điểm Nghẽn Hệ Thống Sau Kiểm Toán Trace 0d16259d

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-01  
**Tác giả / Agent:** Lead Quantitative Validation Engineer & System Architect  
**Mục tiêu:** Khắc phục triệt để và toàn diện 5 điểm nghẽn hệ thống phát hiện qua kiểm toán toàn diện 749 observations, 94 Alphas trên WorldQuant Brain trong Trace `0d16259d5bc9fad5cff5ac2037c373bd`:
1. **Chấm dứt "Death Loop" tại Intent Gate (`expression_nodes.py:315`):** Cho phép trạng thái intent `PARTIAL` tiếp tục đi vào sinh biểu thức nếu có ít nhất 1 intent hợp lệ (`supported_count > 0`), đồng bộ với chuẩn ADR-144, xóa bỏ 5-7 vòng lặp rỗng `PENDING_GENERATION` mỗi iteration.
2. **Kích hoạt Cơ chế Cứu Alpha Near-Pass Sharpe Cao (`decision_nodes.py` & `decision_promotion.py`):** Mở rộng định tuyến sang `optimize_agent` cho các alpha đạt `Sharpe >= 1.25`, `Fitness >= 0.70`, và `Turnover <= 0.45`, cứu 16 Alphas tiềm năng từng bị loại oan ở Iteration 1 để tối ưu hóa decay/bounding vượt sàn Fitness 1.00 một cách tự nhiên.
3. **Nối thông Trí nhớ Liên-Iteration (`service.py:run_loop`):** Tích lũy danh sách `experiments` qua các iteration trong cùng một run và nạp vào state của iteration tiếp theo, chấm dứt tình trạng "mất trí nhớ" (Cross-Iteration Amnesia) và đưa dữ liệu chẩn đoán thực tế vào Prompt LLM.
4. **Khai tử Hoàn toàn Fallback Catalog Cơ học (`generation/generator.py`):** Xóa bỏ hoàn toàn việc gọi `_catalog_fallback_expressions` khi semantic admission rỗng, tuân thủ 100% Pure LLM Fail-Fast để xoay chuyển giả thuyết sạch sẽ.
5. **Đồng bộ Nguyên tử Hàng đợi tại `_static_validate` (`expression_nodes.py`):** Cập nhật `candidate_queue = valid_batch[1:]` và dọn sạch khi rỗng, triệt tiêu con trỏ ma và lỗi nhảy cóc bước mô phỏng.

**Nguồn tham chiếu:**
- Báo cáo kiểm toán: `docs/reports/audit-trace-0d16259d5bc9fad5cff5ac2037c373bd.md`
- Kế hoạch triển khai: `docs/plans/2026-10-01-remediate-trace-0d16259d-systemic-bottlenecks.md`
- Quyết định kiến trúc liên quan: ADR-144, ADR-145, ADR-147, ADR-148
- Bộ kiểm thử: `tests/unit/test_remediation_trace_0d16259d.py`

**Phạm vi tác động:**
- `src/brain_research/graph/nodes/expression_nodes.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/graph/nodes/decision_promotion.py`
- `src/brain_research/application/service.py`
- `src/brain_research/application/generation/generator.py`
- `tests/unit/test_remediation_trace_0d16259d.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Kiểm toán Trace ID `0d16259d5bc9fad5cff5ac2037c373bd` (kéo dài 2h09m, 94 Alphas đánh giá: 91 Rejected, 3 Passed) xác định 5 vấn đề cốt lõi:
1. **Lỗi Kẹt Cổng Intent (Line 315 `expression_nodes.py`):** Khi `hypothesis_agent` sinh intent trừu tượng (`revision_velocity`, `consensus_migration`), `FieldIntentMapper` trả về trạng thái `PARTIAL` (đã khớp 2/4 intents). Do `expression_nodes.py` kiểm tra cứng `if active_intent_map.status is not IntentMapStatus.SUPPORTED:`, hệ thống coi `PARTIAL` là lỗi, xả hàng đợi và gán candidate rỗng `PENDING_GENERATION`. Hậu quả: Lặp 5-7 vòng rỗng mỗi iteration, đốt 33 lượt Syntax Repair và hơn 50% thời gian chạy.
2. **Bẫy Fitness Gate & Bỏ rơi Alpha Sharpe cao:** 16 Alphas ở Iteration 1 đạt Sharpe 1.25 đến 1.48 (PnL > $3.5M - $4M) nhưng bị đánh rớt 100% vì Fitness chỉ đạt 0.70-0.95 do Turnover cao kéo tụt hệ số căn thức `sqrt(Returns / Turnover)`. Hệ thống không có đường định tuyến cứu nhóm alpha cận đạt này sang `optimize_agent`.
3. **Mất liên kết Ngữ cảnh giữa các Iteration:** Mỗi iteration trong `run_loop` chạy thread LangGraph riêng biệt và khởi tạo lại `experiments = []`. Kết quả mô phỏng của Iteration 1 bị vứt bỏ, Iteration 2 và 3 bắt đầu mù mờ từ con số 0, không nhận được bất kỳ phản hồi chẩn đoán định lượng nào từ các thử nghiệm trước.
4. **Fallback Cơ học Vô nghĩa:** Khi biểu thức LLM trượt semantic gate, hàm `_catalog_fallback_expressions` tự động ghép nối thô thiển các trường rank/zscore cơ học, làm mất sạch ý nghĩa kinh tế.
5. **Lệch pha Hàng đợi Static Validate:** `_static_validate` chỉ cập nhật `candidate_batch` mà không đồng bộ nguyên tử `candidate_queue`, gây rò rỉ con trỏ cũ.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Sửa Cổng Intent tại `expression_nodes.py` theo Chuẩn ADR-144:**
   - Thay thế điều kiện ép cứng `status is not SUPPORTED`.
   - Tính toán `supported_count` từ các binding có `mapping_kind in (MappingKind.DIRECT, MappingKind.APPROVED_PROXY)`.
   - Chỉ kích hoạt nhánh unsupported khi `len(bindings) > 0 and supported_count == 0` (100% intent không map được). Trạng thái `PARTIAL` với $\ge 1$ intent hợp lệ được tiếp tục đi vào sinh biểu thức bình thường.
2. **Kích hoạt Cứu Alpha Near-Pass Sharpe Cao:**
   - Trong `_route_after_research_decision` (`decision_nodes.py`): Bổ sung điều kiện kích hoạt `optimize_agent` khi:
     `eval_sharpe >= 1.25 and eval_fitness >= 0.70 and cand_turnover <= 0.45`.
   - Trong `_optimize_agent` (`decision_promotion.py`): Đồng bộ biến `is_candidate_viable` để tiếp nhận và tối ưu hóa nhóm ứng viên này qua lưới decay thích ứng và bounding $[-2.5, 2.5]$ nhằm đưa Fitness lên $\ge 1.00$.
3. **Truyền Ngữ cảnh Lịch sử Liên-Iteration trong `run_loop`:**
   - Duy trì `accumulated_experiments: list[CandidateExperiment] = []` qua các vòng lặp trong `AutonomousRunService.run_loop`.
   - Sau mỗi iteration, tích lũy các experiments hợp lệ. Ở iteration tiếp theo, truyền danh sách này vào `run_once`, nạp 20 phần tử gần nhất vào `state["experiments"]` để `_build_prior_feedback` đưa vào prompt LLM làm dữ liệu chẩn đoán thực tế.
4. **Khai tử Fallback Catalog trong `generation/generator.py`:**
   - Xóa bỏ việc gọi `_catalog_fallback_expressions` khi semantic admission rỗng. Trả về `candidates = []` để `_expression_agent` fail-fast và xoay trục giả thuyết mới.
5. **Đồng bộ Nguyên tử Hàng đợi tại `_static_validate`:**
   - Khi có `valid_batch`: `output["candidate_queue"] = [c.model_dump(mode="json") for c in valid_batch[1:]]`.
   - Khi `not valid_batch`: `output["candidate_queue"] = []`.

---

## 3. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

- Bộ test suite `tests/unit/test_remediation_trace_0d16259d.py` đạt 100% PASS bao phủ cả 5 trường hợp kỹ thuật.
- Toàn bộ test suite hồi quy (`test_unsupported_data_gate_adr144.py`, `test_post_simulation_routing_adr142.py`, `test_audit_remediation_trace_f1402f52.py`) tiếp tục đạt 100% PASS.
- `uv run ruff check src tests main.py` đạt chuẩn.
- `uv run python -m compileall -q src tests main.py` biên dịch thành công 100%.
