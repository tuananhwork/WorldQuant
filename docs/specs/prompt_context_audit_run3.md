# Đặc tả Kiểm toán Luồng Prompt và Context (Audit Specification - Iteration 3)

**Trạng thái:** ACTIVE / TECHNICAL_SPECIFICATION  
**Ngày cập nhật:** 2026-09-17  
**Mục tiêu:** Đặc tả kỹ thuật kiểm toán các giao diện prompt, hợp đồng dữ liệu ngữ cảnh (context contracts), ranh giới ngôn ngữ và các điểm đứt gãy trong chuỗi `research → hypothesis → generation → evaluation → reflection` dựa trên dữ liệu thực tế từ lượt chạy `run-ccd67f62-248d-468b-89cc-bde1d36f557f` (Trace ID: `4f8f714dbce57a53a3f1a2a5d78bee7a`).  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- Trace Dump: `.local/trace_iter3_4f8f714d.json`
- Database: `.local/brain-research.db`
- Báo cáo kiểm toán: `docs/reports/iter3_audit_report.md`

**Phạm vi (Scope):**
- Kiểm toán 100% các cuộc gọi LLM trong trace `4f8f714dbce57a53a3f1a2a5d78bee7a` (17 GENERATION nodes).
- Phân tích hợp đồng dữ liệu giữa các module: `hypothesis_formulation.py`, `generation.py`, `analysis.py`, `hypothesis_planning.py`.
- Thiết lập các tiêu chuẩn nghiệm thu (Acceptance Criteria) cho việc sửa đổi prompt/context ở các phiên bản tiếp theo.

**Assumption:**
- Các quy định tại `LLM_PROMPT_RULES.md` là bất biến (Immutable Policy).
- Không thực hiện sửa đổi source code trong đợt kiểm toán này.

**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Prime Audit Agent  
**Change log:** 2026-09-17 — Khởi tạo văn bản đặc tả kiểm toán chi tiết cho lượt chạy Iteration 3.

---

## 1. Kiến trúc Luồng Context và Danh mục các Node LLM

Trong lượt chạy `run-ccd67f62-248d-468b-89cc-bde1d36f557f`, hệ thống thực thi chuỗi LangGraph qua 17 cuộc gọi LLM thuộc 3 loại Node chính:

```
[ Research Agent ] 
       │ (Research Packet & Papers)
       ▼
[ Hypothesis Formulation Node (llm:HypothesisFormulation) ]  <─── (2 calls)
       │ (Research Hypothesis & Intents)
       ▼
[ Expression Generation Node (llm:GeneratedAlphaBatch) ]    <─── (4 calls)
       │ (FASTEXPR Alpha Candidates)
       ▼
[ WQ Browser Simulation & Evaluation ]
       │ (Metrics & Diagnostics)
       ▼
[ Synthesis & Reflection Node (llm:SynthesisReflection) ]   <─── (11 calls)
       │ (Next Actions & Findings)
       └───────(Feedback Loop to Next Iteration)───────►
```

---

## 2. Phân tích Chi tiết Hợp đồng Context tại TỪNG Node

### 2.1 Node Giả thuyết (`llm:HypothesisFormulation`)

- **Số lượt gọi trong Trace:** 2 lượt (Gen 0 - Span `646c407bbcd9783f`, Gen 8 - Span `fbdb1253fb591765`).
- **Input Contract:**
  - System Prompt: Định nghĩa vai trò nhà nghiên cứu định lượng, danh mục Intent cho phép, các ranh giới domain cấm (13F, Macro, Borrow Fee).
  - User Prompt: Vũ trụ mục tiêu (TOP500 / TOP3000), danh sách bài báo nghiên cứu ngoài (arXiv, NBER, FRED, Quantpedia), chủ đề nghiên cứu (Theme), lịch sử nghiên cứu quá khứ.
