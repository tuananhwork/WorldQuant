# Kế Hoạch & Instruction Prompt: Thuật Toán Tiến Hóa Alpha Đa Thế Hệ (Genetic AST Crossover & MCTS Mutation Engine)

**PRD/Spec tham chiếu:** [`docs/prds/worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md), [`docs/plans/worldquant-brain-self-improving-alpha-generation.md`](../plans/worldquant-brain-self-improving-alpha-generation.md)  
**Trạng thái:** READY_FOR_IMPLEMENTATION  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-08-27  
**Mục tiêu:** Nâng cấp thuật toán tinh chỉnh Alpha từ đột biến 1 bước đơn giản (Single-step Mutation) lên Thuật toán Tiến hóa Đa Thế hệ kết hợp Cây Cú pháp AST Crossover và Monte Carlo Tree Search (MCTS Mutation Engine), nhằm lai ghép các gen Alpha có Sharpe $> 1.20$ để tạo ra thế hệ F1 có Sharpe vượt trội $> 1.80$.  
**Assumptions:** Việc kết hợp các sub-tree biểu thức hiệu quả từ 2 Alpha độc lập (ví dụ gen Momentum + gen Fundamental Valuation) có khả năng sinh ra biểu thức mới có Alpha Sharpe cao hơn và rủi ro sụt giảm thấp hơn.  
**Câu hỏi mở:** Tỷ lệ lai ghép (Crossover Rate) và tỷ lệ đột biến (Mutation Rate) nên thiết lập là bao nhiêu để cân bằng giữa tính đa dạng và tốc độ hội tụ của quần thể Alpha?  
**Tác giả:** AI Assistant  
**Change log:** 2026-08-27 — Khởi tạo Prompt chi tiết hướng dẫn agent triển khai Genetic AST Crossover & MCTS Mutation.

---

## 📌 Prompt Dành Cho Agent Lập Trình (Copy nguyên văn phần dưới đây cho Agent tiếp theo)

```markdown
Bạn là một Agent lập trình Python chuyên nghiệp. Hãy phát triển Phân hệ Thuật toán Tiến hóa Alpha Đa Thế hệ (Genetic AST Crossover & MCTS Mutation Engine) theo các chi tiết kĩ thuật dưới đây:

### 1. Phạm vi & Tệp Cần Thay Đổi
- `src/brain_research/domain/transformations.py` (Xây dựng AST Subtree Extractor & AST Crossover Engine)
- `src/brain_research/application/generation.py` (Phát triển Multi-step MCTS Mutation Engine & Genetic Pipeline)
- `src/brain_research/domain/memory.py` (Quản lý quần thể Alpha Population & Tournament Selection)
- `src/brain_research/graph/autonomous.py` & `src/brain_research/agents/alpha_agent.py` (Nâng cấp vòng lặp tinh chỉnh sang Tiến hóa Đa thế hệ)
- `tests/unit/test_genetic_mcts_mutation.py` (Tạo mới unit test)

### 2. Yêu cầu Chi tiết

1. **Phát triển Engine AST Subtree Extraction & Crossover (`domain/transformations.py`):**
   - Xây dựng lớp `ASTGeneticEngine`:
     - `extract_subtrees(expr: str) -> List[ASTNode]`: Phân tích biểu thức AST và trích xuất các nhánh cây cú pháp hợp lệ (sub-tree expressions).
     - `crossover(parent1_expr: str, parent2_expr: str) -> List[str]`: Chọn ngẫu nhiên 1 nhánh sub-tree từ `parent1` và thay thế vào 1 vị trí phù hợp trong `parent2`, tạo ra 2 biểu thức F1 offspring hoàn chỉnh.
     - Đảm bảo biểu thức F1 sau lai ghép hợp lệ 100% về mặt cú pháp AST và kiểu dữ liệu toán tử.

2. **Phát triển Multi-Step MCTS Mutation Engine (`application/generation.py`):**
   - Xây dựng lớp `MCTSMutationEngine`:
     - Thay vì chỉ đột biến 1 bước (đổi decay / neutralization), MCTS Engine thực hiện chuỗi tìm kiếm từ 3 đến 5 bước biến đổi sâu tuần tự:
       - Step 1: Toán tử thay đổi (Operator substitution, vd: `ts_rank` -> `ts_zscore`).
       - Step 2: Điều chỉnh tham số cửa sổ thời gian (Lookback period tuning, vd: 10 -> 20).
       - Step 3: Thêm bộ lọc nhiễu (Smoothing filter, vd: `ts_decay_linear(..., 5)`).
       - Step 4: Bọc trung hòa ngành hoặc trọng số vốn hóa (`group_rank`, `multiply(..., log(volume))`).
     - Đánh giá điểm rủi ro và giá trị kỳ vọng (Value Function / Rollout Policy) tại mỗi bước biến đổi để chọn đường đi tối ưu.

3. **Quản lý Quần Thể Alpha & Chọn Lọc Tự Nhiên (`domain/memory.py`):**
   - Định nghĩa `AlphaPopulation`:
     - Lưu trữ danh sách Alpha theo thế hệ (`generation_id`).
     - Hàm `select_parents_tournament(k: int = 2, tournament_size: int = 3) -> List[AlphaModel]`: Sử dụng giải thuật Tournament Selection để chọn ra các Alpha có Fitness Score (Sharpe ratio, Turnover, Fitness) cao nhất làm tập cha mẹ.

4. **Nâng cấp Graph Workflow Tiến Hóa Đa Thế Hệ (`graph/autonomous.py`):**
   - Thay thế logic `remediate_near_pass_candidate` 1 bước bằng `run_multi_generation_evolution_cycle(candidate, max_generations=3)`.
   - Vòng lặp tiến hóa: Lai ghép (Crossover) + Đột biến MCTS -> Mô phỏng local / WQ -> Đánh giá điểm -> Chọn lọc quần thể cho thế hệ tiếp theo cho tới khi đạt Sharpe $> 1.80$.

5. **Bổ sung Unit Tests (`tests/unit/test_genetic_mcts_mutation.py`):**
   - Test 1: Cho 2 biểu thức cha mẹ `ts_rank(sales / assets, 10)` và `group_rank(close / open, sector)` -> `crossover` sinh ra các biểu thức F1 hợp lệ kết hợp cả 2 gen.
   - Test 2: MCTS Mutation Engine thực hiện chuỗi biến đổi 3 bước và trả về biểu thức có điểm kỳ vọng cao hơn biểu thức gốc.
   - Test 3: Đảm bảo vòng lặp quần thể (Population selection) không bị treo hoặc tràn bộ nhớ khi chạy tiến hóa qua 3 thế hệ.

### 3. Lệnh Kiểm Trả Độc Lập Sau Khi Hoàn Thành (Verification Commands)
Chạy chính xác các lệnh sau từ thư mục gốc repository:
```bash
uv run pytest tests/unit/test_genetic_mcts_mutation.py -q
uv run pytest -q
uv run mypy src/brain_research
uv run ruff check src tests main.py
```
```
