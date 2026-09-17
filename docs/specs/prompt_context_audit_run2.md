# Báo cáo Kỹ thuật Đánh giá Context & Prompt LLM (Run 2 Specification)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-17  
**Mục tiêu:** Chi tiết hóa các thông số kỹ thuật, vết thực thi (trace details), hợp đồng dữ liệu (contracts) và quy cách refactoring đối với luồng prompt và context LLM trong dự án WorldQuant BRAIN sau đợt kiểm toán lượt chạy `run-fc83a99a-bdac-4b8b-934b-0555c52bea81` (trace `7842d1dd5bf6939947102c0a3db463cd`).  
**Nguồn tham chiếu:**  
- `docs/reports/iter2_audit_report.md`  
- `docs/dev_rules/LLM_PROMPT_RULES.md`  
- `docs/dev_rules/AI_DOCUMENT_RULES.md`  
- `.local/trace_iter2_7842d1dd.json`  
- Codebase: `src/brain_research/graph/nodes/`, `src/brain_research/application/`  
**Assumption:** Tất cả dữ liệu kiểm toán được trích xuất từ trace JSON nguyên bản `7842d1dd5bf6939947102c0a3db463cd` của Langfuse Telemetry và cơ sở dữ liệu SQLite `.local/brain-research.db`.  
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Auditor Agent  
**Change log:** 2026-09-17 — Khởi tạo tài liệu đặc tả kỹ thuật chi tiết cho prompt & context audit run 2.

---

## 1. Phạm vi Kỹ thuật & Hợp đồng Đánh giá (Technical Scope & Audit Contract)

### 1.1 Bối cảnh Môi trường Vận hành
- **Run ID:** `run-fc83a99a-bdac-4b8b-934b-0555c52bea81`
- **Trace ID:** `7842d1dd5bf6939947102c0a3db463cd`
- **Model Target:** `gemini-3.8-flash-high` via OpenAI-compatible local proxy (`http://127.0.0.1:8317/v1`)
- **Pipeline Mode:** Autonomous Research Graph (LangGraph)
- **Total Observations:** 305 spans/generations (2 CHAIN, 216 SPAN, 18 GENERATION, 69 AGENT)
- **Total LLM Calls:** 18 calls (2 Hypothesis Formulation, 5 Alpha Generation, 11 Synthesis Reflection)
- **Run Outcome:** `COMPLETED_WITHOUT_SUBMISSION` (1 main iteration, 11 real WQ Brain simulations, 0 passed policy hurdles)

---

## 2. Vết Thực thi Chi tiết của 18 Lượt gọi LLM (Trace Lineage Execution)

