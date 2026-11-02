# Quyết định Kiến trúc 219: Thanh Trừng Sinh Biểu Thức Rule-Based & Tập Trung Hóa Ngưỡng Policy

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-26  
**Tác giả / Agent:** Claude Code  
**Mục tiêu:** Thực thi triệt để ADR-76 / ADR-212 (Pure LLM Sovereignty, Fail-Closed) bằng cách xóa các nhánh sinh/biến đổi biểu thức rule-based còn sót, loại bỏ câu chữ chỉ định phương pháp (prescriptive remediation) khỏi ngữ cảnh LLM, và gom mọi ngưỡng Sharpe/Fitness/Turnover về một điểm duy nhất.

**Nguồn tham chiếu:**
- `docs/decisions/76-eliminate-offline-formula-fallbacks-and-enforce-fail-closed-pure-llm.md`
- `docs/decisions/212-pure-llm-sovereignty-fail-closed-and-diagnostic-reprompt.md`
- `docs/decisions/84-centralize-hardcoded-quantitative-thresholds-into-unified-config.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md` (mục 2.3, 4)
- `docs/dev_rules/CODEBASE_DESIGN_RULES.md` (Zero-Residue Purge)

## 1. Bối cảnh

Audit sau PR #2 cho thấy ADR-76/212 chưa được thực thi hết: `AlphaGenerator` vẫn gọi `_catalog_fallback_expressions` ở chế độ `enforced`; `AlphaMutationEngine`, `ASTGeneticEngine`, MCTS và `ExperimentPlanner` vẫn sinh biểu thức từ template (`ts_decay_linear(...)`, `group_neutralize(..., subindustry)`); các thông điệp phản hồi gửi LLM chỉ định toán tử/phương pháp; ngưỡng `1.25 / 0.70 / 1.0` bị lặp ở hàng chục nơi và lệch nhau (`min_fitness` 0.70 vs 1.0).

## 2. Quyết định

1. **Xóa sinh biểu thức rule-based**: `_catalog_fallback_expressions`, `agents/alpha/mutation.py`, `domain/ast/genetic.py`, hai engine MCTS, các wrapper `AlphaAgent.mutate*/crossover/run_evolution`, các nhánh offline `client is None` của `research_decision` (mutate, stagnation-jump, AST-crossover). Khi LLM không trả đầu ra hợp lệ, pipeline fail-closed.
2. **`ExperimentPlanner` chỉ phát chỉ thị**: các plan `SMOOTHING`, `NEUTRALIZATION`, `MUTATION`, `CROSSOVER`, `EXPLORATION_JUMP` có `proposed_expression=None`; LLM tự viết biểu thức. `ROBUSTNESS_TEST`/`PORTFOLIO_TEST` giữ biểu thức mục tiêu nguyên trạng.
3. **Ngữ cảnh LLM chỉ chứa quan sát**: xóa `OperatorFamilyRecommendation` và toàn bộ gợi ý họ toán tử; các nhãn `Fix:` trong compact feedback, lesson của semantic memory, hint của validator được thay bằng `Diagnostic:` nêu số liệu quan sát so với ngưỡng policy. Con số trong văn bản prompt lấy từ policy, không hardcode.
4. **Một nguồn ngưỡng**: `domain/policy_thresholds.resolve_policy_thresholds(policy, settings)` (policy → Settings → default của field). Kết quả chỉ-theo-Settings được cache theo biến môi trường `EVALUATION_*`/`ALPHA_INVERSION_MAX_SHARPE` và mtime `.env`. Thêm `Settings.alpha_inversion_max_sharpe` và dải “promising” (`PROMISING_MARGIN`).
5. **Không nuốt lỗi âm thầm**: mọi `except Exception: pass/continue` ghi `logger.debug(..., exc_info=True)`.
6. **Node mỏng**: mọi hàm dưới `graph/` ≤ 100 dòng. Các thân node khổng lồ được chuyển thành method-object theo pha (`ExpressionGenerationStage`, `_ResearchDecisionStage`, `_HypothesisStage`, `_EvaluateStage`, `_AnalyzeStage`, `_BrowserSimulateStage`, `_PersistMemoryStage`, `_OptimizeStage`, `_RobustnessStage`, `_BrowserSubmitStage`, `_GenerationPass`); wiring của `build_autonomous_workflow` dùng bảng dữ liệu. Hành vi giữ nguyên (đồ thị tự động có cùng tập node/cạnh).