- **Output Contract:** JSON Schema `HypothesisFormulation` với các trường: `title`, `statement`, `rationale`, `mechanism`, `target_proxies`, `expected_direction`, `holding_horizon_days`, `target_intents`, `target_categories`, `target_field_keywords`.
- **Kiểm toán Chi tiết theo 8 tiêu chí:**
  1. *Conflict/Instruction chồng chéo:* System Prompt ở Gen 0 đưa ra danh sách `CATALOG-BACKED CONCEPTUAL INTENTS` không chứa `analyst_estimates`, mâu thuẫn với User Prompt yêu cầu theme `ANALYST_SENTIMENT`.
  2. *Độ đủ/đúng của Context:* Nạp các bài báo ngoài ngành (OSHA, trợ cấp tàn tật SSI, mua nhà lũ lụt) gây loãng ngữ cảnh.
  3. *Truyền nhận Context:* Giả thuyết sinh ra ở Gen 0 và Gen 8 đều có chất lượng cấu trúc tốt, phản ánh đúng cơ chế kinh tế từ bài báo arXiv.
  4. *Context bị mất/overwrite:* Không phát hiện mất mát thông tin nghiêm trọng tại node này.
  5. *Thông tin dư thừa / Context rot:* Rác dữ liệu từ tin tức NBER và Quantpedia blog chiếm tới 40% dung lượng User Prompt.
  6. *Bias/Constraint:* Cấm đoán đúng các miền unsupported (13F, Macro), tuân thủ ranh giới domain.
  7. *Lặp lại kiến thức cũ:* Gen 8 sinh ra Giả thuyết mới ("Media Attention Friction") khác biệt với Gen 0 ("Asymmetric Sentiment Saturation"), thể hiện khả năng sáng tạo tốt ở cấp độ Giả thuyết.
  8. *Ảnh hưởng Downstream:* **Đứt gãy tại khâu chuyển tiếp:** Các Intent sắc bén mà Giả thuyết sinh ra (`sentiment_score`, `volume`, `returns`, `analyst_estimates`) khi chuyển sang Catalog Intent Resolver bị xén bớt chỉ còn 2 trường.

### 2.2 Node Sinh Biểu thức Alpha (`llm:GeneratedAlphaBatch`)

- **Số lượt gọi trong Trace:** 4 lượt (Gen 1, Gen 5, Gen 9, Gen 13).
- **Input Contract:**
  - System Prompt: Quy tắc cú pháp FASTEXPR, hướng dẫn turnover/smoothing, quy tắc decorrelation, ràng buộc chuẩn hóa tỷ lệ.
  - User Prompt: Giả thuyết nghiên cứu, danh sách `Allowed fields`, `Allowed operators`, `IMMUTABLE OPPORTUNITY ALLOCATION CONTRACT`, `SEMANTIC INTENT CONTRACT`, phản hồi mô phỏng quá khứ (`Prior Simulation Telemetry`), các mẫu tự tương quan cao (`Known High Self-Correlation Directives`), và danh sách mẫu alpha thành công (`HIGH-PERFORMING SIGNAL LINEAGE TOPOLOGY`).
- **Output Contract:** JSON Schema `GeneratedAlphaBatch` (`hypothesis`, `expressions`, `rationale`).
- **Kiểm toán Chi tiết theo 8 tiêu chí:**
  1. *Conflict/Instruction chồng chéo:* Mâu thuẫn trực tiếp về việc có nên bắt buộc dùng Time-series Smoothing hay không (System Prompt). Mâu thuẫn giữa danh sách 11 trường trong Allocation Contract và 2 trường trong `Allowed fields`.
  2. *Độ đủ/đúng của Context:* Thiếu trường phân loại nhóm (`subindustry`) trong `Allowed fields` mặc dù prompt yêu cầu trung hòa nhóm.
  3. *Truyền nhận Context:* **Thất bại nặng nề:** Do `Allowed fields` chỉ có 2 trường, LLM bị cưỡng bức sinh đi sinh lại 4 batch công thức xoay quanh `sales_estimate_count_2` và `snt_buzz_ret`. Ở Gen 5, LLM chép lại nguyên văn câu Giả thuyết của Gen 1.
  4. *Context bị truyền sai/nhiễm bẩn:* Nhầm lẫn nạp công thức FAILED ở lượt chạy trước (`scale(ts_covariance(...))`, Sharpe = -0.23) vào danh sách `HIGH-PERFORMING SIGNAL LINEAGE TOPOLOGY`.
  5. *Context rot:* Prompt dài >14,000 ký tự, chứa hàng chục chuỗi feedback bị cắt vụn do truncate.
  6. *Bias/Constraint:* **Vi phạm nghiêm trọng Quy tắc 2 (`LLM_PROMPT_RULES.md`):** Nhồi nhét 8 công thức alpha mẫu cụ thể vào prompt. Feedback mô phỏng chỉ định cưỡng bức toán tử `group_neutralize` và nhóm `subindustry`.
  7. *Lặp lại biểu thức cũ:* 100% công thức sinh ra ở cả 4 batch chỉ là các hoán vị toán học đơn giản của 2 trường dữ liệu cũ.
  8. *Ảnh hưởng Downstream:* Biểu thức sinh ra đi vào mô phỏng thật trên WorldQuant API, 100% bị từ chối do nhiễu tín hiệu sentiment và thiếu tính đa dạng.

### 2.3 Node Phản hồi & Rút Kinh nghiệm (`llm:SynthesisReflection`)

