# Đặc tả Kỹ thuật: Bắt buộc Kích hoạt Strict AST Preflight Validator & Chuẩn hóa Đánh giá Mô phỏng

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-10  
**Mục tiêu:** Bắt buộc kích hoạt bộ kiểm soát tĩnh nghiêm ngặt `StrictAstPreflightValidator` tại 100% các điểm entry point trước khi tạo hoặc điều phối `SimulationRequest`; đảm bảo cơ chế `explicit_holdout` và khử trùng lặp `rejection_reasons` hoạt động nhất quán, triệt tiêu 100% các lỗi mô phỏng không đáng có trên WorldQuant Brain platform.  
**Tài liệu tham chiếu:**
- Langfuse Trace 1: `03a9d854f2f467798f8ba9f592e7e703` (`.local/trace_03a9d854f2f467798f8ba9f592e7e703.json`)
- Langfuse Trace 2: `63517010c5fdda303229b9b117f5af7e` (`.local/trace_63517010c5fdda303229b9b117f5af7e.json`)
- Quy tắc sinh tài liệu: `docs/dev_rules/AI_DOCUMENT_RULES.md`
- Hướng dẫn phát triển: `CLAUDE.md` và `docs/dev_rules/CLAUDE.md`
- Module nguồn: `src/brain_research/application/ast_validator.py`, `src/brain_research/graph/autonomous.py`, `src/brain_research/domain/evaluation.py`, `src/brain_research/agents/evaluation_agent.py`, `src/brain_research/adapters/direct_api.py`.  
**Giả định (Assumptions):**
- WorldQuant Brain Platform API chỉ trả về In-Sample (`is`) metrics trong giai đoạn simulation; Out-of-Sample metrics (`os`) chỉ tồn tại sau khi submission được ghi nhận hoặc khi có holdout partition tường minh.
- Tất cả các tác vụ mô phỏng trong production đều thông qua Direct REST API (`BrainDirectApiAdapter`).  
**Câu hỏi mở (Open Questions):**
- Trong tương lai, có cần tích hợp thêm dynamic syntax feedback từ Brain compiler error message vào catalog operator rules hay không?  
**Tác giả / Subagent:** Subagent 4 (Simulation Pipeline & Evaluation Audit)  
**Lịch sử thay đổi (Changelog):**
- 2026-09-10: Khởi tạo đặc tả kỹ thuật dựa trên phân tích kiểm toán độc lập 2 lượt chạy thật (`03a9d854f2f467798f8ba9f592e7e703` và `63517010c5fdda303229b9b117f5af7e`).

---

## 1. DẪN CHỨNG THỰC TẾ ĐÃ CHỨNG MINH (VERIFIED FACTS)

Từ 2 lượt chạy thực tế trên hệ thống:

1. **Từ Trace `03a9d854f2f467798f8ba9f592e7e703` (93 observations)**:
   - 3/9 simulation bị `FAILED` do lỗi arity (`bucket` 3 tham số), sai trường phân nhóm (`group_mean` với `pv13_5l_scibr`) và lỗi tham số `ts_regression`, làm lãng phí ~155.2 giây và 3 lượt quota API.
   - Trích xuất metric `draw_down` bị `null` do lệch key (`draw_down` vs `drawdown`).
   - Lỗi nhân bản IS sang test/os sinh lỗi giả `THRESHOLD_FAILED:test.sharpe`.
2. **Từ Trace `63517010c5fdda303229b9b117f5af7e` (254 observations)**:
   - Tỷ lệ mô phỏng thành công tăng lên **90.9%** (20/22 SUCCEEDED).
   - Metric `drawdown` đã trích xuất thành công và đồng nhất 100% trên cả 20 observation hợp lệ.
   - Vẫn còn 2 biểu thức bị lỗi `FAILED` trên platform (`cand-plan-713c4f6a` dùng `pv13_hierarchy_min51_f1_513_sector` và `...mut-1-2` dùng `bucket(..., pv13_...)`) do lượt chạy này diễn ra trước khi validator được ép buộc tại mọi entry point.

---

## 2. PHẠM VI (SCOPE)

### Trong phạm vi (In-Scope)
- **Bắt buộc kích hoạt `StrictAstPreflightValidator` tại 100% các điểm entry point**:
  - `_static_validate` và `_simulation_semantic_errors` trong `autonomous.py`.
  - `_screening_simulate` và `_browser_simulate` trong `autonomous.py`.
  - `_browser_simulate` trong `workflow.py`.
  - `simulate_batch` và `simulate` trong `direct_api.py` (preflight guard lớp cuối cùng).
