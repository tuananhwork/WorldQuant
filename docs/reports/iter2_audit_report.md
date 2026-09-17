# Báo cáo Kiểm toán Context & Prompt LLM (Iteration 2 Audit Report)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-17  
**Mục tiêu:** Kiểm toán chi tiết trace execution `7842d1dd5bf6939947102c0a3db463cd` của lượt chạy `run-fc83a99a-bdac-4b8b-934b-0555c52bea81`, đánh giá tính nhất quán context, luồng dữ liệu giữa các node, các vi phạm quy tắc prompt và tác động downstream đối meo chuỗi `research → hypothesis → generation → simulation`.  
**Nguồn tham chiếu:**  
- Trace detail JSON: `.local/trace_iter2_7842d1dd.json`  
- Database: `.local/brain-research.db`  
- Quy tắc thiết kế prompt: `docs/dev_rules/LLM_PROMPT_RULES.md`  
- Quy tắc tài liệu: `docs/dev_rules/AI_DOCUMENT_RULES.md`  
**Assumption:** Trace `7842d1dd5bf6939947102c0a3db463cd` phản ánh đầy đủ và chính xác luồng thực thi LangGraph, các sự kiện Langfuse Telemetry và tương tác LLM Direct API trong Iteration 2.  
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Auditor Agent  
**Change log:** 2026-09-17 — Khởi tạo báo cáo kiểm toán Iteration 2 chi tiết theo 8 câu hỏi kiểm tra prompt & context.

---

## 1. Tóm tắt Kết quả Kiểm toán (Executive Summary)

Lượt chạy `run-fc83a99a-bdac-4b8b-934b-0555c52bea81` (trace `7842d1dd5bf6939947102c0a3db463cd`) bao gồm **305 observations** (2 CHAIN, 216 SPAN, 18 GENERATION, 69 AGENT), thực hiện tổng cộng **18 lượt gọi LLM** (sử dụng mô hình `gemini-3.8-flash-high` qua Local Gateway Direct API `http://127.0.0.1:8317/v1`):
- **2 lượt gọi `llm:HypothesisFormulation`** (`hypothesis_agent`)
- **5 lượt gọi `llm:GeneratedAlphaBatch`** (`expression_agent`)
- **11 lượt gọi `llm:SynthesisReflection`** (`analyze` / Reflection Agent)

Trạng thái kết thúc lượt chạy: `COMPLETED_WITHOUT_SUBMISSION` (1 iteration chính bao gồm nhiều chu kỳ sub-loop, 11 mô phỏng WorldQuant Brain thực tế, 0 candidate đạt vượt ngưỡng chính sách).

### Kết quả Kiểm toán Tổng quan theo 8 Câu hỏi Yêu cầu:
1. **Context Conflict / Mâu thuẫn Directive**: **CÓ VI PHẠM.** System prompt của `hypothesis_agent` cấm sử dụng dữ liệu chuỗi vĩ mô (`Pure Macroeconomic Series`), nhưng User prompt lại nhồi dữ liệu FRED Macro (`PPIACO`). System prompt của `expression_agent` vừa yêu cầu tạo biểu thức đơn giản 2-3 trường, vừa ép buộc tích hợp TẤT CẢ intents (`SEMANTIC INTENT CONTRACT`).
2. **Context Sufficiency & Correctness**: **CHƯA ĐỦ.** Thiếu thông tin cú pháp toán tử chuẩn xác cho các hàm phức hợp như `ts_regression`, dẫn tới việc LLM sinh tham số `0` gây ra `SIMULATION_ERROR`.
3. **Upstream Output Flow**: **BỊ ĐỨT GÃY SEVERE.** Mặc dù `research_agent` có truyền bài báo academic vào `hypothesis_agent`, nhưng ở các sub-loop pivot tiếp theo, node `hypothesis_agent` không gọi LLM hoặc bị cổng `_hypothesis_statement_consistent` hủy bỏ kết quả LLM pivot để ghi đè bằng statement cũ.
4. **Context Loss / Overwrite / Stale**: **VI PHẠM NHIỀU NHẤT.** Cổng `_hypothesis_statement_consistent` yêu cầu trùng lặp từ vựng 15% với statement cũ, khiến cho mọi nỗ lực PIVOT sang giả thuyết mới của LLM bị coi là "diverged" và bị GHI ĐÈ bằng statement cũ. 4/5 giả thuyết trong lượt chạy bị lặp lại 100% nội dung.
5. **Context Rot / Dư thừa**: System prompt của `expression_agent` quá dài (~6.5k chars) chứa nhiều chỉ thị lặp lại và các công thức ví dụ hardcode gây loãng context.
6. **Hardcode / Bias / Restriction**: **VI PHẠM CRITICAL.** Hardcode ngưỡng con số tĩnh (`Sharpe >= 1.25`, `Fitness >= 1.00`, `Turnover <= 0.70`) và hardcode công thức mẫu `divide(num, add(abs(denom), 1e-4))` trong system prompt của `expression_agent`, vi phạm nghiêm trọng `LLM_PROMPT_RULES.md`.
7. **Repetition of Old Research/Hypothesis**: **CÓ.** Do lỗi ghi đè ở `hypothesis_agent`, hệ thống liên tục lặp lại 1 giả thuyết duy nhất qua 4 sub-loop liên tiếp dưới các `hypothesis_id` khác nhau.
8. **Chuỗi `research → hypothesis → generation`**: Chuỗi bị nghẽn ở mắt xích `hypothesis → generation` do giả thuyết không đổi, buộc `expression_agent` phải sinh biểu thức xoay quanh 1 ý tưởng đã thất bại.

