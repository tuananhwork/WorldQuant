---
name: observe-trace
description: Deterministic inspection and forensic debugging of Langfuse Trace IDs and Observation IDs for autonomous alpha research runs. Make sure to use this skill whenever the user or system provides a Trace ID (32-char) or Observation ID (16-char), or asks to inspect, observe, audit, or debug an alpha research run, LangGraph execution tree, candidate lifecycle, simulation failure, or optimizer steps, even if they do not explicitly say "observe trace". Never dump raw JSON or scan huge terminal logs; always use this skill to run deterministic inspection commands.
metadata:
  origin: WorldQuant Brain Autonomous Research
---

# Observe Trace: Langfuse Inspection & Diagnostic Playbook

Use this skill when auditing, observing, or debugging an autonomous research run using its **Trace ID** or **Observation ID**.

This skill guarantees **zero context overflow** and deterministic evidence by executing `scripts/observe_trace.py` via `uv run python` instead of dumping multi-megabyte JSON payloads into the agent context.

---

## The Golden Rules

1. **Never dump raw API JSON or parse logs blindly**: An autonomous research trace contains 50 to 250+ observations and tens of megabytes of JSON. Always inspect through `scripts/observe_trace.py`.
2. **Follow the 3-Phase Diagnostic Playbook**:
   - **Phase 1: Quick Scan**: Get the big picture (duration, total cost, simulation outcomes, top alphas).
   - **Phase 2: Target Isolation**: Isolate the failing node, specific alpha candidate, or error spans.
   - **Phase 3: Deep Dive & Causality**: Read exact prompts, FastExpr expressions, simulation metrics, and trace causality (ancestors/children).
3. **Evidence-Based Reporting**: Report concrete numbers (Sharpe, Fitness, Turnover, latency, rejection codes). Never guess why an alpha failed.

---

## Three-Phase Diagnostic Playbook

```
                         GẶP TRACE ID / OBSERVATION ID
                                       │
                                       ▼
                  PHASE 1: SCAN TỔNG QUAN (QUICK SCAN)
                  Chạy: uv run python scripts/observe_trace.py <ID> --summary
                  • Nắm: Thời lượng, chi phí, số lượng candidates, số simulations.
                  • Đánh giá: Có simulation nào pass không? Top Sharpe là bao nhiêu?
                                       │
                                       ▼
                  PHASE 2: ĐỊNH VỊ ĐIỂM NÓNG (TARGET ISOLATION)
                  ┌────────────────────┬────────────────────┐
                  ▼                    ▼                    ▼
           Trace bị lỗi/timeout    Muốn xem luồng DAG   Muốn soi 1 Alpha cụ thể
           --errors                --tree --depth 2     --candidate <candidate_id>
                                       │
                                       ▼
                  PHASE 3: SOI CHI TIẾT & CAUSALITY (DEEP DIVE)
                  • Soi chi tiết node:   --obs <obs_id>
                  • Truy vết ngược cha:  --ancestors (Ai gọi node này?)
                  • Mở rộng nhánh con:   --children  (Node này đã làm những gì?)
```

---

## CLI Command Reference

All commands run via `uv run python scripts/observe_trace.py <TARGET_ID>`:

### 1. Overview & Summary
```bash
# Hiển thị KPI, tổng chi phí LLM, xếp hạng Top Candidates & Top Optimizer Variants kèm Alpha ID
uv run python scripts/observe_trace.py <TRACE_ID> --summary
```

### 2. Execution Tree (LangGraph Hierarchy)
```bash
# Xem cây phân cấp tổng thể (giới hạn độ sâu 2 tầng để tránh ngập mắt)
uv run python scripts/observe_trace.py <TRACE_ID> --tree --depth 2

# Xem chi tiết toàn bộ các tầng (bao gồm từng cuộc gọi LLM generation)
uv run python scripts/observe_trace.py <TRACE_ID> --tree

# Lọc cây theo loại node hoặc tên
uv run python scripts/observe_trace.py <TRACE_ID> --tree --filter-type AGENT
uv run python scripts/observe_trace.py <TRACE_ID> --tree --filter-name simulate_alpha
```

### 3. Vòng Đời Của Một Alpha Candidate
```bash
# Xem toàn bộ hành trình 19+ bước từ lúc sinh ra đến mô phỏng, đánh giá và optimizer (kèm link WQB)
uv run python scripts/observe_trace.py <TRACE_ID> --candidate <CANDIDATE_ID>
```

