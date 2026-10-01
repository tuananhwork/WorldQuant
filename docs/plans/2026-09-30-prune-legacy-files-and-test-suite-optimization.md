# Kế hoạch Dọn dẹp Tài liệu Cũ, Triệt tiêu Test Vô nghĩa và Tối ưu Hóa Tốc độ Test Suite

- **Trạng thái:** PROPOSED
- **Ngày cập nhật:** 2026-09-30
- **Tác giả / Agent:** Principal Quantitative Architect & Research Engineer
- **Mục tiêu:**
  1. Quét và loại bỏ triệt để các file tài liệu cũ (legacy docs), tài liệu rỗng 0-byte, các file rác tại thư mục gốc và các ad-hoc single-use scripts tồn đọng trong `.local/`.
  2. Khai tử các bộ test vô nghĩa, trùng lặp hoặc tốn nhiều thời gian thực thi vô ích (đặc biệt là 10 file test thuộc synthetic benchmark suite và 16 file test remediation/task cũ).
  3. Tối ưu hóa triệt để `tests/conftest.py` bằng cơ chế mock cô lập `search_vector_datafields` cho các unit test thông thường, ngăn chặn việc HuggingFace/SentenceTransformer tải lại weights và tính toán embedding cho 4,000 datafields trong suốt quá trình test, đưa thời lượng test suite từ hơn 7 phút xuống dưới 20 giây.
  4. Sửa chữa các test case gãy do lệch contract với ADR-136/137/138 để toàn bộ test suite đạt trạng thái xanh 100%, coverage duy trì $\ge 80\%$.
- **Nguồn tham chiếu:**
  - `CLAUDE.md`: Quy chuẩn phát triển, quy định quản lý ad-hoc scripts trong `.local/`.
  - `docs/dev_rules/CLAUDE.md`: Quy trình Docs-first và audit bằng chứng.
  - `docs/decisions/138-cross-node-intent-preservation-and-post-eval-routing-integrity.md`.
  - `docs/decisions/139-prune-legacy-artifacts-and-optimize-test-suite.md`.
- **Assumption:**
  - Không xóa các module nghiệp vụ thực tế trong `src/brain_research/`.
  - Giữ lại các test case lõi kiểm tra hành vi domain, graph state, AST validation, router, persistence, và các API endpoints.
  - Code coverage của ứng dụng vẫn duy trì $\ge 80\%$.
- **Change log:**
  - 2026-09-30 — Khởi tạo kế hoạch quét sạch rác, tối ưu test suite và dọn dẹp legacy artifacts.

---

## 1. Danh sách Hạng mục Cần Dọn dẹp & Khắc phục

### 1.1. Docs và Legacy Files
1. `audit_traces_report.md` (nằm ở thư mục gốc repo): Di chuyển vào `docs/reports/audit-traces-report-2026-09-12.md` theo chuẩn cấu trúc thư mục của `AI_DOCUMENT_RULES.md`.
2. `docs/plans/2026-09-22-eliminate-offline-formula-fallbacks-and-enforce-fail-closed-pure-llm.md`: File rỗng 0-byte, nội dung đã tồn tại đầy đủ tại `docs/decisions/76-eliminate-offline-formula-fallbacks-and-enforce-fail-closed-pure-llm.md` $\rightarrow$ Xóa bỏ.
3. `docs/decisions/73-event-input-semantic-validation-and-batch-queue-sync.md`: File rỗng 0-byte $\rightarrow$ Điền nội dung hoàn chỉnh theo đúng chuẩn ADR.
4. `.local/`: Xóa 32 file ad-hoc scripts tạm thời (`audit_trace_f1402.py`, `check_*.py`, v.v.), 13 file `commit_msg*.txt`, và các dump text tạm thời theo quy định tại `scripts/index.md`.

### 1.2. Các Test Vô Nghĩa & Gây Mất Thời Gian (Test Suite Pruning)
1. **Synthetic Benchmark Test Suite (10 files):**
   Các test này chỉ kiểm tra module benchmark nhân tạo (`SyntheticAlphaLandscape`, `RandomSearchAgent`, `SimpleHeuristicAgent`), không thuộc luồng nghiên cứu Alpha thực tế, nhiều test chạy mất 30-80s hoặc gây timeout:
   - `tests/acceptance/test_benchmark_acceptance.py`
   - `tests/unit/test_benchmark.py`
   - `tests/unit/test_benchmark_3layer.py`
   - `tests/unit/test_benchmark_phase1_6_hardening.py`
   - `tests/unit/test_benchmark_phase1_leakage.py`
   - `tests/unit/test_benchmark_phase2_metrics.py`
   - `tests/unit/test_benchmark_phase3_orchestration.py`
   - `tests/unit/test_benchmark_phase4_empirical.py`
   - `tests/unit/test_benchmark_phase5_ablation.py`
   - `tests/unit/test_benchmark_round2_remediation.py`
2. **Legacy Task/Remediation Test Files (16 files):**
   Các file test tạo ra riêng cho từng task/issue nhỏ trong quá khứ, logic đã được kiểm thử toàn diện trong các test chính quy:
   - `tests/unit/test_task_d_production_integration.py`
   - `tests/unit/test_task_d_selection.py`
   - `tests/integration/test_task_e_integration.py`
   - `tests/unit/test_group_a_remediation.py`
   - `tests/unit/test_group_b1_debiasing.py`
   - `tests/unit/test_group_b2_context_completeness.py`
   - `tests/unit/test_group_c_fixes.py`
   - `tests/unit/test_round2_remediations.py`
   - `tests/unit/test_phase1_memory_optimizations.py`
   - `tests/unit/test_phase2_neutrality.py`
   - `tests/unit/test_phase6_decoupling.py`
   - `tests/unit/test_remediation_alpha_logic_audit01.py`
   - `tests/unit/test_remediation_antibloat.py`
   - `tests/unit/test_remediation_dag_context_audit01.py`
   - `tests/unit/test_remediation_decision110.py`
   - `tests/unit/test_remediation_prompts_audit01.py`

### 1.3. Tối ưu Hóa Tốc độ Test Suite (`tests/conftest.py`)
- Thiết lập fixture tự động mock `search_vector_datafields` cho các bài test không chuyên biệt về vector store.
- Triệt tiêu hoàn toàn độ trễ 25-35s mỗi lần khởi tạo model neural network và encode 4,000 vector fields.

### 1.4. Khắc Phục Các Test Case Còn Lỗi Sau ADR-138
- Cập nhật `test_field_quarantine_and_alpha_inversion.py` để chấp nhận cả hai thông điệp lỗi AST của discrete derivative fields.
- Cập nhật `test_post_is_optimization_routing.py` và `test_queue_pollution_and_decision_routing.py` có `candidate_id` trong `optimization_report`.
- Cập nhật `test_concurrent_simulation_pool.py` với số lần retry thực tế của unified exponential retry.
- Cập nhật `test_audit_remediation_trace_f1402f52.py` với `EvidenceQuality.CITED`.
- Cập nhật `test_live_contract_probes.py` mock đầy đủ trường và toán tử catalog để probe catalog đạt PASS.