---

## 2. Phân tích Chi tiết từng Node Call LLM

### 2.1 Node 1: `hypothesis_agent` (`llm:HypothesisFormulation`)

- **Số lượt gọi LLM trong trace:** 2 lượt (SEQ 01 `2e7e50e2f59b963c` và SEQ 06 `59c5e70988db2234`).
- **Bối cảnh thực thi:** Node chịu trách nhiệm chuyển hóa bài báo nghiên cứu (`ResearchPacket`) và định hướng chủ đề (`InvestmentTheme`) thành giả thuyết kiểm chứng được (`CanonicalHypothesisCard`).

#### Chi tiết Đánh giá 8 Tiêu chí tại Node 1:
1. **Context Conflict:** System prompt chứa quy tắc cấm: `"EXPLICITLY UNSUPPORTED DOMAINS: Do NOT formulate hypotheses on... Pure Macroeconomic Series (e.g. T10Y2Y as single-stock matrices)..."`. Tuy nhiên, User prompt ở SEQ 06 lại được chèn dữ liệu FRED: `[c2836b22-3ad9-4dc8-81f8-17f5fa2b4cf5] [FRED Macroeconomic Data] Series: PPIACO | As-of: 2026-08-01 | Latest Value: 287.928`. Điều này gây ra mâu thuẫn trực tiếp trong context.
2. **Context Sufficiency:** Context cung cấp trích dẫn bài báo và catalog intents. Tuy nhiên ở các sub-loop 3, 4, 5, node hoàn toàn bỏ qua việc thu thập context mới do không kích hoạt LLM call.
3. **Upstream Output Flow:** Ở SEQ 01 và SEQ 06, bài báo từ `research_agent` được đưa vào prompt dưới dạng `ACADEMIC / EXTERNAL RESEARCH CLAIMS:` và có ảnh hưởng đến output của LLM. Tuy nhiên, kết quả phản hồi `reflection_directives` từ node `analyze` bị vô hiệu hóa khi pivot.
4. **Context Loss / Overwrite:** **[RẤT SERIOUS]** Khi `research_decision` phát lệnh `PIVOT` hoặc `NEW_HYPOTHESIS`, LLM tạo ra một giả thuyết hoàn toàn mới. Tuy nhiên, đoạn code trong `src/brain_research/graph/nodes/hypothesis_nodes.py`:
   ```python
   if formulation is not None and not _hypothesis_statement_consistent(current_packet.hypothesis, formulation.statement):
       logger.warning("LLM hypothesis diverged from packet; preserving packet hypothesis")
       formulation = None
   ```
   Hàm `_hypothesis_statement_consistent` tính toán lexical overlap 15% giữa statement cũ và statement mới sinh. Vì giả thuyết pivot là ý tưởng mới nên tỷ lệ overlap < 15%, dẫn tới việc hệ thống bỏ kết quả của LLM và **GHI ĐÈ** lại statement cũ!
