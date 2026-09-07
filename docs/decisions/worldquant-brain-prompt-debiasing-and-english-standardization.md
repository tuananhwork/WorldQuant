# Quyết định Kiến trúc: Chuẩn hóa Ngôn ngữ LLM Thuần nhất Tiếng Anh, Xóa bỏ Thiên kiến và Hardcode trong Sinh Alpha

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-07  
**Mục tiêu:** Thiết lập nguyên tắc bất biến: 100% LLM Prompts và phản hồi ngữ cảnh (Context / Feedback / Reflection) chạy hoàn toàn bằng tiếng Anh kỹ thuật định lượng; triệt tiêu hoàn toàn positive/negative bias và các hằng số chết (magic constants) trong prompt; thay thế danh sách trường tĩnh bằng tuyển chọn trường danh mục động (Dynamic Catalog Selection).  
**Nguồn tham chiếu:**
- `docs/specs/worldquant-brain-prompt-debiasing-and-english-standardization.md`
- `docs/decisions/README.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
**Assumption:**
- Các mô hình Foundation LLM tiên tiến nhất (Gemini 3.8 Flash High, Claude 3.5 Sonnet, GPT-4o) đạt tỷ lệ tuân thủ schema JSON và sinh biểu thức toán học FASTEXPR chuẩn xác nhất khi context thuần nhất tiếng Anh chuyên ngành.
- Tiếng Việt được bảo toàn làm ngôn ngữ tương tác người dùng (UI, PRD, Báo cáo kiểm toán, CLI docstrings).
**Câu hỏi mở:**
- Liệu có cần mở rộng cơ chế dynamic policy injection cho cả các chỉ số rủi ro bậc hai (Maximum Drawdown, Margin) trong tương lai hay không.
**Người/agent tạo:** Agent 2 (Prompt Auditor & Architecture Decision Author)  
**Change log:** 2026-09-07 — Khởi tạo quyết định kiến trúc chuẩn hóa ngôn ngữ tiếng Anh và khử thiên kiến toàn diện cho hệ thống prompt.

---

## 1. Bối cảnh & Vấn đề Thực tế

Trong đợt audit toàn diện hệ thống LLM Prompts của WorldQuant BRAIN, đã phát hiện 4 nhóm vấn đề kỹ thuật làm suy giảm nghiêm trọng chất lượng sinh Alpha và tính ổn định của hệ thống:
1. **Bilingual Mixing (Code-Switching):**
   Tại `src/brain_research/application/generation.py` (dòng 1186–1242 và 1352–1408), các thông điệp phản hồi kết quả mô phỏng (`_build_prior_feedback`) bị chèn các câu chỉ dẫn tiếng Việt (*"Biểu thức... bị vi phạm Turnover... Hãy đề xuất các phương án catalog-valid làm giảm turnover (làm mượt chuỗi thời gian)"*) đan xen trực tiếp giữa các nhãn tiếng Anh (*"Rejections"*, *"Status"*, *"Sharpe"*, *"Turnover"*). Điều này khiến tokenizer bị phân rã, gây hiện tượng hallucination ở trường `hypothesis` (sinh lẫn lộn tiếng Việt và tiếng Anh) và làm suy giảm khả năng tuân thủ schema JSON của mô hình `gemini-3.8-flash-high`.
2. **Positive Bias & Mandate cưỡng bức:**
   Tại `context_compiler.py` (dòng 578), prompt phát lệnh ép buộc: *"CROSS-DATASET & EXPLORATION MANDATE: Combine at least one alternative dataset field with a core economic driver..."*. Mệnh lệnh này bóp nghẹt tính sáng tạo của mô hình, ngăn cản việc khám phá các Alpha đơn danh mục mạnh (pure fundamental, pure price-volume). Đồng thời, prompt còn thiên vị một chiều phương pháp "làm mượt chuỗi thời gian" khi gặp Turnover cao.
3. **Negative Bias & Cấm đoán cảm tính:**
   Tại `generation.py` (dòng 1638), System Prompt áp đặt các quy tắc cấm cứng như: *- DO NOT use close-open as the SOLE primary signal* và *- DO NOT nest identical ranking or scaling operators more than 2 times*. Các câu cấm này mang tính phỏng đoán cá nhân (heuristics), không phản ánh bản chất toán học của sàn, trong khi hệ thống đã có tầng Static AST Validator và Evaluation Gate để thẩm định khách quan.
4. **Hardcode & Magic Constants:**
   Prompt chứa các ngưỡng số chết: `Sharpe < 1.25`, `Turnover > 0.70`, `Fitness < 1.0`. Điều này **mâu thuẫn trực tiếp** với tuyên bố trong System Prompt: *"do not assume fixed metric thresholds"*. Ngoài ra, mảng tĩnh 89 trường `CORE_PROMPT_FIELDS` làm mô hình bị neo vào một nhóm biến hẹp, bỏ qua danh mục hơn 4,500 trường dữ liệu WorldQuant thực tế.

---

## 2. Các Phương án Cân nhắc & Đánh đổi (Tradeoffs)

### Phương án 1: Giữ nguyên prompt song ngữ và bổ sung hướng dẫn ép ngôn ngữ
- *Ưu điểm:* Không cần sửa đổi các chuỗi template phản hồi.
- *Nhược điểm:* Thất bại về mặt bản chất; các mô hình LLM khi gặp prompt pha trộn ngôn ngữ (mixed-language prompts) sẽ luôn bị suy giảm xác suất tuân thủ schema, làm tăng độ trễ và tỷ lệ reject JSON.

### Phương án 2: Dịch toàn bộ hệ thống sang 100% tiếng Việt
- *Ưu điểm:* Thống nhất một ngôn ngữ duy nhất bằng tiếng Việt.
- *Nhược điểm:* Các thuật toán toán tử WorldQuant (`ts_decay_linear`, `group_neutralize`, `winsorize`), tên trường dữ liệu (`volume`, `ebitda`, `implied_volatility`) và tài liệu toán học định lượng gốc 100% là tiếng Anh. Dịch sang tiếng Việt làm mất ngữ nghĩa chuyên ngành, khiến LLM suy luận sai lệch về mặt tài chính định lượng.

### Phương án 3 (CHỌN): Tách bạch ranh giới ngôn ngữ (Language Boundary Separation)
- **100% English-only cho LLM Prompt & Inference Context:** Mọi trao đổi giữa Agent và LLM (System prompt, User prompt, Feedback, Reflection, Error remediation) phải bằng tiếng Anh định lượng chuẩn.
- **Tiếng Việt cho Human-Facing Surface:** Bảo lưu toàn bộ tiếng Việt cho tài liệu dự án (`docs/`), giao diện người dùng Web Dashboard (`ui/`), CLI output và audit log dành cho nhà nghiên cứu.
- **Dynamic Policy & Dynamic Catalog Selection:** Thay thế toàn bộ magic constants bằng thực thể `EvaluationPolicy` hiện hành và dùng cơ chế Semantic BM25 Retrieval động từ catalog.

---

## 3. Quyết định Kiến trúc Chốt (Architectural Decision)

1. **Chuẩn hóa 100% English-only Interface:**
   - Xóa bỏ toàn bộ các câu tiếng Việt tại `_build_prior_feedback` trong `generation.py`.
   - Viết lại toàn bộ bài học định lượng (`Remediation Directive`) bằng tiếng Anh học thuật súc tích, trung lập, phân tách rõ giữa triệu chứng vi phạm và hướng khắc phục cấu trúc.
2. **Khử Positive Bias:**
   - Sửa `CROSS-DATASET & EXPLORATION MANDATE` thành `CROSS-DATASET & EXPLORATION GUIDANCE`, khuyến khích mở cả single-domain lẫn cross-dataset signals.
   - Xóa bỏ gợi ý thiên lệch ép "làm mượt chuỗi thời gian" khi gặp High Turnover; thay bằng định hướng đa dạng (structural persistence, regime conditioning, long-window statistics).
3. **Khử Negative Bias:**
   - Xóa bỏ các lệnh cấm cảm tính `DO NOT use close-open` và `DO NOT nest identical ranking operators`.
   - Nâng ngưỡng cảnh báo bão hòa Theme từ `count >= 2` lên `count >= 5` và fail_rate >= 0.80 để không triệt tiêu sớm không gian nghiên cứu.
   - Xóa bỏ câu trùng lặp dài 241 ký tự tại dòng 1648 của System Prompt.
4. **Dynamic Policy Injection:**
   - Mọi ngưỡng số (`0.70`, `0.01`, `1.25`, `1.0`) trong prompt feedback được thay thế 100% bằng việc đọc thuộc tính từ đối tượng `EvaluationPolicy` được tiêm vào (`policy.max_turnover`, `policy.min_turnover`, `policy.min_sharpe`, `policy.min_fitness`).
5. **Dynamic Catalog Selection:**
   - Xóa bỏ hoàn toàn mảng tĩnh `CORE_PROMPT_FIELDS` (89 fields).
   - Chuẩn hóa việc chọn trường vào prompt qua thuật toán `retrieve_semantic_fields` (BM25 Semantic Similarity + Group Tiering + Stratified Category Sampling) từ `BrainCatalog` đang nạp.

---

## 4. Tác động Kiến trúc & Hệ thống (Architectural Impact)

- **Độ tin cậy LLM (Model Reliability):** Triệt tiêu hiện tượng code-switching giúp `gemini-3.8-flash-high` tuân thủ schema JSON đạt độ chính xác gần như tuyệt đối, loại bỏ lỗi sinh lẫn lộn tiếng Việt trong trường hypothesis.
- **Tính tổng quát của Chính sách (Policy Agnosticism):** Hệ thống có thể chuyển đổi linh hoạt giữa các bộ policy khắt khe khác nhau (ví dụ: Level SILVER Sharpe >= 1.25 vs Level GOLD Sharpe >= 1.50) mà không lo prompt phát ra thông điệp sai lệch.
- **Không gian Khám phá Mở (Unconstrained Search Space):** Việc bỏ cấm cảm tính và bỏ mandate ép buộc giúp không gian tìm kiếm Alpha của agent mở rộng hơn, cho phép khai phá những nhân tố giá/khối lượng hoặc cơ bản tinh vi mà trước đây bị prompt ngăn chặn.

---

## 5. Kế hoạch Kiểm chứng & Tiêu chí Nghiệm thu

- Chạy kiểm thử unit test cho context compiler và generation prompt builder: `pytest tests/unit/test_generation.py tests/unit/test_context_compiler.py`.
- Kiểm tra chuỗi prompt sinh ra: Không chứa ký tự Unicode tiếng Việt (`re.search(r'[àáạảã...]', prompt) is None`).
- Xác nhận không còn chuỗi lặp dòng 1642-1648 trong System Prompt.
- Xác nhận các giá trị policy tùy biến được phản ánh chính xác trong feedback text.
