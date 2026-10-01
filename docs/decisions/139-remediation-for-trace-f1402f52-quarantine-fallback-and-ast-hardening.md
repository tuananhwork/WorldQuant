# Quyết định Kiến trúc 139: Bịt Kín Rò Rỉ Cách Ly, Khai Tử Fallback Chia Rank và Gia Cố Rào Chắn AST Sau Audit Trace f1402f52

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-30  
**Tác giả / Agent:** Principal Quantitative Architect & Research Engineer  
**Mục tiêu:** Khắc phục triệt để và toàn diện các nguyên nhân cốt lõi khiến Alpha tạo ra có hiệu năng kém (0/22 đạt chuẩn, 63.6% dính Concentrated Weight, Sharpe âm sâu đến -0.68) qua kiểm toán chuyên sâu 172 observations của Trace `f1402f52cb772830c2b04b797ea1e90e`:
1. **Khắc phục Lỗ hổng Rò rỉ Trường Bị Cách Ly (Quarantine Leakage):** Sửa lỗi bỏ sót trích xuất `quarantined_fields` trong Batch Evaluation (`evaluation_nodes.py`) và bắt buộc lọc sạch `quarantined_fields` khỏi mọi danh sách fields xuất hiện trong User Prompt của tất cả các LLM nodes.
2. **Khai tử Biểu thức Fallback Cơ học Chia Rank (`divide(rank, rank)`):** Xóa bỏ hoàn toàn toán tử `divide` khỏi các phép gập mảng phân vị (`rank`, `zscore`, `ts_rank`) trong `_catalog_fallback_expressions` (`generation.py`) - tác nhân gây nổ mẫu số và dồn 80% vốn vào cổ phiếu rác; tích hợp `StrictAstPreflightValidator` vào quá trình tuyển chọn fallback.
3. **Tái cấu trúc Prompt Directive về Fitness Mechanics & Triệt tiêu "Frankenstein Expression":** Sửa nhận thức sai lệch của LLM về sàn Turnover 0.125 (Turnover < 12.5% được hưởng sàn 0.125 và không bao giờ bị phạt); cấm ghép thô bạo trực tiếp biến kế toán chu kỳ quý trễ với biến phái sinh phân tích thưa thớt (`analyst_revision_rank_derivative`) mà không qua chuẩn hóa và làm mượt độc lập.
4. **Gia cố AST Guard cho Biến Phái sinh Rời rạc (`*_derivative`):** Chặn các trường dạng `*_derivative`, `*_diff` không được làm toán hạng trực tiếp cho `ts_delta` và `ts_zscore` để chống phương sai bằng 0 và bước nhảy phân phối đột biến.
5. **Giới hạn Độ sâu Lồng ghép Toán tử Nhóm ($\le 2$ tầng):** Ngăn chặn hiện tượng triệt tiêu thông tin và phương sai gốc khi lồng ghép 3-4 tầng `group_neutralize(group_rank(group_zscore(...)))`.

**Nguồn tham chiếu:**
- `docs/plans/2026-09-30-audit-remediation-trace-f1402f52.md`
- `docs/decisions/137-llm-prompt-context-purification-and-cross-node-datafield-coherence.md`
- `docs/decisions/138-cross-node-intent-preservation-and-post-eval-routing-integrity.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `tests/unit/test_audit_remediation_trace_f1402f52.py`

**Phạm vi tác động:**
- `src/brain_research/graph/nodes/evaluation_nodes.py`
- `src/brain_research/application/generation.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/application/ast_validator.py`
- `tests/unit/test_audit_remediation_trace_f1402f52.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Kiểm toán toàn diện Trace `f1402f52cb772830c2b04b797ea1e90e` (phiên thực thi `run-4157a58e-3638-4854-a4a3-8650e5c4010f`, 172 observations, 22 candidates mô phỏng) phát hiện 5 nguyên nhân gốc rễ khiến chất lượng Alpha sinh ra suy thoái nghiêm trọng:
1. **Rò rỉ trường bị cách ly (Quarantine Leakage):** Mặc dù trong state đã ghi nhận `quarantined_fields`, hàm chuẩn bị ngữ cảnh ở observation `[064]` vẫn ném nguyên các trường phái sinh độc hại (`analyst_revision_rank_derivative`, `growth_potential_rank_derivative`, `cashflow_efficiency_rank_derivative`) vào `thematic_fields` của Prompt do nhánh `simulation_batch` trong `evaluation_nodes.py` bỏ sót việc trích xuất và tích lũy `quarantined_fields`.
2. **Ảo ảnh Fallback Cơ học Chia Rank (`divide(rank, rank)`):** Khi biểu thức LLM bị từ chối ngữ nghĩa tại observation `[125]`, hàm `_catalog_fallback_expressions` âm thầm thay thế bằng các công thức fallback cơ học dạng `group_zscore(divide(divide(rank(A), rank(B)), rank(C)), industry)`. Do mẫu số rank tiệm cận 0, thương số nổ tung lên vô cùng, dồn 80% vốn vào 2-3 cổ phiếu rác, dẫn tới 63.6% candidates dính lỗi `CONCENTRATED_WEIGHT`.
3. **Hiểu sai Fitness Floor 0.125 & Bẫy "Frankenstein Expression":** LLM Strategist hiểu máy móc rằng Turnover 2.01% bị phạt bởi mẫu số sàn 0.125, nên ép Turnover lên 10-18% bằng cách trừ trực tiếp biến kế toán quý (`ebitda`, `debt`) với biến phân tích rời rạc (`analyst_revision_rank_derivative`). Hai biến lệch pha chu kỳ và phân phối làm tín hiệu bị phá nát thành nhiễu trắng, khiến Sharpe tụt xuống -0.50 đến -0.68.
4. **Bất ổn định toán tử chuỗi thời gian trên biến phái sinh:** Các trường dạng `*_derivative` là điểm phân vị rời rạc. Khi áp dụng `ts_delta` hoặc `ts_zscore` trực tiếp, phương sai thường xuyên bằng 0 hoặc nổ đột biến.
5. **Triệt tiêu biên độ thông tin gốc:** Việc lồng ghép 3-4 tầng toán tử nhóm `group_neutralize(group_rank(group_zscore(...)))` làm phẳng hoàn toàn tín hiệu, khiến Sharpe không thể bứt phá.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Chuẩn hóa Tích lũy và Lọc Cách Ly (Quarantine Integrity):**
   - Trong `evaluation_nodes.py`: Bổ sung vòng lặp duyệt qua `batch_evals` trong `if current.simulation_batch:`. Với mỗi candidate trượt kiểm tra có điều kiện cách ly (`is_quarantine_trigger_failure`), gọi `extract_quarantine_culprits` và hợp nhất vào `output["quarantined_fields"]`.
   - Trong `alpha_agent.py`: Khử trùng lặp triệt để trong `_resolve_thematic_fields` và `_build_refinement_prompt`. Mọi trường trong `quarantined_fields` bị loại trừ 100% khỏi `thematic_fields` và keyword targeting đưa vào Prompt.
