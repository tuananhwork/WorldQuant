# Kế hoạch Khắc phục 6 Phát hiện Kiểm toán Run c1254005 (Remediation Plan)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-18  
**Mục tiêu:** Thực hiện sửa đổi nhỏ gọn, chính xác (surgical fixes) cho 6 phát hiện kiểm toán được ghi nhận trong báo cáo `docs/reports/audit_prompt_context_run_c1254005.md`, đảm bảo tuân thủ nghiêm ngặt các quy tắc trong `docs/dev_rules/` (CLAUDE.md, LLM_PROMPT_RULES.md, AI_DOCUMENT_RULES.md, GIT.md).  
**Nguồn tham chiếu:**
- `docs/reports/audit_prompt_context_run_c1254005.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/GIT.md`

---

## 1. Phạm vi & Chi tiết 6 Phát hiện (Scope)

### Phát hiện 1: Upstream Context Poisoning (`src/brain_research/application/research.py`)
- **Vấn đề:** Tóm tắt thô bài báo arXiv (>200 từ chứa các thông số siêu cụ thể như Russell 2000, Student-t, GPT-4o mini, 40-day holding period, Sharpe 2.33) bị chèn trực tiếp vào trường `hypothesis` và `contract.mechanism` của `ResearchPacket`.
- **Khắc phục:** Trong `ResearchPacketBuilder.build()`, lọc bỏ các thông số định lượng/mô hình thô của bài báo và tóm tắt/chuẩn hóa tóm tắt thành phát biểu cơ chế kinh tế định tính ngắn gọn (1-2 câu).

### Phát hiện 2: Intent Accumulation & Over-constraint (`src/brain_research/graph/nodes/hypothesis_nodes.py` & `models.py`)
- **Vấn đề:** `CanonicalHypothesisCard` tích tụ tới 28 `required_intents` (bao gồm các intent không có trong catalog như `esg_score`, `news_volume`), dẫn đến việc cổng `expression_coverage` chặn liên tiếp các giả thuyết (`EXPRESSION_MISSING_INTENT`).
- **Khắc phục:**
  1. Giới hạn cứng `required_intents` <= 4 items trong `CanonicalHypothesisCard` (`src/brain_research/domain/models.py`).
  2. Lọc danh sách `required_intents` đối chiếu với danh mục `BrainCatalog` khả thi tại `hypothesis_nodes.py` và các hợp đồng liên quan.

### Phát hiện 3: Disconnected Context / Domain Field Check (`src/brain_research/graph/nodes/planning_nodes.py` & `hypothesis_contract.py`)
- **Vấn đề:** Giả thuyết yêu cầu dữ liệu FX/Sovereign spread nhưng catalog chỉ có cổ phiếu single-stock. Hệ thống nạp các trường cổ phiếu không liên quan (`beta_last_90_days_spy`, `cap`, `returns`) tạo ra biểu thức mất kết nối ngữ cảnh kinh tế.
- **Khắc phục:** Bổ sung bước kiểm tra tính khả thi domain dữ liệu (Hypothesis Catalog Domain Feasibility Check) trong `hypothesis_contract.py` và `planning_nodes.py` để xoay trục (pivot) hoặc từ chối giả thuyết yêu cầu nhóm dữ liệu không hỗ trợ.

### Phát hiện 4: Vi phạm Rules - Prescriptive Operator Recommendations (`src/brain_research/application/analysis.py`)
- **Vấn đề:** Báo cáo chẩn đoán thất bại mô phỏng trong `analysis.py` chứa các chỉ thị toán tử cụ thể (`Apply ts_mean(snt_buzz_bfl, 5)`, `Apply group_neutralize(...)`), vi phạm `LLM_PROMPT_RULES.md` Mục 2.3.
- **Khắc phục:** Xóa bỏ hoàn toàn các chỉ định tên toán tử cụ thể trong `analysis.py` (dòng 353, 401, 438,...); chỉ báo cáo số liệu định lượng quan sát được so với ngưỡng chính sách và phân tích đánh đổi (trade-offs).