- **Số lượt gọi trong Trace:** 11 lượt gọi (mỗi khi có thử nghiệm mô phỏng hoàn tất).
- **Input Contract:**
  - System Prompt: Quy định vai trò chuyên gia phân tích định lượng, yêu cầu phản hồi lý do thành công/thất bại dựa trên bằng chứng chỉ số (Sharpe, Fitness, Turnover, Diagnostic Report).
  - User Prompt: Giả thuyết, danh sách thử nghiệm, chỉ số quan sát được, các lỗi chẩn đoán định lượng (`NOISY_SUBTERM`, `UNSMOOTHED_HIGH_NOISE_SIGNAL`).
- **Output Contract:** JSON Schema với các trường: `conclusion`, `confidence`, `evidence_summary`, `tags`, `next_actions`.
- **Kiểm toán Chi tiết theo 8 tiêu chí:**
  1. *Conflict/Instruction chồng chéo:* Không phát hiện mâu thuẫn trong prompt của Node này.
  2. *Độ đủ/đúng của Context:* Nhận đầy đủ chỉ số PnL, Sharpe, Fitness, Turnover và kết quả chẩn đoán từ `AlphaDiagnosticEngine`.
  3. *Truyền nhận Context:* Sinh ra các phân tích định lượng chính xác (`conclusion` và `next_actions` rõ ràng, chỉ ra đúng nguyên nhân nhiễu tín hiệu).
  4. *Context bị mất/overwrite:* Không bị mất thông tin.
  5. *Context rot:* Ngắn gọn, súc tích (User prompt ~2,000-3,000 chars), mật độ thông tin cao.
  6. *Bias/Constraint:* Không bị bias, đánh giá khách quan dựa trên metric.
  7. *Lặp lại kiến thức cũ:* Đưa ra các khuyến nghị hành động mới (`next_actions`) mang tính xây dựng.
  8. *Ảnh hưởng Downstream:* **Khuyến nghị bị bỏ rơi:** Mặc dù `next_actions` của Node này yêu cầu dừng sử dụng dữ liệu tin tức, các node phía sau (Planner & Catalog Resolver) không tiếp thu khuyến nghị này để thay đổi danh mục trường.

---

## 3. Tiêu chuẩn Nghiệm thu Kỹ thuật cho Refactoring Luồng Prompt (Acceptance Criteria)

Để khắc phục toàn bộ các lỗi đã phát hiện trong lượt kiểm toán này, phiên bản nâng cấp của hệ thống phải đạt các tiêu chí sau:

1. **Tuân thủ 100% `LLM_PROMPT_RULES.md`:**
   - [ ] Tuyệt đối không còn bất kỳ công thức alpha mẫu cụ thể nào trong `HIGH-PERFORMING SIGNAL LINEAGE TOPOLOGY` hay System Prompt.
   - [ ] Phản hồi chẩn đoán lỗi (Remediation Feedback) không chứa các câu lệnh chỉ định cưỡng bức toán tử (`group_neutralize`, `subindustry`).
   - [ ] Toàn bộ chuỗi prompt gửi tới LLM là 100% tiếng Anh kỹ thuật định lượng chuẩn.
2. **Khắc phục Đứt gãy Luồng Context & Bẫy 2 Trường:**
   - [ ] Catalog Field Retriever phải cấp tối thiểu từ 5-10 trường thuộc ít nhất 3 category khác nhau (`PRICE_VOLUME`, `FUNDAMENTAL`, `ANALYST`, `NEWS`) cho mỗi prompt sinh alpha.
   - [ ] Tự động đưa các thuộc tính phân loại nhóm (`subindustry`, `industry`, `sector`) vào `Allowed fields` khi catalog kích hoạt các toán tử Group.
3. **Cơ chế Xoay trục theo Phản hồi (Feedback-Driven Dynamic Pivot):**
   - [ ] Thêm cơ chế Blacklist Field Pair khi Node `SynthesisReflection` kết luận một nhóm trường bị lỗi `NOISY_SUBTERM`. Planner Agent phải tự động loại bỏ cặp trường đó ở iteration kế tiếp.
4. **Làm sạch Context & Chống Prompt Saturation:**
   - [ ] Thêm Semantic Relevance Filter loại bỏ 100% các bài báo không thuộc lĩnh vực tài chính chứng khoán (như NBER y tế, lao động, lũ lụt).
   - [ ] Nén các mẫu tự tương quan (Correlation Feedback) thành motif toán học tổng quát thay vì nối chuỗi string thô dài hàng ngàn ký tự.
   - [ ] Lọc strictly danh sách Lineage Topology, chỉ nạp các công thức có `passed == True` và `Sharpe >= 1.25`.
