# Kế Hoạch Triển Khai: Bãi Bỏ Cơ Chế Sửa Công Thức Rule-Based và Chuyển Sang Full LLM Alpha Refiner

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-21  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Kế hoạch hành động từng bước (step-by-step implementation plan) để tái cấu trúc toàn bộ luồng quyết định sửa đổi alpha trong LangGraph, xóa bỏ code bọc template tĩnh, và xây dựng node `alpha_refiner_node` thuần LLM.  
**Nguồn tham chiếu:**
- `docs/decisions/64-eliminate-rulebased-remediation-and-enable-full-llm-formula-decisions.md`
- `docs/specs/64-full-llm-alpha-refinement-and-rulebased-elimination-spec.md`
- `docs/dev_rules/TDD_RULES.md`
- `docs/dev_rules/CLAUDE.md`
**Phạm vi tác động:**
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/application/dynamic_diagnostic.py`
- `tests/unit/test_alpha_refiner.py`
- `tests/unit/test_decision_nodes.py`

---

## 1. Phân Kỳ Triển Khai (Implementation Phases)

### Phase 1: Xây Dựng Module LLM Alpha Refiner & Prompt Contract (TDD Red-Green)
1. **Nhiệm vụ 1.1**: Viết unit test mới `tests/unit/test_alpha_refiner_llm.py`:
   - Kiểm tra prompt builder tạo đúng định dạng JSON 100% tiếng Anh chuẩn với các metrics, failed checks, và historical variants.
   - Kiểm tra parser xử lý phản hồi từ LLM thành danh sách `AlphaCandidate` hợp lệ.
2. **Nhiệm vụ 1.2**: Hiện thực hóa phương thức `AlphaAgent.refine_candidate_with_llm(...)`:
   - Gửi yêu cầu đến LLM client với system prompt định lượng không thiên lệch (Zero Sample Alpha Hardcoding).
   - Xác thực biểu thức đầu ra qua `ExpressionCompiler`.

### Phase 2: Dọn Dẹp và Bãi Bỏ Toàn Bộ Template Mutation Trong `decision_nodes.py`
1. **Nhiệm vụ 2.1**: Xóa bỏ khối bọc chuỗi template tĩnh (`remediation_candidates.append(...)`, `ts_decay_linear(group_neutralize(...))`).
2. **Nhiệm vụ 2.2**: Xóa bỏ cơ chế `STAGNATION_DETECTED_EXPLORATION_JUMP` cộng ghép chuỗi AST thô bạo (`add(..., rank(...))`).
3. **Nhiệm vụ 2.3**: Định tuyến toàn bộ các trường hợp `NEEDS_STABILIZATION`, `EVALUATION_FAILED`, `NEAR_PASS_OPTIMIZATION` sang hàm `AlphaAgent.refine_candidate_with_llm(...)`.

### Phase 3: Kiểm Thử Tích Hợp & Đánh Giá Hồi Quy (Regression Testing)
1. **Nhiệm vụ 3.1**: Chạy toàn bộ test suite unit:
   ```bash
   uv run pytest tests/unit -m "not slow" -q
   ```
2. **Nhiệm vụ 3.2**: Chạy kiểm tra linting và type-checking:
   ```bash
   uv run ruff check src tests main.py
   uv run mypy src/brain_research main.py
   ```
3. **Nhiệm vụ 3.3**: Chạy thử nghiệm mô phỏng offline xác thực dòng chảy dữ liệu state không bị gián đoạn.

---

## 2. Tiêu Chí Đóng Task (Done Criteria)

- [ ] Quyết định 64 được lập chỉ mục đầy đủ trong `docs/decisions/README.md`.
- [ ] Tài liệu đặc tả kỹ thuật và kế hoạch thực thi sẵn sàng theo chuẩn `AI_DOCUMENT_RULES.md`.
- [ ] Không còn bất kỳ đoạn mã bọc template chuỗi tĩnh nào trong luồng quyết định sửa đổi alpha.
- [ ] Toàn bộ test suite pass 100% với độ bao phủ $\ge 80\%$.