2. **Khai tử Biểu thức Fallback Chia Rank:**
   - Trong `generation.py`: Loại bỏ hoàn toàn `"divide"` khỏi `multifield_combiners` khi kết hợp các unary terms (`rank`, `zscore`, `reverse`).
   - Tích hợp `StrictAstPreflightValidator(catalog)` trực tiếp vào hàm `add(expression)` của `_catalog_fallback_expressions` để đảm bảo 100% biểu thức fallback đều vượt qua các rào chắn AST.
3. **Tái cấu trúc Prompt Directives về Fitness Mechanics:**
   - Trong System Prompt của `reflect_and_decide_strategy` và `_build_refinement_prompt`: Khẳng định rõ ràng: *Turnover < 12.5% được hưởng sàn 0.125 và KHÔNG BAO GIỜ bị phạt. Không cố tình đẩy turnover lên bằng cách thêm nhiễu hoặc rút ngắn decay.*
   - Bổ sung *Anti-Frankenstein Expression Rule*: Cấm trừ/cộng trực tiếp biến kế toán quý với biến đạo hàm thưa thớt; bắt buộc chuẩn hóa `group_zscore` và làm mượt thời gian riêng biệt từng nhân tố trước khi phối hợp.
   - Khuyến nghị sử dụng các toán tử chuỗi thời gian phi tuyến tính (`ts_regression`, `ts_rank`, `signed_power`) và tương tác trực giao với biến giá/khối lượng thực (`returns`, `volume`, `adv20`).
4. **Rào chắn AST cho Biến Phái sinh Rời rạc (`check_derivative_timeseries_safety`):**
   - Chặn các trường có hậu tố `_derivative`, `_diff`, `_change`, `revision_rank`, `sparse` không được làm toán hạng trực tiếp cho `ts_delta` và `ts_zscore` trừ khi đã được làm mượt qua `ts_decay_linear` hoặc `ts_mean`.
5. **Giới hạn Độ sâu Lồng ghép Toán tử Nhóm (`check_group_operator_nesting`):**
   - Duyệt AST từ gốc đến lá và đếm số lượng toán tử nhóm (`group_neutralize`, `group_rank`, `group_zscore`, `group_scale`). Từ chối các biểu thức lồng nhau $> 2$ tầng để bảo toàn phương sai và biên độ tín hiệu.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Ngăn chặn hoàn toàn việc sinh ra các công thức chia rank nổ mẫu số gây `CONCENTRATED_WEIGHT`.
  - Phục hồi khả năng tự học (self-healing) của pipeline: LLM không còn bị đầu độc bởi các trường độc hại đã bị cách ly.
  - Định hướng LLM tối ưu hóa Fitness thực chất thông qua Sharpe và Annualized Returns thay vì chạy theo turnover ảo.
  - Nâng cao tính ổn định toán học của biểu thức nhờ các rào chắn AST tĩnh chặt chẽ.
- **Rủi ro & Giảm thiểu:**
  - *Rủi ro:* Giảm số lượng biểu thức sinh ra từ fallback pool.
  - *Giảm thiểu:* Fallback pool tập trung vào chất lượng hơn số lượng; các biểu thức còn lại đều có căn cứ kinh tế và an toàn toán học cao.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

- Bộ test suite `tests/unit/test_audit_remediation_trace_f1402f52.py` đạt 100% PASS (6/6 tests).
- `uv run ruff check src tests main.py` đạt chuẩn, zero warnings/errors.
- `uv run python -m compileall -q src tests main.py` biên dịch thành công 100%.
- Cập nhật dòng thời gian Quyết định Kiến trúc trong `docs/decisions/README.md`.