### 4. Giám Sát Thời Gian Thực (Active Run Monitoring)
```bash
# Xem N observation mới nhất của tiến trình đang chạy ngầm (mặc định 10)
uv run python scripts/observe_trace.py <TRACE_ID> --recent
uv run python scripts/observe_trace.py <TRACE_ID> --recent 20
```

### 5. Lọc Lỗi & Thất Bại (Failures & Timeouts)
```bash
# Quét toàn bộ trace để tìm node bị ERROR, WARNING, BROWSER_TIMEOUT hoặc check thất bại
uv run python scripts/observe_trace.py <TRACE_ID> --errors
```

### 6. Quét Toàn Bộ LLM Calls (Telemetry & Invocations)
```bash
# Liệt kê tất cả các lượt gọi LLM trong trace kèm model, latency, tokens, cost và output preview
uv run python scripts/observe_trace.py <TRACE_ID> --llm

# Lọc các lần gọi LLM theo tên (ví dụ: chỉ xem các lần gọi AlphaRefinement)
uv run python scripts/observe_trace.py <TRACE_ID> --llm --filter-name AlphaRefinement
```

### 7. Soi Chi Tiết Một Observation / LLM Node (Hỗ Trợ Short ID Prefix)
```bash
# Soi trực tiếp qua Observation ID (hỗ trợ cả ID đầy đủ lẫn tiền tố 6-8 ký tự từ cây tree)
uv run python scripts/observe_trace.py <OBS_ID_OR_PREFIX>

# Soi với toàn bộ nội dung không cắt ngắn (dùng khi cần đọc nguyên văn prompt/expression)
uv run python scripts/observe_trace.py <OBS_ID_OR_PREFIX> --full

# Chỉ trích xuất riêng Prompt & Context thô không escape (để copy/paste hoặc tái lập lỗi)
uv run python scripts/observe_trace.py <OBS_ID_OR_PREFIX> --prompt

# Chỉ trích xuất riêng kết quả Completion của LLM
uv run python scripts/observe_trace.py <OBS_ID_OR_PREFIX> --output-only
```

### 8. Truy Vết Nhân Quả (Causality Chain)
```bash
# Truy vết ngược lên gốc: Node này sinh ra từ đâu? Ai là caller?
uv run python scripts/observe_trace.py <OBS_ID> --ancestors

# Mở rộng cây con xuống dưới: Node này đã gọi những sub-spans hoặc LLMs nào?
uv run python scripts/observe_trace.py <OBS_ID> --children
```

---

## Domain Metrics Interpretation Guide

Khi phân tích kết quả trả về từ `scripts/observe_trace.py`:

| Chỉ số / Trạng thái | Ngưỡng / Ý nghĩa | Hướng xử lý |
| :--- | :--- | :--- |
| **`Sharpe >= 1.25` & `Fitness >= 1.0`** | Đạt chuẩn WorldQuant Brain IS qualification | Kiểm tra tiếp Turnover (1% - 70%) và Margin (>= 10 bps). |
| **`THRESHOLD_FAILED:fitness`** | Fitness dưới ngưỡng chính sách | Cần tối ưu decay, neutralization hoặc thêm rank scaling. |
| **`THRESHOLD_FAILED:sharpe`** | Sharpe ratio không đủ cao | Cần xem xét kết hợp tín hiệu phụ hoặc cải thiện hypothesis. |
| **`BROWSER_TIMEOUT` / `UNKNOWN_EXTERNAL_RESULT`** | Mô phỏng bị treo quá 300s trên nền tảng WQB | Biểu thức quá phức tạp hoặc WQB queue quá tải. |
| **`INHERITED_VARIANTS_UNIMPROVED`** | Optimizer thử nghiệm các biến thể nhưng không vượt qua gốc | Cần chuyển sang Refinement Prompt mới hoặc đổi giả thuyết. |
| **`status=BLOCKED`** | Node LangGraph dừng theo policy hoặc circuit breaker | Kiểm tra lý do block trong output của node kế trước. |

---

## Tham Khảo Thêm
- [trace_patterns.md](references/trace_patterns.md): Sổ tay các tình huống lỗi thường gặp và cách khắc phục.
