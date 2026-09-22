# Kế Hoạch Triển Khai: Mở Rộng Ngân Sách Tinh Chỉnh Alpha Ngôi Sao Lên 6 Thế Hệ và Hạn Mức Giả Thuyết Động (Plan 67)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-21  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Kế hoạch hành động để nâng cấp các hằng số ngân sách tinh chỉnh, mở rộng hạn mức giả thuyết động, và cập nhật test suite.  
**Nguồn tham chiếu:**
- `docs/decisions/67-expand-elite-refinement-budget-and-dynamic-hypothesis-cap.md`
- `docs/specs/67-expand-elite-refinement-budget-and-dynamic-hypothesis-cap-spec.md`
**Phạm vi tác động:**
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/graph/nodes/persistence_nodes.py`
- `tests/unit/test_alpha_refiner_llm.py`

---

## 1. Phân Kỳ Triển Khai (Implementation Phases)

### Phase 1: Cập Nhật Ngân Sách & Dynamic Cap Trong Code
1. **Nhiệm vụ 1.1**: Cập nhật `decision_nodes.py`:
   - `max_depth = 6` cho Elite Tier (PnL $\ge \$1	ext{M}$ hoặc Sharpe $\ge 1.25$).
   - `max_depth = 4` cho Promising Tier.
   - `max_depth = 2` cho Standard Tier.
   - `limit = 4` cho số biến thể sinh ra trong mỗi lượt gọi LLM Refiner.
   - Áp dụng `get_dynamic_hypothesis_max_experiments` nâng trần lên 12 khi có Elite Alpha.
2. **Nhiệm vụ 1.2**: Cập nhật `alpha_agent.py`:
   - Cập nhật default `limit = 4` trong `refine_candidate_with_llm`.
   - Cập nhật prompt context hiển thị đúng `max_generations = 6`.

### Phase 2: Kiểm Thử & Xác Thực (Verification)
1. **Nhiệm vụ 2.1**: Cập nhật unit tests trong `tests/unit/test_alpha_refiner_llm.py` để xác thực `max_depth = 6` và dynamic cap = 12.
2. **Nhiệm vụ 2.2**: Chạy `uv run ruff check src tests main.py` và `uv run pytest tests/unit -m "not slow" -q`.

---

## 2. Tiêu Chí Nghiệm Thu (Done Criteria)

- [ ] ADR 67 được lập chỉ mục đầy đủ trong `docs/decisions/README.md`.
- [ ] Codebase cập nhật đầy đủ ngân sách 6 thế hệ và dynamic cap 12.
- [ ] 100% unit tests vượt qua với 0 lỗi linter.
