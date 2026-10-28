# Quy tắc Thiết kế Prompt LLM: Chuẩn hóa Tiếng Anh, Khử Thiên kiến Sample Alpha và Tự do Sáng tạo

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-28  
**Mục tiêu:** Thiết lập quy chuẩn bất biến cho toàn bộ luồng prompt LLM trong dự án WorldQuant BRAIN: 100% prompt phải được viết bằng tiếng Anh kỹ thuật định lượng chuẩn; tuyệt đối không bias / hardcode các sample alpha hoặc công thức mẫu vào prompt; giữ prompt ở mức generic để mô hình tự do sáng tạo và khai phá không gian alpha mới.  
**Nguồn tham chiếu:**
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `CLAUDE.md`
- `docs/decisions/29-prompt-debiasing-and-english-standardization.md`
**Assumption:**
- Model chạy qua gateway OpenAI-compatible (`LLM_MODEL_NAME`, mặc định `gemini-3.8-flash-high`; xem `docs/ops/worldquant-brain-runtime.md`). Mọi model đều tuân thủ JSON schema và sinh FASTEXPR ổn định hơn khi context thuần tiếng Anh chuyên ngành; rule này không phụ thuộc model cụ thể.
- Tiếng Việt được bảo lưu cho bề mặt giao tiếp với con người (tài liệu trong `docs/`, CLI log cho developer/researcher). UI Dashboard (`ui/`) đã deprecated.
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Codex  
**Change log:**
- 2026-09-08 — Khởi tạo tài liệu quy tắc chuẩn hóa prompt LLM, cấm hardcode sample alpha và bảo đảm tính generic sáng tạo.
- 2026-10-28 — Bỏ danh sách model lỗi thời; bổ sung quy tắc ánh xạ intent → field do LLM sở hữu (ADR-220).

---

## 1. Nguyên tắc 1: 100% Thuần nhất Tiếng Anh Kỹ thuật Định lượng (Pure Standard English)

Mọi trao đổi giữa hệ thống và LLM **bắt buộc phải sử dụng 100% tiếng Anh chuẩn kỹ thuật định lượng** (Standard Technical English). Tuyệt đối không để xảy ra hiện tượng song ngữ hoặc chèn tiếng Việt vào prompt (Code-Switching).

### Phạm vi áp dụng 100% tiếng Anh:
- **System Prompts**: Tất cả các định nghĩa vai trò, ràng buộc cú pháp FASTEXPR, hướng dẫn tạo alpha và quy tắc hệ thống.
- **User Prompts**: Tất cả dữ liệu ngữ cảnh, giả thuyết nghiên cứu (hypotheses), diễn giải chủ đề đầu tư (investment theme descriptions / rationales), dữ liệu catalog, bằng chứng học thuật.
- **Context Compiler & Dynamic Assembly**: Toàn bộ chuỗi định dạng trường dữ liệu, toán tử, thứ tự ưu tiên (objective hierarchy) và gợi ý khám phá (dynamic exploration guidance).
- **Remediation & Reflection Prompts**: Các thông điệp phản hồi kết quả mô phỏng thất bại, chỉ thị khắc phục (Remediation Directives), gợi ý điều chỉnh tham số hoặc tái cấu trúc logic.
- **Diagnostic Cues & Explanations**: Mọi mô tả chẩn đoán lỗi mô phỏng (quantitative cues, observed metrics vs thresholds, trade-off analysis).
- **Assistant Pre-fills & Few-Shot (nếu có)**: Toàn bộ nội dung mẫu.

### Ranh giới ngôn ngữ (Language Boundary Separation):
- **LLM Context Space:** 100% English only. Không chứa ký tự Unicode tiếng Việt trong bất kỳ biến nào được đưa vào chuỗi prompt gửi tới LLM.
- **Human Surface:** Tiếng Việt được sử dụng cho tài liệu thiết kế (`docs/`), giao diện người dùng Web Dashboard (`ui/`), CLI output dành cho con người và báo cáo kiểm toán.

---

## 2. Nguyên tắc 2: Tuyệt đối Không Bias / Hardcode Sample Alpha vào Prompt

Hệ thống phải loại bỏ hoàn toàn các dạng "mớm bài" (prompt priming), công thức mẫu (sample alphas), hoặc các khuôn mẫu toán học định sẵn trong prompt.

### Các hành vi vi phạm nghiêm trọng:
1. **Hardcode Sample Alpha Expressions:**
   - Cấm đưa các biểu thức alpha mẫu cụ thể vào prompt (ví dụ: `rank(ts_decay_linear(volume / ts_mean(volume, 20), 5))`, `rank(volume)`, `rank(cap)`, `add(abs(x), 0.001)`).
   - Cấm gợi ý các công thức toán tử kết hợp làm ví dụ trong prompt vì LLM sẽ sao chép hoặc biến thể cục bộ quanh các mẫu này thay vì tự sáng tạo.
2. **Inject Trực tiếp Formula Patterns từ bài báo:**
   - Cấm trích xuất các công thức thô (`formula_patterns`) từ bài báo hoặc nguồn bên ngoài để nhồi vào prompt dưới dạng *"Formula patterns extracted from cited sources: ..."*.
   - Cấm gán điểm ưu tiên (priority bonus) hay cộng dồn `formula_patterns` vào danh sách candidate biểu thức. Chỉ trích xuất cơ chế kinh tế (economic mechanism, anomaly, direction, horizon) để LLM tự chuyển hóa thành biểu thức.
