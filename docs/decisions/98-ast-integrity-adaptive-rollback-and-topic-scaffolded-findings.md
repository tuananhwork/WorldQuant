# Quyết định Kiến trúc 98: Thẩm Định AST Thuần LLM, Trần Thoái Lui Thích Ứng ARC 7-5-4-3 và Bộ Nhớ Bài Học Theo Chủ Đề (AST Integrity, Adaptive Rollback Ceiling, and Topic-Scaffolded Memory)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-24  
**Tác giả / Agent:** Principal AI & Distributed Systems Architect  
**Mục tiêu:** Thực hiện chuẩn hóa kiến trúc toàn diện theo 5 đề mục thăm dò và phản hồi người dùng:
1. Đảm bảo 100% công thức alpha do LLM quyết định: Xóa bỏ hoàn toàn cơ chế tự động sửa chuỗi/mẫu số (`stabilize_unstable_denominators`) và tự gọt arity; chuyển toàn bộ sang thẩm định tĩnh và gửi phản hồi chẩn đoán (Diagnostic Feedback) để LLM tự sửa.
2. Áp dụng Trần thoái lui đỉnh thích ứng (Adaptive Rollback Ceiling - ARC) với 4 phân tầng tỷ lệ 7 - 5 - 4 - 3, mở rộng không gian tối ưu cho alpha tiềm năng cao.
3. Bỏ hoàn toàn cơ chế cắt ngắn chuỗi 250 ký tự trên findings; chuẩn hóa conclusion của LLM dưới 1000 tokens và lọc bài học theo chủ đề nghiên cứu (Topic-Scaffolded Findings) kèm phân tách hai khối PROVEN SEEDS và FALSIFIED MECHANISMS.
4. Ghi nhận hiện trạng Đề mục 1 (7 themes giữ nguyên làm neo toán học, xoay vòng Universe/Region ở trạng thái PENDING do tài khoản USA) và Đề mục 2 (duy trì Hybrid RRF retrieval làm nền tảng, ghi chú lộ trình LLM reranking).

**Nguồn tham chiếu:**
- `docs/reports/probe_factor_themes_and_universe_rotation.md`
- `docs/reports/probe_datafield_retrieval_and_filtering_5_traces.md`
- `docs/reports/probe_ast_validation_and_formula_integrity.md`
- `docs/reports/probe_rollback_circuit_breaker_threshold.md`
- `docs/reports/probe_historical_findings_in_prompt_effectiveness.md`
- `docs/plans/remediation_ast_integrity_and_llm_formula_sovereignty.md`
- `docs/plans/remediation_adaptive_rollback_ceiling_ratio_7_5_4_3.md`
- `docs/plans/remediation_topic_scaffolded_findings_and_prompt_economy.md`

