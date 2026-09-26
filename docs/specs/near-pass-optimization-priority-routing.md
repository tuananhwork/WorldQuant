# Đặc tả Kỹ thuật: Ưu Tiên Tuyến Định Tuyến Tối Ưu Hóa Near-Pass (ADR-116)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-26  
**Tác giả / Agent:** Lead Quantitative Architect & State Machine Specialist  
**Mục tiêu:** Định tuyến ưu tiên các ứng viên Alpha có chỉ số vượt trội hoặc tiệm cận ngưỡng pass (Near-Pass) sang `optimize_agent` trước khi State Machine chuyển sang giả thuyết mới (`NEW_HYPOTHESIS`).  
**Nguồn tham chiếu:**
- `docs/decisions/116-priority-routing-for-near-pass-optimization.md`
- `docs/dev_rules/CLAUDE.md`

---

## 1. Chi Tiết Thay Đổi Trong `src/brain_research/graph/nodes/persistence_nodes.py`

### 1.1. Hàm `_route_after_decision`
Cấu trúc điều phối mới:
1. **Kiểm tra Pass Full IS**: Nếu `evaluation.passed == True` $ightarrow$ Định tuyến sang `optimize_agent` (nếu chưa tối ưu) hoặc `submit_preflight`.
2. **Kiểm tra Near-Pass / Promising Candidates (Ưu tiên cao)**:
   - Nếu `evaluation.passed == False` và candidate chưa từng được tối ưu (`optimization_report is None`):
     - Tính `eval_sharpe`, `cand_pnl`, `cand_turnover`.
     - Nếu thỏa mãn:
       - `eval_sharpe >= 1.20` HOẶC
       - `eval_sharpe >= target_sharpe * 0.95` HOẶC
       - `cand_pnl > 1,000,000.0` HOẶC
       - `(cand_pnl > 200,000.0 and eval_sharpe >= 0.30)` HOẶC
       - `(cand_pnl > 1,000,000.0 and cand_turnover < 0.10)`
       $ightarrow$ **Lập tức định tuyến sang `optimize_agent`**.
3. **Chuyển Đổi Giả Thuyết (`NEW_HYPOTHESIS`)**:
   - Nếu không thuộc diện Near-Pass:
     - Nếu `hypothesis_queue` còn phần tử $ightarrow$ `hypothesis_agent`.
     - Ngược lại $ightarrow$ `research_agent`.
4. **Tiếp Tục Giả Thuyết (`CONTINUE_HYPOTHESIS`)**:
   - Chuyển sang `expression_agent`.
5. **Hàng Đợi Tiếp Theo**:
   - Chuyển sang `persist_memory`.

---

## 2. Tiêu Chí Chấp Nhận (Acceptance Criteria)

- [x] Candidate có Sharpe 1.53, Fitness 0.97 được chuyển vào `optimize_agent` ngay cả khi `decision = NEW_HYPOTHESIS`.
- [x] Candidate đã có `optimization_report` không bị chuyển lại vào `optimize_agent`.
- [x] 100% unit tests và linting pass.