5. **Context Rot / Dư thừa:** Dữ liệu vĩ mô FRED `PPIACO` là dư thừa đối với bài toán xây dựng alpha cổ phiếu đơn lẻ cross-sectional.
6. **Hardcode / Bias:** Prompt giới hạn cứng vũ trụ `TOP500 (USA)` và danh mục dataset categories, làm giảm khả năng tự do khám phá các vũ trụ khác.
7. **Repetition:** 4 giả thuyết `hyp-5fe25152...`, `hyp-06a8f500...`, `hyp-7695e9b5...`, `hyp-31db6b0b...` có phát sinh trong DB nhưng đều mang **100% cùng một nội dung statement và rationale**.
8. **Ảnh hưởng Chuỗi Downstream:** Do `hypothesis_agent` không cập nhật được giả thuyết mới khi pivot, toàn bộ luồng sinh biểu thức downstream ở 4 sub-loop sau đều bị lặp lại ý tưởng cũ.

---

### 2.2 Node 2: `expression_agent` (`llm:GeneratedAlphaBatch`)

- **Số lượt gọi LLM trong trace:** 5 lượt (SEQ 02, SEQ 07, SEQ 11, SEQ 13, SEQ 16).
- **Bối cảnh thực thi:** Node nhận giả thuyết và danh mục trường/toán tử catalog, sinh ra từ 1 đến 4 biểu thức FASTEXPR.

#### Chi tiết Đánh giá 8 Tiêu chí tại Node 2:
1. **Context Conflict:** Mâu thuẫn giữa 2 chỉ thị trong System prompt:
   - Directive A: `"Field Subset Selection: Construct each candidate expression using a focused, economically complementary subset of 2 to 3 fields..."`
   - Directive B: `SEMANTIC INTENT CONTRACT: Each generated candidate expression MUST combine and incorporate ALL required economic intents listed below using their mapped fields...`
   Khi danh sách intent có 4-5 items, Directive B bắt buộc nhồi tất cả intent vào 1 công thức, trực tiếp vi phạm Directive A.
2. **Context Sufficiency:** Thiếu thông tin arity/signature tham số chuẩn cho toán tử `ts_regression`. Ở SEQ 02, LLM đã sinh biểu thức: `scale(ts_regression(ts_zscore(anl4_fs_detail_estimates_basic_af_v4_nd_currency, 20), ts_zscore(snt_buzz, 20), 20, 0, 0))`. Việc truyền `0` vào tham số lookback đã khiến API WorldQuant Brain báo lỗi: `SIMULATION_ERROR: Got invalid value "0" for attribute "lookback", should be a positive integer.`.
3. **Upstream Output Flow:** Giả thuyết từ `hypothesis_agent` được đưa vào `Research hypothesis:`. Tuy nhiên, do `hypothesis_agent` bị kẹt 1 giả thuyết, `expression_agent` phải nhận cùng một hypothesis 4 lần liên tiếp.
4. **Context Loss / Overwrite:** Context giả thuyết cũ bị stale và lặp lại ở các call SEQ 07, 11, 13, 16.
5. **Context Rot / Dư thừa:** System prompt kéo dài 6,488 ký tự với nhiều đoạn hướng dẫn lặp lại ("DYNAMIC SAFETY AND HYGIENE CONSTRAINTS", "METRIC OPTIMIZATION & FORMULATION DIRECTIVES").
6. **Hardcode / Bias (Vi phạm `LLM_PROMPT_RULES.md`):**
   - **Hardcode Magic Numbers:** `Target Sharpe ratio >= 1.25, Fitness >= 1.00, and Turnover <= 0.70.` xuất hiện trực tiếp trong system prompt thay vì tiêm động từ policy.
   - **Hardcode Công thức Mẫu (Sample Recipe):** System prompt chứa đoạn text hardcode công thức:
     `MANDATORY SAFE DENOMINATOR PROTECTION: ... Always wrap denominator using max(abs(denom), 1e-4) or add(abs(denom), 1e-4) (e.g. divide(num, add(abs(denom), 1e-4)) or divide(num, max(abs(denom), 0.001)).`
     Việc này mớm bài trực tiếp cho LLM, vi phạm Mục 2 của `LLM_PROMPT_RULES.md`.
7. **Repetition:** LLM bị quẩn quanh 2 nhóm trường chính (`anl4_fs_detail_estimates_...` và `snt_buzz_ret` / `snt_buzz_bfl`), không mở rộng sang các trường khác trong catalog.
8. **Ảnh hưởng Chuỗi Downstream:** Các biểu thức sinh ra ở SEQ 02 chứa tham số `0` dẫn tới mô phỏng trên WQ Brain bị crash hàng loạt (`SIMULATION_ERROR`).