| Seq | Observation ID | Start Time | Node Name | LLM Generation Name | Prompt Length (Sys/User) | Summary Input Context / Hypothesis | Output Result Summary |
|---|---|---|---|---|---|---|---|
| 01 | `2e7e50e2f59b963c` | 00:57:50.315Z | `hypothesis_agent` | `llm:HypothesisFormulation` | 3,306 / 10,037 | Target: TOP500 (USA), Claims from arXiv paper on LLM sentiment | Formulated `hyp-f53a9c7c...` ("Cross-sectional equities exhibiting persistent upward long-horizon analyst EPS consensus migration...") |
| 02 | `5c86ece395ef0070` | 00:58:11.081Z | `expression_agent` | `llm:GeneratedAlphaBatch` | 6,484 / 11,608 | `hyp-f53a9c7c...`, intents: `analyst_estimates`, `sentiment_score` | Generated 2 expressions. Contains invalid `ts_regression(..., 20, 0, 0)` causing `SIMULATION_ERROR`. |
| 03 | `11180a4e85313da6` | 00:58:29.996Z | `analyze` | `llm:SynthesisReflection` | 678 / 1,904 | `hyp-f53a9c7c...`, 1 failed experiment (`SIMULATION_ERROR: lookback=0`) | Reflected error: lookback parameter 0 and noise in unsmoothed signal construct. |
| 04 | `4c3c6033bdcf86a7` | 00:59:07.751Z | `analyze` | `llm:SynthesisReflection` | 678 / 2,624 | `hyp-f53a9c7c...`, 3 failed experiments | Reflected lookback 0 bug and severe signal noise. |
| 05 | `844e8de9205bf796` | 00:59:58.174Z | `analyze` | `llm:SynthesisReflection` | 678 / 2,956 | `hyp-f53a9c7c...`, 5 failed experiments | Re-reflected implementation errors (zero lookback) and unmitigated signal noise. |
| 06 | `59c5e70988db2234` | 01:00:03.273Z | `hypothesis_agent` | `llm:HypothesisFormulation` | 3,307 / 4,410 | Target: TOP500 (USA), arXiv claims + FRED macro `PPIACO` | Formulated `hyp-5fe25152...` ("Cross-sectional U.S. large-cap equities exhibiting high pre-earnings analyst forecast dispersion...") |
| 07 | `44a7ae91170bd7bc` | 01:00:13.725Z | `expression_agent` | `llm:GeneratedAlphaBatch` | 6,488 / 13,906 | `hyp-5fe25152...`, intents: `analyst_estimates`, `sentiment_score` | Generated expressions using `anl4_fs_detail_estimates...` and `snt_buzz_bfl`. |
| 08 | `8b8d6024bd298e31` | 01:01:35.884Z | `analyze` | `llm:SynthesisReflection` | 678 / 2,535 | `hyp-5fe25152...`, exp-5248a84cb3af (Sharpe 0.06, Fitness 0.02) | Reflected failure: weight concentration and poor sub-universe Sharpe. |
| 09 | `6d9aa46eeb5ff3a6` | 01:04:04.860Z | `analyze` | `llm:SynthesisReflection` | 678 / 3,334 | `hyp-5fe25152...`, 3 failed experiments | Reflected failure: interaction fails to predict post-earnings drift. |
| 10 | `328b2761323dfb2f` | 01:04:14.053Z | `analyze` | `llm:SynthesisReflection` | 678 / 3,846 | `hyp-5fe25152...`, 5 failed experiments | Reflected failure: peak Sharpe 0.06, fitness 0.02. |
| 11 | `47744900efb21db2` | 01:04:28.040Z | `expression_agent` | `llm:GeneratedAlphaBatch` | 6,490 / 14,244 | `hyp-7695e9b5...` (recycled statement from `hyp-5fe25152...`) | Generated expressions using `anl4_fs_detail_estimates...` and `snt_buzz_ret`. |
| 12 | `8ff38006eaf7da75` | 01:06:09.398Z | `analyze` | `llm:SynthesisReflection` | 678 / 2,686 | `hyp-06a8f500...` (recycled statement), exp-a2836eee4e70 | Reflected negative Sharpe (-0.32) and fitness (-0.07). |
| 13 | `5529b44bb0b74cf4` | 01:06:34.937Z | `expression_agent` | `llm:GeneratedAlphaBatch` | 6,488 / 13,888 | `hyp-06a8f500...` (recycled statement), intents: analyst & sentiment | Generated interaction expressions. |
| 14 | `12d7ee38f5900bd0` | 01:08:15.653Z | `analyze` | `llm:SynthesisReflection` | 678 / 3,074 | `hyp-7695e9b5...` (recycled statement), exp-31126fff2567 | Reflected Sharpe -0.41, Turnover 0.47, Fitness -0.06. |
| 15 | `f9c71e31fd36a5f7` | 01:10:42.498Z | `analyze` | `llm:SynthesisReflection` | 678 / 3,513 | `hyp-7695e9b5...` (recycled statement), 3 failed iterations | Reflected peak Sharpe -0.32, peak fitness -0.04. |
| 16 | `ad670cf18a8c1f47` | 01:11:03.945Z | `analyze` | `llm:SynthesisReflection` | 678 / 3,950 | `hyp-7695e9b5...` (recycled statement), 5 failed experiments | Reflected NOISY_SUBTERM fault and negative Sharpe -0.32. |
| 17 | `a5e31b2175a175a9` | 01:11:17.574Z | `expression_agent` | `llm:GeneratedAlphaBatch` | 6,462 / 13,938 | `hyp-31db6b0b...` (recycled statement), intents: analyst & sentiment | Generated expressions using `sales_estimate_count_2` and `snt_buzz_ret`. |
| 18 | `47cd540573c6eb30` | 01:14:05.998Z | `analyze` | `llm:SynthesisReflection` | 678 / 2,954 | `hyp-31db6b0b...` (recycled statement), exp-e086212c7ade | Reflected low Sharpe (0.21), fitness (0.05), turnover (0.23). |

---

## 3. Đặc tả Kỹ thuật Khắc phục 6 Vấn đề Kiến trúc Prompt & Context

