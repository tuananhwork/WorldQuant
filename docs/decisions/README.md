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