---

### 2.3 Node 3: `analyze` / Reflection Agent (`llm:SynthesisReflection`)

- **Số lượt gọi LLM trong trace:** 11 lượt (SEQ 03, 04, 05, 08, 09, 10, 12, 14, 15, 16, 18).
- **Bối cảnh thực thi:** Tổng hợp kết quả mô phỏng, phân tích nguyên nhân thất bại và đề xuất hướng khắc phục (`next_actions`).

#### Chi tiết Đánh giá 8 Tiêu chí tại Node 3:
1. **Context Conflict:** Không có mâu thuẫn nội bộ prompt. Prompt ngắn gọn, tập trung vào JSON schema reflection.
2. **Context Sufficiency:** Context đủ và đúng, chứa danh sách thử nghiệm, chỉ số Sharpe/Turnover/Fitness, lý do từ chối và báo cáo chẩn đoán (`DiagnosticReport`).
3. **Upstream Output Flow:** Nhận dữ liệu thực tế từ `evaluate` node chuẩn xác.
4. **Context Loss / Overwrite:** Do upstream `hypothesis_agent` lặp lại 1 giả thuyết, `SynthesisReflection` bị buộc phải đánh giá 1 giả thuyết thất bại 8 lần liên tiếp, đưa ra các kết luận phản hồi tương tự nhau ("Conditioning post-earnings announcement drift on pre-earnings analyst forecast dispersion fails...").
5. **Context Rot / Dư thừa:** Dữ liệu prompt rất sạch (~678 chars system prompt, ~2k-3k chars user prompt).
6. **Hardcode / Bias:** Không chứa công thức mẫu hay bias hằng số.
7. **Repetition:** Phản hồi bị lặp nội dung do đầu vào giả thuyết không thay đổi.
8. **Ảnh hưởng Chuỗi Downstream:** Mặc dù `SynthesisReflection` sinh ra các chỉ thị hữu ích (`next_actions`), các chỉ thị này không thể giúp `hypothesis_agent` pivot sang ý tưởng mới vì cổng `_hypothesis_statement_consistent` đã chặn mất việc đổi statement.

---

## 3. Tổng hợp các Vấn đề, Nguyên nhân Gốc rễ và Giải pháp Đề xuất