**Phạm vi tác động:**
- `src/brain_research/config.py`
- `src/brain_research/domain/alpha.py`
- `src/brain_research/domain/transformations.py`
- `src/brain_research/domain/memory.py`
- `src/brain_research/application/analysis.py`
- `src/brain_research/application/ast_validator.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `src/brain_research/graph/nodes/expression_nodes.py`
- `tests/unit/test_ast_compiler_sovereignty.py`
- `tests/unit/test_adaptive_rollback_ceiling.py`
- `tests/unit/test_topic_scaffolded_findings_and_prompt_economy.py`

**Assumption:**
- Các mô hình Foundation LLM tạo ra các alpha có cấu trúc tối ưu nhất khi được trao quyền quyết định toán học 100% và nhận phản hồi chẩn đoán khách quan thay vì bị mã nguồn tự ý chắp vá chuỗi.
- Việc lọc bài học theo chủ đề giúp triệt tiêu hoàn toàn ô nhiễm chéo ngữ cảnh và tối ưu hóa ngân sách prompt.

**Câu hỏi mở:** Có nên mở rộng thêm các toán tử thống kê bậc cao (như ts_theil_sen, ts_partial_corr) vào gợi ý chẩn đoán cho LLM hay không.

**Change log:**
- 2026-09-24: Hoàn thành triển khai và nghiệm thu 100% theo các kế hoạch remediation đã được các auditor độc lập xác nhận VERDICT PASS.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua đợt kiểm toán chuyên sâu trên 5 trace gần nhất, hệ thống bộc lộ 3 vấn đề kiến trúc cần khắc phục:
1. **Can thiệp ngầm vào biểu thức:** Hàm `stabilize_unstable_denominators` và cơ chế auto-strip arity âm thầm sửa đổi công thức của LLM, vi phạm nguyên tắc chủ quyền biểu thức của LLM.
2. **Ngắt mạch thoái lui cứng 3 lần:** Dễ giết chết non các alpha tiềm năng cao (như alpha Sharpe 1.23 - 1.76 chỉ thiếu chút ít fitness) do không đủ số lần thử nghiệm vi chỉnh tham số.
3. **Cắt cụt bài học kinh nghiệm:** Cơ chế cắt ngắn 250 ký tự làm què cụt luận điểm kinh tế học, kết hợp với việc thiếu lọc theo chủ đề gây ô nhiễm ngữ cảnh giữa các đề tài khác nhau.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Trao quyền 100% quyết định công thức cho LLM
- Xóa bỏ việc can thiệp chuỗi của `stabilize_unstable_denominators`, biến thành thanh tra thụ động (`is_denominator_stabilized`).
- Bãi bỏ việc tự gọt đối số arity của `winsorize` và `scale`, ném lỗi cú pháp ngữ nghĩa rõ ràng.
- Bãi bỏ 5 template gán cứng của `SubUniverseStabilizer`.
- Khi có lỗi cú pháp hoặc mẫu số rủi ro, hệ thống gửi phản hồi chẩn đoán khách quan (Diagnostic Feedback) để LLM tự sửa qua `llm:AlphaRefinementResponse`.

### 2.2. Trần thoái lui đỉnh thích ứng ARC (Adaptive Rollback Ceiling) tỷ lệ 7-5-4-3
- Cấu hình 4 phân tầng ARC trong `Settings`:
  - Tier 1 (Near-Pass: Peak Sharpe $\ge 1.20$ hoặc PnL $> \$2.000.000$): Trần = 7 lần rollback.
  - Tier 2 (Moderate: $1.00 \le 	ext{Peak Sharpe} < 1.20$ hoặc PnL $> \$1.000.000$): Trần = 5 lần rollback.
  - Tier 3 (Standard: $0.80 \le 	ext{Peak Sharpe} < 1.00$): Trần = 4 lần rollback.
  - Tier 4 (Low Signal: Peak Sharpe $< 0.80$): Trần = 3 lần rollback (cắt lỗ sớm).

### 2.3. Bộ nhớ bài học theo chủ đề và bảo tồn nguyên văn
- Bỏ cắt cụt 250 ký tự; nạp nguyên văn conclusion vào prompt.
- Ràng buộc LLM sinh conclusion cô đọng dưới 1000 tokens tập trung vào cơ chế kinh tế.
- Lọc bài học theo chủ đề (`theme`) và khử trùng lặp theo `hypothesis_id`.
- Phân tách cấu trúc rõ ràng trong Prompt: `PROVEN PROMISING DIRECTIONS` và `FALSIFIED MECHANISMS`.

---

## 3. Tiêu chí Nghiệm thu & Kiểm chứng (Acceptance Criteria & Verification)

- **Auditor Độc lập 1:** `auditor-ast-formula-integrity` $ightarrow$ **VERDICT: PASS**.
- **Auditor Độc lập 2:** `auditor-adaptive-rollback` $ightarrow$ **VERDICT: PASS**.
- **Auditor Độc lập 3:** `auditor-findings-and-memory` $ightarrow$ **VERDICT: PASS**.
- Toàn bộ 95 unit tests chuyên biệt liên quan đều đạt 100% PASSED; linter ruff đạt 0 lỗi.
