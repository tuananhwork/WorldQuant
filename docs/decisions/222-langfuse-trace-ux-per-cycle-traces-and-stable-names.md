# Quyết định Kiến trúc 222: Trace Langfuse Theo Chu Kỳ, Tên Observation Cố Định và Tóm Tắt Kết Quả

**Trạng thái:** ACTIVE
**Ngày cập nhật:** 2026-10-28
**Tác giả / Agent:** Claude Code
**Mục tiêu:** Làm trace Langfuse đọc được và lọc được trên UI: mỗi harvest cycle là một trace trong session của run, tên observation là bộ từ vựng cố định, kết quả (verdict, KPI, lỗi) hiện ngay trên cây trace qua `level`/`status_message`, và score không lẫn quần thể.
**Nguồn tham chiếu:** `src/brain_research/application/tracing_core.py`, `tracing_run_scope.py`, `tracing_names.py`, `tracing_scores.py`, `tracing_kpis.py`, `tracing.py`, `tracing_generation.py`, `llm.py`, `agents/data_cartographer/traced_tool.py`, `scripts/observe_trace.py`, `scripts/langfuse_score_configs.py`; ADR-167 (generation hierarchy), ADR-198 (tracing overhaul), ADR-221 (parallel lanes).
**Phạm vi tác động:** Tầng tracing, run loop, evaluation/optimizer/robustness spans, Direct API adapter span, cartographer tools, LLM client, script quan sát.

## 1. Bối cảnh & Vấn đề Thực tế

- `trace_run` mở một observation gốc cho cả run: một trace kéo dài hàng giờ với hàng trăm observation, timeline khó đọc và score cấp trace (trung bình Sharpe mọi candidate) vô nghĩa. Mỗi lane (ADR-221) dùng `session_id=<run>-laneN` nên một run thành nhiều session rời.
- Tên observation chứa ID động (`simulate_alpha:<cand>`, `optimizer:variant:<cand>`, `robustness:test:2_<cand>`, `optimizer:step:3`): Langfuse gom latency/cost/filter theo tên nên mỗi candidate thành một loại riêng.
- Gần như mọi node là `agent`, kể cả node tất định; `level`/`status_message` chỉ dùng khi có exception, nên candidate bị loại, simulation lỗi, cache hit trông giống hệt span thành công.
- Score optimizer có fallback `trace_id = run_id` (không phải trace id) → score mồ côi. Score optimizer và score đánh giá chính trùng tên (`sharpe_ratio`) nên analytics trộn hai quần thể; `evaluation_passed` trùng nghĩa với `evaluation_verdict`.
- KPI cấp run (`total_simulations`, `run_verdict`) nằm trong whitelist metadata nhưng không bao giờ được ghi.
- Tool call của cartographer không có observation; generation LLM gộp mọi retry và báo model cấu hình thay vì model thực sự trả lời; lượt chat nhồi nguyên JSON schema của tools vào metadata mỗi turn; tag theo alpha ghi vào metadata observation (Langfuse chỉ có tag cấp trace) nên không lọc được gì.

## 2. Quyết định Kiến trúc

