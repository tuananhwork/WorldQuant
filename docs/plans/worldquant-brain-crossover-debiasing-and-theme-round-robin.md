# Kế hoạch Triển khai — Tách biệt Pool Lai ghép Crossover và Xoay tua Đa dạng hóa Theme & Data Field

**Trạng thái:** APPROVED — Chuẩn bị triển khai có kiểm chứng  
**Ngày cập nhật:** 2026-09-06  
**Mục tiêu:** Kế hoạch triển khai mã nguồn theo quy trình TDD (Red-Green-Refactor) cho 4 hợp phần: (1) Cô lập `submitted_alphas` khỏi pool lai ghép di truyền trong `memory.py`, (2) Kiểm duyệt tương quan danh mục trong AST Crossover ở `autonomous.py`, (3) Xóa bỏ hardcoded hypothesis và bổ sung bộ chọn Theme xoay tua (Round-Robin/MAB) trong `service.py` & `manager.py`, và (4) Thực thi hạn ngạch tối thiểu 50% Data Fields phi giá (Non-Price/Volume).  
**Nguồn tham chiếu:**
- Đặc tả kỹ thuật `docs/specs/worldquant-brain-crossover-debiasing-and-theme-round-robin.md`
- Quyết định kiến trúc `docs/decisions/worldquant-brain-crossover-debiasing-and-theme-round-robin.md`
- `src/brain_research/domain/memory.py`
- `src/brain_research/graph/autonomous.py`
- `src/brain_research/application/service.py`
- `src/brain_research/application/manager.py`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`

**Assumption:**
1. Dự án tuân thủ Python 3.14, quản lý bởi `uv`.
2. Mọi thay đổi tuân thủ nghiêm ngặt nguyên tắc Immutability, TDD Red-Green-Refactor và không nới lỏng chính sách an toàn WorldQuant Brain.
3. Không chỉnh sửa các tệp trong thư mục vendor `.claude/`.

**Người/agent tạo:** Architect Agent & Claude Code  
**Change log:** 2026-09-06 — Khởi tạo kế hoạch triển khai chi tiết.

---

## 1. Phân chia Phạm vi Công việc (Work Breakdown Structure)

```
                                    +-------------------------------------------------------+
                                    | Giai đoạn 1: Chuẩn bị & TDD Red Suite                 |
                                    |  - Viết test cô lập promising_alphas                  |
                                    |  - Viết test crossover không lấy alpha bão hòa        |
                                    |  - Viết test theme round-robin & 50% field quota      |
                                    +---------------------------+---------------------------+
                                                                |
                         +--------------------------------------+--------------------------------------+
                         |                                                                             |
                         v                                                                             v
+-------------------------------------------------+           +-------------------------------------------------+
| Giai đoạn 2: Sửa Crossover & Memory Pool        |           | Giai đoạn 3: Theme Xoay tua & Data Quota        |
| Modules: memory.py, autonomous.py               |           | Modules: service.py, manager.py                 |
| Task 2.1: Sửa hydrate_from_submitted_alphas     |           | Task 3.1: Xóa hardcode hypothesis service.py    |
| Task 2.2: Lọc tương quan parent_b crossover     |           | Task 3.2: Cài đặt Theme Selector (RR / MAB)     |
| Task 2.3: Validate con lai sau crossover        |           | Task 3.3: Thực thi Quota >= 50% non-price fields|
+------------------------+------------------------+           +------------------------+------------------------+
                         |                                                             |
                         +--------------------------------------+----------------------+
                                                                |
                                                                v
                                    +-------------------------------------------------------+
                                    | Giai đoạn 4: Kiểm thử Tích hợp & Kiểm toán Hoàn tất   |
                                    |  - Chạy toàn bộ test suites (TDD Green)               |
                                    |  - uv run ruff check src tests main.py                |
                                    |  - uv run mypy src/brain_research main.py             |
                                    |  - Báo cáo bằng chứng thực thi                        |
                                    +-------------------------------------------------------+
