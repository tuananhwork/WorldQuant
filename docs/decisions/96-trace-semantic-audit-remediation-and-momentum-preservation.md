# Quyết định Kiến trúc 96: Khắc Phục Gãy Ngữ Nghĩa LLM, Chuẩn Hóa Redaction Công Thức và Bảo Toàn Đà Tối Ưu Alpha (Trace Semantic Audit Remediation & Momentum Preservation)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-24  
**Tác giả / Agent:** Lead Quantitative Architect & AI Systems Team  
**Mục tiêu:** Khắc phục triệt để 5 điểm gãy ngữ nghĩa và điều phối được phát hiện qua đợt kiểm toán toàn diện trace `bb8690df69718a7915c9a385dabd98d6`:
1. Sửa lỗi Regex Redaction trong `hypothesis_planning.py`: Chỉ che các toán tử FASTEXPR thực thụ, bảo tồn nguyên vẹn các chú giải tiếng Anh trong ngoặc đơn như `(R&D...)` và `(measured by...)`.
2. Sửa lỗi cắt chuỗi thô `[:256]` trong `hypothesis_nodes.py`: Dùng `packet.title` và hàm cắt theo ranh giới câu trọn vẹn `truncate_at_sentence_boundary`, loại bỏ việc cắt xé từ giữa câu.
3. Chuẩn hóa thông điệp sửa lỗi thứ nguyên AST Compiler và bổ sung hướng dẫn Prompt: Hướng dẫn LLM sử dụng toán tử chuẩn `reverse(...)` thay vì `subtract(1, group_rank)` và tránh cộng trừ hằng số với rank.
4. Bảo toàn đà tối ưu hóa cho Alpha Near-Pass (Momentum Preservation Guard): Ngăn chặn Strategist Reflection đưa các toán tử toán học cốt lõi (`multiply`, `group_rank`, `signed_power`, `ts_decay_linear`) vào `forbidden_motifs` khi alpha đã đạt Sharpe $\ge 1.20$ hoặc PnL $> \$2.000.000$.
5. Ưu tiên làn điều phối Near-Pass Optimization: Đưa kiểm tra `optimize_agent` lên trước `next_candidate_queued` trong `_route_after_research_decision` để alpha tiệm cận chuẩn được vi chỉnh thông số ngay lập tức.

**Nguồn tham chiếu:**
- `docs/reports/llm_semantic_audit_trace_bb8690df.md`
- `docs/decisions/93-llm-input-prompt-hardening-clean-truncation-and-catalog-metadata-repair.md`
- `docs/decisions/95-alpha-evolution-pipeline-remediation-and-near-pass-optimization.md`
- `src/brain_research/application/hypothesis_planning.py`
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `src/brain_research/graph/nodes/persistence_nodes.py`
- `src/brain_research/domain/alpha.py`
- `src/brain_research/agents/alpha_agent.py`

**Phạm vi tác động:**
- `src/brain_research/application/hypothesis_planning.py`
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `src/brain_research/graph/nodes/persistence_nodes.py`
- `src/brain_research/domain/alpha.py`
- `src/brain_research/agents/alpha_agent.py`
- `tests/unit/test_alpha_evolution_remediation.py`
- `tests/unit/test_hypothesis_planning.py`
**Assumption:**
- Các mô hình LLM suy luận chuẩn xác hơn khi prompt giữ trọn vẹn ngữ nghĩa tiếng Anh và không bị cắt xén hoặc che giấu nhầm từ ngữ bằng regex.
- Alpha tiệm cận chuẩn (Near-Pass) đạt hiệu quả cao nhất khi được giữ vững các toán tử cốt lõi và tối ưu hóa tham số thông qua `optimize_agent`.
**Câu hỏi mở:** Có cần tự động điều chỉnh hệ số co giãn percentile rank trong optimize_agent hay không.
**Change log:**
- 2026-09-24: Khởi tạo quyết định kiến trúc 96 xử lý 5 điểm gãy ngữ nghĩa, compiler remediation và bảo toàn đà tối ưu hóa từ trace bb8690df.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua đợt kiểm toán ngữ nghĩa chuyên sâu trên trace mới `bb8690df69718a7915c9a385dabd98d6`, hệ thống đã đạt bước tiến lớn về độ ổn định (100% mô phỏng thành công, 0 lỗi crash API, Sharpe đạt đỉnh 1.23 và PnL $3.01M). Tuy nhiên, 5 điểm gãy ngữ nghĩa và điều phối đã cản trở Alpha tiến hóa vượt ngưỡng 1.25 để nộp chính thức:
1. **Redaction Regex xóa nhầm văn bản tiếng Anh:** Biểu thức `_FORMULA_CALL_START` khớp với mọi từ tiếng Anh có mở ngoặc `word (`, làm biến mất các định nghĩa kinh tế quan trọng (`knowledge capital investments (R&D...)` bị che thành `[formula omitted]`).
2. **Cắt cụt thô `packet.hypothesis[:256]`:** Gây xé từ giữa chừng trong prompt của Hypothesis Batch (`...structurally depresses report`).
3. **Lỗi thứ nguyên khi LLM nghịch đảo rank:** LLM dùng `subtract(1, group_rank)` hoặc `add(rank, -1.0)` do chưa được hướng dẫn dùng toán tử nền tảng `reverse(...)`.
4. **Hiện tượng dao động con lắc (Pendulum Oscillation) của Strategist:** Khi alpha đạt Sharpe 1.23 và PnL $3.01M bằng phép nhân tương tác (`multiply`), Strategist ở vòng sau lại đưa `multiply` vào `forbidden_motifs`, ép chuyển sang phép cộng làm tín hiệu sụp đổ.
5. **Điểm che khuất điều phối (Routing Shadowing):** Làn Near-Pass Optimization bị đặt sau `next_candidate_queued`, khiến alpha tiệm cận chuẩn bị bỏ qua không được đưa vào `optimize_agent`.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Giới hạn phạm vi Formula Redaction Regex
Cập nhật `_redact_balanced_formula_calls` trong `src/brain_research/application/hypothesis_planning.py`:
- Định nghĩa tập hợp các toán tử FASTEXPR hợp lệ (`_FASTEXPR_OPERATORS`) và tiếp đầu ngữ chuẩn (`ts_`, `group_`).
- Chỉ thực hiện che giấu `[formula omitted]` khi tên hàm thuộc danh mục toán tử FASTEXPR. Các từ tiếng Anh thông thường đi kèm mở ngoặc đơn giải thích được bảo tồn nguyên vẹn 100%.

