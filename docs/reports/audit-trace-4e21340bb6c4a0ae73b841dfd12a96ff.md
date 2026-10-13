# Báo Cáo Kiểm Toán Viễn Trắc & Đối Chiếu Codebase: Phân Tích Trace 4e21340b và Toàn Bộ Điểm Gãy Trong Luồng Tạo Alpha

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-09  
**Tác giả / Agent:** Lead Quantitative Architect & Observability Specialist  
**Mục tiêu:** Báo cáo kiểm toán chuyên sâu về Trace `4e21340bb6c4a0ae73b841dfd12a96ff` (Run `run-5bab8ca9-e8dc-41a3-92ee-d35b7e84924a`); đối chiếu với codebase để vạch trần tất cả các điểm gãy kiến trúc, tắc nghẽn hiệu năng, lãng phí LLM và sự cố fail-closed làm luồng tạo alpha hoạt động kém hiệu quả.

**Nguồn tham chiếu:**  
- Trace Langfuse: `4e21340bb6c4a0ae73b841dfd12a96ff` (848 observations, 197 generations, 169 agents, 475 spans, latency 5h 35m)  
- Run ID: `run-5bab8ca9-e8dc-41a3-92ee-d35b7e84924a`  
- Cơ sở dữ liệu SQLite: `data/brain-research.db` (Bảng `runs`, `candidates`, `simulations`, `evaluations`, `audit_events`, `iterations`)  
- Codebase tham chiếu:
  - `src/brain_research/graph/nodes/hypothesis_contract.py`
  - `src/brain_research/agents/data_cartographer/agent.py`
  - `src/brain_research/graph/nodes/cartography_nodes.py`
  - `src/brain_research/application/generation/generator.py`
  - `src/brain_research/application/optimizer.py`
  - `src/brain_research/graph/nodes/decision_promotion.py`
  - `src/brain_research/graph/autonomous.py`
  - `src/brain_research/application/tracing.py`

---

## 1. Tóm Tắt Thực Nghiệm Trace 4e21340b

| Chỉ số quan sát | Giá trị thực nghiệm |
|---|---|
| **Trace Name / ID** | `worldquant:autonomous_run` / `4e21340bb6c4a0ae73b841dfd12a96ff` |
| **Run ID** | `run-5bab8ca9-e8dc-41a3-92ee-d35b7e84924a` |
| **Tổng thời gian chạy (Latency)** | 20,122.8 giây (~5 giờ 35 phút 22 giây) |
| **Tổng số Observations** | 848 (197 GENERATION, 169 AGENT, 475 SPAN, 7 CHAIN) |
| **Tổng số Tokens LLM** | 2,014,472 tokens (Model: `gemini-3.8-flash-high`) |
| **Tổng thời gian LLM** | 6,388.8 giây (~106.5 phút / 1.77 giờ) |
| **Số lần gọi Syntax Repair** | 82 lần (Chiếm 41.6% tổng số lượt gọi LLM, ngốn 391K tokens, 47.1 phút) |
| **Tổng số Candidate sinh ra** | 57 candidates (51 EVALUATED, 1 BLOCKED, 1 REJECTED_EARLY, 4 STATIC_VALID tồn đọng) |
| **Tổng số Simulation trên sàn** | 52 lượt (51 SUCCEEDED, 1 UNKNOWN_EXTERNAL_RESULT do timeout) |
| **Số Alpha Đạt Chuẩn (Passed)** | 1 alpha tinh hoa: `RR6Egerd` (Sharpe 2.10, Fitness 1.24, Pass 6/6 Robustness, PROMOTED) |
| **Kết cục toàn run** | **BLOCKED** tại Iteration 6 do lỗi `ALLOCATION_CONTRACT_THEME_MISSING` |

---

## 2. Toàn Cảnh Luồng Thực Thi & Các Điểm Gãy Trọng Yếu

