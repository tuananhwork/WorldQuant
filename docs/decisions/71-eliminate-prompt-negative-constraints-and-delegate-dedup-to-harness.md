# Quyết định Kiến trúc 71: Loại Bỏ Ràng Buộc Tiêu Cực (Negative Constraints & Historical Motifs) Khỏi Prompt và Giao Toàn Quyền Chống Trùng Lặp Cho Python Harness

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-22  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Xóa bỏ hoàn toàn khối văn bản danh sách cấm `STRICT NEGATIVE CONSTRAINTS (AVOID PRIOR MATHEMATICAL MOTIFS & REJECTED STRUCTURAL FINGERPRINTS)` và việc nhồi nhét 10–50 công thức/fingerprints cũ vào prompt của `expression_agent` và `alpha_agent`. Chuyển giao 100% trách nhiệm kiểm soát trùng lặp cho bộ khung thực thi kỹ thuật tĩnh (Deterministic Python Harness: AST Fingerprint Hash & Semantic Deduplicator) nhằm triệt tiêu hiệu ứng thiên lệch mỏ neo (Anchor Bias / Pink Elephant Paradox), tiết kiệm hơn 50% token và giải phóng không gian sáng tạo tự do cho LLM.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/decisions/70-pure-llm-dual-agent-evolution-harness.md`
- Trace thực tế: `worldquant:autonomous_run: cdf16c5f46c53a82b30a6069d79f1d78`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/application/generation.py`
**Phạm vi tác động:**
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/application/generation.py`
- `docs/decisions/README.md`
- `tests/unit/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

1. **Hiệu Ứng Nghịch Lý Cấm Đoán (Pink Elephant Negative Prompting Paradox)**:
   - Dữ liệu trace `cdf16c5f46c53a82b30a6069d79f1d78` cho thấy khi nhồi nhét 50 mã `Structural Fingerprints` và công thức cũ vào prompt với lời đe dọa "Cấm lặp lại", cơ chế Attention của LLM bị thu hút mạnh mẽ vào chính những chuỗi token bị cấm.
   - Hậu quả: 100% công thức sinh ra bị loại bỏ do trùng lặp cấu trúc với chính danh sách cấm (`rejected_count: 2`, lý do `structural_repeat: 2`).
2. **Sản Sinh Các Biểu Thức Bất Thường (Formula Contortion & Signal Destruction)**:
   - Để "né" danh sách cấm, LLM bị ép sinh ra các phép ghép nối vô nghĩa như `add(add(..., rank(fscore)), rank(guidance))`, khiến danh mục co cụm chỉ còn 13–16 cổ phiếu, PnL rơi tự do từ +$201k xuống âm -$29k.
3. **Lãng Phí Token & Vi Phạm Dev Rules (`LLM_PROMPT_RULES.md`)**:
   - Tiêu tốn hơn 2,500 tokens vô ích cho mỗi request chỉ để in danh sách mã băm rác.
   - Vi phạm nguyên tắc cốt lõi: *"Zero Sample Alpha Hardcoding & Zero Formula Recipes"* (việc in 50 công thức cũ thực chất là đang bơm 50 công thức mẫu vào prompt).

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1 Xóa Bỏ Hoàn Toàn Danh Sách Cấm Khỏi Prompt
1. **Loại bỏ vĩnh viễn** khối `STRICT NEGATIVE CONSTRAINTS (AVOID PRIOR MATHEMATICAL MOTIFS & REJECTED STRUCTURAL FINGERPRINTS)` trong `alpha_agent.py` và `generation.py`.
2. **Không truyền** danh sách các chuỗi công thức hay mã băm fingerprint cũ vào prompt.
3. Thay thế bằng chỉ thị nguyên lý tích cực, ngắn gọn:
   > *"Focus on novel orthogonal factor synthesis and clear economic causation derived directly from the provided hypothesis and catalog metadata."*

### 2.2 Giao 100% Trách Nhiệm Chống Trùng Lặp Cho Python Harness
* **Phân định rõ ràng ranh giới trách nhiệm**:
  - **LLM Generator/Modeler (Tầng Nhận Thức)**: 100% tự do sáng tạo cấu trúc toán học từ trực giác kinh tế, không bị phân tâm bởi danh sách cấm.
  - **Python Harness (Tầng Khung Kỹ Thuật)**: Hàm `ExpressionCompiler.fingerprint()`, node `dedupe`, và `ASTDistanceCalculator` sẽ thực hiện so sánh toán học chính xác 100% trong $< 1$ mili-giây. Nếu LLM tình cờ sinh lại công thức đã có, Harness tự động loại bỏ an toàn.

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **AC-1 (Zero Negative Formula Dumps)**: Toàn bộ prompt của `alpha_agent.py` và `generation.py` không còn in bất kỳ danh sách công thức/fingerprint cũ nào.
2. **AC-2 (Token Efficiency)**: Giảm hơn 40% kích thước prompt tokens ở pha sinh biểu thức ban đầu.
3. **AC-3 (Deterministic Deduplication Invariance)**: Node `dedupe` và `ExpressionCompiler` tiếp tục chặn 100% các công thức trùng lặp một cách tự động.
4. **AC-4 (Test Suite Pass Rate 100%)**: Toàn bộ unit tests và linter checks đạt 100% pass rate (`pytest`, `ruff`).