### 2.2. Truncation an toàn cho tên bất thường (Anomaly Name)
Trong `src/brain_research/graph/nodes/hypothesis_nodes.py`:
- Ưu tiên sử dụng `packet.hypothesis_payload.anomaly_name` hoặc `packet.title`.
- Nếu phải dùng `packet.hypothesis`, sử dụng hàm `truncate_at_sentence_boundary(packet.hypothesis, max_chars=256)` thay cho lát cắt thô `[:256]`.

### 2.3. Hướng dẫn đảo chiều Rank bằng `reverse(...)` và Remediation AST Compiler
- Bổ sung thông điệp sửa lỗi rõ ràng trong `src/brain_research/domain/alpha.py`: Khi phát hiện toán tử số học kết hợp rank với hằng số, hướng dẫn LLM dùng `reverse(rank_expr)` hoặc `group_zscore(expr, group)`.
- Cập nhật System Prompt của Alpha Modeler trong `src/brain_research/agents/alpha_agent.py`: Nêu rõ quy tắc sử dụng `reverse(...)` và cấm thêm bớt hằng số vào rank.

### 2.4. Khóa bảo tồn đà tối ưu hóa cho Alpha Near-Pass (Momentum Preservation Guard)
Trong `src/brain_research/agents/alpha_agent.py`:
- Bổ sung chỉ thị cho Strategist System Prompt: Cấm cấm đoán các toán tử cốt lõi của alpha đã đạt Sharpe $\ge 1.20$ hoặc PnL $\ge \$2.000.000$.
- Bổ sung lớp phòng vệ lập trình (programmatic guard) trong `reflect_and_decide_strategy`: Tự động lọc bỏ các toán tử cốt lõi (`multiply`, `divide`, `group_rank`, `rank`, `ts_decay_linear`, `signed_power`, `ts_zscore`, `zscore`) khỏi `response.forbidden_motifs` khi candidate thỏa mãn điều kiện Near-Pass.

### 2.5. Tối ưu hóa thứ tự ưu tiên điều phối Near-Pass
Trong `src/brain_research/graph/nodes/persistence_nodes.py`:
- Chuyển khối kiểm tra `Near-Pass Optimization Route` lên **TRƯỚC** kiểm tra `if current.next_candidate_queued: return "persist_memory"`.
- Đảm bảo candidate đạt Sharpe $\ge 1.20$ hoặc PnL $> \$1.000.000$ với Sharpe $\ge 0.65$ lập tức được chuyển sang `optimize_agent` để tinh chỉnh decay/neutralization.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Giữ vững 100% ngữ nghĩa kinh tế tài chính từ Research Idea sang Hypothesis Batch.
  - Ngăn ngừa hoàn toàn hiện tượng tự hủy hoại đà tiến hóa (destructive oscillation) của Alpha Strategist.
  - Tự động kích hoạt chu trình tinh chỉnh tham số decay đưa các alpha tiệm cận chuẩn (Sharpe 1.23) cán mốc $\ge 1.25$ để Submit.
- **Rủi ro & Phòng vệ:**
  - Rủi ro LLM vẫn sinh lỗi thứ nguyên: Đã có AST Compiler hướng dẫn remediation cụ thể và `ExpressionCompiler` thẩm định static validate trước khi gửi mô phỏng.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. `test_redact_balanced_formula_calls_preserves_english_parentheticals`: Bảo tồn các đoạn văn tiếng Anh có mở ngoặc `(R&D...)` không bị che thành `[formula omitted]`. (**PASSED**)
2. `test_strategist_momentum_preservation_guard_near_pass`: Alpha đạt Sharpe 1.23, PnL $3M không bị cấm `multiply` và `signed_power` trong `forbidden_motifs`. (**PASSED**)
3. `test_near_pass_not_shadowed_by_next_candidate_queued`: Candidate Near-Pass được định tuyến vào `optimize_agent` ngay cả khi `next_candidate_queued == True`. (**PASSED**)
4. Toàn bộ 58 unit tests cốt lõi liên quan đều đạt 100% PASSED; `ruff check` đạt 0 lỗi. (**PASSED**)
