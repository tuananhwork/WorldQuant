# Kế hoạch Triển khai & Kiểm chứng: Kiến trúc Nghiên cứu Alpha Hai Băng tần & Vệ sinh Ngữ cảnh Bộ nhớ (Dual-Band Research Architecture & Memory Sanitization Plan)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-07  
**Mục tiêu:** Thiết lập kế hoạch chi tiết 5 giai đoạn theo phương pháp TDD (Red -> Green -> Refactor) để hiện thực hóa Kiến trúc Nghiên cứu Alpha Hai Băng tần (Band 1: Stateless Exploration vs Band 2: Stateful MCTS Exploitation) và Vệ sinh Ngữ cảnh Bộ nhớ (Memory Context Sanitization), đảm bảo giảm >80% token overhead, triệt tiêu false positive theme lockout, bảo vệ toán tử nguyên thủy và loại bỏ hoàn toàn phantom fields.  
**Nguồn tham chiếu:**
- `docs/decisions/worldquant-brain-dual-band-research-and-memory-sanitization.md`
- `docs/specs/worldquant-brain-dual-band-research-and-memory-sanitization.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `src/brain_research/graph/autonomous.py`
- `src/brain_research/application/generation.py`
- `src/brain_research/application/context_compiler.py`
- `src/brain_research/domain/cartography.py`
- `src/brain_research/domain/alpha.py`
- `src/brain_research/benchmark/agents.py`
**Phạm vi (Scope):**
- **Giai đoạn 1:** Vệ sinh bộ nhớ ngắn hạn `_build_prior_feedback` (nén single-line, AST deduplication, top 2 items, giảm token >80%).
- **Giai đoạn 2:** Nâng cấp ngưỡng bão hòa Theme trong `cartography.py` từ `N >= 5` lên `N >= 20`.
- **Giai đoạn 3:** Vệ sinh `context_compiler.py` (lọc phantom fields, bảo vệ primitive building blocks, giới hạn negative constraints `depth >= 3`).
- **Giai đoạn 4:** Xây dựng router phân luồng Hai Băng tần trong `autonomous.py` và `generation.py` (Band 1 phi trạng thái vs Band 2 MCTS kích hoạt khi `Sharpe >= 1.0` hoặc `Fitness >= 0.8`).
- **Giai đoạn 5:** Kiểm thử toàn diện TDD, đo lường token, kiểm tra lint ruff, mypy type-check và thu thập bằng chứng nghiệm thu (Evidence bundle).
**Giả định (Assumptions):**
- Toàn bộ quy trình triển khai tuân thủ chu trình TDD nghiêm ngặt, giữ mức test coverage >= 80%.
- Cơ chế AST Fingerprint Deduplication tại backend hoạt động độc lập và không phụ thuộc vào LLM in-context memory.
- Việc phân tách băng tần không làm thay đổi các safety gates hiện có (Submit Verification Protocol, Quota Guard, Policy Thresholds).
**Hợp đồng & Giao diện Kỹ thuật (Contracts):**
- Tuân thủ 100% các hợp đồng dữ liệu đã định nghĩa tại `docs/specs/worldquant-brain-dual-band-research-and-memory-sanitization.md`.
**Tiêu chí Chấp thuận Nghiệm thu (Acceptance Criteria):**
- **AC-1:** `_build_prior_feedback` chỉ sinh tối đa 2 items ngắn gọn dạng single-line, loại bỏ các mục trùng lặp AST fingerprint; số lượng token của khối này giảm >80%.
- **AC-2:** `cartography.is_theme_saturated()` không trả về `True` khi `count < 20` (tránh khóa non theme).
- **AC-3:** `_build_correlation_feedback` không chứa trường dữ liệu nằm ngoài active catalog; các toán tử nguyên thủy (`ts_decay_linear`, `rank`, `ts_mean`, `zscore`) không bao giờ bị đưa vào câu cấm.
- **AC-4:** Band 1 hoạt động phi trạng thái, sinh ứng viên đa dạng; Band 2 chỉ kích hoạt khi ứng viên đạt `Sharpe >= 1.0` hoặc `Fitness >= 0.8`.
- **AC-5:** Tất cả unit test mới và hiện có đều vượt qua (100% pass), ruff check sạch và mypy không phát hiện lỗi kiểu dữ liệu.
**Rủi ro & Biện pháp Giảm thiểu (Risks & Mitigations):**
- *Rủi ro:* Cắt giảm feedback trong Band 1 khiến LLM sinh lại công thức đã thử.  
  *Biện pháp:* Chốt chặn AST Fingerprint Gate tại backend phát hiện trùng trong <1ms và từ chối ngay tại máy local.
- *Rủi ro:* Tăng ngưỡng bão hòa theme lên 20 có thể làm chậm quá trình luân chuyển qua các theme mới.  
  *Biện pháp:* Dynamic Multi-Armed Bandit (MAB) Roulette và Pareto scoring tiếp tục điều tiết trọng số khám phá dựa trên xác suất thành công.
**Điều kiện Hoàn tác & Dừng (Rollback & Stop Conditions):**
- Hoàn tác tức thời cấu hình nếu phát hiện lỗi logic router làm tắc nghẽn luồng xử lý hoặc suy giảm chất lượng alpha sinh ra.
- Dừng khẩn cấp bằng lệnh `uv run python main.py emergency-stop` nếu phát hiện lặp vô hạn hoặc vi phạm quota sàn.
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Lead Quantitative Architect (WorldQuant BRAIN Platform)  
**Change log:** 2026-09-07 — Phê duyệt kế hoạch triển khai và kiểm thử 5 giai đoạn cho kiến trúc Dual-Band và Memory Sanitization.

---

## 1. Bản đồ Lộ trình Triển khai (Phases Roadmap)

```
┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
│ Giai đoạn 1: Vệ sinh Bộ nhớ Phản hồi (_build_prior_feedback Sanitization)                        │
│ - TDD: Viết test cho format single-line, AST dedup, top-2 items, token reduction > 80%           │
│ - Refactor _build_prior_feedback trong generation.py                                             │
└───────────────────────────────────────────────┬──────────────────────────────────────────────────┘
                                                │
                                                ▼
┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
│ Giai đoạn 2: Nâng cấp Ngưỡng Bão hòa Theme trong Cartography (N >= 20)                           │
│ - TDD: Viết test xác minh không bão hòa khi N < 20, chỉ bão hòa khi count >= 20 & ratio >= 0.40  │
│ - Cập nhật get_theme_saturation_score trong cartography.py                                       │
└───────────────────────────────────────────────┬──────────────────────────────────────────────────┘
                                                │
                                                ▼
┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
│ Giai đoạn 3: Vệ sinh Phản hồi Tương quan & Bảo vệ Toán tử Nguyên thủy                            │
│ - TDD: Viết test lọc phantom fields và bảo vệ primitive operators (ts_decay_linear, rank...)     │
│ - Cập nhật context_compiler.py (Negative constraints depth >= 3)                                 │
└───────────────────────────────────────────────┬──────────────────────────────────────────────────┘
                                                │
                                                ▼
┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
│ Giai đoạn 4: Hiện thực hóa Kiến trúc Hai Băng tần (Dual-Band Orchestration)                       │
│ - TDD: Viết test cho Band 1 (Stateless Exploration) & Band 2 (MCTS Sharpe >= 1.0 / Fitness >= 0.8)│
│ - Cập nhật autonomous.py và router LangGraph                                                     │
└───────────────────────────────────────────────┬──────────────────────────────────────────────────┘
                                                │
                                                ▼
┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
│ Giai đoạn 5: Kiểm thử Hệ thống Toàn diện, Benchmarking & Handoff Evidence                        │
│ - Chạy test suite đầy đủ, đo lường token giảm thiểu, ruff check, mypy strict type check          │
│ - Lập tài liệu bàn giao nghiệm thu kèm bằng chứng thực thi                                       │
└──────────────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Kế hoạch Chi tiết Từng Giai đoạn (Detailed Phase Breakdown)

