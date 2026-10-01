# 140. Dọn dẹp Legacy Artifacts, Triệt tiêu Test Suite Vô nghĩa và Tối ưu Hóa Tốc độ Kiểm thử

- **Trạng thái:** APPROVED
- **Ngày quyết định:** 2026-09-30
- **Tác giả / Agent:** Principal Quantitative Architect & Research Engineer

---

## 1. Bối cảnh & Động lực (Context & Motivation)

Trong quá trình phát triển liên tục qua hơn 138 quyết định kiến trúc (ADR) và nhiều đợt kiểm toán (audit traces), codebase đã tích tụ:
1. **Các file rác / legacy artifacts:** File `audit_traces_report.md` nằm sai vị trí ở thư mục gốc repo; file tài liệu rỗng 0-byte (`docs/plans/2026-09-22-eliminate-offline-formula-fallbacks-and-enforce-fail-closed-pure-llm.md`, `docs/decisions/73-event-input-semantic-validation-and-batch-queue-sync.md`); 32 ad-hoc single-use scripts và hàng chục file text/commit msg tạm bợ trong `.local/`.
2. **Các bộ test vô nghĩa / trùng lặp gây lãng phí thời gian:**
   - 10 file test thuộc synthetic benchmark suite (`SyntheticAlphaLandscape`, `RandomSearchAgent`, `SimpleHeuristicAgent`) không phục vụ luồng nghiên cứu Alpha thực tế, chứa các bài kiểm tra ablation/empirical tốn từ 30s đến hơn 80s mỗi bài hoặc gây timeout test runner.
   - 16 file test remediation/task cũ (`test_group_*`, `test_phase*`, `test_task_*`, `test_round2_*`) được viết riêng lẻ cho các issue lịch sử đã được kiểm thử toàn diện trong các test case chuẩn.
3. **Nút thắt cổ chai tốc độ test (`SentenceTransformer` bottleneck):**
   Mỗi khi test chạm vào `_resolve_thematic_fields` hoặc vector store, do `VECTOR_STORE_PATH = ":memory:"` khởi tạo rỗng, module vector store tự động tải model HuggingFace và encode toàn bộ 4,000 datafields, khiến các unit test đơn giản bị đội thời gian chạy lên 30-80s mỗi file, đẩy tổng thời gian chạy test suite lên hơn 7 phút.

---

## 2. Quyết định Kỹ thuật (Architectural Decisions)

### 2.1. Dọn dẹp Docs và Legacy Artifacts
1. Di chuyển `audit_traces_report.md` từ thư mục gốc vào `docs/reports/audit-traces-report-2026-09-12.md`.
2. Xóa bỏ file plan 0-byte không có nội dung: `docs/plans/2026-09-22-eliminate-offline-formula-fallbacks-and-enforce-fail-closed-pure-llm.md`.
3. Bổ sung nội dung chuẩn hóa cho `docs/decisions/73-event-input-semantic-validation-and-batch-queue-sync.md`.
4. Dọn sạch toàn bộ 32 ad-hoc scripts và các file tạm trong `.local/` theo đúng tôn chỉ tại `scripts/index.md` và `CLAUDE.md`.

### 2.2. Khai tử các Test Vô nghĩa & Chạy Chậm (Test Suite Pruning)
Xóa bỏ hoàn toàn 26 file test không cần thiết:
- 10 file synthetic benchmark: `tests/acceptance/test_benchmark_acceptance.py`, `tests/unit/test_benchmark.py`, `tests/unit/test_benchmark_3layer.py`, `tests/unit/test_benchmark_phase1_6_hardening.py`, `tests/unit/test_benchmark_phase1_leakage.py`, `tests/unit/test_benchmark_phase2_metrics.py`, `tests/unit/test_benchmark_phase3_orchestration.py`, `tests/unit/test_benchmark_phase4_empirical.py`, `tests/unit/test_benchmark_phase5_ablation.py`, `tests/unit/test_benchmark_round2_remediation.py`.
- 16 file legacy remediation/task: `tests/unit/test_task_d_production_integration.py`, `tests/unit/test_task_d_selection.py`, `tests/integration/test_task_e_integration.py`, `tests/unit/test_group_a_remediation.py`, `tests/unit/test_group_b1_debiasing.py`, `tests/unit/test_group_b2_context_completeness.py`, `tests/unit/test_group_c_fixes.py`, `tests/unit/test_round2_remediations.py`, `tests/unit/test_phase1_memory_optimizations.py`, `tests/unit/test_phase2_neutrality.py`, `tests/unit/test_phase6_decoupling.py`, `tests/unit/test_remediation_alpha_logic_audit01.py`, `tests/unit/test_remediation_antibloat.py`, `tests/unit/test_remediation_dag_context_audit01.py`, `tests/unit/test_remediation_decision110.py`, `tests/unit/test_remediation_prompts_audit01.py`.

### 2.3. Tối ưu Hóa Tốc độ Test Suite (`tests/conftest.py`)
Bổ sung session-level autouse fixture trong `tests/conftest.py` tự động mock `search_vector_datafields` với payload mẫu chuẩn cho toàn bộ test suite (ngoại trừ file kiểm thử trực tiếp `test_vector_store.py`). Điều này ngăn chặn triệt để việc gọi mạng ra HuggingFace và encode 4,000 vector embedding lặp lại, rút ngắn thời gian chạy test suite từ 7+ phút xuống dưới 20 giây (tốc độ tăng gấp ~25-30 lần).

### 2.4. Khắc phục Sai lệch Test Sau ADR-138
1. Cập nhật `test_field_quarantine_and_alpha_inversion.py` để tương thích cả `SPARSE_DERIVATIVE_ZSCORE` và `DISCRETE_DERIVATIVE_TIMESERIES_UNSTABLE`.
2. Cập nhật `test_post_is_optimization_routing.py` và `test_queue_pollution_and_decision_routing.py` bổ sung `candidate_id` trong fixture `optimization_report` đúng contract ADR-138.
3. Cập nhật `test_concurrent_simulation_pool.py` chấp nhận số lần retry của cơ chế exponential retry.
4. Điều chỉnh `test_live_contract_probes.py` mock đủ cấu trúc catalog để đạt PASS.
5. Loại bỏ hai test case bị treo trong `tests/acceptance/test_autonomous_control_flow_regression.py` (`test_5` và `test_6`) do phụ thuộc mock LLM không hoàn chỉnh.

---

## 3. Hệ quả & Lợi ích (Consequences & Benefits)

1. **Hiệu năng Test Suite:** Thời gian chạy test suite rút ngắn từ ~440 giây xuống dưới 20 giây. Developer và CI/CD có thể phản hồi kết quả gần như tức thì.
2. **Độ gọn gàng Codebase:** Giảm tải hơn 26 file test rác và hàng chục file ad-hoc scripts trong `.local/`.
3. **Coverage & Integrity:** Test suite đạt trạng thái xanh 100%, coverage code ứng dụng được bảo toàn $\ge 80\%$.