### Phát hiện 5: Hardcode Lookback Horizon Text Buckets trong System Prompt (`src/brain_research/application/generation.py`)
- **Vấn đề:** System prompt trong `generation.py` (dòng 2755, 2782) chứa các khối text hardcode về phân loại lookback window (1-2 days, 5-10 days, 20-60 days).
- **Khắc phục:** Xóa bỏ các văn bản hardcode mốc thời gian tĩnh; định dạng linh hoạt từ `holding_horizon_days` của chính sách đánh giá / thẻ giả thuyết.

### Phát hiện 6: Local Mutation Bottleneck khi Sharpe < 0.80 (`src/brain_research/agents/alpha_agent.py`)
- **Vấn đề:** Bộ đột biến ứng viên chỉ thực hiện bọc hàm ngoài (`ts_decay_linear`, `group_rank`, `ts_mean`) quanh cùng một cụm nhân tố gốc có Sharpe thấp (0.17 - 0.61).
- **Khắc phục:** Khi Sharpe < 0.80, kích hoạt đột biến cấu trúc lõi AST (`subtree_mutation`, `operator_perturbation`) hoặc thay thế nhân tố lõi (`structural factor substitution`) thay vì lặp lại các phép bọc ngoài cục bộ.

---

## 2. Giả định & Phụ thuộc (Assumptions & Dependencies)

- **Ngôn ngữ Prompt:** 100% tiếng Anh cho mọi prompt, diagnostic feedback, và context gửi cho LLM.
- **Bảo toàn Hợp đồng:** Không phá vỡ giao diện của `ResearchPacket`, `CanonicalHypothesisCard`, hay `GraphState`.
- **Bộ kiểm thử:** Tất cả unit test phải chạy qua `uv run pytest tests/unit -m "not slow" -q` và `uv run pytest -q`.

---

## 3. Tiêu chí Nghiệm thu (Acceptance Criteria)

1. `ResearchPacketBuilder.build()` trả về phát biểu cơ chế kinh tế 1-2 câu ngắn gọn, không chứa tên mô hình (Student-t, GPT-4o), mã chỉ số (Russell 2000), hay con số cụ thể của bài báo (Sharpe 2.33, 40-day).
2. `CanonicalHypothesisCard.required_intents` luôn được giới hạn <= 4 items và chỉ chứa các intent có trường tương ứng trong catalog.
3. `hypothesis_contract.py` và `planning_nodes.py` phát hiện giả thuyết yêu cầu domain không hỗ trợ (FX, Sovereign) và từ chối/xoay trục thay vì nạp trường rủi ro cổ phiếu ngẫu nhiên.
4. `analysis.py` không chứa bất kỳ từ khóa chỉ định toán tử như `ts_mean(`, `group_neutralize(`, `max(abs(` trong chuỗi `actionable_prescription`.
5. `generation.py` không chứa các chuỗi mốc thời gian hardcode `1-2 days (Ultra-Short), Holding Horizon = 5-10 days`.
6. `alpha_agent.py` kích hoạt đột biến AST lõi và thay thế nhân tố khi Sharpe < 0.80.
7. Có đầy đủ unit tests mới trong `tests/unit/` cover 6 phát hiện và toàn bộ test suite pass.

---

## 4. Quản lý Rủi ro & Điểm dừng (Risks & Stop Conditions)

- **Rủi ro:** Sửa đổi `CanonicalHypothesisCard.required_intents` có thể ảnh hưởng đến các fixture test cũ khởi tạo mảng intent dài.
  - *Giải pháp:* Đảm bảo logic validator tự động slice `[:4]` một cách mượt mà.
- **Điểm dừng (Stop Condition):** Nếu có bất kỳ test suite regression nào không thể khắc phục hoặc vi phạm quy tắc LLM Prompt, dừng lại kiểm tra và điều chỉnh.