## 3. Hệ quả

- **Tích cực**: 100% biểu thức vào mô phỏng là sản phẩm của LLM đã qua validator; ngữ cảnh LLM không còn chỉ định toán tử/phương pháp; đổi policy không cần sửa nhiều file; log đủ để chẩn đoán nhánh best-effort.
- **Đánh đổi**: khi không có LLM hoặc LLM thất bại, hệ thống dừng/đổi giả thuyết thay vì tự thoát bằng rule; plan của `ExperimentPlanner` chỉ là chỉ thị cho các nhánh failure-mode.
- **Test**: xóa các test chuyên cho khái niệm đã chết (fallback, mutation engine, MCTS, AST crossover/jump, operator families); cập nhật các test còn lại sang hợp đồng mới.

## 4. Nợ kỹ thuật còn lại (chưa thuộc ADR này)

- ~100 hàm > 100 dòng ngoài `graph/` (`context_compiler.retrieve_semantic_fields`, `tracing._extract_node_output_summary`, `api.create_app`, `optimizer.optimize`, `domain/alpha._validate_cached`, `service._run_once_impl`, …) cần tách theo pha trong các thay đổi riêng, mỗi lần một hàm kèm test hồi quy.
- `AlphaPromotionPolicy` vẫn có default riêng (`min_fitness=0.70`) khác Settings; cần quyết định nghiệp vụ.
- Trường `ResearchMemory.catalog_operators` giữ lại vì schema persisted (`extra="forbid"`).

## Bổ sung 2026-10-29: ngoại lệ đảo dấu (chủ dự án phê duyệt)

Đảo dấu là phép biến đổi cố định duy nhất được phép trên biểu thức. Đây là quyết định của chủ dự án ngày 2026-10-29.

- **Bằng chứng.** Run31–run41 có 584 candidate ban đầu. Chiều tín hiệu gần như tung đồng xu: ở |Sharpe| ≥ 0.5 có 78 dương và 84 âm. Cả 23 candidate có Sharpe ≤ −0.8 đều bị bỏ, không được tinh chỉnh, optimize hay đảo dấu.
- **Lý do.** Đảo dấu không làm mất thông tin: |Sharpe|, turnover và độ phân tán trọng số giữ nguyên. Nó chỉ sửa chiều mà hypothesis đoán sai, không thay đổi cấu trúc tín hiệu.
- **Cách làm.** `domain/ast/polarity.invert_polarity` bọc biểu thức thành `subtract(0, expr)`, hoặc gỡ ra nếu biểu thức đã có dạng đó. Phase `_invert_strong_negatives` ([POLICY:POLARITY_INVERSION], `graph/decision/polarity.py`) xếp hàng bản đảo của mọi candidate trong lô vừa simulate có Sharpe ≤ −0.8 × `min_sharpe` của policy.
- **Giới hạn.** Mỗi candidate chỉ được đảo một lần: lineage ghi `polarity_inversion` và bản đảo không bao giờ bị đảo tiếp. Bản đảo đã từng simulate thì không xếp hàng lại.
- **Phạm vi không đổi.** Mọi thay đổi cấu trúc khác vẫn thuộc về LLM modeler.


## Bổ sung 2026-10-30: ngoại lệ nghiêng thanh khoản (theo quyền technical được giao)

Phép biến đổi cố định thứ hai, chỉ dùng để sửa đúng check `LOW_SUB_UNIVERSE_SHARPE`. Câu "đảo dấu là phép biến đổi cố định duy nhất" ở mục trên nay có thêm ngoại lệ này.