```
┌─────────────────────────────────────────────────────────────────────────────────────────────────┐
│                      SƠ ĐỒ TỔNG THỂ LUỒNG NGHIÊN CỨU & 7 ĐIỂM GÃY TẠI TRACE 4E21340B            │
└─────────────────────────────────────────────────────────────────────────────────────────────────┘

  [research_agent] ──► [research_manager] ──► [hypothesis_agent]
                                                     │
                                                     ▼
                                          [data_cartographer_agent]
                                                     │ ◄─── ❌ ĐIỂM GÃY 2: Ảo giác field (actual_eps, eps_mean)
                                                     ▼      lọt vào prompt do thiếu catalog filter
                                              [planner_agent]
                                                     │
                                                     ▼
                                            [expression_agent]
                                                     │ ◄─── ❌ ĐIỂM GÃY 2b: GENERATION_BLOCKED (Iter 4 & 5)
                                                     ▼      bị vỡ do catalog thiếu actual_eps
                                            [static_validate]
                                                     │
                                                     ▼
                                                  [dedupe]
                                                     │
                                                     ▼
                                            [browser_simulate] ◄─── ❌ ĐIỂM GÃY 1: Crash run tại Iter 6!
                                                     │              ALLOCATION_CONTRACT_THEME_MISSING
                                                     ▼              (Xung đột ADR-200/201 vs fail-closed)
                                                 [evaluate]
                                                     │ ◄─── ❌ ĐIỂM GÃY 4: 56.8% candidate bị loại do
                                                     ▼      vi phạm CONCENTRATED_WEIGHT (29/51)
                                                 [analyze]
                                                     │ ◄─── ❌ ĐIỂM GÃY 7: Đốt 1.08M tokens văn xuôi
                                                     ▼      finding_synthesis_reflection vô bổ
                                            [research_decision]
                                             │               ▲
                   NEAR_PASS ┌───────────────┴───────────────┤
                             ▼                               │
                      [optimize_agent] ──────────────────────┘
                             │ ◄─── ❌ ĐIỂM GÃY 3: Dịch bệnh cú pháp! Gọi SyntaxRepair 82 lần
                             │      (41.6% LLM calls, cháy 47.1 phút) do AST depth > 10
                             ▼
                     [robustness_agent] (Candidate RR6Egerd: 6/6 pass, Sharpe 2.10, Fitness 1.24)
                             │
                             ▼
                      [promotion_agent] (PROMOTED, confidence 0.98, pass 4 gates)
                             │
                             ▼
                     [submit_preflight] ──► [persist_memory] (COMPLETED_WITHOUT_SUBMISSION)
                             │                          ▲
                             │                          │ ❌ ĐIỂM GÃY 5: Alpha tinh hoa RR6Egerd bị
                             └──────────────────────────┘      bỏ rơi; không ghi vào submission_operations
                                                               (CLI manual submit không tìm thấy)
                             
        [Lặp nội bộ 27 vòng trong worldquant:iteration-3 kéo dài 5h21m] ◄─── ❌ ĐIỂM GÃY 6: Mất đồng bộ trace!
```

---

## 3. Bóc Tách Chi Tiết 7 Điểm Gãy Hệ Thống

### ❌ Điểm Gãy 1: Fatal Block Tại Iteration 6 — Xung Đột Hợp Đồng Theme Cũ Với Kiến Trúc Dataset-Driven Mới
- **Bằng chứng Trace & DB:**
  - Lúc `2026-10-08 21:39:36.772861` tại span `browser_simulate`:
    ```json
    "ALLOCATION_CONTRACT_BLOCKED": {
      "reasons": ["ALLOCATION_CONTRACT_THEME_MISSING"],
      "allocation_id": "alloc-ef152703",
      "candidate_id": "candidate-pkt-53fadaaf7d6b-1-a4b117"
    }
    ```
  - State của run chuyển thành `BLOCKED`, toàn bộ tiến trình dừng khẩn cấp.
- **Đối chiếu Codebase:**
  - `src/brain_research/graph/nodes/hypothesis_contract.py:542-544`:
    ```python
    raw_theme = contract.get("selected_theme") or contract.get("theme")
    if not raw_theme:
        return ["ALLOCATION_CONTRACT_THEME_MISSING"]
    ```
  - **Nguyên nhân gốc rễ:** Cam kết ADR-200 (`fa097c9`) và ADR-201 (`1c24586`) đã gỡ bỏ hoàn toàn việc phân bổ cứng theo theme ("eliminate rigid theme legacy", "purge of static theme mappings", chuyển sang pure dataset-driven exploration), khiến `selected_theme` hợp lệ là `None`. Tuy nhiên, node `_allocation_contract_mismatches` chưa được cập nhật quy chuẩn này, vẫn fail-closed nếu thiếu theme.

