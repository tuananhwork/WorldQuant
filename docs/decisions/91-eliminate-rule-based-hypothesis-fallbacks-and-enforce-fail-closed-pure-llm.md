# Quyết định Kiến trúc 91: Bãi Bỏ Fallback Giả Thuyết Bằng Template Cơ Hội và Thực Thi Cơ Chế Thuần LLM Cho Tầng Hypothesis

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-23  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Xóa bỏ hoàn toàn việc nạp và gán template cơ hội tĩnh (`opportunity_seed_hypothesis`, `ResearchOpportunityEngine`, `formulate_hypothesis_from_opportunity`) trong `hypothesis_nodes.py`, bảo đảm 100% giả thuyết nghiên cứu được sinh hoặc phục hồi từ LLM (`ResearchHypothesisBatch` / `HypothesisFormulation`) hoặc từ hàng đợi `hypothesis_queue`, triệt tiêu toàn bộ các fallback quy tắc làm sai lệch nội dung nghiên cứu.  
**Nguồn tham chiếu:**
- `docs/decisions/76-eliminate-offline-formula-fallbacks-and-enforce-fail-closed-pure-llm.md`
- `docs/decisions/63-pure-llm-semantic-dedup-research-engine.md`
- `docs/decisions/90-preserve-pure-llm-research-packet-in-manager-and-hypothesis-formulation.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
**Phạm vi tác động:**
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `tests/unit/test_pure_llm_research_packet_preservation.py`
- `tests/unit/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

1. **Tồn dư của Fallback Quy tắc (Residual Rule-based Fallbacks):**
   - Mặc dù Quyết định 76 đã bãi bỏ fallback công thức ngoại tuyến ở `expression_nodes.py`, tầng `hypothesis_nodes.py` vẫn giữ logic di sản: tạo `opportunity_seed_hypothesis` từ `ResearchOpportunityEngine().discover_and_rank` và `DYNAMIC_THEME_TEMPLATES`.
   - Khi có bất kỳ sự cố nào hoặc trong các nhánh fallback, hệ thống vẫn có thể bốc các template tĩnh (như *"Multi-Horizon Trend Exhaustion & Contrarian Reversal"*) để thế chỗ cho giả thuyết của LLM.
2. **Yêu cầu Kiến trúc:**
   - Người dùng yêu cầu dứt khoát: **"loại bỏ fallback, đảm bảo pure LLM"**.
   - Không được phép tồn tại bất kỳ cơ chế nào tự động tạo giả thuyết từ template tĩnh trong `hypothesis_nodes.py`.
   - Toàn bộ giả thuyết nghiên cứu phải bắt nguồn từ LLM: hoặc qua `complete_json` sinh `ResearchHypothesisBatch`, hoặc từ `hypothesis_queue` đã được LLM sinh trước đó.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Bãi bỏ Toàn diện Template Cơ hội Tĩnh trong `hypothesis_nodes.py`**:
   - Xóa bỏ hoàn toàn biến `opportunity_seed_hypothesis` và các lời gọi `ResearchOpportunityEngine().discover_and_rank`, `formulate_hypothesis_from_opportunity` trong `src/brain_research/graph/nodes/hypothesis_nodes.py` (cả ở pha khởi tạo ban đầu lẫn pha `is_pivot`).
   - Gỡ bỏ import `ResearchOpportunityEngine` khỏi `hypothesis_nodes.py`.

2. **Quy định Nguồn Giả thuyết Thuần LLM (100% Pure LLM Hypothesis Lifecycle)**:
   - *Pha Tiêu thụ Hàng đợi (Queue Consumption):* Nếu `hypothesis_queue` có phần tử, lấy giả thuyết từ đầu hàng đợi (vốn đã được LLM sinh ra từ batch trước).
   - *Pha Sinh Giả thuyết Mới (LLM Formulation):* Gọi LLM qua `client.complete_json(response_model=ResearchHypothesisBatch)` với `EvidenceDossier` xây dựng từ `current_packet`.
     - Giả thuyết đầu tiên trở thành `current_hypothesis`.
     - Các giả thuyết còn lại trong batch được đưa vào `hypothesis_queue`.
   - *Pha Chuyển hướng Trực giao (LLM Pivot Formulation):* Khi `is_pivot` là `True`, ưu tiên lấy giả thuyết tiếp theo trong `hypothesis_queue` nếu có; nếu không, gọi LLM sinh luận điểm trực giao mới.
   - *Pha Dừng An toàn (Fail-Closed):* Khi LLM không khả dụng hoặc lỗi và không còn giả thuyết hợp lệ trong hàng đợi hay packet gốc, hệ thống dừng an toàn với trạng thái `HYPOTHESIS_BLOCKED`, không tự động bịa ra giả thuyết từ template.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực**:
  - Triệt tiêu 100% nguy cơ "Frankenstein Context" và template tĩnh xâm nhập vào pipeline alpha.
  - Đồng bộ hoàn toàn với Quyết định 63 (Pure-LLM Research Engine) và Quyết định 76 (Fail-Closed Pure LLM).
  - Codebase gọn gàng, giảm độ phức tạp và loại bỏ các nhánh fallback thừa.
- **Rủi ro & Giảm thiểu**:
  - Các test unit chạy offline cần có mock LLM client hoặc truyền dữ liệu hợp lệ trong `research_packet` / `hypothesis_queue`.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. Không còn bất kỳ tham chiếu nào tới `ResearchOpportunityEngine` hoặc `opportunity_seed_hypothesis` trong `src/brain_research/graph/nodes/hypothesis_nodes.py`.
2. Khi `is_pivot` hoặc khởi tạo, giả thuyết chỉ được tạo từ LLM hoặc `hypothesis_queue`.
3. Toàn bộ unit tests liên quan pass 100%.
4. Linter `uv run ruff check src tests main.py` sạch 0 lỗi.
