# Đặc tả Kỹ thuật: Luồng Chuyển đổi Ngữ cảnh Prompt LLM và Quy chuẩn Kiểm toán Run 4

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-17  
**Mục tiêu:** Xây dựng đặc tả kỹ thuật chi tiết về cấu trúc prompt, luồng ngữ cảnh (context flow), hợp đồng dữ liệu giữa các node LLM, và phương án khắc phục các điểm đứt gãy ngữ cảnh dựa trên kết quả kiểm toán Trace `ef9594db77847eae277b06ae9d321bf1` (Run `run-2ec54c28-7091-45f7-a160-cb85509a8a95`).  
**Nguồn tham chiếu:**  
- `docs/reports/iter4_audit_report.md`  
- `docs/dev_rules/LLM_PROMPT_RULES.md`  
- `docs/dev_rules/AI_DOCUMENT_RULES.md`  
- `docs/dev_rules/CLAUDE.md`  
**Phạm vi (Scope):** Tất cả các node có gọi LLM trong graph nghiên cứu alpha (`hypothesis_agent`, `expression_agent`, `analyze`), bộ biên dịch ngữ cảnh (`context_compiler.py`, `generation.py`), bộ ánh xạ intent (`pipeline_contracts.py`), và bộ ghi nhận phản hồi (`hypothesis_contract.py`).  
**Contract / Acceptance Criteria:**  
1. 100% prompt gửi tới LLM tuân thủ tiêu chuẩn Tiếng Anh kỹ thuật định lượng (English Purity).  
2. Không còn biểu thức mẫu hardcode (Sample Alphas) hoặc chỉ thị khắc phục cưỡng bức (Prescriptive Remediation) trong bất kỳ prompt nào.  
3. Bộ lọc `Allowed fields` phải bảo toàn được các trường dữ liệu catalog khớp với từ khóa của giả thuyết (`target_keywords`).  
4. Node `analyze` (`llm:SynthesisReflection`) bắt buộc phải nhận được công thức FASTEXPR thực tế và danh sách trường dữ liệu thực tế đã mô phỏng.  
5. Giảm kích thước prompt của Expression Agent xuống < 8,000 chars bằng cách loại bỏ nhiễu tích tụ.  
**Assumption:** Tất cả mô hình LLM (`gemini-3.8-flash-high`) đạt hiệu suất tối ưu khi prompt thuần tiếng Anh, dữ liệu trường chính xác và không bị giới hạn bởi các bẫy logic cứng.  
**Câu hỏi mở:** Có nên mở rộng danh mục intent tĩnh sang bộ truy xuất ngữ nghĩa tự động (Semantic Retrieval) cho toàn bộ 100+ trường catalog hay không.  
**Người/agent tạo:** Context Audit Subagent (Codex)  
**Change log:** 2026-09-17 — Khởi tạo đặc tả kỹ thuật kiểm toán và cải tiến luồng ngữ cảnh prompt cho Run 4.

---

## 1. Kiến trúc Luồng Ngữ cảnh Thực tế (Observed) vs Kỳ vọng (Target)

### 1.1 Sơ đồ Luồng Ngữ cảnh Thực tế (Bị Đứt Gãy trong Run 4)

```
[ Research Agent ] (Lấy bài báo arXiv, tin tức)
       │
       ▼ (Chuyển claims tiếng Anh)
[ Hypothesis Agent ] ──► Tự sinh Giả thuyết: "Target Price Revision & Broker Dispersion"
       │                 Intents: target_price_revision_velocity, broker_dispersion
       ▼
[ FieldIntentMapper & Contract Gate ] ──► BẮT BẤY: Ép intents thành 2 trường cố định:
       │                                  - sales_estimate_count_2 (Analyst)
       │                                  - snt_buzz_bfl / snt_buzz_ret (Social Media)
       ▼ (Cắt bỏ trường Target Price trong catalog)
[ Expression Agent ] ──► Cưỡng chế prompt: Allowed fields CHỈ CÓ 2 trường trên.
       │                 LLM buộc phải SỬA GIẢ THUYẾT THÀNH: "Analyst coverage stability..."
       │                 Sinh công thức: eps_number * snt_buzz_ret
       ▼
[ Simulation & Evaluation ] ──► Mô phỏng thất bại (Sharpe = 0.06 - 0.52, Turnover = 0.76)
       │
       ▼ (Gửi metrics thất bại + Giả thuyết GỐC)
[ Analyze Node (Reflection) ] ──► Đánh giá MÙ: Kết luận "Target Price Revision thất bại"
       │                           (Dù chưa từng mô phỏng Target Price!)
       ▼
[ Memory / Database ] ──► Ghi kết luận sai vào DB -> Khóa dải nghiên cứu Target Price!
```

### 1.2 Sơ đồ Luồng Ngữ cảnh Kỳ vọng (Target Architecture)