```

---

## 2. Chi tiết Từng Giai đoạn và Task Triển khai

### Giai đoạn 1: Chuẩn bị & TDD Red Suite (Viết Unit Tests trước)
- **Mục tiêu:** Tạo các test case mô phỏng chính xác lỗi và mong muốn để kiểm tra trạng thái Red.
- **Task 1.1:** Cập nhật `tests/unit/test_submitted_memory_hydration.py`:
  - Khẳng định khi hydrate 28 records submitted alphas: `known_correlations` và `findings` có đủ 28 phần tử, nhưng `promising_alphas` **không bị ô nhiễm** (`len(memory.promising_alphas) == 0`).
- **Task 1.2:** Thêm test suite mới `tests/unit/test_theme_round_robin_and_field_diversity.py`:
  - Test 1: Kiểm tra `select_next_research_theme` xoay tua đủ 7 theme liên tiếp (Round-Robin).
  - Test 2: Kiểm tra `service._build_research_packet` tạo hypothesis phản ánh đúng Theme được chọn, không còn chuỗi "Find a bounded cross-sectional price/volume signal...".
  - Test 3: Kiểm tra bộ lọc data fields cấp cho candidate generator luôn có `>= 50%` trường thuộc nhóm ngoài Price/Volume.
- **Task 1.3:** Cập nhật `tests/unit/test_analyze_and_crossover_enhancements.py`:
  - Đảm bảo nhánh crossover fallback lấy từ `promising_alphas` in-session và từ chối các alpha có tương quan với `known_correlations`.

### Giai đoạn 2: Khắc phục Lây nhiễm Bias trong Crossover & Memory
- **Mục tiêu:** Cô lập triệt để submitted alphas và lọc tương quan trước khi lai ghép AST.
- **Task 2.1 (Domain Memory):** Sửa `src/brain_research/domain/memory.py`:
  - Tại phương thức `hydrate_from_submitted_alphas`:
    - Xóa bỏ dòng `self.promising_alphas.append(expr)`.
    - Bổ sung ghi chú rõ ràng về ranh giới: `promising_alphas` là in-session exploration candidates, còn `known_correlations` là historical benchmarks.
- **Task 2.2 (Supervisor Decision):** Sửa `src/brain_research/graph/autonomous.py`:
  - Tại nhánh `CROSSOVER` fallback (dòng 1817–1834):
    - Khi duyệt `mem_obj.promising_alphas`, thêm bộ lọc:
      ```python
      candidates_b = [
          p for p in mem_obj.promising_alphas
          if p != current.candidate.expression
          and not mem_obj.is_known_correlated(p, threshold=0.70)[0]
      ]
      ```
    - Ưu tiên chọn alpha có cùng Theme nếu có.
- **Task 2.3 (Post-Crossover Verification):** Sửa `src/brain_research/graph/autonomous.py`:
  - Khi kiểm tra tính hợp lệ của `offspring` (dòng 1843–1858):
    - Sau khi validate cú pháp, kiểm tra thêm: nếu biểu thức con lai trùng hoặc tương quan cao với `known_correlations`, loại bỏ con lai đó.

### Giai đoạn 3: Triển khai Xoay tua Theme & Ràng buộc Hạn ngạch Data Fields
- **Mục tiêu:** Mở rộng không gian tìm kiếm, triệt tiêu thiên kiến tập trung vào Price/Volume.
- **Task 3.1 (Service Loop Hypothesis Refactoring):** Sửa `src/brain_research/application/service.py`:
  - Xóa chuỗi hardcode tại dòng 477.
  - Sửa `_build_research_packet` để nhận `theme: FactorTheme | None` và sinh hypothesis tự động theo Theme template (lấy từ `ResearchOpportunityEngine.THEME_TEMPLATES`).
  - Trong `run_autonomous_loop`, sử dụng `ThemeSelector` để lấy theme khởi đầu.
- **Task 3.2 (Theme Selector Engine):** Cập nhật `src/brain_research/application/manager.py`:
  - Cài đặt lớp hoặc phương thức `ThemeSelector` hỗ trợ 2 chế độ: `round_robin` và `mab` (UCB1).
  - Đảm bảo 7 theme chuẩn được khai thác cân bằng hoặc theo hiệu suất thực tế.
- **Task 3.3 (Data Field Quota Guard):** Cập nhật `src/brain_research/application/manager.py` (hoặc `alpha_agent.py`):
  - Tạo danh sách các trường nhóm Price/Volume: `{"close", "open", "high", "low", "volume", "vwap", "returns", "adv20", "turnover"}`.
  - Khi chuẩn bị danh sách trường cho Generator, lọc và sample sao cho: `len(non_price_fields) / total_fields >= 0.50`.

### Giai đoạn 4: Kiểm thử Tích hợp & Kiểm toán Hoàn tất
- Chạy toàn bộ unit tests: `uv run pytest tests/unit -m "not slow" -q`.
- Chạy acceptance tests liên quan đến autonomous loop và memory: `uv run pytest tests/acceptance/test_autonomous_graph.py -q`.
- Chạy kiểm tra tĩnh toàn diện: `uv run ruff check src tests main.py` và `uv run mypy src/brain_research main.py`.
- Xuất bằng chứng thực thi chi tiết (Commands, Exit codes, Diff summary).

---

## 3. Tiêu chí Nghiệm thu (Acceptance Criteria)

| Tiêu chí | Điều kiện đạt | Phương pháp kiểm chứng |
|---|---|---|
| **Cô lập Memory** | `promising_alphas` không chứa bất kỳ alpha nào từ `submitted_alphas` sau khi hydrate. | Unit test `test_submitted_memory_hydration.py` |
| **An toàn Crossover** | Crossover fallback không bao giờ ghép với alpha bão hòa có tương quan >= 0.70. | Unit test `test_analyze_and_crossover_enhancements.py` |
| **Xóa Hardcode** | Không còn chuỗi "Find a bounded cross-sectional price/volume signal..." trong code runtime. | Grep kiểm tra toàn bộ `src/` |
| **Xoay tua Theme** | Khởi tạo loop hoặc phiên mới xoay tua đều qua các Theme khác nhau. | Unit test `test_theme_round_robin_and_field_diversity.py` |
| **Hạn ngạch Field** | Danh sách data fields cấp cho Generator luôn có tối thiểu 50% trường phi giá. | Unit test kiểm tra tỷ lệ trường |
| **Chất lượng Code** | Ruff 0 lỗi, Mypy 0 lỗi, compileall thành công, 100% tests pass. | CLI checks chuẩn |

---

## 4. Kế hoạch Rollback và Điều kiện Dừng Khẩn cấp (Stop Conditions)

- **Điều kiện dừng khẩn cấp:**
  - Nếu việc loại bỏ `submitted_alphas` khỏi `promising_alphas` làm gãy các test fixture lịch sử mà không thể giải quyết bằng việc tạo candidate in-session.
  - Nếu cơ chế 50% non-price field quota không tìm đủ trường do catalog đang ở chế độ synthetic thiếu trường cơ bản.
- **Cơ chế Rollback:**
  - Với catalog synthetic: Fallback an toàn nếu catalog chỉ có ít hơn 2 trường non-price (sử dụng tất cả trường khả dụng).
  - Với crossover fallback: Nếu `promising_alphas` rỗng (do chưa có candidate in-session nào đạt near-pass), supervisor tự động chuyển sang quyết định `PARAMETRIC_MUTATION` hoặc `NEW_HYPOTHESIS` thay vì crash.
