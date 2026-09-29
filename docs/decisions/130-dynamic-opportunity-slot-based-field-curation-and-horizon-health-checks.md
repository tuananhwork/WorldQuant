# Quyết định Kiến trúc 130: Động Hóa Phân Bổ Cơ Hội, Định Vị Trường Theo Vai Trò Cấu Trúc (Slot-Based) và Đồng Bộ Tần Số Cập Nhật Dữ Liệu Theo Chân Trời Đầu Tư

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-29  
**Tác giả / Agent:** Principal Quantitative Architect & Research Engineer  
**Mục tiêu:** Nâng cấp toàn diện cơ chế chọn Datafields và Operators thành hệ thống 3 lớp tối ưu: (1) Động hóa phân bổ cơ hội nghiên cứu trong `ResearchManager` bằng cách hòa trộn danh mục và từ khóa thực tế từ `ResearchPacket` thay vì bị ghi đè bởi template tĩnh; (2) Phân nhóm các trường thành các vai trò cấu trúc công thức (Functional Structural Slots: Core Signal, Scale Denominator, Regime Risk Filter, Grouping) để định hướng LLM lắp ghép biểu thức mạch lạc, sạch thứ nguyên và triệt tiêu lỗi tập trung vốn; (3) Kiểm định sức khỏe dữ liệu tiền mô phỏng (Pre-simulation Data Health Check) và đồng bộ tần số cập nhật dữ liệu (`MARKET_DAILY` vs `FLOW_QUARTERLY`) theo chân trời nắm giữ (Holding Horizon).  
**Nguồn tham chiếu:**
- `docs/plans/2026-09-29-dynamic-opportunity-slot-based-curation-and-horizon-alignment.md`
- `docs/reports/audit-trace-2230b3d179139db61dc2d89d5195d0a5.md`
- `docs/decisions/128-metric-dynamics-fitness-prompt-injection-and-horizon-alignment.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
**Phạm vi tác động:**
- `src/brain_research/application/manager.py`
- `src/brain_research/application/generation.py`
- `src/brain_research/application/context_compiler.py`
- `tests/unit/test_dynamic_opportunity_and_slot_curation.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Từ kết quả kiểm toán chuyên sâu trên trace `2230b3d179139db61dc2d89d5195d0a5`:
1. **Xung đột Ngữ nghĩa giữa Ý tưởng LLM và Template Quản lý:**
   - Khi `research_agent` sinh ra ý tưởng quyền chọn/biến động (`target_categories: ["OPTION", "PRICE VOLUME", "ANALYST"]`), `ResearchManager` lại gán vào cơ hội `MACRO_CROSS_ASSET` với bộ từ khóa hardcode sẵn (`beta`, `correlation`, `returns`, `volume`, `market`), vô tình loại bỏ hoàn toàn các từ khóa ban đầu của LLM.
2. **Thiếu Định vị Vai trò Cấu trúc Công thức (Slot Architecture):**
   - Danh sách 16-20 trường được đưa vào Prompt dưới dạng một mảng phẳng (flat list) theo category (`ANALYST`, `FUNDAMENTAL`, `MODEL`, `PRICE VOLUME`). LLM không được hướng dẫn trường nào đóng vai trò tín hiệu lõi (Numerator), trường nào là mẫu số quy mô (Scale Denominator), trường nào là nhân tố lọc rủi ro (Regime/Risk Conditioning). Điều này dễ dẫn đến việc nhân bừa bãi nhiều trường z-score hoặc chia sai thứ nguyên gây lỗi `CONCENTRATED_WEIGHT` hoặc `UNITS`.
3. **Lệch pha giữa Tần số Cập nhật Dữ liệu và Chân trời Đầu tư (Horizon Misalignment):**
   - Khi chiến lược có chân trời ngắn hạn (1 đến 5 ngày), thuật toán BM25/Vector Search vẫn cố nhồi nhét các trường tài chính quý (`sales`, `equity`, `ebitda` cập nhật 90 ngày một lần) mà không có trường giá/khối lượng/rủi ro hàng ngày, tạo ra tín hiệu bậc thang tĩnh và làm tăng vọt turnover khi có tái cân bằng đột ngột.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Động Hóa Phân Bổ Cơ Hội (Dynamic Opportunity Enrichment)
- Trong `ResearchManager.allocate()` (`manager.py`):
  - Khi có `packet` với `target_categories` hoặc `target_field_keywords`:
  - Hệ thống tự động hòa trộn các danh mục và từ khóa của packet vào cơ hội được chọn (`top_opp`):
    ```python
    if packet is not None:
        pkt_cats = getattr(packet, "target_categories", None)
        pkt_kws = getattr(packet, "target_field_keywords", None)
        new_updates = {}
        if pkt_cats:
            merged_cats = list(dict.fromkeys(list(pkt_cats) + list(top_opp.target_categories)))
            new_updates["target_categories"] = merged_cats
        if pkt_kws:
            merged_kws = list(dict.fromkeys(list(pkt_kws) + list(top_opp.target_keywords)))
            new_updates["target_keywords"] = merged_kws
        if new_updates:
            top_opp = top_opp.model_copy(update=new_updates)
            opp_metadata.update(new_updates)
    ```
  - Nhờ đó, cả `allocation_contract` và Prompt của `hypothesis_agent` đều giữ trọn vẹn các ý định và từ khóa kinh tế do LLM khởi xướng.