```
[ Research Agent ] 
       │
       ▼
[ Hypothesis Agent ] ──► Giả thuyết: "Target Price Revision & Broker Dispersion"
       │                 Keywords: target_price, revision_velocity, dispersion, broker
       ▼
[ Catalog Semantic Resolver ] ──► Truy xuất TOÀN BỘ trường catalog khớp keywords:
       │                          - target_price, target_price_mean
       │                          - sales_estimate_dispersion, anl4_fs_detail_estimates...
       ▼
[ Expression Agent ] ──► Prompt Generic: Allowed fields chứa ĐẦY ĐỦ các trường trên.
       │                 Không ép buộc Intent Contract duy nhất.
       │                 LLM tự do sáng tạo công thức kết hợp Target Price + Dispersion.
       │                 Giữ nguyên Giả thuyết gốc.
       ▼
[ Simulation & Evaluation ] ──► Mô phỏng công thức Target Price thực sự.
       │
       ▼ (Gửi metrics + BIỂU THỨC THỰC TẾ + TRƯỜNG THỰC TẾ)
[ Analyze Node (Reflection) ] ──► Đánh giá CHÍNH XÁC công thức và trường dữ liệu đã chạy.
       │
       ▼
[ Memory / Database ] ──► Ghi nhận bài học chuẩn xác vào DB.
```

---

## 2. Chi tiết 16 Thế hệ LLM (Generations) trong Trace `ef9594db`

Dưới đây là bảng đặc tả chi tiết 16 lượt gọi LLM trong lượt chạy vừa qua, ghi nhận vai trò, mô hình, mục tiêu và đứt gãy ngữ cảnh tại từng điểm:

| STT | Timestamp | Node Name | Model | Input Length | Key Content / Mapped Fields | Đứt gãy Ngữ cảnh / Phản mẫu (Anti-Pattern) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | 01:55:08 | `llm:HypothesisFormulation` | `gemini-3.8-flash-high` | System: 3,306<br>User: 9,965 | Theme: `ANALYST_SENTIMENT`<br>Title: *Analyst Target Price Revision Velocity and Dispersion Duality* | Trích dẫn claim arXiv nhưng sinh giả thuyết dựa hoàn toàn vào từ khóa theme. |
| **2** | 01:55:30 | `llm:GeneratedAlphaBatch` | `gemini-3.8-flash-high` | System: 6,480<br>User: 12,149 | Allowed fields: `sales_estimate_count_2`, `snt_buzz_bfl`<br>Output hypothesis bị ghi đè. | Ép 2 trường không khớp giả thuyết; LLM bị buộc phải sửa giả thuyết trong output JSON. |
| **3** | 01:57:08 | `llm:SynthesisReflection` | `gemini-3.8-flash-high` | System: 678<br>User: 2,001 | Evaluated: candidate-8a8a586c (Sharpe 0.06)<br>Hypothesis: Target Price & Dispersion | Reflection đánh giá sai lệch: phán xét Giả thuyết Target Price dựa trên biểu thức `eps_count - snt_buzz`. |
| **4** | 01:58:57 | `llm:SynthesisReflection` | `gemini-3.8-flash-high` | System: 678<br>User: 2,765 | Summary 3 experiments failed.<br>Peak Sharpe: 0.06 | Tích tụ kết luận sai lệch vào memory suy ngẫm. |
| **5** | 01:59:05 | `llm:HypothesisFormulation` | `gemini-3.8-flash-high` | System: 3,308<br>User: 4,463 | Theme: `ANALYST_SENTIMENT`<br>Title: *Analyst Target Price Consensus Convergence* | Lặp lại 90% ý tưởng của Gen 1 do prompt trói chặt vào các từ khóa cũ. |
| **6** | 01:59:16 | `llm:GeneratedAlphaBatch` | `gemini-3.8-flash-high` | System: 6,508<br>User: 14,588 | Allowed fields: `anl4_fs_detail_estimates...eps_number`, `snt_buzz_ret` | Tiếp tục ép 2 trường đếm EPS và return sentiment; lặp lại motif công thức nhân thô. |
| **7** | 02:01:08 | `llm:SynthesisReflection` | `gemini-3.8-flash-high` | System: 678<br>User: 2,101 | Evaluated: exp-a1d93764 (Sharpe 0.60, Fitness 0.17) | Ghi nhận Sharpe 0.60 nhưng gán lỗi do "compound subterms" của Target Price (dù biểu thức không có Target Price). |
| **8** | 02:02:47 | `llm:SynthesisReflection` | `gemini-3.8-flash-high` | System: 678<br>User: 2,773 | Summary 3 experiments failed. | Khóa dải nghiên cứu multi-component sentiment. |
| **9** | 02:02:56 | `llm:SynthesisReflection` | `gemini-3.8-flash-high` | System: 678<br>User: 3,059 | Summary 5 experiments failed. | Đẩy dữ liệu sai vào `research_findings`. |
| **10** | 02:03:11 | `llm:GeneratedAlphaBatch` | `gemini-3.8-flash-high` | System: 6,508<br>User: 14,124 | Allowed fields: `eps_number`, `snt_buzz_ret` | Prompt bắt đầu phình to với các remediation directives chỉ định ép buộc. |
| **11** | 02:05:10 | `llm:SynthesisReflection` | `gemini-3.8-flash-high` | System: 678<br>User: 2,290 | Evaluated candidate (Sharpe 0.14) | Phản hồi suy ngẫm bị trùng lặp. |
| **12** | 02:07:08 | `llm:SynthesisReflection` | `gemini-3.8-flash-high` | System: 678<br>User: 3,172 | Summary 3 variations failed. | Ghi nhận lỗi "timing mismatches between data series". |
| **13** | 02:08:42 | `llm:SynthesisReflection` | `gemini-3.8-flash-high` | System: 678<br>User: 3,498 | Summary 5 variations failed. | Phán xét "Discontinue multi-source composite interaction alphas". |
| **14** | 02:08:57 | `llm:GeneratedAlphaBatch` | `gemini-3.8-flash-high` | System: 6,508<br>User: 18,309 | Allowed fields: `eps_number`, `snt_buzz_ret`<br>15+ remediation lines, 8 exemplars | Context Rot cực đỉnh: Prompt chứa 18,309 chars, đầy lỗi AST mutation thô (`group_neutralize... found '4'`). |
| **15** | 02:10:29 | `llm:SynthesisReflection` | `gemini-3.8-flash-high` | System: 678<br>User: 4,281 | Summary 9 executed experiments. | Suy ngẫm phình to theo chuỗi thực nghiệm thất bại. |
| **16** | 02:12:00 | `llm:SynthesisReflection` | `gemini-3.8-flash-high` | System: 678<br>User: 4,586 | Final summary: 11 experiments failed. | Đóng lượt chạy `COMPLETED_WITHOUT_SUBMISSION`. |