- **Bằng chứng.** 13 alpha có Sharpe 1.3–2.0 chỉ trượt `LOW_SUB_UNIVERSE_SHARPE`. Con của chúng qua LLM refinement và optimizer giữ được Sharpe 1.6–1.99 nhưng không con nào qua check này. Thử live trên `refine-ce1a7678` (Sharpe 1.99, sub-universe 0.72/0.86): `rank(cap)` nâng lên 0.82/0.83, còn `power(rank(cap), 2)` cho alpha `88RkdpKa` Sharpe 1.71, Fitness 1.24, qua mọi check IS (sub-universe 0.90/0.74). Với tín hiệu fundamental (`refine-2c103a87`) thì nghiêng làm Sharpe sụp còn 0.25–0.39, nên phải để optimizer chấm điểm thay vì áp cứng.
- **Lý do.** Check này đo Sharpe trên nhóm cổ phiếu thanh khoản nhất. Nhân tín hiệu với một rank thanh khoản dương giữ nguyên dấu và thứ tự trong từng nhóm thanh khoản, chỉ dồn trọng số về phía mã thanh khoản. Phép này không đổi cấu trúc ý tưởng.
- **Cách làm.** `domain/ast/liquidity_tilt.liquidity_tilt_variants` sinh hai bản `multiply(expr, power(rank(cap), 2))` (nghiêng mạnh, bản đã qua check live) và `multiply(expr, rank(adv20))` (nghiêng nhẹ, thước đo thanh khoản khác), chỉ dùng field có trong catalog. Giới hạn hai bản để một bước optimizer (ngân sách khoảng 4 simulation) vẫn còn chỗ cho variant của LLM. `[POLICY:LIQUIDITY_TILT]` trong `application/optimizer_variant_generation.py` đặt các bản này lên đầu danh sách variant khi incumbent trượt check đó; phần còn lại vẫn do LLM sinh, và optimizer giữ bản tốt nhất theo điểm như mọi variant khác.
- **Phạm vi không đổi.** Mọi thay đổi cấu trúc khác vẫn thuộc về LLM modeler.

## Bổ sung 2026-11-01: ngoại lệ backfill khoảng trống dữ liệu (theo quyền technical được giao)

Phép biến đổi cố định thứ ba, chỉ dùng để sửa đúng check `CONCENTRATED_WEIGHT`.

- **Bằng chứng.** Trong 82 simulation mạnh (Sharpe ≥ 1.25, Fitness ≥ 1), 37 bị chặn chỉ bởi `CONCENTRATED_WEIGHT` và/hoặc `LOW_SUB_UNIVERSE_SHARPE` (26 họ alpha). Trong 75 lần trượt `CONCENTRATED_WEIGHT` có ghi ngày, 64 lần rơi vào đúng một ngày (2022-01-25): hôm đó rất ít mã có dữ liệu, nên vài mã có dữ liệu ôm phần lớn trọng số. Bậc truncation trong repair ladder không giới hạn được chuyện này: truncation 0.01 vẫn cho value 0.5. Thử live `ts_backfill(expr, 5)` cho hai họ bị chặn: `refine-00544f34-opt-s4v2` từ Sharpe 1.97 xuống 1.90, qua mọi check IS; `refine-7660cddc` từ 1.61 xuống 1.56, hết `CONCENTRATED_WEIGHT`, chỉ còn trượt sub-universe.
- **Cách làm.** `domain/ast/coverage_backfill.coverage_backfill` bọc tín hiệu thành `ts_backfill(expr, 5)` (bỏ qua nếu ngoài cùng đã là `ts_backfill`). `[POLICY:CHECK_REPAIRS]` trong `application/optimizer_variant_generation.py` đặt bản backfill lên đầu danh sách variant khi incumbent trượt `CONCENTRATED_WEIGHT`. Nếu trượt cả sub-universe thì các bản nghiêng thanh khoản được áp lên bản đã backfill. Optimizer chấm điểm các bản này như mọi variant khác.
- **Phạm vi không đổi.** Mọi thay đổi cấu trúc khác vẫn thuộc về LLM modeler.
