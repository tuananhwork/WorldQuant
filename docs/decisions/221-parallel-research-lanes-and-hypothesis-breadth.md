# Quyết định Kiến trúc 221: Research Lane Song Song và Ngân Sách Bề Rộng Giả Thuyết

**Trạng thái:** ACTIVE
**Ngày cập nhật:** 2026-10-28
**Tác giả / Agent:** Claude Code
**Mục tiêu:** Tăng thông lượng farm alpha bằng cách chạy nhiều vòng nghiên cứu song song dưới một gate simulation dùng chung, và chuyển ngân sách từ chuỗi tinh chỉnh sâu sang nhiều giả thuyết độc lập kèm tín hiệu đồng thuận giữa các thử nghiệm anh em.
**Nguồn tham chiếu:** `src/brain_research/application/service_run_loop.py`, `src/brain_research/adapters/direct_api/adapter_support.py`, `src/brain_research/graph/decision/disposition_handlers.py`, `src/brain_research/application/alpha_pass_report.py`, `src/brain_research/adapters/vector_store.py`; ADR-196 (motif circuit breaker), ADR-212 (fail-closed).
**Phạm vi tác động:** Run loop, Direct API adapter, decision stage, evaluation events, vector store cache, `config.py`, `tests/conftest.py`.

## 1. Bối cảnh & Vấn đề Thực tế