### ❌ Điểm Gãy 2: Ảo Giác Trường Dữ Liệu Tại Data Cartographer Khiến Iteration 4 & 5 Bị `GENERATION_BLOCKED`
- **Bằng chứng Trace & DB:**
  - Tại Iteration 4 & 5 (21:37:19 - 21:38:10):
    - `data_cartographer_agent` / `llm:DataCartographyContract:finalize` trả về trường: `actual_eps` và `eps_mean`.
    - Prompt `GeneratedAlphaBatch` bị nạp: `Allowed fields by Category: - FUNDAMENTAL_BASIC: actual_eps...`.
    - LLM sinh ra 3 biểu thức có `actual_eps`.
    - Sau đó `expression_agent` kiểm tra catalog và báo lỗi:
      ```json
      "GENERATION_BLOCKED": {
        "reason": "NO_VALID_GENERATION_CANDIDATE",
        "rejection_reasons": {"invalid_syntax": 3, "semantic_admission_failed": 1},
        "rejection_diagnostics": [{"detail": "field is not in catalog: actual_eps"}]
      }
      ```
    - Cả 2 iteration bị hủy bỏ mà không có candidate nào được mô phỏng.
- **Đối chiếu Codebase:**
  - `src/brain_research/agents/data_cartographer/agent.py`:
    Khi nhận kết quả `DataCartographyContract` từ LLM qua `complete_json` hoặc `model_validate_json`, không hề có bước lọc giao tập bắt buộc:
    `[f for f in contract.final_selected_fields if f in catalog.field_names]`.
    Trường ảo giác lọt thẳng vào `state.selected_prompt_fields` và `state.allocation_contract`.

### ❌ Điểm Gãy 3: "Dịch Bệnh" Vi Phạm Cú Pháp & Bùng Nổ Chi Phí — 82 Lần Gọi `llm:SyntaxRepairResponse`
- **Bằng chứng Trace & DB:**
  - Tổng cộng **82 lượt gọi** `llm:SyntaxRepairResponse` (chiếm 41.6% trong tổng số 197 lượt gọi LLM).
  - Xuất phát từ: `optimize_agent` (46 lượt) và `research_decision` (36 lượt).
  - Tiêu tốn **391,103 tokens** và **2,826 giây (~47.1 phút)** chỉ để vá biểu thức.
  - Phân loại lỗi cú pháp:
    1. **41 lần:** `Compiler validation errors: ['expression depth 11 exceeds limit 10']` (Vượt quá độ sâu AST tối đa 10).
    2. **21 lần:** `Compiler validation errors: ['HETEROGENEOUS_QUANTILE_ALIGNMENT: Arithmetic subtract combines bounded quantile rank space with unranked continuous space']`.
    3. **4 lần:** `EXCESSIVE_GROUP_OPERATOR_NESTING: group operator nesting depth (3 > 2)`.
    4. **3 lần:** `EXCESSIVE_RANK_NESTING: excessive nested rank depth (3 > 2)`.
- **Đối chiếu Codebase:**
  - `src/brain_research/application/optimizer.py` và `AlphaRefinement`:
    Bộ biến dị AST của optimizer và prompt gợi ý của LLM liên tục bọc thêm các hàm toán học (như `ts_decay_linear`, `group_neutralize`, `ts_zscore`, `divide`) xung quanh biểu thức gốc vốn đã có độ sâu 6-8, khiến độ sâu vượt qua ngưỡng 10 của WorldQuant Brain. Hệ thống không có bước tự động gọt tỉa (AST prune / flattening) trước khi validate, dẫn tới việc kích hoạt vòng lặp vá lỗi LLM tốn kém.