- **Chuẩn hóa Gating Đánh giá (`domain/evaluation.py` & `evaluation_agent.py`)**:
  - Đảm bảo cờ `explicit_holdout` hoạt động nhất quán, triệt tiêu 100% lỗi giả mạo `THRESHOLD_FAILED:test.sharpe` khi chỉ có In-Sample metrics.
  - Khử trùng lặp danh sách `rejection_reasons`.

### Ngoài phạm vi (Out-of-Scope)
- Sửa đổi core backend của WorldQuant Brain.

---

## 3. THIẾT KẾ KỸ THUẬT & HỢP ĐỒNG (TECHNICAL SPECIFICATION & CONTRACTS)

### 3.1. Điểm chặn Strict AST Preflight tại Entry Points

Mỗi node trước khi dispatch `SimulationRequest` bắt buộc thực thi hàm kiểm tra:
```python
validator = StrictAstPreflightValidator(catalog)
is_valid, errors = validator.validate_expression(expression)
if not is_valid:
    # Chặn ngay tại local, đánh dấu REJECTED_EARLY / SEMANTIC_VALIDATION_FAILED
    # Không tạo SimulationRequest, không gửi HTTP POST tới Brain API
```

Các vị trí áp dụng:
1. `src/brain_research/graph/autonomous.py`:
   - Trong `_simulation_semantic_errors`: Sử dụng `StrictAstPreflightValidator` để kiểm tra từng candidate trong batch.
   - Trong `_screening_simulate`: Chặn biểu thức không hợp lệ trước khi gửi screening API.
2. `src/brain_research/adapters/direct_api.py`:
   - Trong `simulate()`: Kiểm tra AST trước khi gửi POST request tới `/simulations`. Nếu không hợp lệ, trả về ngay `SimulationResult(status=FAILED, error_code="LOCAL_PREFLIGHT_REJECTED: ...")`.

### 3.2. Chuẩn hóa Holdout Evaluation & Khử trùng lặp

1. **`domain/evaluation.py`**:
   - Khi `explicit_holdout == False` và policy không bắt buộc `test` partition (`"test" not in policy.require_metric_sets`), tuyệt đối không so sánh các chỉ số `min_test_sharpe`, `min_test_fitness`, `max_train_test_sharpe_gap`.
2. **`evaluation_agent.py`**:
   - Khử trùng lặp danh sách `rejection_reasons` bằng `list(dict.fromkeys(extracted))`.

---

## 4. TIÊU CHÍ NGHIỆM THU (ACCEPTANCE CRITERIA)

| Mã AC | Tiêu chí nghiệm thu | Phương pháp kiểm chứng |
| :--- | :--- | :--- |
| **AC-1** | `StrictAstPreflightValidator` chặn biểu thức lỗi `bucket` và lỗi `group_*` tại tất cả các node trước khi gửi API. | Unit tests mô phỏng luồng autonomous graph và direct_api. |
| **AC-2** | `BrainDirectApiAdapter.simulate()` tự động từ chối biểu thức không hợp lệ với mã `LOCAL_PREFLIGHT_REJECTED`, không tốn network call. | Test gọi `simulate()` với biểu thức sai. |
| **AC-3** | In-Sample simulation không bao giờ bị đánh rớt bởi lỗi `THRESHOLD_FAILED:test.sharpe`. | Test đánh giá `evaluate_simulation`. |
| **AC-4** | Danh sách `rejection_reasons` của `EvaluationDecision` và `EvaluationAgent` không bao giờ có phần tử trùng lặp. | Test assert `len(reasons) == len(set(reasons))`. |
| **AC-5** | Toàn bộ test suite (`uv run pytest`) và linter (`uv run ruff check`) đạt 100% pass. | Chạy toàn bộ test suite. |

---

## 5. RỦI RO & KẾ HOẠCH ROLLBACK (RISKS & ROLLBACK PLAN)

- **Rủi ro:** Một số toán tử Brain mới cập nhật chưa có trong allowlist bị chặn tại local.
- **Biện pháp giảm thiểu:** Cập nhật catalog qua lệnh `uv run python main.py catalog sync --force-operators`.
- **Kế hoạch Rollback:** Khi cần thiết, có thể vô hiệu hóa strict preflight bằng cấu hình môi trường hoặc khôi phục commit Git trước đó.
