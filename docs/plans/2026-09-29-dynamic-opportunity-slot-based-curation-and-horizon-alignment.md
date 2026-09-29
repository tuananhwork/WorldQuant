# Kế hoạch Triển khai: Động hóa Phân bổ Cơ hội, Định hướng Trường theo Vai trò Cấu trúc (Slot-Based) và Kiểm tra Tần số Thời gian (Horizon Alignment)

**Trạng thái:** APPROVED  
**Ngày tạo:** 2026-09-29  
**Tác giả / Role:** Principal Quantitative System Architect  
**Mục tiêu:** Nâng cấp toàn diện cơ chế chọn Datafields và Operators trên 3 mắt xích trọng yếu:
1. **Động hóa Phân bổ Cơ hội (Dynamic Opportunity Allocation)** trong `ResearchManager`: Hòa trộn linh hoạt các danh mục và từ khóa từ `ResearchPacket` của LLM thay vì bị ghi đè bởi template cố định.
2. **Định hướng Trường theo Vai trò Cấu trúc (Slot-based / Role-based Architecture)** trong `generation.py`: Phân nhóm datafields trong prompt thành các vai trò chức năng (`CORE_SIGNAL`, `SCALE_DENOMINATOR`, `REGIME_RISK_FILTER`, `GROUPING_CLASSIFICATION`) và hướng dẫn ghép slot chặt chẽ.
3. **Kiểm tra Tương thích Tần số Dữ liệu & Horizon (Horizon Alignment & Data Health)** trong `context_compiler.py`: Ưu tiên trường `MARKET_DAILY` cho horizon ngắn (<= 10 ngày) và lọc bỏ các trường độ phủ kém hoặc nhiễu.

---

## 1. Phạm vi & Giả định (Scope & Assumptions)

- **Phạm vi tác động:**
  - `src/brain_research/application/manager.py`: `ResearchManager.allocate()`
  - `src/brain_research/application/generation.py`: `_format_prompt_fields()`, prompt guidelines
  - `src/brain_research/application/context_compiler.py`: `retrieve_semantic_fields()`
  - `tests/unit/test_dynamic_opportunity_and_slot_curation.py`: Bộ kiểm thử mới
- **Giả định:**
  - Không phá vỡ tương thích ngược với các trường catalog hiện có.
  - Tuân thủ 100% `docs/dev_rules/LLM_PROMPT_RULES.md`: Không hardcode công thức mẫu, 100% tiếng Anh trong prompt.

---

## 2. Kế hoạch Thực hiện theo Pha (Phased Execution)

### Pha 1: Docs-First & Test-Driven Development (TDD)
- Viết tài liệu ADR-130 và cập nhật `docs/decisions/README.md`.
- Viết test suite `tests/unit/test_dynamic_opportunity_and_slot_curation.py` mô tả các hành vi kỳ vọng của 3 nâng cấp.
- Chạy test để xác nhận pha Red (thất bại dự kiến).

### Pha 2: Triển khai 3 Nâng cấp (Green Phase)
- **Nâng cấp 1 (`manager.py`):** Trong `allocate()`, khi có `packet`, kết hợp `packet.target_categories` và `packet.target_field_keywords` vào `top_opp` để bảo tồn ý tưởng kinh tế của LLM.
- **Nâng cấp 2 (`generation.py`):** Trong `_format_prompt_fields()`, phân loại các trường thành 4 slot chức năng: Core Signal, Scale Denominator, Regime Risk Filter, Grouping.
- **Nâng cấp 3 (`context_compiler.py`):** Trong `retrieve_semantic_fields()`, kiểm tra horizon của packet/opportunity; nếu horizon ngắn (<= 10 ngày), cộng điểm ưu tiên cho trường daily market và hạ điểm trường quarterly không có vận tốc cập nhật.

### Pha 3: Tinh gọn & Kiểm chứng Toàn diện (Refactor & Audit)
- Chạy test suite mới và toàn bộ test liên quan.
- Chạy Ruff linter và Compileall syntax check.
- Commit sạch theo chuẩn Conventional Commits.

---

## 3. Rủi ro & Biện pháp Phòng ngừa (Risks & Rollback)
- **Rủi ro:** Khi kết hợp keywords từ packet, nếu packet sinh từ khóa quá rộng hoặc sai chính tả có thể gây loãng.
  - **Khắc phục:** Duyệt qua hàm đối chiếu catalog (`_resolve_catalog_fields` / `cat_avail`) để loại bỏ từ khóa không có thật.
- **Biện pháp hoàn tác:** Nếu có sự cố, khôi phục lại các hàm với commit tương ứng.