### Giai đoạn 1: Vệ sinh Bộ nhớ Phản hồi (`_build_prior_feedback`)
1. **Mục tiêu:** Rút gọn khối feedback phản hồi trong prompt, loại bỏ trùng lặp AST fingerprint, giới hạn tối đa 2 items và chuyển sang định dạng single-line chuẩn mực.
2. **Các bước thực hiện (TDD):**
   - **Bước 1.1 (Red):** Tạo file test `tests/unit/test_memory_sanitization.py`:
     - Test kiểm tra số lượng mục phản hồi không vượt quá 2 (`len(items) <= 2`).
     - Test kiểm tra khử trùng lặp các biểu thức có cùng AST Fingerprint (ví dụ `rank(close / open)` và `rank(close / open)`).
     - Test đo lường độ dài ký tự và số token của feedback string (giảm $ge 80%$ so với template cũ).
     - Test xác nhận định dạng single-line không chứa các khối văn xuôi dài dòng.
   - **Bước 1.2 (Green):** Refactor hàm `_build_prior_feedback` trong `src/brain_research/application/generation.py`:
     - Tích hợp `seen_fingerprints: set[str]` để deduplicate ngay khi nạp `items_to_format`.
     - Giới hạn `top_k = 2` trong `query_relevant_feedback`.
     - Định dạng output dạng 1 dòng duy nhất cho mỗi item: `- [FAILED - <MetricReason>]: '<Expression>' -> <ActionableHint>`.
   - **Bước 1.3 (Refactor & Check):** Chạy kiểm thử `uv run pytest tests/unit/test_memory_sanitization.py -q`.

---

### Giai đoạn 2: Nâng cấp Ngưỡng Bão hòa Theme trong Cartography (`N >= 20`)
1. **Mục tiêu:** Loại bỏ hoàn toàn tình trạng false positive lockout khi khám phá các theme mới, nâng ngưỡng bão hòa lên $N ge 20$.
2. **Các bước thực hiện (TDD):**
   - **Bước 2.1 (Red):** Thêm test cases vào `tests/unit/test_cartography_saturation.py` hoặc `tests/unit/test_portfolio_discovery.py`:
     - Test với `count = 5, total = 10` -> `get_theme_saturation_score < 0.60` và `is_theme_saturated == False`.
     - Test với `count = 19, total = 30` -> `is_theme_saturated == False`.
     - Test với `count = 20, total = 40 (ratio = 0.50)` -> `is_theme_saturated == True`.
   - **Bước 2.2 (Green):** Cập nhật hàm `get_theme_saturation_score` trong `src/brain_research/domain/cartography.py`:
     - Thay đổi mẫu số từ `3.0` thành `20.0`.
     - Điều kiện kích hoạt bão hòa: `count >= 20 and ratio >= 0.40`.
   - **Bước 2.3 (Refactor & Check):** Chạy kiểm thử `uv run pytest tests/unit/test_cartography_saturation.py -q`.

---

### Giai đoạn 3: Vệ sinh Phản hồi Tương quan & Bảo vệ Toán tử Nguyên thủy
1. **Mục tiêu:** Lọc sạch các trường phantom không có trong active catalog và bảo vệ các building blocks cơ bản khỏi bị cấm oan trong prompt.
2. **Các bước thực hiện (TDD):**
   - **Bước 3.1 (Red):** Tạo test trong `tests/unit/test_context_compiler_sanitization.py`:
     - Test với danh sách `toxic_denominators` chứa trường hợp lệ (`volume`) và phantom field (`unlisted_alt_metric`) -> Chỉ `volume` được giữ lại.
     - Test với danh sách `seen_skeletons` chứa `ts_decay_linear(...)`, `rank(...)` -> Xác nhận không có dòng cấm `DO NOT generate expressions matching: ts_decay_linear(...)`.
     - Test với cây phức hợp `ts_decay_linear(rank(ts_delta(close, 5)), 10)` (độ sâu $ge 3$) -> Ràng buộc cấm được tạo chính xác.
   - **Bước 3.2 (Green):** Cập nhật hàm `_build_correlation_feedback` trong `src/brain_research/application/context_compiler.py`:
     - Lọc danh sách denominators theo `active_catalog_fields`.
     - Thêm bộ lọc kiểm tra `extract_ast_depth(skeleton) >= 3` và loại trừ tập `PRIMITIVE_OPERATORS`.
   - **Bước 3.3 (Refactor & Check):** Chạy kiểm thử `uv run pytest tests/unit/test_context_compiler_sanitization.py -q`.