| STT | Node / Span | Input / Prompt Liên quan | Bằng chứng từ Trace/DB/Code | Vấn đề (Issue) | Root Cause | Tác động (Impact) | Hướng xử lý Đề xuất |
|---|---|---|---|---|---|---|---|
| 1 | `hypothesis_agent` | `user_prompt` khi PIVOT (SEQ 01, 06) | DB `research_hypotheses` có 4 hypothesis mang 100% cùng statement & rationale (`hyp-5fe25152`, `hyp-06a8f500`, `hyp-7695e9b5`, `hyp-31db6b0b`). Code `hypothesis_nodes.py` & `hypothesis_contract.py`. | Cổng `_hypothesis_statement_consistent` hủy bỏ kết quả LLM pivot và GHI ĐÈ bằng statement cũ. | Hàm `_hypothesis_statement_consistent` áp dụng kiểm tra lexical overlap 15% ngay cả khi đang trong chế độ PIVOT / NEW_HYPOTHESIS. | Phá hủy toàn bộ cơ chế pivot tự động. Waster LLM calls, simulation budget để lặp lại 1 ý tưởng thất bại qua 4 sub-loop. | Bỏ qua kiểm tra `_hypothesis_statement_consistent` khi `is_pivot` là True hoặc khi `research_decision` là `NEW_HYPOTHESIS` / `PIVOT`. |
| 2 | `hypothesis_agent` | `if current.hypothesis_queue:` trong `_hypothesis_agent` | Trace chỉ có 2 LLM calls `llm:HypothesisFormulation` dù chạy qua 5 sub-loop. | Node bỏ qua lượt gọi LLM pivot khi `hypothesis_queue` không rỗng. | Logic ưu tiên pop queue diễn ra trước khi kiểm tra điều kiện `should_formulate_llm`. | 60% lượt chạy sub-loop bị dùng lại giả thuyết cũ trong queue thay vì để LLM xây dựng giả thuyết mới từ bài báo. | Xóa / flush queue cũ hoặc ưu tiên LLM pivot formulation khi nhận signal `PIVOT` / `NEW_HYPOTHESIS`. |
| 3 | `hypothesis_agent` | User prompt SEQ 06 (`ACADEMIC / EXTERNAL RESEARCH CLAIMS`) | Trace observation `59c5e70988db2234` chèn `PPIACO` FRED macro text. | Mâu thuẫn context: System prompt cấm vĩ mô, User prompt nhồi dữ liệu vĩ mô. | `hypothesis_planning.py` đưa toàn bộ fetched sources vào claim context mà không lọc domain vĩ mô. | Gây nhiễu LLM, lãng phí token context cho dữ liệu không dùng được trong alpha cổ phiếu. | Lọc bỏ nguồn FRED macro trước khi dựng `ACADEMIC / EXTERNAL RESEARCH CLAIMS` trong `hypothesis_planning.py`. |
| 4 | `expression_agent` | System prompt `llm:GeneratedAlphaBatch` (tất cả 5 calls) | `generation.py` lines chứa `Target Sharpe ratio >= 1.25`, `divide(num, add(abs(denom), 1e-4))`, và `SEMANTIC INTENT CONTRACT`. | Vi phạm `LLM_PROMPT_RULES.md`: Hardcode magic numbers, hardcode công thức mẫu, và ép buộc kết hợp tất cả intents. | Prompt template tĩnh chứa con số cứng, mẫu code ví dụ và ràng buộc intent cứng nhắc. | LLM bị mớm bài sao chép mẫu `add(abs(x), 1e-4)`, sinh công thức cồng kềnh quá tải intent, mất tính sáng tạo. | Tiêm động policy thresholds; loại bỏ snippet công thức mẫu; nới lỏng intent contract cho phép 1-2 intents linh hoạt. |
| 5 | `expression_agent` | Output SEQ 02 (`5c86ece395ef0070`) | Log lỗi WQ Brain: `SIMULATION_ERROR: Got invalid value "0" for attribute "lookback"`. | LLM sinh `ts_regression(..., 20, 0, 0)` với tham số `0` gây crash mô phỏng. | Catalog metadata thiếu thông tin arity/signature chi tiết cho `ts_regression`, prompt guardrails không chặn số 0. | Mô phỏng WQ Brain bị từ chối ngay lập tức, lãng phí lượt mô phỏng. | Bổ sung chi tiết signature toán tử đa đối số trong catalog; nâng cấp AST preflight check chặn tham số `0` ở time-series ops. |
| 6 | `analyze` -> `hypothesis_agent` | Output `llm:SynthesisReflection` (`next_actions`) | 11 calls reflection sinh ra `next_actions` nhưng giả thuyết downstream không thay đổi. | Phản hồi chẩn đoán định lượng bị đứt gãy, không tác động được đến việc pivot giả thuyết mới. | Do Vấn đề 1 (bị ghi đè statement cũ), các `reflection_directives` không thể tạo ra giả thuyết mới tương ứng. | Hệ thống mất khả năng tự học và tự điều chỉnh qua các thử nghiệm thất bại. | Giải quyết Vấn đề 1 để thông luồng nhận `reflection_directives` vào prompt của `llm:HypothesisFormulation`. |

---

## 4. Kết luận & Hướng phát triển

Đợt kiểm toán Iteration 2 trên trace `7842d1dd5bf6939947102c0a3db463cd` đã làm rõ những nghẽn kiến trúc và vi phạm prompt quan trọng nhất:
1. **Nghẽn cốt lõi ở `hypothesis_agent`**: Cổng `_hypothesis_statement_consistent` và logic pop queue đã vô tình vô hiệu hóa khả năng PIVOT của LLM, khiến hệ thống chạy lặp 1 giả thuyết thất bại qua 4 sub-loop liên tiếp.
2. **Vi phạm `LLM_PROMPT_RULES.md` ở `expression_agent`**: System prompt vẫn còn chứa magic numbers (`1.25`, `1.00`, `0.70`), công thức mẫu hardcode (`add(abs(x), 1e-4)`), và ràng buộc nhồi nhét intent.
3. **Lỗi tham số cú pháp toán tử**: `ts_regression` sinh tham số `0` làm sập mô phỏng do thiếu signature ràng buộc trong catalog.

Việc khắc phục các điểm trên theo các hướng đề xuất sẽ mở khóa hoàn toàn khả năng sáng tạo alpha tự động, đảm bảo luồng tự học `research → hypothesis → generation → reflection` hoạt động thông suốt và tuân thủ 100% quy chuẩn dự án.
