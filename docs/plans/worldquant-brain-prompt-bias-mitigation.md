# Kế Hoạch Triển Khai: Khắc Phục Triệt Để Rủi Ro Dữ Liệu UNKNOWN và Các Thiên Kiến HARDCODE Gây Lệch Lạc LLM

**Mã tài liệu:** `WQ-PLAN-PROMPT-BIAS-MITIGATION-001`  
**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-07  
**Mục tiêu:** Kế hoạch triển khai chi tiết nhằm khắc phục triệt để các khiếm khuyết trong prompt gửi cho LLM được xác định qua audit report `docs/reports/worldquant-brain-prompt-bias-and-unknown-metadata-audit.md`: loại bỏ nhãn `unknown` và làm giàu metadata trường, chấm dứt bẫy ép buộc cross-dataset không khả thi, mở rộng nhận diện 66 toán tử trong bộ nhớ/cartography, và nới lỏng các lệnh cấm cấu trúc cực đoan.  
**Nguồn tham chiếu:**  
- `docs/reports/worldquant-brain-prompt-bias-and-unknown-metadata-audit.md`  
- `src/brain_research/domain/catalog_data.py`  
- `src/brain_research/adapters/direct_api.py`  
- `src/brain_research/application/generation.py`  
- `src/brain_research/application/context_compiler.py`  
- `src/brain_research/domain/memory.py`  
- `docs/dev_rules/AI_DOCUMENT_RULES.md`  
- `docs/dev_rules/CLAUDE.md`  
**Giả định (Assumptions):**  
- Hệ thống chạy trên nền tảng Python 3.14 quản lý bởi `uv`.  
- Các thay đổi không làm ảnh hưởng đến tính toàn vẹn của AST compiler và các hợp đồng API WorldQuant Brain hiện hữu.  
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Codex / DeepSeek Harness  
**Lịch sử thay đổi (Change Log):**  
- 2026-09-07: Khởi tạo kế hoạch triển khai chi tiết 5 phân hệ.

---

## 1. Phạm Vi và Tiêu Chí Nghiệm Thu (Acceptance Criteria)

- **AC-1 (Zero Unknown Categories & Enriched Metadata)**:
  - 100% các trường dữ liệu khi nạp từ `/data-fields/summary` hoặc khi format ra prompt đều có category tài chính chuẩn tắc (`FUNDAMENTAL_BASIC`, `PRICE_VOLUME`, `FINANCIAL_RATIOS`, `OPTIONS`, `ANALYST_ESTIMATES`, `CLASSIFICATION`, `OTHER`), không chứa `unknown` hay `[unknown]`.
- **AC-2 (Dynamic Cross-Dataset Guidance Without Double Bind)**:
  - Chỉ ra lệnh kết hợp nhóm dữ liệu thay thế khi nhóm đó **thực sự tồn tại** trong `prompt_fields`. Nếu không có, phát lệnh khám phá chung hợp lệ.
- **AC-3 (Full Operator Recognition in Cartography)**:
  - `extract_expression_fields` lọc toàn bộ 66 toán tử BrainCatalog và các phân nhóm (`exchange`, `country`, `subindustry`, v.v.), không để `ts_zscore` hay `group_scale` lọt vào `explored_field_tokens`.
- **AC-4 (Unconstrained Decorrelation Directives)**:
  - `compress_correlation_feedback` không cấm cào bằng các toán tử cốt lõi như `ts_decay_linear(...)` hay `*(*(...))`.
- **AC-5 (Quality Assurance)**:
  - 100% bài kiểm thử đơn vị mới và hồi quy vượt qua, không có cảnh báo `ruff` hay lỗi `mypy`.
