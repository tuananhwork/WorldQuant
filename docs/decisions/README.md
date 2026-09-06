# Nhật ký Quyết định Kiến trúc & Vận hành (Decision Log)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-03  
**Mục tiêu:** Cung cấp dòng thời gian (timeline) và bảng tra cứu tập trung cho toàn bộ các quyết định kiến trúc, công nghệ và vận hành quan trọng của WorldQuant BRAIN Alpha Factory.  
**Nguyên tắc:** Mỗi quyết định lớn phải có 1 file tài liệu độc lập trong thư mục này và bắt buộc phải được ghi nhận vào bảng Timeline dưới đây.

---

## Bảng Timeline Quyết định (Decision Timeline)

| Ngày | Mã / Quyết định | Trạng thái | Tóm tắt nội dung | Phạm vi / Tác động |
|---|---|---|---|---|
| **2026-08-25** | [`worldquant-brain-alpha-operating-policy.md`](./worldquant-brain-alpha-operating-policy.md) | **ACTIVE** | Thiết lập chính sách vận hành cốt lõi: Submit Verification Protocol 2 bước, khóa submit thật mặc định, kiểm soát Rate Limit và Self-Correlation > 0.70. | Runtime Supervisor, Submission Service, Quota Guard |
| **2026-09-03** | [`worldquant-brain-hybrid-data-catalog.md`](./worldquant-brain-hybrid-data-catalog.md) | **APPROVED** | Thiết lập Cơ chế Hybrid Data Catalog: Local-First Runtime nạp snapshot giàu metadata (<50ms, zero 429), Manual Sync CLI phân trang an toàn (sleep 0.6s + backoff), và Delta Detection siêu nhẹ (1 request diff check). Khắc phục triệt để lỗi LLM nhận metadata unknown. | Direct API, Catalog Sync, CLI catalog, Alpha Generator |
| **2026-09-03** | [`alpha-research-effectiveness.md`](./alpha-research-effectiveness.md) | **PROPOSED** | Tách proxy exploration khỏi authoritative evidence, chuẩn hóa hypothesis, semantic validation, contextual memory và selection có kiểm chứng. | Research, Generation, Evaluation, Memory, Graph, Persistence |
| **2026-09-03** | [`worldquant-brain-operators-local-cache.md`](./worldquant-brain-operators-local-cache.md) | **APPROVED** | Thiết lập Cơ chế Local-First Caching và Rich Metadata cho 66 toán tử WorldQuant BRAIN (/operators): parse arity an toàn, bảo toàn 100% metadata, TTL 7 ngày, hỗ trợ CLI sync/check delta. | Catalog Operator Model, Direct API, Catalog Sync, CLI catalog, Expression Compiler |
| **2026-09-04** | [`worldquant-brain-operator-debiasing-and-diversity.md`](./worldquant-brain-operator-debiasing-and-diversity.md) | **APPROVED** | Chiến lược Đa dạng hóa Toán tử và Xóa bỏ Định kiến Mẫu (De-biasing) trong Sinh Alpha: Phân bổ 5 Alpha Archetypes, Dynamic Grammar Roulette, và cân bằng điểm ưu tiên Novelty-Quality. | Alpha Generator, Prompting, Genetic Engine, MCTS Mutation |
| **2026-09-05** | [`worldquant-brain-platform-scope-and-orthogonal-architecture.md`](./worldquant-brain-platform-scope-and-orthogonal-architecture.md) | **APPROVED** | Đóng băng phạm vi cấp phép Level GOLD (Region USA, Equity) và thiết lập Kiến trúc Lọc Trực Giao Hai Tầng (Dynamic Field Selection, Pareto Selection, Local PnL Screening, Closed-loop 403 Feedback) không dùng câu cấm tiêu cực trong Prompt. | Generation, Selection, Direct API, Runtime, Persistence |
| **2026-09-06** | [`worldquant-brain-remediation-and-crossover-enhancements.md`](./worldquant-brain-remediation-and-crossover-enhancements.md) | **APPROVED** | Kiểm soát Bloat trong Logic Remediation (`AlphaAgent` AST Depth Guard & Operator De-duplication) và Bắt buộc Lọc Khoảng cách Cấu trúc (`0.05 <= AST Similarity <= 0.60`) trong AST Crossover (`autonomous.py`). | Alpha Agent, Autonomous Graph, Genetic Recombination, Portfolio Cartography |
| **2026-09-06** | [`worldquant-brain-single-point-smoothing-and-neutralization-hygiene.md`](./worldquant-brain-single-point-smoothing-and-neutralization-hygiene.md) | **APPROVED** | Chuẩn hóa Vệ sinh Toán tử và Cơ chế Single-Point Smoothing: Bóc tách `group_neutralize` trùng lặp ở root AST, chuyển đổi `ts_decay_linear` ở root sang cấu hình `simulation_settings['decay']`, triệt tiêu hoàn toàn Double Decay và Double Neutralization. | Alpha Agent, AST Normalizer, Robustness Suite, Direct API, Autonomous Graph |
| **2026-09-06** | [`worldquant-brain-crossover-debiasing-and-theme-round-robin.md`](./worldquant-brain-crossover-debiasing-and-theme-round-robin.md) | **APPROVED** | Tách biệt Pool Lai ghép Crossover và Xoay tua Đa dạng hóa Theme & Data Field: Cô lập submitted alphas khỏi `promising_alphas`, xóa hardcode hypothesis trong service, xoay tua Theme (Round-Robin/MAB) và áp hạn ngạch >= 50% non-price data fields. | Research Memory, Autonomous Graph, Service Loop, Manager / Planner, Opportunity Engine |
| **2026-09-06** | [`worldquant-brain-mutation-debiasing-and-turnover-mechanisms.md`](./worldquant-brain-mutation-debiasing-and-turnover-mechanisms.md) | **APPROVED** | Tái cấu trúc Mutation: Xóa bỏ ghép chuỗi khuôn mẫu `group_neutralize(ts_decay_linear(...))`, chuyển lỗi sang LLM Reflection Loop, và chuẩn hóa cơ chế toán tử giảm turnover (`trade_when`, `ts_mean`, `quantile` vs `clip`, `winsorize`). | Alpha Agent, Autonomous Graph, Evaluation Feedback, Generation |
| **2026-09-06** | [`worldquant-brain-data-field-enrichment-and-operator-diversity.md`](./worldquant-brain-data-field-enrichment-and-operator-diversity.md) | **APPROVED** | Tích hợp Nhóm Dữ liệu Options và Đa dạng hóa Toán tử FASTEXPR Chuẩn mực: Thêm category OPTIONS (6 fields), Cross-Dataset Exploration Guidance trong Prompt, và chuẩn hóa cú pháp toán tử bậc cao không vi phạm Expression-Neutrality. | Field Catalog, Alpha Agent, LLM Prompt, Expression Compiler |
| **2026-09-06** | [`worldquant-brain-comprehensive-alpha-debiasing-and-deep-ast-sanitizer.md`](./worldquant-brain-comprehensive-alpha-debiasing-and-deep-ast-sanitizer.md) | **APPROVED** | Khử thiên kiến toàn diện (Prompt Priming, Memory Feedback Loop, Base LLM Prior, Turnover Risk Bias) và nâng cấp Deep Recursive AST Sanitizer bóc tách toàn cây. | Alpha Generation, Research Memory, AST Transformations, MCTS Mutation |
| **2026-09-06** | [`worldquant-brain-creative-exploration-engine.md`](./worldquant-brain-creative-exploration-engine.md) | **APPROVED** | Nâng cấp Động cơ Khai phá Sáng tạo: Gom nhóm trường dữ liệu theo Category, hiển thị chữ ký toán tử thu gọn (Compact Signatures), và thiết lập Cross-Dataset Synergy Mandate. | Alpha Generation, Catalog Domain, LLM Prompting |
| **2026-09-07** | [`worldquant-brain-prompt-context-compiler-refactor.md`](./worldquant-brain-prompt-context-compiler-refactor.md) | **APPROVED** | Refactor Prompt/Context Compiler cho Alpha Generation: Nén evidence (mechanism -> empirical claim -> alpha implication), lọc semantic fields (Top 10-25), compact operator arity contracts, nén self-correlation thành negative structural fingerprints, triệt tiêu section rỗng và phân cấp ưu tiên (Hierarchy). | Generation, Context Compiler, Prompt Assembly, Alpha Agent |

---

## Hướng dẫn cho AI Agent & Developer khi ra quyết định mới

1. **Khi nào cần tạo Decision Record mới?**
   - Thay đổi kiến trúc dữ liệu, luồng trạng thái LangGraph hoặc adapter kết nối sàn WorldQuant.
   - Bổ sung cơ chế bảo vệ, quota guard hoặc chính sách an toàn mới.
   - Thay đổi cách tích hợp LLM, sinh biểu thức, hoặc kiểm tra rủi ro.
2. **Quy trình thực hiện:**
   - Bước 1: Tạo file mới `docs/decisions/<kebab-case-slug>.md` theo cấu trúc chuẩn tiếng Việt và metadata bắt buộc.
   - Bước 2: Thêm 1 dòng mới vào bảng Timeline ở file này (`docs/decisions/README.md`) tương ứng với ngày ra quyết định.
   - Bước 3: Cập nhật các tài liệu liên quan trong `docs/specs/`, `docs/ops/` hoặc `docs/prds/`.