3. **Chỉ định Phương thức Khắc phục Cưỡng bức (Prescriptive Remediation):**
   - Cấm phát lệnh chỉ định toán tử hoặc công thức sửa lỗi cụ thể khi mô phỏng thất bại (ví dụ: cấm *"Apply ts_decay_linear or group_rank to reduce churn"* hoặc *"Incorporate group neutralization to balance portfolio exposure"*).
   - Thay vào đó: Chỉ báo cáo chỉ số định lượng quan sát được so với ngưỡng chính sách, phân tích đánh đổi toán học tổng quát (trade-offs), và để LLM tự quyết định cấu trúc biểu thức phù hợp với giả thuyết.

---

## 3. Nguyên tắc 3: Giữ Prompt Generic để LLM Tự do Sáng tạo và Khai phá

Mục tiêu cốt lõi của hệ thống sinh Alpha tự động là **khai phá không gian alpha mới** (Novel Alpha Discovery) chưa từng xuất hiện. Do đó, prompt phải mang tính generic tối đa:

1. **Cung cấp Thành phần Nền tảng (Foundational Primitives):**
   - **Cú pháp toán học & Ngữ pháp FASTEXPR**: Định dạng hàm, số lượng đối số (arity bounds), quy tắc đơn vị (Unit constraints như `densify` nhận Group).
   - **Catalog Fields & Operators**: Danh mục toán tử hợp lệ từ sàn WorldQuant và danh mục trường dữ liệu được truy xuất động kèm metadata (category, description, data type, unit).
   - **Ràng buộc Chính sách Động (Policy Constraints)**: Các tiêu chí sàn yêu cầu (Sharpe, Turnover, Fitness, Sub-universe Sharpe, Max Weight...).
   - **Cơ chế Kinh tế Định tính (Economic Mechanism & Anomaly Intuition)**: Giả thuyết cốt lõi về bản chất thị trường (bất cân xứng thông tin, trôi dạt lợi nhuận sau công bố, phản ứng thái quá, động lượng tổ chức...).
2. **Không Ràng buộc Cấu trúc (Structure-Agnostic):**
   - Không ép buộc LLM phải tuân theo bất kỳ mô thức (archetype) định sẵn nào (không bắt buộc kết hợp cross-dataset, không cấm các biểu thức thuần fundamental hay thuần price-volume nếu có cơ sở kinh tế).
   - Cho phép mô hình tự do kết hợp các phép biến đổi phi tuyến, mô hình hồi quy, điều kiện lọc theo chế độ thị trường (regime conditioning), hoặc biến đổi thống kê bậc cao.
3. **Khuyến khích Đa dạng Toán học trong Batch (Intra-Batch Diversity):**
   - Hướng dẫn LLM sinh các ứng viên trong cùng một batch với các cấu trúc toán học và góc nhìn kinh tế trực giao (orthogonal) nhau, tránh tạo ra các phiên bản chỉ thay đổi số lookback của cùng một công thức.

---

## 4. Nguyên tắc 4: Tiêm Động Chính sách & Danh mục (Dynamic Policy & Dynamic Catalog Injection)

Để giữ prompt luôn generic và tương thích với mọi môi trường vận hành:

1. **Không Hardcode Hằng số Chết (Zero Magic Numbers in Prompts):**
   - Tất cả các ngưỡng định lượng (`max_turnover`, `min_turnover`, `min_sharpe`, `min_fitness`, `sub_universe_sharpe`, `max_weight`...) phải được đọc trực tiếp từ thực thể `EvaluationPolicy` hoặc cấu hình vận hành đang kích hoạt.
   - Tuyệt đối không viết cứng các con số như `0.70`, `0.01`, `1.25`, `1.00`, `0.37`, `0.10` vào chuỗi prompt hay docstrings hướng dẫn LLM.
2. **Truy xuất Danh mục Động (Dynamic Catalog Retrieval):**
   - Cấm sử dụng các danh sách trường tĩnh đóng khung (như mảng tĩnh `CORE_PROMPT_FIELDS`).
   - Toàn bộ trường dữ liệu đưa vào prompt phải thông qua bộ chọn lọc ngữ nghĩa động (Semantic Hybrid Retrieval / Hierarchical Filtering) từ `BrainCatalog` theo giả thuyết và chủ đề đang nghiên cứu.
   - Cấm bảng từ vựng viết cứng intent → field, intent → từ đồng nghĩa hoặc topic → intent mồi. Ánh xạ intent → field do LLM quyết định (`llm_contracts/intent_grounding/`, ADR-220); mã chỉ kiểm chứng tên field có trong shortlist catalog.

---

## 5. Danh mục Kiểm tra Tuân thủ (Checklist Nghiệm thu Prompt)

Trước khi merge bất kỳ thay đổi nào liên quan đến prompt hoặc context:

- [ ] **English Purity:** Toàn bộ chuỗi prompt (System, User, Feedback, Rationale) không chứa bất kỳ ký tự tiếng Việt hoặc ngoại ngữ nào khác ngoài tiếng Anh kỹ thuật.
- [ ] **No Sample Alphas:** Không có bất kỳ biểu thức alpha mẫu, cụm toán tử mẫu (`rank(volume)`, `add(abs(x), 0.001)`...) nào trong prompt.
- [ ] **No Raw Paper Formulas:** Không có `formula_patterns` thô từ bài báo được chèn vào prompt; không có logic cộng điểm thiên vị cho biểu thức sao chép bài báo.
- [ ] **Generic & Unbiased:** Hướng dẫn khám phá mang tính mở, không ép buộc archetype hay cấm đoán cảm tính.
- [ ] **Dynamic Thresholds:** Các ngưỡng so sánh trong phản hồi chẩn đoán được tiêm động từ `policy`.
- [ ] **Dynamic Fields:** Không dùng danh sách trường tĩnh; trường được chọn lọc theo catalog thực tế.
