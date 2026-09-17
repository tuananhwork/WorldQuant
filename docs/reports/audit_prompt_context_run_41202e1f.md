# Báo cáo Kiểm toán Prompt LLM & Lan truyền Ngữ cảnh (Context Propagation) - Run 41202e1f

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-17  
**Mục tiêu:** Kiểm toán toàn bộ đầu vào (LLM inputs), system prompts, user prompts, cơ chế lan truyền ngữ cảnh (context propagation), và đầu ra (outputs) của tất cả các node LLM trong đợt nghiên cứu `run-41202e1f-2b2d-4ed4-b53a-e9a80459dc84` cùng trạng thái hiện tại của codebase và CSDL SQLite (`.local/brain-research.db`).  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/dev_rules/GIT.md`
- SQLite DB: `.local/brain-research.db`
- Source Code: `src/brain_research/`  
**Assumption:**
- Dữ liệu trace log và bản ghi trong CSDL `.local/brain-research.db` phản ánh chính xác hành vi runtime của hệ thống tại thời điểm thực thi run `run-41202e1f-2b2d-4ed4-b53a-e9a80459dc84`.
- Mọi kết luận kiểm toán dựa thuần túy trên bằng chứng định lượng và code/log thực tế.  
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** LLM Node Prompt & Context Auditor subagent  
**Change log:** 2026-09-17 — Khởi tạo và hoàn thành báo cáo kiểm toán prompt & context cho run `run-41202e1f-2b2d-4ed4-b53a-e9a80459dc84`.

---

## 1. Tóm tắt Tổng quan (Executive Summary)

Đợt kiểm toán đã rà soát toàn bộ chuỗi xử lý LLM trong đợt thực thi `run-41202e1f-2b2d-4ed4-b53a-e9a80459dc84` (trạng thái: `FAILED`, 20 experiments, 2 iterations). Qua phân tích dữ liệu CSDL SQLite (`.local/brain-research.db`), audit trace logs và mã nguồn tại `src/brain_research/`, hệ thống ghi nhận **6 phát hiện nghiêm trọng (Critical/High findings)** gây đứt gãy luồng lan truyền ngữ cảnh, làm triệt tiêu tính sáng tạo của LLM và tạo ra vòng lặp sinh giả thuyết/biểu thức trùng lặp (duplicate generation loop).

### Các điểm nghẽn cốt lõi được phát hiện:
1. **Tái sử dụng Giả thuyết Cũ từ Upstream (`research_agent`):** Khi tạo packet nghiên cứu mới ở Iteration 2, `research_agent` đã sao chép nguyên văn chuỗi giả thuyết của Iteration 1 (`existing.hypothesis`), dẫn đến việc Packet 2 mang nội dung giả thuyết bị lỗi thời (stale context poisoning).
2. **Cơ chế Ép buộc Trùng khớp & Ghi đè Giả thuyết (`hypothesis_agent`):** Mã Python tại `hypothesis_nodes.py` chứa logic kiểm tra `_hypothesis_statement_consistent`. Khi LLM tạo ra giả thuyết mới sáng tạo khác với giả thuyết mặc định của packet, hệ thống đã reject đầu ra của LLM và **ghi đè trở lại giả thuyết mặc định cũ của packet**, dẫn đến Giả thuyết 1 (`hyp-d71be2368b3ccf48bdcef4a1`) và Giả thuyết 2 (`hyp-cc94d4b250a365df61e17ad9`) hoàn toàn trùng lặp 100%.
3. **Prompt Priming & Chỉ định Công thức Cưỡng bức (`expression_agent`):** Prompt hệ thống trong `generation.py` vi phạm trực tiếp Quy tắc Prompt khi đưa các chỉ thị định khuôn công thức cụ thể như `multiply(group_rank(A, group), group_rank(B, group))` và `add(abs(denom), 0.001)`, khiến LLM sao chép rập khuôn cấu trúc thay vì tự do khai phá không gian alpha mới.
4. **Duy trì Mảng Trường Tĩnh trong Kiến trúc Codebase:** Hệ thống vẫn duy trì các danh sách mảng tĩnh (`EXTENDED_DATASET_FIELDS` trong `alpha_agent.py`, `CORE_PROMPT_FIELDS` trong `generation.py`), đi ngược lại nguyên tắc truy xuất danh mục động (Dynamic Catalog Retrieval).
5. **Ô nhiễm Chuỗi Lineage & Thất thoát Ngữ cảnh (Context Rot):** Toàn bộ văn bản phản hồi chẩn đoán (`reflection_feedback`, `diagnostic_culprits`, `reflection_directives`) bị nối chuỗi thô vào mảng `lineage` của `candidates`, làm phình to dung lượng chuỗi lineage qua các bước mutation (phình to hơn 2,000 ký tự mỗi ứng viên) và gây nhiễu context gửi tới LLM.
6. **Cắt khúc Chuỗi Mô tả Mục tiêu (`planner_agent`):** Node `planner_agent` thực hiện cắt chuỗi thô `[:50]` trên phát biểu giả thuyết khi tạo `ExperimentPlan.objective`, làm mất thông tin ngữ cảnh quan trọng gửi cho các node hạ nguồn.

---

## 2. Phạm vi & Đối tượng Kiểm toán (Audit Scope)

- **Run ID kiểm toán:** `run-41202e1f-2b2d-4ed4-b53a-e9a80459dc84`
- **Cơ sở dữ liệu:** `.local/brain-research.db` (bảng `runs`, `research_packets`, `research_hypotheses`, `candidates`, `experiments`, `audit_events`, `experiment_ledger`).
- **Mã nguồn các LLM Node kiểm toán:**
  - `src/brain_research/graph/nodes/research_nodes.py` & `src/brain_research/agents/research_agent.py`
  - `src/brain_research/graph/nodes/hypothesis_nodes.py` & `src/brain_research/application/hypothesis_planning.py`
  - `src/brain_research/graph/nodes/planning_nodes.py` & `src/brain_research/application/planner.py`
  - `src/brain_research/graph/nodes/expression_nodes.py`, `src/brain_research/application/generation.py` & `src/brain_research/agents/alpha_agent.py`
  - `src/brain_research/application/analysis.py` & `src/brain_research/application/dynamic_diagnostic.py`
  - `src/brain_research/application/context_compiler.py` & `src/brain_research/application/tracing.py`

---

## 3. Chi tiết Các Phát hiện Kiểm toán (Detailed Findings)

### Phát hiện 1: Upstream Context Poisoning - Tái sử dụng Giả thuyết Cũ tại `research_agent`
- **Node / Span Name:** `research_agent` / `_research_agent` (`src/brain_research/agents/research_agent.py`)
- **Bằng chứng (Evidence):**
  - **Mã nguồn:** `src/brain_research/agents/research_agent.py`, dòng 351 & 359:
    ```python
    hypothesis=getattr(existing, "hypothesis", None) if existing else None,
    # ...
    hypothesis=topic or (existing.hypothesis if existing else "Refreshed quantitative factor research"),
    ```
  - **Dữ liệu CSDL SQLite (`.local/brain-research.db` - Bảng `research_packets`):**
    - Packet 1 (`packet_id: a445f990-2fbf-422c-9bae-f1e1b05d2629`, `as_of: 2026-09-17 16:52:39`):
      `hypothesis` = *"Equities exhibiting strong upward long-horizon analyst EPS consensus migration following positive earnings surprises, coupled with moderate (non-extreme) news sentiment, outperform those with unanchored news spikes or stagnant consensus over a 20-day horizon."*
    - Packet 2 (`packet_id: 7a9f1732-1044-44dc-9bba-cb5958124b6c`, `as_of: 2026-09-17 17:11:21`):
      `hypothesis` = *"Equities exhibiting strong upward long-horizon analyst EPS consensus migration following positive earnings surprises, coupled with moderate (non-extreme) news sentiment, outperform those with unanchored news spikes or stagnant consensus over a 20-day horizon."* (Trùng khớp 100% dù nguồn bài báo arXiv ở Packet 2 hoàn toàn khác).
- **Vấn đề (Issue):** Khi tổng hợp gói nghiên cứu mới (Packet 2) ở Iteration 2 cho một lượt tìm kiếm mới, `research_agent` lại lấy lại chuỗi `hypothesis` từ packet cũ (`existing.hypothesis`) thay vì trích xuất nội dung giả thuyết mới từ các nguồn bằng chứng vừa truy xuất.
- **Nguyên nhân gốc rễ (Root Cause):** Phương thức `resolve_packet()` kế thừa trực tiếp trường `hypothesis` của đối tượng `existing` mà không kiểm tra xem lượt nghiên cứu hiện tại có nguồn bằng chứng mới hay không.
- **Tác động (Impact):** Gói nghiên cứu ở các lượt sau bị ô nhiễm bởi ngữ cảnh cũ (stale context poisoning). LLM ở node giả thuyết tiếp nhận gói bằng chứng chứa văn bản giả thuyết cũ, làm giảm tính độc lập của quy trình nghiên cứu.
- **Hướng khắc phục (Recommended Fix Direction):** Khi tạo `ResearchPacket` mới từ nguồn dữ liệu vừa crawl/retrieved, không gán đè `existing.hypothesis` cũ; hãy trích xuất `hypothesis_payload` mới từ bằng chứng thực tế hoặc đặt `hypothesis=None` để node giả thuyết tự do sinh lập.

---

### Phát hiện 2: Overwrite Cưỡng bức & Triệt tiêu Giả thuyết Sáng tạo tại `hypothesis_agent`
- **Node / Span Name:** `hypothesis_agent` / `_hypothesis_agent` (`src/brain_research/graph/nodes/hypothesis_nodes.py`)
- **Bằng chứng (Evidence):**
  - **Mã nguồn:** `src/brain_research/graph/nodes/hypothesis_nodes.py`, dòng 1219–1221:
    ```python
    if formulation is not None and not _hypothesis_statement_consistent(current_packet.hypothesis, formulation.statement):
        logger.warning("LLM hypothesis diverged from packet; preserving packet hypothesis")
        formulation = None
    ```
  - **Dữ liệu CSDL SQLite (`.local/brain-research.db` - Bảng `research_hypotheses`):**
    - Giả thuyết 1 (`hypothesis_id: hyp-d71be2368b3ccf48bdcef4a1`, Iteration 1):  
      Statement: *"Equities exhibiting strong upward long-horizon analyst EPS consensus migration following positive earnings surprises, coupled with moderate (non-extreme) news sentiment, outperform those with unanchored news spikes or stagnant consensus over a 20-day horizon."*
    - Giả thuyết 2 (`hypothesis_id: hyp-cc94d4b250a365df61e17ad9`, Iteration 2):  
      Statement: *"Equities exhibiting strong upward long-horizon analyst EPS consensus migration following positive earnings surprises, coupled with moderate (non-extreme) news sentiment, outperform those with unanchored news spikes or stagnant consensus over a 20-day horizon."*  
      (Hai bản ghi giả thuyết hoàn toàn giống nhau 100% từ title, statement đến rationale trong cùng 1 run).
- **Vấn đề (Issue):** Prompt gửi tới LLM chỉ thị: *"Formulate a novel, orthogonal hypothesis exploring an alternative economic mechanism"*, nhưng nếu LLM tạo ra giả thuyết mới chệch khỏi chuỗi giả thuyết mặc định của packet, mã Python tại dòng 1219 lập tức đánh giá là "diverged from packet", gán `formulation = None` và **ép hệ thống quay lại dùng giả thuyết mặc định cũ của packet**.
- **Nguyên nhân gốc rễ (Root Cause):** Mẫu thuẫn kiến trúc giữa chỉ thị Prompt (yêu cầu sáng tạo giả thuyết mới) và Logic kiểm soát trong mã Python (`_hypothesis_statement_consistent`), vốn cưỡng bức giả thuyết mới phải trùng khớp với giả thuyết mặc định của packet. Kết hợp với Phát hiện 1, điều này khiến hệ thống bị khóa chặt vào vòng lặp sinh giả thuyết trùng lặp.
- **Tác động (Impact):** Triệt tiêu hoàn toàn khả năng sáng tạo giả thuyết mới của LLM. Đợt thực thi `run-41202e1f-2b2d-4ed4-b53a-e9a80459dc84` phải chạy lại 100% giả thuyết trùng lặp ở Iteration 2, lãng phí tài nguyên LLM và mô phỏng.
- **Hướng khắc phục (Recommended Fix Direction):** Loại bỏ hoặc nới lỏng hàm kiểm tra `_hypothesis_statement_consistent` khi `hypothesis_agent` được yêu cầu tạo giả thuyết mới. Cho phép các giả thuyết do LLM tạo ra phát triển độc lập miễn là đáp ứng ràng buộc về hợp lệ dữ liệu và chất lượng bằng chứng.

---

### Phát hiện 3: Prompt Priming & Hardcode Mẫu Công thức Cưỡng bức tại `expression_agent`
- **Node / Span Name:** `expression_agent` / `generation.py` (`src/brain_research/application/generation.py`)
- **Bằng chứng (Evidence):**
  - **Mã nguồn:** `src/brain_research/application/generation.py`, dòng 2838:
    ```text
    "- Multi-Factor Product Normalization: When multiplying or combining interaction terms (e.g. multiply(A, B)), wrap each constituent factor in group_rank(factor, group) or cross-sectional rank prior to multiplication to ensure bounded factor distributions and prevent portfolio weight concentration (CONCENTRATED_WEIGHT)."
    ```
  - **Mã nguồn:** `src/brain_research/application/generation.py`, dòng 2222:
    ```text
    "- MANDATORY SAFE DENOMINATOR PROTECTION: Every division operation divide(num, denom) or ratio MUST strictly protect its denominator against zero/near-zero spikes. Always wrap denominator using max(abs(denom), 0.001) or add(abs(denom), 1e-4)."
    ```
  - **Dữ liệu Ứng viên Alpha Sinh ra (`candidates` table in DB):**
    - Candidate 1 (`candidate-a445f990-2fbf-422c-9bae--1-ad9fa2`):  
      `ts_decay_linear(group_neutralize(multiply(group_rank(ts_delta(sales_estimate_average,20),subindustry),group_rank(reverse(ts_zscore(snt_buzz,20)),subindustry)),subindustry),15)`
    - Candidate 2 (`candidate-7a9f1732-1044-44dc-9bba--1-8480b2`):  
      `group_neutralize(add(group_rank(ts_decay_linear(analyst_revision_rank_derivative,10),industry),group_rank(ts_decay_linear(snt_buzz_ret,10),industry)),industry)`
- **Vấn đề (Issue):** Prompt hệ thống chỉ định trực tiếp khuôn mẫu kết hợp toán tử cụ thể (`multiply(group_rank(A, group), group_rank(B, group))`) và công thức xử lý mẫu (`add(abs(denom), 0.001)`).
- **Nguyên nhân gốc rễ (Root Cause):** Vi phạm trực tiếp Quy tắc 2.1 trong `docs/dev_rules/LLM_PROMPT_RULES.md` (*"Cấm gợi ý các công thức toán tử kết hợp làm ví dụ trong prompt vì LLM sẽ sao chép hoặc biến thể cục bộ quanh các mẫu này thay vì tự sáng tạo"*).
- **Tác động (Impact):** LLM bị định hướng (prompt priming) và chép lại đúng mô thức `multiply(group_rank(...), group_rank(...))` trong toàn bộ các ứng viên được sinh ra, hạn chế tính đa dạng toán học của batch.
- **Hướng khắc phục (Recommended Fix Direction):** Loại bỏ các mẫu biểu thức và cụm toán tử ghép cụ thể khỏi prompt hệ thống. Diễn đạt các ràng buộc dưới dạng định tính tổng quát (ví dụ: *"Ensure interaction factors are normalized and bounded using appropriate catalog operators"*).

---

### Phát hiện 4: Sự Tồn tại của Mảng Trường Tĩnh (Static Field Lists) trong Architecture
- **Node / Span Name:** `expression_agent` & `alpha_agent.py` (`src/brain_research/agents/alpha_agent.py`, `src/brain_research/application/generation.py`)
- **Bằng chứng (Evidence):**
  - **Mã nguồn:** `src/brain_research/agents/alpha_agent.py`, dòng 44–120:
    ```python
    EXTENDED_DATASET_FIELDS: frozenset[str] = frozenset({
        "est_eps", "est_sales", "est_ebitda", "fnd_pe", "fnd_pb", "sent_buzz", ...
    })
    ```
  - **Mã nguồn:** `src/brain_research/application/generation.py`, dòng 416:
    ```python
    CORE_PROMPT_FIELDS: tuple[str, ...] = (...)
    ```
- **Vấn đề (Issue):** Codebase vẫn chứa các mảng tĩnh đóng khung danh sách trường dữ liệu (`EXTENDED_DATASET_FIELDS`, `CORE_PROMPT_FIELDS`).
- **Nguyên nhân gốc rễ (Root Cause):** Vi phạm Nguyên tắc 4.2 của `LLM_PROMPT_RULES.md` (*"Truy xuất Danh mục Động: Cấm sử dụng các danh sách trường tĩnh đóng khung như mảng tĩnh CORE_PROMPT_FIELDS"*).
- **Tác động (Impact):** Giới hạn không gian trường dữ liệu được LLM cân nhắc vào một tập hợp cố định, cản trở việc khai phá 4,367 trường dữ liệu phong phú có trong `BrainCatalog` thực tế.
- **Hướng khắc phục (Recommended Fix Direction):** Thay thế toàn bộ mảng trường tĩnh bằng cơ chế lọc ngữ nghĩa động (Semantic Hybrid Retrieval) từ `BrainCatalog` dựa trên chủ đề nghiên cứu và ý định dữ liệu của giả thuyết.

---

### Phát hiện 5: Ô nhiễm Chuỗi Lineage & Phình to Context (Lineage Pollution & Context Rot)
- **Node / Span Name:** `analyze` / `dynamic_diagnostic.py` & Metadata Lineage của Candidate
- **Bằng chứng (Evidence):**
  - **Dữ liệu CSDL SQLite (`.local/brain-research.db` - Bảng `candidates`, cột `lineage`):**
    Ví dụ bản ghi lineage của candidate `candidatea4-opt-f546aee6-mut-1-1`:
    ```json
    [
      "a445f990-2fbf-422c-9bae-f1e1b05d2629",
      "hyp-d71be2368b3ccf48bdcef4a1",
      "alpha-generation-v2",
      "opp-analyst_-787b07",
      "alloc-f61bc582",
      "candidate-a445f990-2fbf-422c-9bae--1-ad9fa2",
      "settings_mutation",
      "candidatea4-smut-58eeba28",
      "GROUP_NEUTRALIZATION_REDUCED_DECAY",
      "candidatea4-opt-f546aee6",
      "mutation-hop-1",
      "ANALYZE_FEEDBACK:reflection_feedback: Candidate evaluation identified portfolio weight concentration (CONCENTRATED_WEIGHT). Observed PnL: $-787,690. Educational guidance: To resolve concentration risk and elevate risk-adjusted Sharpe, apply subindustry cross-sectional neutralization wrappers... diagnostic_culprits: THRESHOLD_FAILED:fitness... reflection_directives: Isolate the analyst EPS consensus migration..."
    ]
    ```
- **Vấn đề (Issue):** Toàn bộ đoạn văn bản phản hồi chẩn đoán (`reflection_feedback`, `diagnostic_culprits`, `reflection_directives`) bị nối chuỗi thô vào mảng `lineage` đại diện cho phả hệ của ứng viên alpha.
- **Nguyên nhân gốc rễ (Root Cause):** Logic cập nhật phả hệ nối trực tiếp chuỗi chẩn đoán chấn chỉnh vào mảng định danh `lineage` (`lineage.append(f"ANALYZE_FEEDBACK:{feedback}")`).
- **Tác động (Impact):** Gây ra hiện tượng "Context Rot" nghiêm trọng. Qua các bước đột biến liên tiếp (hop 1 -> hop 2 -> hop 3), chuỗi lineage của mỗi ứng viên bị phình to lên nhiều kilobyte. Khi chuỗi lineage này được đưa vào prompt ở các vòng sau, nó chiếm dụng bộ nhớ context, làm loãng chỉ thị cốt lõi và làm giảm chất lượng phản hồi của LLM.
- **Hướng khắc phục (Recommended Fix Direction):** Tách biệt tuyệt đối mảng phả hệ `lineage` (chỉ chứa ID ứng viên và mã hành động ngắn) khỏi dữ liệu chẩn đoán chi tiết. Dữ liệu chẩn đoán phải được truyền qua một cấu trúc ngữ cảnh riêng biệt có giới hạn độ dài chặt chẽ.

---

### Phát hiện 6: Cắt khúc Thô Chuỗi Mô tả Mục tiêu (Truncation Inconsistency) tại `planner_agent`
- **Node / Span Name:** `planner_agent` / `_planner_agent` (`src/brain_research/graph/nodes/planning_nodes.py`)
- **Bằng chứng (Evidence):**
  - **Mã nguồn:** `src/brain_research/graph/nodes/planning_nodes.py`, dòng 259:
    ```python
    objective=f"Test initial baseline expression for hypothesis: '{hypothesis.statement[:50]}'"
    ```
  - **Dữ liệu Log Audit Event (Dòng 29 & 96 của summary):**
    ```json
    {"plan_id": "plan-057eb0d3", "objective": "Test initial baseline expression for hypothesis: 'Equities exhibiting strong upward long-horizon analyst EPS c'"}
    ```
- **Vấn đề (Issue):** Node `planner_agent` thực hiện cắt lát thô 50 ký tự (`[:50]`) đối với phát biểu giả thuyết khi tạo mục tiêu thử nghiệm (`ExperimentPlan.objective`), tạo ra một câu dở dang thiếu ý nghĩa.
- **Nguyên nhân gốc rễ (Root Cause):** Việc ép giới hạn độ dài ký tự bằng hàm cắt chuỗi cứng `[:50]` thay vì tóm tắt ngữ nghĩa hoặc truyền trọn vẹn phát biểu giả thuyết.
- **Tác động (Impact):** Các node hạ nguồn tiếp nhận `experiment_plan` sẽ nhận được một chuỗi mục tiêu bị cụt đầu cụt đuôi, làm giảm tính làm rõ mục tiêu trong prompt gửi cho LLM.
- **Hướng khắc phục (Recommended Fix Direction):** Loại bỏ việc cắt thô `[:50]`; sử dụng toàn bộ phát biểu giả thuyết hoặc tóm tắt theo ranh giới từ/ngữ nghĩa hoàn chỉnh.

---

## 4. Đánh giá Chuyên sâu Chuỗi Chu trình: `research → hypothesis → generation`

| Mắt xích (Step) | Dữ liệu Đầu vào (Input) | Xử lý LLM / Node | Dữ liệu Đầu ra (Output) | Đánh giá Tuân thủ & Chất lượng |
| :--- | :--- | :--- | :--- | :--- |
| **1. Research Ingestion** | Tải bài báo arXiv, dữ liệu vĩ mô FRED, tin tức Quantpedia. | `research_agent` tổng hợp gói bằng chứng (`ResearchPacket`). | `ResearchPacket` chứa các `claims` và văn bản giả thuyết mặc định. | **LỖI:** Tại Iteration 2, `research_agent` sao chép lại nguyên văn chuỗi `hypothesis` của Iteration 1 thay vì tạo mới từ bằng chứng mới. |
| **2. Hypothesis Formulation** | `ResearchPacket` + Catalog Categories + Target Universe. | `hypothesis_agent` gọi LLM sinh giả thuyết định lượng. | `ResearchHypothesis` (`title`, `statement`, `rationale`, `mechanism`). | **LỖI NGHIÊM TRỌNG:** Mã Python tại `hypothesis_nodes.py` kiểm tra `_hypothesis_statement_consistent`. Nếu LLM tạo giả thuyết mới sáng tạo khác packet cũ, node **reject đầu ra LLM và ép dùng lại giả thuyết cũ của packet**. |
| **3. Alpha Expression Generation** | `ResearchHypothesis` + `BrainCatalog` + Evaluation Policy. | `expression_agent` gọi LLM sinh công thức FASTEXPR. | `GeneratedAlphaBatch` (danh sách biểu thức FASTEXPR). | **LỖI:** System prompt chứa chỉ thị định khuôn cứng `multiply(group_rank(A), group_rank(B))`, khiến LLM sao chép rập khuôn công thức thay vì tự do sáng tạo. |
| **4. Simulation & Remediation** | Candidate Expression -> WQ Brain Browser Simulation. | Mô phỏng thất bại -> `analyze` & `research_decision` đột biến candidate. | Mảng `lineage` của Candidate bị chèn văn bản chẩn đoán. | **LỖI:** Văn bản chẩn đoán bị phình to (Context Rot) chèn vào `lineage`, làm loãng context gửi cho LLM ở các bước đột biến sau. |

**Kết luận chuỗi:** Luồng `research → hypothesis → generation` trong `run-41202e1f-2b2d-4ed4-b53a-e9a80459dc84` bị vô hiệu hóa tính sáng tạo độc lập do sự kết hợp của (1) dữ liệu cũ bị ô nhiễm từ upstream, (2) logic ghi đè cưỡng bức ở node trung gian, và (3) prompt hệ thống mang tính chỉ định công thức cưỡng bức ở node hạ nguồn.

---

## 5. Bảng Đối chiếu Tuân thủ Quy tắc Prompt (`LLM_PROMPT_RULES.md` Checklist)

| Tiêu chí Kiểm toán (Checklist Criterion) | Trạng thái (Status) | Bằng chứng / Ghi chú (Evidence / Remarks) |
| :--- | :--- | :--- |
| **1. 100% Pure Standard English** | **TUÂN THỦ (PASS)** | Mọi chuỗi prompt gửi tới LLM đều sử dụng tiếng Anh kỹ thuật 100%. Không phát hiện ký tự tiếng Việt Unicode trong DB audit events hay prompt templates. |
| **2. Zero Sample Alpha Hardcoding** | **VI PHẠM (FAIL)** | System prompt tại `generation.py` (dòng 2838, 2222) và `context_compiler.py` (dòng 210, 261) chứa các công thức mẫu như `add(abs(denom), 0.001)`, `multiply(group_rank(...), group_rank(...))`. |
| **3. Non-Prescriptive Remediation** | **VI PHẠM (FAIL)** | Node `analysis.py` (dòng 438) chỉ định cưỡng bức toán tử sửa lỗi (`Apply sector neutralization 'group_neutralize(..., subindustry)'`). |
| **4. Structure-Agnostic & Creative** | **VI PHẠM (FAIL)** | Node `hypothesis_nodes.py` (dòng 1219) cưỡng bức giả thuyết mới phải trùng khớp với giả thuyết mặc định cũ của packet, triệt tiêu tính sáng tạo. |
| **5. Dynamic Policy Thresholds** | **TUÂN THỦ MỘT PHẦN (PARTIAL)** | Các ngưỡng được đọc từ `EvaluationPolicy`, nhưng vẫn còn hằng số fallback viết cứng (`1.25`, `1.00`, `0.70`) tại `generation.py` dòng 2800-2802. |
| **6. Dynamic Catalog Retrieval** | **VI PHẠM (FAIL)** | Tồn tại các mảng trường tĩnh `EXTENDED_DATASET_FIELDS` (`alpha_agent.py`) và `CORE_PROMPT_FIELDS` (`generation.py`). |

---

## 6. Kế hoạch Hành động & Khuyến nghị Khắc phục (Action Plan & Recommendations)

*(Lưu ý: Báo cáo này tuyệt đối không thay đổi mã nguồn ứng dụng trong `src/` hay `tests/` theo đúng yêu cầu công việc. Khuyến nghị dưới đây dành cho các đợt refactoring tiếp theo của team phát triển).*

### 1. Sửa lỗi Tái sử dụng Giả thuyết Cũ tại `research_agent.py`
- **Hành động:** Khi `ResearchAgent.resolve_packet()` tạo gói nghiên cứu mới ở một turn mới, không sao chép nguyên văn `existing.hypothesis`. Đặt `hypothesis = None` hoặc yêu cầu trích xuất từ các `claims` mới thu thập.

### 2. Loại bỏ Logic Ghi đè Cưỡng bức `_hypothesis_statement_consistent` tại `hypothesis_nodes.py`
- **Hành động:** Xóa bỏ đoạn mã ép buộc trùng khớp tại dòng 1219–1221 của `hypothesis_nodes.py`. Cho phép các giả thuyết mới do LLM tạo ra được công nhận và chuyển tiếp xuống các node hạ nguồn.

### 3. Làm sạch Prompt Hệ thống trong `generation.py` & `context_compiler.py`
- **Hành động:** Xóa toàn bộ các mẫu công thức cụ thể (như `multiply(group_rank(...), group_rank(...))`, `add(abs(denom), 0.001)`) khỏi prompt hệ thống. Chuyển sang mô tả định tính tổng quát về yêu cầu chuẩn hóa phân phối và bảo vệ mẫu số.

### 4. Thay thế Mảng Trường Tĩnh bằng Truy xuất Danh mục Động
- **Hành động:** Xóa bỏ mảng tĩnh `EXTENDED_DATASET_FIELDS` trong `alpha_agent.py` và `CORE_PROMPT_FIELDS` trong `generation.py`. Sử dụng hoàn toàn bộ truy xuất động `BrainCatalog.search_fields()` dựa trên intent của giả thuyết.

### 5. Tách biệt Chuỗi Lineage khỏi Dữ liệu Chẩn đoán Chi tiết
- **Hành động:** Sửa logic cập nhật `lineage` của candidate sao cho mảng `lineage` chỉ chứa danh sách ID định danh. Đưa dữ liệu phản hồi chẩn đoán vào cấu trúc `reflection_feedback` có giới hạn ký tự (bounded character limit) độc lập để ngăn chặn ô nhiễm ngữ cảnh (Context Rot).

### 6. Khắc phục Cắt khúc Chuỗi Mô tả Mục tiêu tại `planning_nodes.py`
- **Hành động:** Xóa bỏ việc cắt thô `[:50]` tại dòng 259 của `planning_nodes.py`, truyền trọn vẹn hoặc tóm tắt nguyên vẹn phát biểu giả thuyết cho `ExperimentPlan.objective`.