---

## 3. Quy chuẩn Sửa đổi Luồng Ngữ cảnh và Prompt (Remediation Requirements)

Để chấm dứt hoàn toàn các lỗi đứt gãy ngữ cảnh trên trong các lượt chạy tiếp theo, hệ thống cần tuân thủ 5 quy chuẩn sửa đổi sau:

### 3.1 Cấu trúc lại Bộ chọn Trường Dữ liệu (`Allowed Fields Gate`)
- **Yêu cầu:** Loại bỏ logic lọc cứng loại trừ trong `generation.py` (dòng 2380-2440).
- **Quy tắc:** Mọi trường trong catalog có tên hoặc từ khóa khớp với `target_field_keywords` của giả thuyết MUST được đưa vào danh sách `Allowed fields` gửi cho LLM. Không để `FieldIntentMapper` đơn phương cắt bỏ các trường Target Price hay Dispersion.

### 3.2 Chuẩn hóa Rào cản Intent Contract (`Semantic Intent Contract`)
- **Yêu cầu:** Chuyển `SEMANTIC INTENT CONTRACT` từ dạng chỉ thị cưỡng chế (Mandatory Instruction) sang dạng định hướng mềm (Soft Guidance).
- **Quy tắc:** Không bắt buộc 100% biểu thức trong batch phải chứa cùng lúc tất cả các trường đại diện. Cho phép LLM tạo ra các biểu thức đơn trường (single-field) hoặc tiểu tổ hợp (sub-combinations) 2 trường để kiểm chứng độc lập tác động của từng nhân tố.

### 3.3 Loại bỏ Hoàn toàn Biểu thức Mẫu Hardcode (`Zero Sample Alpha Rule`)
- **Yêu cầu:** Xóa bỏ toàn bộ section `HIGH-PERFORMING SIGNAL LINEAGE TOPOLOGY` chứa 8 công thức mẫu khỏi User Prompt của Expression Agent.
- **Quy tắc:** Tuân thủ Nguyên tắc 2 của `LLM_PROMPT_RULES.md`. Chỉ cung cấp cho LLM danh mục toán tử hợp lệ, cú pháp FASTEXPR, số lượng đối số, và mô tả ngữ nghĩa của trường.

### 3.4 Cấu trúc lại Node Reflection (`SynthesisReflection`)
- **Yêu cầu:** Cập nhật schema input của node `analyze`.
- **Quy tắc:** Prompt gửi cho `SynthesisReflection` BẮT BỘC phải bao gồm:
  1. Biểu thức FASTEXPR thực tế đã chạy (`candidate.expression`).
  2. Danh sách trường thực tế đã sử dụng (`candidate.fields_used`).
  3. Chỉ số mô phỏng thực tế (`sharpe`, `fitness`, `turnover`, `drawdown`).
  Node suy ngẫm chỉ được đưa ra kết luận dựa trên mối quan hệ giữa công thức thực tế và kết quả thực tế.

### 3.5 Tái cấu trúc Bộ tích tụ Phản hồi (Remediation Prompt Pruning)
- **Yêu cầu:** Giới hạn phình dung lượng prompt (Context Pruning).
- **Quy tắc:**
  - Chỉ giữ lại tối đa **2 thông điệp phản hồi định lượng gần nhất** (Observed Metrics vs Policy Thresholds).
  - Loại bỏ tất cả các câu phán xét định tính mang tính cưỡng bức (*"Abandon complex models..."*, *"Discontinue multi-source..."*).
  - Loại bỏ tất cả các thông báo lỗi cú pháp AST Validation thô do engine mutation gây ra trước khi đưa vào prompt LLM.