---

### Giai đoạn 4: Hiện thực hóa Kiến trúc Hai Băng tần (Dual-Band Orchestration)
1. **Mục tiêu:** Tách biệt luồng sinh giả thuyết mới (Band 1: Stateless) và luồng khai thác tối ưu hóa cục bộ (Band 2: Stateful MCTS).
2. **Các bước thực hiện (TDD):**
   - **Bước 4.1 (Red):** Tạo test trong `tests/unit/test_dual_band_research.py`:
     - Test luồng sinh Band 1: Xác nhận prompt sinh alpha mới từ arXiv paper không chứa bất kỳ công thức thất bại nào từ memory.
     - Test kích hoạt Band 2: Ứng viên có `Sharpe = 0.85, Fitness = 0.50` -> Không vào Band 2; Ứng viên có `Sharpe = 1.10` hoặc `Fitness = 0.85` -> Chuyển vào Band 2 MCTS queue với đầy đủ phả hệ đơn tuyến.
     - Test AST Fingerprint Gate: Biểu thức tương đương hoán vị sinh ra từ Band 1/2 bị chặn ngay tại backend gate.
   - **Bước 4.2 (Green):** Cập nhật `src/brain_research/graph/autonomous.py` và `src/brain_research/application/generation.py`:
     - Bổ sung logic phân nhánh trong node `screening_evaluate` và `hypothesis_generate`.
     - Kết nối `Band2ExploitationEngine` với phả hệ `promising_alphas`.
     - Tích hợp chốt chặn `validate_fingerprint_gate` trước mọi lệnh mô phỏng.
   - **Bước 4.3 (Refactor & Check):** Chạy kiểm thử `uv run pytest tests/unit/test_dual_band_research.py -q`.

---

### Giai đoạn 5: Kiểm thử Hệ thống Toàn diện & Thu thập Bằng chứng
1. **Mục tiêu:** Chạy toàn bộ test suite, kiểm tra lint/type safety và lập báo cáo bàn giao.
2. **Các lệnh kiểm thử thực thi:**
   ```bash
   # 1. Chạy toàn bộ unit test nhanh
   uv run pytest tests/unit -m "not slow" -q

   # 2. Chạy toàn bộ test suite và đo lường độ bao phủ (coverage >= 80%)
   uv run pytest -q

   # 3. Kiểm tra định dạng và quy chuẩn mã nguồn (Ruff Linter)
   uv run ruff check src tests main.py

   # 4. Kiểm tra an toàn kiểu dữ liệu tĩnh (Mypy Strict Type Check)
   uv run mypy src/brain_research main.py

   # 5. Kiểm tra tính toàn vẹn cú pháp bytecode (Python Compileall)
   uv run python -m compileall -q src tests main.py
   ```

---

## 3. Tiêu chí Bàn giao & Bằng chứng Nghiệm thu (Handoff Artifacts)

Khi hoàn thành việc triển khai, bộ bằng chứng nghiệm thu bắt buộc phải bao gồm:
1. **Đường dẫn tài liệu cập nhật:**
   - Decision 33: `docs/decisions/worldquant-brain-dual-band-research-and-memory-sanitization.md`
   - Technical Spec: `docs/specs/worldquant-brain-dual-band-research-and-memory-sanitization.md`
   - Implementation Plan: `docs/plans/worldquant-brain-dual-band-research-and-memory-sanitization.md`
   - Decision Timeline Index: `docs/decisions/README.md`
2. **Bằng chứng Kiểm thử & Chất lượng Mã nguồn:**
   - Kết quả đầu ra của `pytest` xác nhận 100% test cases passed.
   - Kết quả đầu ra của `ruff` (0 errors).
   - Kết quả đầu ra của `mypy` (0 errors).
   - Bảng so sánh token usage xác nhận mức giảm $>80%$ tại khối `_build_prior_feedback`.