- Một chu kỳ graph chạy tuần tự: trong lúc LLM sinh/tinh chỉnh (thường 30–500s mỗi lượt, có lúc gateway rớt kết nối sau 300s) thì không có simulation nào chạy, và ngược lại.
- Dữ liệu trong `data/brain-research.db` (44 giả thuyết có simulation thành công): trung vị 4 thử nghiệm mỗi giả thuyết, nhưng có chuỗi dài 16–31. Audit trước đó đo được bước tinh chỉnh có trung vị thay đổi Sharpe −0.17 và biến thể tốt nhất của optimizer kém cha −0.36: chuỗi sâu chủ yếu khai thác nhiễu IS (winner's curse).
- Một alpha vượt IS mà không có thử nghiệm anh em nào gần ngưỡng là dấu hiệu chọn lọc may mắn, nhưng log không cho thấy điều đó.

## 2. Quyết định Kiến trúc

1. **Research lane song song.** `research_parallel_lanes` (mặc định 2, tối đa 8): `run_loop` cấp cao nhất phát N vòng độc lập bằng `ThreadPoolExecutor`, run id `<run>-lane<N>`. Lane lỗi chỉ ghi cảnh báo, không dừng lane khác; chỉ ném lỗi khi không lane nào có kết quả. Lane worker không tự phát lane con. Chỉ lane 0 đồng bộ PnL OS; checkpoint chỉ dọn một lần ở coordinator.
2. **Gate simulation dùng chung.** Mọi `BrainDirectApiAdapter.simulate()` đi qua `shared_simulation_gate(wqb_platform_concurrent_simulations)` (BoundedSemaphore toàn tiến trình). Mặc định 2: run27 với gate 3 có 41 lần `CONCURRENT_SIMULATION_LIMIT_EXCEEDED`, 3 lần 429 và một simulation cạn 6 lần retry trong giờ đầu; vòng một lane trước đó (run26) không có lần nào.
3. **Ngân sách thử nghiệm mỗi giả thuyết.** `RunLimits.max_hypothesis_experiments` (từ `research_hypothesis_max_experiments`, mặc định 8, 0 = tắt). Phase `_hypothesis_budget_breaker` chạy ngay sau định tuyến theo policy: giả thuyết hiện tại đã có ≥ N thử nghiệm và candidate hiện tại chưa pass → `NEW_HYPOTHESIS` với lý do `HYPOTHESIS_EXPERIMENT_BUDGET_EXHAUSTED`. Candidate đã pass không bị chặn. **Gia hạn (2026-10-29):** nếu candidate hiện tại là near-pass (theo `current_is_near_pass`, kể cả khi đã qua optimizer) hoặc vừa lập Sharpe cao nhất của giả thuyết, giả thuyết được thêm tối đa `N // 2` thử nghiệm (trần cứng `N + N // 2`). Lý do: run33 bỏ alpha `88RqopJX` (Sharpe 1.54, Fitness 1.38, chỉ trượt `LOW_SUB_UNIVERSE_SHARPE`) đúng ở thử nghiệm thứ 9/8.
4. **Đồng thuận anh em.** `sibling_support()` đếm thử nghiệm khác cùng giả thuyết có Sharpe ≥ `min_sharpe − 0.15`; giá trị đi kèm event IS-pass (`sibling_support`) và dòng log tiến trình. Đây là chú thích, chưa phải gate chặn promote.
5. **An toàn đa luồng.** Cache client Qdrant tạo dưới lock (trước đây hai lane cùng mở storage local, lane thua rơi về bản sao snapshot và ghi đè cache). Quy tắc chung ghi tại `CODEBASE_DESIGN_RULES.md` C6.

## 3. Tác động Hệ thống & Rủi ro

- Thông lượng: LLM của lane này chạy chồng lên simulation của lane kia; trần simulation đồng thời không đổi (2).
- Rủi ro trùng lặp giữa lane: hai lane có thể khám phá giả thuyết gần nhau. Dedupe theo fingerprint vẫn chặn biểu thức trùng; trùng ở mức ý tưởng cần theo dõi qua log.
- Ghi đồng thời SQLite (domain DB, checkpoint) từ hai thread: SQLAlchemy/SQLite serialize ghi; chưa thấy lỗi khoá trong run27/run28 nhưng cần theo dõi `database is locked`.
- Log tiến trình cắt run id ở 12 ký tự nên hai lane hiện cùng tiền tố; phân biệt lane qua DB (`run_id`).
- Ngân sách 8 có thể cắt sớm một giả thuyết đang cải thiện thật; motif breaker (ADR-196) vẫn hoạt động độc lập.
- Test đơn vị ép `RESEARCH_PARALLEL_LANES=1` qua `tests/conftest.py`; test lane truyền giá trị tường minh.

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng

- Test: `tests/unit/test_parallel_research_lanes.py` (lane chạy đồng thời với run id riêng, lane lỗi không dừng lane khác, đỉnh gate không vượt giới hạn), `tests/unit/test_hypothesis_depth_cap.py`, `tests/unit/test_sibling_consensus.py`, `tests/unit/test_vector_store.py::test_concurrent_lanes_share_one_client_for_the_same_path`.
- Live: run28 (gate 2) không có `CONCURRENT_SIMULATION_LIMIT_EXCEEDED` hay 429 trong 25 phút đầu; run27 ghi nhận `HYPOTHESIS_EXPERIMENT_BUDGET_EXHAUSTED` một lần và chuyển giả thuyết bình thường.
- Chưa kiểm chứng: tỷ lệ alpha vượt IS và giá trị `sibling_support` trên alpha thật cần nhiều giờ chạy để so sánh với các run trước. Nếu `sibling_support = 0` chiếm đa số alpha vượt IS mà sau đó trượt OS, nâng chú thích thành gate promote.

## Bổ sung 2026-10-29: chọn target tinh chỉnh theo độ mạnh

Đo trên run31–run40 (mỗi lần simulate): tinh chỉnh cha có Sharpe ≥ 1.0 cho Sharpe ≥ 1.25 ở 19,3% số lần; cha 0.5–1.0 cho 2,0%; cha < 0.5 cho 0%; candidate ban đầu 0,7%; biến thể optimizer 26,2%. Strategist (LLM) có lúc chọn target cũ yếu (Sharpe 0.36) trong khi giả thuyết đã có candidate 1.03–1.12. Phase `_prefer_strong_target` ([POLICY:TARGET_STRENGTH], `graph/decision/target_resolution.py`): nếu đỉnh của giả thuyết đạt ≥ 0.8 × `min_sharpe` của policy và |Sharpe| của target do strategist chọn thấp hơn đỉnh quá 0.1 × `min_sharpe`, target được đổi sang đỉnh. Không cắt tinh chỉnh cha 0.5–1.0 vì nhóm này vẫn hiệu quả hơn sinh candidate mới.

