# Kế Hoạch & Prompt Triển Khai: Nâng Cấp Mutation Engine Với Genetic Programming & AST Crossover

**PRD/Spec tham chiếu:** [`docs/prds/worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md), [`docs/plans/prompt-04-multi-generation-genetic-mcts-mutation.md`](../plans/prompt-04-multi-generation-genetic-mcts-mutation.md)  
**Trạng thái:** READY_FOR_IMPLEMENTATION  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-08-27  
**Mục tiêu (Target):** Nâng cấp module đột biến biểu thức Alpha (Mutation Engine) từ các phép tinh chỉnh tham số cục bộ đơn giản (thay đổi số ngày decay, thêm ts_rank) thành bộ giải thuật tiến hóa cấu trúc AST (Genetic Programming with AST Crossover & Mutation), giúp Alpha vượt qua các hố cực trị cục bộ (Local Optima) và tạo ra các đột phá toán học mới mà không tiêu tốn vô ích quota backtest.  
**Assumptions:** Biểu thức WorldQuant tuân thủ cú pháp hàm lồng nhau; parser AST đã có trong `src/brain_research/domain/alpha.py` hoặc `transformations.py`; mọi đột biến đều phải kiểm tra tính hợp lệ về kiểu dữ liệu (ts vs group vs cross-sectional).  
**Câu hỏi mở:** Tỷ lệ cân bằng giữa Crossover (kết hợp 2 alpha tốt) và Mutation (thay thế nhánh con bằng toán tử/field mới) nên là 70/30 hay 50/50?  
**Tác giả:** AI Architecture Agent  
**Change log:** 2026-08-27 — Khởi tạo task specification chi tiết để bàn giao agent triển khai độc lập.

---

## 📌 Hướng Dẫn & Prompt Cho Agent Lập Trình (Copy phần dưới cho Agent thực hiện)

Bạn là một Quantitative Developer chuyên về Thuật toán tiến hóa (Genetic Programming / Symbolic Regression). Hãy xây dựng bộ **AST Genetic Mutation & Crossover Engine** cho hệ thống nghiên cứu Alpha theo các yêu cầu chi tiết dưới đây:

### 1. Mục Tiêu Cụ Thể (Task Target)
- Hiện tại, hàm `remediate_near_pass_candidate` và `generate_step_mutations` chỉ thực hiện các phép thay đổi rất nông (tăng tham số decay window từ 5 lên 10, bọc thêm `group_rank`). Khi alpha bị kẹt ở ngưỡng Sharpe 1.15 (chuẩn WQB cần > 1.25), các đột biến nông này chỉ tạo ra các biến thể tương đương mà không thoát khỏi cực trị cục bộ.
- **Mục tiêu:** Xây dựng giải thuật tiến hóa biểu thức dựa trên cây cú pháp trừu tượng (AST):
  - **Subtree Crossover:** Ghép 1 nhánh con (Sub-signal) từ Alpha A (ví dụ: tín hiệu Volume Spike) vào nhánh con của Alpha B (tín hiệu Mean-Reversion) để tạo tín hiệu lai đa nhân tố.
  - **Subtree Mutation & Operator Perturbation:** Thay thế ngẫu nhiên hoặc có định hướng một nhánh toán tử con bằng toán tử tương đương về mặt toán học nhưng khác biệt về tính chất lọc nhiễu.
  - **Exploration Jump (MCTS/Novelty Search):** Bơm một nhân tố trực giao (orthogonal factor) hoàn toàn mới từ Catalog vào biểu thức khi phát hiện chuỗi đột biến bị đi vào ngõ cụt.

### 2. Phạm Vi & Các Tệp Cần Thay Đổi
- `src/brain_research/domain/transformations.py` (Thêm các toán tử biến đổi AST: `ast_crossover`, `ast_subtree_mutation`, `ast_node_replacement`)
- `src/brain_research/application/generation.py` (Tích hợp chế độ sinh `generate_genetic_variants` kết hợp giữa LLM và AST-level transformations)
- `src/brain_research/application/planner.py` (Thêm kịch bản `ExperimentDecision.CROSSOVER` và `ExperimentDecision.EXPLORATION_JUMP`)
- `src/brain_research/graph/autonomous.py` (Kết nối luồng ra quyết định trong node `research_decision` để gọi Genetic Engine khi gặp bế tắc)
- `tests/unit/test_genetic_mcts_mutation.py` (Tạo mới bộ test bao phủ)

### 3. Yêu Cầu Kỹ Thuật Chi Tiết
1. **Phát Triển Bộ Thao Tác Cây Cú Pháp AST (`domain/transformations.py`):**
   - **Parse to Tree:** Chuyển đổi biểu thức dạng chuỗi (`str`) thành cấu trúc cây Node có thể duyệt và chỉnh sửa:
     ```python
     class ASTNode:
         name: str  # e.g., "ts_decay_linear", "close", "add", "5"
         args: list[ASTNode]
         node_type: Literal["operator", "field", "constant"]
     ```
   - **AST Crossover:** Cho 2 biểu thức $P_1$ và $P_2$, chọn ngẫu nhiên 1 subtree hợp lệ trong $P_1$ và hoán đổi với 1 subtree có cùng kiểu trả về trong $P_2$.
   - **AST Subtree Mutation:** Chọn 1 node trong cây và thay thế bằng một sub-expression mới sinh ra từ Catalog (ví dụ thay `ts_mean(close, 10)` bằng `ts_decay_linear(group_rank(close, sector), 15)`).
   - **Type & Domain Safety:** Đảm bảo sau khi crossover/mutation, biểu thức mới không bị lỗi type mismatch (ví dụ: không lấy kết quả của ma trận cross-sectional nhét vào hàm đòi hỏi time-series đơn lẻ mà không có group operator).

2. **Cơ Chế Exploration Jump (Thoát Local Optima):**
   - Theo dõi "Lineage & Stagnation": Nếu một họ alpha qua 3 thế hệ đột biến liên tiếp mà Sharpe không tăng quá 0.05, kích hoạt `EXPLORATION_JUMP`:
     - Tự động bổ sung một tín hiệu trực giao: `add(old_alpha, 0.3 * ts_zscore(unexplored_field, 20))`.
     - Buộc hệ thống mở rộng không gian tìm kiếm thay vì tinh chỉnh tiếp.

3. **Tích Hợp Vào Chu Trình Ra Quyết Định (`planner.py` & `autonomous.py`):**
   - Khi `research_decision` nhận diện candidate là `NEAR_PASS` nhưng đã thử đột biến tham số mà không đạt, chuyển hướng sang `genetic_engine.generate_offspring(parent_a, parent_b)`.

4. **Kiểm Thử (Unit Tests - `tests/unit/test_genetic_mcts_mutation.py`):**
   - Test Parse & Unparse AST: Đảm bảo biến đổi chuỗi sang cây và ngược lại bảo toàn nguyên vẹn tính toán học.
   - Test Crossover hợp lệ: Lai ghép giữa 2 biểu thức hợp lệ sinh ra biểu thức con hợp lệ về mặt ngữ pháp WorldQuant.
   - Test Subtree Mutation: Đột biến cây tạo ra fingerprint mới và không làm vỡ cấu trúc ngoặc.
   - Test Thoát Stagnation: Xác nhận cơ chế nhảy trực giao được kích hoạt khi chuỗi đột biến không tiến triển.

### 4. Lệnh Kiểm Tra Bắt Buộc (Verification Commands)
```bash
uv run pytest tests/unit/test_genetic_mcts_mutation.py -q
uv run pytest tests/unit -m "not slow" -q
uv run mypy src/brain_research
uv run ruff check src tests main.py
```