1. **Trace theo chu kỳ, session theo run.** `trace_run` không mở observation; nó đặt `RunTraceScope` (ContextVar, an toàn theo thread lane) mang `session_id = base run id`, user/version/environment và tag `lane:N`. Mỗi `trace_iteration` ngoài trace đang hoạt động là gốc của trace `worldquant.iteration` (observation `iteration`). Khi run kết thúc, kết quả ghi qua `scope.update(output=...)` được phát thành trace ngắn `worldquant.run_summary` trong cùng session. Metadata truyền xuống mọi observation chỉ gồm vài ID ngắn (`run_id`, `base_run_id`, `iteration_id`, `lane`, `environment`, `release`, `version`, `wqb_adapter_mode`), vì Langfuse ép giá trị về chuỗi ≤ 200 ký tự và chép chúng lên mọi observation.
2. **Tóm tắt kết quả ở đầu output.** Output của iteration và run summary bắt đầu bằng `summary` (một dòng: trạng thái, số thử nghiệm, số IS pass, Sharpe tốt nhất) và `kpis` (kèm lý do loại phổ biến nhất); cùng dòng đó là `status_message`. Kết quả chu kỳ là score cấp trace `cycle.is_passes`, `cycle.best_sharpe`, nên bảng Traces lọc/sắp xếp được theo kết quả.
3. **Tên observation cố định** (`tracing_names.py`): `wq.simulate`, `eval.candidate`, `optimizer.step`, `optimizer.variant`, `robustness.test`, `db.*`, `research.*`, `cycle-N` (thay `generation-N`, tránh nhầm với kiểu GENERATION của LLM), `cartographer.tool.<tool>`. ID candidate nằm trong metadata và `status_message`. Tên LLM `llm:<Task>` vốn đã là tập hữu hạn nên giữ nguyên (`llm_contracts` không được import tầng application).
4. **Kiểu observation phản ánh node** (`NODE_OBSERVATION_TYPES`): node có LLM là `agent`, gọi nền tảng là `tool`, kiểm tra policy là `evaluator`, cổng chặn là `guardrail`, còn lại `span`. Bảng này là nguồn duy nhất cho cả graph tự trị và graph submission.
5. **Level và status message.** Candidate bị loại → `WARNING` + `REJECTED <cand>: <lý do> | sharpe=… fit=… to=…`; simulation lỗi → `ERROR`; cache hit → `DEBUG`; check nền tảng FAIL (vd. `CONCENTRATED_WEIGHT`) được nêu tên; generation thành công sau retry → `WARNING` + danh sách attempt thất bại; tool cartographer lỗi → `WARNING`.
6. **Một đường ghi score** (`record_candidate_scores`): mọi đường đánh giá (batch, single, optimizer) ghi cùng bộ tên, metadata `{candidate_id, stage}` và `comment = candidate_id`. Đánh giá chính dùng tên trần; optimizer dùng tiền tố `optimizer.`. Không có trace id thì không ghi (không bao giờ đoán trace). Bỏ `evaluation_passed`. `scripts/langfuse_score_configs.py` tạo Score Config (kiểu, khoảng, category) cho các tên này, idempotent.
7. **Generation trung thực.** Generation ghi model thực sự trả lời (field `model` của response) và tính cost theo model đó; mỗi attempt thất bại được liệt kê trong `attempt_failures`; bỏ `totalCost`/`usageDetails` trùng với `cost_details`/`usage_details` native. Lượt chat chỉ ghi tên tool.
8. **Dọn nhiễu.** Xoá `traced_graph_route` (không được dùng) và tag giả trên observation.

## 3. Tác động Hệ thống & Rủi ro

- Trace cũ vẫn đọc được: `observe_trace.py` nhận cả tên mới lẫn tên cũ có ID; nhãn cha tổng hợp đổi thành `iteration:<id> (IN_PROGRESS)`. Dashboard/bộ lọc Langfuse tự tạo theo tên cũ phải đổi sang tên mới.
- Score `sharpe_ratio` từ optimizer chuyển thành `optimizer.sharpe_ratio`; truy vấn score cũ cần tính cả hai tên trong giai đoạn chuyển tiếp.
- Một run giờ là nhiều trace: xem toàn run bằng Sessions view hoặc `observe_trace.py <run_id> --session`. `observe_trace.py <TRACE_ID>` chỉ còn mô tả một chu kỳ.
- Span tầng run nằm ngoài iteration (nếu sau này thêm) sẽ không có trace để gắn vào; mọi span hiện tại đều nằm trong iteration.
- Đã kiểm chứng, không phải lỗi: nghi vấn score evaluate bị ghi hai lần. Đường batch ghi trên `eval.candidate` và bỏ qua cấp node (có `batch_summary`); đường single chỉ ghi ở cấp node.

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng

- Test: `tests/unit/test_trace_ux_adr222.py` (run scope, KPI, status helper, bảng kiểu node, tool cartographer), `tests/unit/test_tracing.py` (trace theo chu kỳ trong session base run, trace run summary), `tests/unit/test_optimizer_langfuse_scores.py` (tiền tố `optimizer.`, không có score mồ côi), `tests/unit/test_observability_tracing.py`, `tests/unit/test_llm_retry_visibility.py`, `tests/unit/test_observe_trace_script.py`, `tests/unit/test_langfuse_score_configs_script.py`.
- Chưa kiểm chứng trên Langfuse thật (container cloud không truy cập được Langfuse local). Khi chạy run tiếp theo có Langfuse: kiểm tra Sessions view gom đủ lane, cây trace tô vàng candidate bị loại, `--errors` chỉ liệt kê WARNING/ERROR, và chạy `scripts/langfuse_score_configs.py --apply` một lần.
