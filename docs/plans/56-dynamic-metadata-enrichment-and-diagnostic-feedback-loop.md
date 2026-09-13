# Kế hoạch triển khai — Bổ sung Metadata Tần suất Dữ liệu & Vòng lặp Chẩn đoán Định lượng Khách quan

**Trạng thái:** IMPLEMENTED  
**Ngày cập nhật:** 2026-09-13  
**Mục tiêu:** Nâng cấp hệ thống để giải quyết triệt để 4 nguyên nhân khiến alpha bị metrics kém (Sharpe < 0, Turnover cao, Co cụm trọng số) từ trace `ddcb784a` mà KHÔNG dùng luật hardcode công thức mẫu:
1. **Catalog Metadata Enrichment**: Bổ sung thuộc tính tần suất dữ liệu (`update_frequency`: `quarterly` vs `daily`) và đặc tính nhiễu vào ngữ cảnh Prompt cho LLM.
2. **Objective Diagnostic Feedback Loop**: Mở rộng node `analyze` (`AlphaDiagnosticEngine`) để tự động trích xuất các chẩn đoán định lượng lỗi (`DATA_FREQUENCY_STEP_DISCONTINUITY`, `UNSMOOTHED_HIGH_NOISE_SIGNAL`) và truyền vào `reflection_directives`.
3. **Intent Relevance Warning**: Bổ sung chỉ số cảnh báo tương quan `INTENT_ALIGNMENT_LOW` trong `ExpressionFeasibilityGate` khi tập field của Alpha không trùng khớp với từ khóa Giả thuyết.

**Nguồn tham chiếu:**
- Trace `worldquant:autonomous_run: ddcb784a50d7a907e2a9d81ada607ae7`
- `CLAUDE.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`

**Assumption:**
- Giữ nguyên tính sáng tạo, không hardcode công thức mẫu hay ép quy tắc sửa đè toán học.
- Toàn bộ thay đổi tuân thủ chuẩn TDD và đạt 100% test pass.

**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Codex / Prime Agent  
**Change log:** 2026-09-13 — Triển khai 100% linh hoạt không hardcode (Catalog Metadata Enrichment, Quantitative Fault Attribution trong `analyze`, Intent Relevance Scoring trong `ExpressionFeasibilityGate`), kiểm thử unit tests pass 100%.

---

## 1. Phạm vi triển khai (Scope of Implementation)

### 1.1 Dynamic Metadata Enrichment (`src/brain_research/domain/catalog_data.py` & `src/brain_research/application/generation.py`)
- Bổ sung hàm suy luận tần suất `infer_field_frequency(name: str) -> str` trong `catalog_data.py`:
  - Phân loại các trường Quý (`quarterly`, `eps`, `fnd`, `saleq`, `balance`, `cashflow`, `asset`, `income`, `debt`, `inventory`, `accrual`) $
ightarrow$ `quarterly`.
  - Phân loại các trường Tin tức/Sentiment (`snt`, `social`, `news`, `sentiment`, `buzz`) $
ightarrow$ `daily_high_noise`.
  - Phân loại các trường Giá/Khối lượng (`returns`, `close`, `volume`, `adv`, `open`, `high`, `low`, `vwap`) $
ightarrow$ `daily_market`.
- Cập nhật `format_field` trong `generation.py` để inject thuộc tính `update_frequency=<freq>` vào chuỗi metadata truyền cho LLM prompt context.

### 1.2 Objective Diagnostic Attribution Engine (`src/brain_research/application/analysis.py`)
- Mở rộng `AlphaDiagnosticEngine.diagnose` trong `analysis.py`:
  - Phát hiện lỗi `DATA_FREQUENCY_STEP_DISCONTINUITY`: Trường dữ liệu Quý bị bọc trong `ts_delta` / `ts_zscore` cửa sổ ngắn ($W \le 40$), gây biến động bậc thang và co cụm trọng số.
  - Phát hiện lỗi `UNSMOOTHED_HIGH_NOISE_SIGNAL`: Trường Sentiment tần suất cao được sử dụng mà không qua hàm làm mịn (`ts_mean`, `ts_decay`), dẫn đến Turnover cao.
  - Tự động sinh `root_cause_attribution` và `actionable_prescription` để đẩy vào `reflection_directives` truyền cho LLM ở vòng lặp sau.

### 1.3 Soft Intent Alignment Warning (`src/brain_research/application/pipeline_contracts.py`)
- Cập nhật `ExpressionFeasibilityGate.check` trong `pipeline_contracts.py`:
  - So sánh tập trường dữ liệu tham chiếu trong công thức (`referenced_fields`) với `card.target_field_keywords`.
  - Nếu giao tập bằng rỗng (0 field trùng khớp), bổ sung cảnh báo không chặn (`INTENT_ALIGNMENT_LOW:referenced_fields_disjoint_from_hypothesis`) vào danh sách lý do kiểm tra.

---

## 2. Tiêu chí nghiệm thu (Acceptance Criteria)

- **AC1 (Metadata Injection)**: Mọi trường dữ liệu được formatted trong prompt context đều có thuộc tính `update_frequency` (ví dụ: `update_frequency=quarterly` hoặc `update_frequency=daily_high_noise`).
- **AC2 (Quantitative Diagnostic Attribution)**: Khi alpha bị từ chối do biến động dữ liệu Quý hoặc Turnover nhiễu Sentiment, node `analyze` sinh đúng mã chẩn đoán `DATA_FREQUENCY_STEP_DISCONTINUITY` hoặc `UNSMOOTHED_HIGH_NOISE_SIGNAL`.
- **AC3 (Intent Alignment Soft Warning)**: Biểu thức có tập field hoàn toàn lệch khỏi Giả thuyết sẽ nhận cảnh báo `INTENT_ALIGNMENT_LOW` trong `reasons` của Feasibility Gate mà không bị chặn cứng.
- **AC4 (TDD & Quality)**: Tất cả unit test mới đạt pass 100%, `uv run ruff check` đạt 0 lỗi.