### 3.1 Đặc tả 1: Sửa đổi Cổng `_hypothesis_statement_consistent` cho Chế độ Pivot
- **File ảnh hưởng:** `src/brain_research/graph/nodes/hypothesis_nodes.py`
- **Mô tả thay đổi:** Trong hàm `_hypothesis_agent`, khi điều kiện `is_pivot` được đánh giá là `True` (hoặc `research_decision` là `NEW_HYPOTHESIS` / `PIVOT`), hệ thống phải chấp nhận kết quả `pivot_formulation` từ LLM mà **KHÔNG ĐƯỢC** gọi hàm `_hypothesis_statement_consistent`.
- **Logic refactored:**
  ```python
  if pivot_formulation is not None:
      # Bypass statement consistency check during explicit pivots to allow novel orthogonal hypotheses
      if not is_pivot and not _hypothesis_statement_consistent(current_packet.hypothesis, pivot_formulation.statement):
          logger.warning("LLM hypothesis diverged from packet during non-pivot run; preserving packet hypothesis")
          pivot_formulation = None
  ```

### 3.2 Đặc tả 2: Xử lý Hàng đợi Hypotheses Queue khi Pivot
- **File ảnh hưởng:** `src/brain_research/graph/nodes/hypothesis_nodes.py`
- **Mô tả thay đổi:** Khi `is_pivot` là `True`, tiến hành xóa các phần tử lặp tồn đọng trong `current.hypothesis_queue` để ngăn chặn việc pop các giả thuyết cũ chưa được pivot.

### 3.3 Đặc tả 3: Lọc Nguồn Dữ liệu Vĩ mô FRED trước khi Tạo Claims Context
- **File ảnh hưởng:** `src/brain_research/application/hypothesis_planning.py`
- **Mô tả thay đổi:** Thêm bộ lọc domain/category trong `build_evidence_dossier` hoặc `_build_claims_context` để loại bỏ các nguồn FRED Macro (như `PPIACO`, `T10Y2Y`) trước khi dựng prompt cho `llm:HypothesisFormulation`.

### 3.4 Đặc tả 4: Chuẩn hóa System Prompt của `expression_agent` theo `LLM_PROMPT_RULES.md`
- **File ảnh hưởng:** `src/brain_research/application/generation.py`
- **Mô tả thay đổi:**
  1. Thay thế các con số ngưỡng cứng (`1.25`, `1.00`, `0.70`) bằng các biến tiêm động từ `evaluation_policy`.
  2. Bỏ hoàn toàn các đoạn code ví dụ hardcode (`divide(num, add(abs(denom), 1e-4))`, `divide(num, max(abs(denom), 0.001))`).
  3. Sửa đổi `SEMANTIC INTENT CONTRACT` thành định hướng linh hoạt (cho phép candidate chỉ sử dụng 1 hoặc 2 intents chính thay vì ép nhồi 100% intents).

### 3.5 Đặc tả 5: Bổ sung Operator Signature & AST Validation Guard cho `ts_regression`
- **File ảnh hưởng:** `src/brain_research/domain/catalog.py` & `src/brain_research/graph/nodes/expression_nodes.py`
- **Mô tả thay đổi:**
  1. Cập nhật catalog operator metadata của `ts_regression` với danh sách tham số chuẩn: `[y, x, lookback]`.
  2. Thêm AST static preflight check phát hiện các hàm time-series có tham số integer lookback <= 0 và loại bỏ trước khi gửi tới API WorldQuant Brain.

### 3.6 Đặc tả 6: Thông luồng Phản hồi Chẩn đoán (`reflection_directives`)
- **File ảnh hưởng:** `src/brain_research/graph/nodes/hypothesis_nodes.py`
- **Mô tả thay đổi:** Đảm bảo `reflection_directives` thu thập từ `SynthesisReflection` được chèn đầy đủ vào User prompt của `llm:HypothesisFormulation` và không bị hủy bỏ bởi logic ghi đè statement.

---

## 4. Kế hoạch Kiểm chứng & Nghiệm thu (Verification & Acceptance Plan)

Sau khi đội ngũ triển khai áp dụng các đặc tả kỹ thuật trên:
1. **Chạy Unit Test:** `uv run pytest tests/unit -m "not slow" -q` để đảm bảo không làm gãy các contract hiện tại.
2. **Chạy Test Suite Toàn bộ:** `uv run pytest -q`.
3. **Chạy Lượt Nghiên cứu Mẫu:** Thực hiện 1 lượt chạy nghiên cứu thử nghiệm và kiểm tra trace log để xác nhận:
   - Khi PIVOT, LLM sinh statement mới và statement mới được chấp nhận (không bị ghi đè statement cũ).
   - Prompt `llm:GeneratedAlphaBatch` không còn chứa con số magic `1.25` hay snippet `add(abs(x), 1e-4)`.
   - Không còn lỗi `SIMULATION_ERROR: Got invalid value "0" for attribute "lookback"`.
