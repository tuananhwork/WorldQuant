# Kế Hoạch Triển Khai: Lựa Chọn Ứng Viên Đa Mục Tiêu, Dọn Dẹp Hàng Đợi Batch và Cơ Chế Bảo Vệ Đỉnh Cao Dòng Họ (Plan 68)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-21  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Kế hoạch triển khai mã nguồn chi tiết cho 4 cải tiến logic trong vòng lặp khép kín.  
**Nguồn tham chiếu:**
- `docs/decisions/68-composite-pareto-batch-selection-and-lineage-peak-rollback.md`
- `docs/specs/68-composite-pareto-batch-selection-and-lineage-peak-rollback-spec.md`
**Phạm vi tác động:**
- `src/brain_research/graph/nodes/evaluation_nodes.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/agents/alpha_agent.py`
- `tests/unit/test_alpha_refiner_llm.py`
- `tests/unit/test_batch_pipeline_sync.py`

---

## 1. Phân Kỳ Triển Khai (Implementation Phases)

### Phase 1: Hiện Thực Hóa Composite Score & Dọn Dẹp Hàng Đợi Trong `evaluation_nodes.py`
1. **Nhiệm vụ 1.1**: Viết hàm `compute_candidate_composite_score` trong `evaluation_nodes.py`.
2. **Nhiệm vụ 1.2**: Cập nhật hàm lựa chọn Best Candidate trong `_evaluate_impl` sử dụng `compute_candidate_composite_score`.
3. **Nhiệm vụ 1.3**: Dọn dẹp `candidate_queue` sau khi batch evaluate xong.

### Phase 2: Cung Cấp Ngữ Cảnh Cả Batch & Rollback Guard Trong `alpha_agent.py` & `decision_nodes.py`
1. **Nhiệm vụ 2.1**: Cập nhật `_build_refinement_prompt` để tiếp nhận `batch_outcomes` và hiển thị tóm tắt kết quả của cả 4 biến thể thế hệ trước.
2. **Nhiệm vụ 2.2**: Cập nhật `decision_nodes.py` để theo dõi đỉnh cao dòng họ và kích hoạt rollback khi thế hệ sau thoái hóa.

### Phase 3: Kiểm Thử Đơn Vị & Kiểm Thử Toàn Cục
1. **Nhiệm vụ 3.1**: Viết unit tests kiểm tra Composite Score, Queue Cleanliness, và Batch Context trong `tests/unit/test_alpha_refiner_llm.py`.
2. **Nhiệm vụ 3.2**: Chạy kiểm tra `ruff` và `pytest` đạt 100% pass rate.

---

## 2. Tiêu Chí Nghiệm Thu (Done Criteria)

- [ ] ADR 68 được đăng ký vào `docs/decisions/README.md`.
- [ ] Cả 4 điểm cải tiến logic được hiện thực hóa và có unit test xác thực.
- [ ] 100% unit tests vượt qua với 0 lỗi linter.