### ❌ Điểm Gãy 4: Vấn Nạn Trọng Số Tập Trung (`CONCENTRATED_WEIGHT`) Loại Bỏ 56.8% Alpha Tiềm Năng
- **Bằng chứng Trace & DB:**
  - 29 trên 51 candidates mô phỏng bị đánh rớt kèm lý do `CONCENTRATED_WEIGHT` / `WQ_CHECK_FAILED:CONCENTRATED_WEIGHT`.
  - Rất nhiều alpha đạt hiệu suất tài chính cao:
    - Alpha `786Lzlo2`: Sharpe 1.29, Fitness 0.54 (Trượt CONCENTRATED_WEIGHT)
    - Alpha `GrOWbJax`: Sharpe 1.31, Fitness 0.58 (Trượt CONCENTRATED_WEIGHT)
    - Alpha `LLZMNaNe`: Sharpe 1.34, Fitness 0.63 (Trượt CONCENTRATED_WEIGHT)
    - Alpha `ZYAQbq23`: Sharpe 1.33, Fitness 0.64 (Trượt CONCENTRATED_WEIGHT)
    - Alpha `leKAKNOl`: Sharpe 1.36, Fitness 0.69 (Trượt CONCENTRATED_WEIGHT)
    - Alpha `wpbQW7Qx`: Sharpe 1.41, Fitness 0.71 (Trượt CONCENTRATED_WEIGHT)
    - Alpha `wpbQAqQ1`: Sharpe 1.37, Fitness 0.69 (Trượt CONCENTRATED_WEIGHT)
    - Alpha `O08AAlG7`: Sharpe 1.44, Fitness 0.53 (Trượt CONCENTRATED_WEIGHT)
- **Đối chiếu Codebase:**
  - Các biểu thức này sử dụng mẫu `group_neutralize(divide(subtract(ts_zscore(...))))`. Hàm `divide` và `ts_zscore` không có rank bọc ngoài hoặc không có trần/sàn ngoại lai (outlier truncation) khiến giá trị tín hiệu của vài mã cổ phiếu lớn áp đảo toàn bộ danh mục, kích hoạt lỗi vi phạm phân bổ trọng số của WorldQuant Brain.

### ❌ Điểm Gãy 5: Alpha Tinh Hoa `RR6Egerd` (Sharpe 2.10, Fitness 1.24) Bị Bỏ Rơi Không Nộp Được
- **Bằng chứng Trace & DB:**
  - Candidate `candidate-pkt-3a3d8c2c1f1f-2-23e58d-opt-s1v0` (Alpha ID: `RR6Egerd`):
    - Sharpe: 2.10, Fitness: 1.24, Turnover: 34.17%, Returns: 11.82%, Margin: 6.92 bps, PnL: $5,847,475.
    - Robustness Agent: 6/6 cấu hình vượt qua (Sharpe 1.97 - 2.16, pass rate 100%, confidence 0.98).
    - Promotion Agent: `stage: PROMOTED`, `promoted: true`.
    - Tuy nhiên, `submit_preflight` kiểm tra `autonomous_submit_enabled: false` (chính sách an toàn mặc định), lập tức đặt `status: COMPLETED_WITHOUT_SUBMISSION` và kết thúc mà **không ghi nhận bản ghi nào vào bảng `submission_operations`**.
- **Đối chiếu Codebase:**
  - `src/brain_research/graph/nodes/decision_promotion.py:781-787`:
    Khi `autonomous_submit_enabled` là `False`, node trả về ngay mà không lưu trữ đối tượng `SubmissionRecord` ở trạng thái chờ duyệt (`PENDING_MANUAL_APPROVAL` hoặc `HARVESTED`).
    Hệ quả: Khi người dùng chạy lệnh kiểm tra thủ công:
    `uv run python main.py approve-submit RR6Egerd`
    Hệ thống phải tạo một request giả định ad-hoc (`manual-approve-RR6Egerd`) vì không tìm thấy metadata submission gốc từ run.

### ❌ Điểm Gãy 6: Mất Đồng Bộ Quan Sát Giữa Langfuse và SQLite (Treo Span 5 Giờ 21 Phút)
- **Bằng chứng Trace & DB:**
  - Trong khi SQLite phân tách thành 11 iterations (`iteration-1` đến `iteration-11`), thì trên Langfuse chỉ có 6 iterations.
  - Observation `worldquant:iteration-3` trên Langfuse kéo dài từ `16:09:42` đến `21:31:28` (**5 giờ 21 phút**), gom toàn bộ 221 observations (27 lần simulate, 23 lần evaluate, 13 lần optimize, 10 lần robustness) vào chung một span khổng lồ.