### 2.2. Định Vị Trường Theo Vai Trò Cấu Trúc (Functional Structural Slots)
- Trong `_format_prompt_fields()` (`generation.py`):
  - Bên cạnh việc liệt kê theo danh mục, bổ sung phần phân loại theo **4 Slot Chức năng**:
    1. `CORE_SIGNAL_CANDIDATES`: Các trường đo lường động lượng, đảo chiều giá, cú sốc khối lượng, hoặc điều chỉnh ước tính (ví dụ: `returns`, `volume`, `earnings_per_share_maximum`, `analyst_revision_rank_derivative`...).
    2. `SCALE_DENOMINATOR_CANDIDATES`: Các trường đo lường quy mô kinh tế hoặc mẫu số chuẩn hóa (ví dụ: `cap`, `adv20`, `equity`, `sales`, `ebitda`...).
    3. `REGIME_RISK_FILTER_CANDIDATES`: Các trường rủi ro hệ thống / phi hệ thống hoặc độ nhạy thị trường (ví dụ: `unsystematic_risk_last_30_days`, `systematic_risk_last_30_days`, `beta_last_30_days_spy`, `correlation_last_30_days_spy`...).
    4. `GROUPING_CLASSIFICATION`: Các khóa phân loại ngành/thị trường (`subindustry`, `industry`, `sector`).
  - Đưa chỉ thị cấu trúc slot vào System Prompt:
    ```
    FASTEXPR FORMULA ARCHITECTURE (SLOT-BASED ROLE GUIDANCE):
    1. Core Signal Slot: Use a CORE_SIGNAL field to capture the economic anomaly.
    2. Risk/Scale Conditioning Slot: Modulate the signal using REGIME_RISK_FILTER or SCALE_DENOMINATOR (protect denominators with max(abs(x), 1e-4)).
    3. Bounding & Neutralization Slot: Apply min(max(..., -2.5), 2.5) wrapped in group_rank and group_neutralize to eliminate extreme outliers.
    4. Temporal Smoothing Slot: Apply ts_decay_linear(..., horizon) to compress turnover and maximize Fitness.
    ```

### 2.3. Kiểm Định Sức Khỏe Dữ Liệu & Đồng Bộ Tần Số Horizon (Horizon Alignment & Health Check)
- Trong `retrieve_semantic_fields()` (`context_compiler.py`):
  - Rút trích `target_horizon` từ `packet` (hoặc `target_horizon_days`).
  - Nếu `target_horizon <= 10` (ngắn hạn):
    - Cộng điểm ưu tiên (`+3.0`) cho các trường có `nature == MARKET_DAILY` hoặc thuộc nhóm `Price Volume` / `Model`.
    - Đảm bảo trong danh sách Top-K trường có ít nhất $60\%$ trường cập nhật hàng ngày (`MARKET_DAILY`) để chống tín hiệu bậc thang.
  - Phạt nặng (`-4.0`) các trường có độ phủ kém (`coverage < 0.60`) để bảo đảm tính thanh khoản trên Universe TOP3000.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tính tương thích:** Hoàn toàn bảo toàn định dạng JSON schema `GeneratedAlphaBatch` và `ThematicDatafieldSelection`.
- **Rủi ro loãng từ khóa:** Được bảo vệ bởi bước kiểm tra `_resolve_catalog_fields`, loại bỏ mọi từ khóa không tồn tại trong Catalog.
- **Tuân thủ quy tắc:** 100% tiếng Anh trong prompt, không hardcode công thức mẫu, không vi phạm `LLM_PROMPT_RULES.md`.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria)

1. **Bộ kiểm thử TDD (`tests/unit/test_dynamic_opportunity_and_slot_curation.py`):**
   - Test 1: `test_dynamic_opportunity_allocation_blends_packet_keywords()`: Xác nhận `ResearchManager.allocate()` hòa trộn từ khóa từ `ResearchPacket` vào `target_categories` và `target_keywords`.
   - Test 2: `test_prompt_fields_formatted_with_structural_slots()`: Xác nhận `_format_prompt_fields()` sinh cấu trúc `FUNCTIONAL STRUCTURAL SLOTS` đầy đủ các vai trò.
   - Test 3: `test_horizon_frequency_alignment_prefers_daily_fields_for_short_horizon()`: Xác nhận `retrieve_semantic_fields()` ưu tiên trường `MARKET_DAILY` khi horizon ngắn (5 ngày).
2. **Linter & Type Checks:** `uv run ruff check src tests main.py` vượt qua không lỗi.
3. **Syntax Validation:** `uv run python -m compileall -q src tests main.py` exit code 0.