- **Đối chiếu Codebase:**
  - `src/brain_research/application/tracing.py` và `src/brain_research/graph/autonomous.py`:
    `trace_iteration` chỉ được kích hoạt một lần duy nhất trước khi gọi `graph.invoke()`. Tuy nhiên, bên trong đồ thị LangGraph, nút `research_decision` quay vòng lại `optimize_agent` và `expression_agent` tới 23 vòng mà không mở thêm span iteration con. Điều này khiến viễn trắc mất khả năng theo dõi tiến độ theo từng vòng lặp con.

### ❌ Điểm Gãy 7: Lãng Phí Hơn 1 Triệu Tokens Vào `finding_synthesis_reflection` Văn Xuôi Không Định Hướng
- **Bằng chứng Trace & DB:**
  - `llm:finding_synthesis_reflection` chạy 44 lần, tiêu tốn **1,085,115 tokens** (chiếm 53.8% tổng tokens toàn bộ trace) và 11.5 phút latency.
  - Mỗi lần thất bại, node này sinh ra các bài luận văn xuôi dài hàng trăm chữ về nguyên nhân kinh tế, nhưng nội dung này chỉ được đẩy vào danh sách `findings` mà không được chuyển đổi thành các ràng buộc AST cụ thể (như: giới hạn độ sâu, bắt buộc dùng rank ngoài, loại trừ toán tử gây concentrated weight) cho các lượt sinh tiếp theo.

---

## 4. Kế Hoạch Khắc Phục Chuẩn Dev Rules Dự Án

| Điểm Gãy | Giải Pháp Triệt Để | File Cần Tác Động |
|---|---|---|
| **1. Theme Contract Mismatch** | Cho phép `selected_theme` là `None` trong `_allocation_contract_mismatches` khi chạy chế độ dataset-driven / v2 exploration (khớp với ADR-200/201). | `src/brain_research/graph/nodes/hypothesis_contract.py` |
| **2. Field Hallucination** | Bổ sung lớp lọc bắt buộc trong `DataCartographerAgent`: loại bỏ mọi field không nằm trong `catalog.field_names` trước khi trả về `DataCartographyContract`. | `src/brain_research/agents/data_cartographer/agent.py` |
| **3. Bùng Nổ Syntax Repair (82 calls)** | 1. Tự động áp dụng AST Simplification & Pruning trước khi gửi validate; 2. Bổ sung luật cấm vượt quá depth 9 ngay trong prompt optimizer. | `src/brain_research/application/optimizer.py`, `src/brain_research/domain/ast/transformers.py` |
| **4. Concentrated Weight** | Bổ sung luật Anti-Concentration trong prompt và AST sanitizer: tự động bọc `rank()` hoặc `group_rank()` ở tầng ngoài cùng khi biểu thức chứa `ts_zscore` hoặc `divide`. | `src/brain_research/application/generation/generator.py` |
| **5. Alpha Tinh Hoa Bị Bỏ Rơi** | Khi `autonomous_submit_enabled=False`, `submit_preflight` vẫn phải lưu bản ghi `SubmissionOperationRecord` với trạng thái `PENDING_MANUAL_APPROVAL` để theo dõi và duyệt nộp qua CLI. | `src/brain_research/graph/nodes/decision_promotion.py` |
| **6. Mất Đồng Bộ Tracing 5h21m** | Phát sinh span con `iteration_cycle` mỗi khi `research_decision` lặp lại chu trình sinh/tối ưu hóa bên trong LangGraph. | `src/brain_research/application/tracing.py`, `src/brain_research/graph/autonomous.py` |
| **7. Lãng Phí Reflection Tokens** | Cắt giảm prompt reflection, chuyển đổi kết quả reflection thành cấu trúc `ReflectionDirectives` ngắn gọn thay vì văn xuôi dài dòng. | `src/brain_research/graph/nodes/decision_nodes.py` |
