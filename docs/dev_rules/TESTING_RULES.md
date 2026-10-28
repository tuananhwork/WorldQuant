# Quy chuẩn Kiến trúc Kiểm thử & Xử lý Vòng đời Test khi có ADR Mới (Testing Rules & ADR Reconciliation Protocol)

Tài liệu này xác lập quy chuẩn kỹ thuật bắt buộc cho toàn bộ hoạt động thiết kế, triển khai, tái cấu trúc và thanh trừng bài kiểm thử (tests) trong dự án WorldQuant BRAIN Alpha Factory.

**Ngày cập nhật:** 2026-10-28 — đối soát seam công khai với code thực tế, thay ngân sách thời gian bằng số đo thật, thêm quy tắc test đồng thời và cách chạy suite dài không treo phiên.

---

## 1. Triết lý Kiểm thử & Ranh giới Kiến trúc (Testing Architecture)

### 1.1. Black-Box Testing qua Public Seams (Cấm đào bới hàm private)
- **Nguyên tắc cốt lõi:** Test kiểm tra hành vi (behavior) và hợp đồng (contract), không kiểm tra chi tiết cài đặt bên trong (implementation details).
- **Public Seam duy nhất:**
  - Application Services: `StrategicDecisionService.decide()`, `AlphaGenerator.generate(GenerationRequest)`, `PromotionService.certify_candidate()`, `AutonomousRunService.run_loop()` (với `run_once` được monkeypatch).
  - Domain AST Facade: `ExpressionStabilizer.validate_and_diagnose()`, `ExpressionCompiler.compile()`.
  - Graph Nodes: gọi hàm node đăng ký trong graph (ví dụ `_research_decision(state.to_state(), alpha_agent=...)`) với `GraphState` dựng từ `GraphStateModel`, rồi assert trên state patch trả về.
  - Pure helpers công khai (không tiền tố `_`) như `sibling_support`, `is_pass_payload`, `format_progress_line`.
- **Tuyệt đối cấm:**
  - Cấm import hoặc mock các hàm private nội bộ (`_inner_*`, `_format_*`, `_build_*`, `_resolve_*`).
  - Khi một module được tái cấu trúc thành Deep Module (ADR-210, ADR-211), các hàm private có quyền bị thay đổi hoặc xóa bỏ hoàn toàn mà không được làm vỡ test suite.

### 1.2. Bắt buộc Sử dụng Immutable DTOs (Chống Parameter Sprawl trong Test)
- Mọi hàm gọi service trong test có trên 3 tham số **bắt buộc** phải đóng gói vào DTO kế thừa `StrictContractModel`:
  - `AlphaGenerator.generate()` phải nhận `GenerationRequest`.
  - `RefinementService.refine()` phải nhận `RefinementInput`.
- **Tuyệt đối cấm:** Gọi service methods với 5-10 keyword arguments rời rạc trong test, buộc code sản xuất phải duy trì các kwargs tương thích ngược rác.

### 1.3. Kiểm tra Bất biến Ngữ nghĩa thay vì Khớp chuỗi Cảm tính (Semantic Invariants over Raw Strings)
- **Kiểm thử Prompt & LLM:**
  - **Cấm:** Khớp chuỗi cứng nhắc từng từ (`assert "Ensure scale denominators are bounded..." in prompt`).
  - **Cấm:** Kiểm tra chặn trên độ dài ký tự (`assert len(sys_prompt) < 10500`).
  - **Bắt buộc:** Kiểm tra tính hợp lệ cú pháp (`ast.parse()`), kiểm tra schema JSON đầu ra (`model_validate()`), hoặc kiểm tra sự vắng mặt của các bẫy cấm kỵ (`assert "add(abs(denom)" not in prompt`).

### 1.4. Cách ly Hạ tầng Checkpoint & DB (Zero-Segfault Mandate)
- Mọi bài test cần kiểm thử LangGraph checkpointer hoặc SQLite **bắt buộc** phải sử dụng fixture chuẩn `sqlite_saver` từ `tests/conftest.py` (vốn đã được cấu hình serializer an toàn `PickleCheckpointSerializer`) hoặc state in-memory.
- **Tuyệt đối cấm:** Tự ý khởi tạo raw `SqliteSaver(sqlite3.connect(":memory:"))` không kèm serde, gây lỗi sập bộ nhớ CPython (`Segmentation fault 139`) do `ormsgpack` trên Python 3.14 đa luồng.

---

### 1.5. Test Đồng thời & Suite Dài (Research Lanes)
- Mọi singleton/cache/gate dùng chung giữa research lane phải có test đồng thời: nhiều thread chờ chung `threading.Barrier(n, timeout=...)`, rồi assert bất biến (cùng một instance, đỉnh đồng thời ≤ giới hạn). Luôn đặt `timeout` cho `Barrier`/`join` để lỗi thành fail thay vì treo.
- `tests/conftest.py` ép `RESEARCH_PARALLEL_LANES=1` cho mọi `Settings()` trong test; test về lane truyền `research_parallel_lanes` tường minh.
- Suite đầy đủ và test import `sentence_transformers`/Qdrant chạy lâu khi máy đang chạy research loop: chạy nền và ghi log (`nohup uv run pytest ... > .local/<name>.log 2>&1 &`), không chạy foreground với timeout ngắn rồi kết luận là treo.

### 1.6. Đặt tên theo Hành vi (Behavior-Based Naming)
- File test, test case và fixture đặt tên theo hành vi/contract tái sử dụng được (`test_hypothesis_depth_cap.py`, `test_exhausted_hypothesis_budget_forces_a_new_hypothesis`), không theo trace/run/observation ID cụ thể.
- Tái hiện sự cố được chuyển thành kịch bản tổng hợp tối giản, xác định, assert bất biến tổng quát; ID sự cố và nguồn điều tra nằm trong `docs/reports/` hoặc `docs/testing/`, không nằm trong tên test, docstring hay fixture. Test của chính chức năng tracing được dùng trace ID tổng hợp.

---

## 2. Quy tắc Xử lý Vòng đời Test khi có ADR Mới (ADR Test Reconciliation Protocol)

```
                       ┌───────────────────────────────────────────┐
                       │       ADR MỚI ĐƯỢC PHÊ DUYỆT / ACTIVE     │
                       └─────────────────────┬─────────────────────┘
                                             │
                                             ▼
                       ┌───────────────────────────────────────────┐
                       │     ĐỐI SOÁT VÀ PHÂN LOẠI TOÀN BỘ TEST    │
                       └─────────────────────┬─────────────────────┘
                                             │
         ┌───────────────────────────────────┼───────────────────────────────────┐
         ▼                                   ▼                                   ▼
┌──────────────────────────────┐ ┌──────────────────────────────┐ ┌──────────────────────────────┐
│       1. PURGE (Xóa bỏ)      │ │     2. REWRITE (Viết lại)    │ │      3. CẤM BIA MỘ (Ban)     │
├──────────────────────────────┤ ├──────────────────────────────┤ ├──────────────────────────────┤
│ Khai tử vĩnh viễn test kiểm  │ Cập nhật assertion của test    │ Tuyệt đối KHÔNG viết test chỉ  │
│ thử class/module đã bị xóa.  │ end-to-end theo đúng contract  │ để kiểm tra:                   │
│ (Không giữ zombie tests)     │ và hành vi của ADR mới.        │ assert not hasattr(obj, '...') │
└──────────────────────────────┘ └──────────────────────────────┘ └──────────────────────────────┘
```

### 2.1. Nguyên tắc "Atomic ADR Delivery" (ADR đi kèm Dọn Test Cũ)
- Một ADR không được xem là hoàn tất nếu chỉ sửa code trong `src/` mà để lại các test cũ của ADR tiền nhiệm trong tình trạng fail hoặc phải vá tạm bằng compatibility shims.
- Tác giả hoặc AI Agent phụ trách ADR mới có **toàn quyền và nghĩa vụ** thanh trừng hoặc cập nhật các test case cũ xung đột với quyết định mới.

### 2.2. Phân loại 3 Hành động Bắt buộc với Test Cũ:
1. **PURGE (Xóa dứt điểm - Ưu tiên hàng đầu cho Dead Modules):**
   - Khi một khái niệm/module bị bãi bỏ hoàn toàn (ví dụ: `theme_diversification.py`, `FactorTheme`, `_catalog_fallback_expressions`, `auto_patch_*`):
   - Toàn bộ file test được viết riêng cho module đó **bắt buộc phải bị xóa bỏ khỏi repository** (`git rm`).
   - Tuyệt đối không giữ lại file test cũ rồi nạp mock để ép nó pass giả tạo.
2. **REWRITE (Viết lại theo Contract mới):**
   - Khi bài test kiểm tra luồng tích hợp end-to-end của hệ thống (ví dụ: luồng sinh alpha, luồng phân bổ cơ hội, luồng đánh giá):
   - Cập nhật các assertions để phản ánh đúng kết quả theo ADR mới (ví dụ: chuyển từ kỳ vọng theme enum cố định sang đề tài tự do và catalog động).
3. **CẤM VIẾT "Test Bia Mộ" (Tombstone Tests Ban):**
   - **Nghiêm cấm** viết các test function chỉ để kiểm tra `assert not hasattr(obj, "DELETED_VAR")`. Lịch sử Git đã chứng minh biến đó đã bị xóa. Code sạch không cần nghĩa trang chứa bia mộ.

### 2.3. Luật Ưu tiên ADR Mới Nhất (The Max-ADR Precedence Rule)
- Trong trường hợp có sự mâu thuẫn giữa 2 bài test hoặc giữa test cũ và code mới:
  $$\text{Độ ưu tiên} = \max(\text{ADR ID})$$
- Bài test phục vụ cho ADR có ID nhỏ hơn bắt buộc phải nhường quyền cho quyết định của ADR có ID lớn hơn. Không bao giờ được phép sửa lùi mã nguồn sản xuất để thỏa mãn bài test của một ADR đã bị thay thế (superseded).

### 2.4. Phân định Ranh giới Khi Nhiều Agent Chạy Song Song
- Khi có nhiều AI Agent cùng làm việc trên repository:
  - Ranh giới trách nhiệm phân chia nghiêm ngặt theo **Domain Package** và **Số hiệu ADR**.
  - Agent thực hiện tái cấu trúc hạ tầng/CI tuyệt đối không can thiệp sửa đổi các file test thuộc phạm vi của Agent đang thực hiện xóa tính năng nghiệp vụ (tránh conflict git).

---

## 3. Phân tầng Bộ Kiểm thử & Thời gian Đo Thực tế

| Tầng kiểm thử | Vị trí / marker | Phạm vi | Thời gian đo (2026-10-28) | Khi chạy |
| :--- | :--- | :--- | :--- | :--- |
| **Fast Unit** | `tests/unit -m "not slow"` | Models, AST, services với LLM/adapter giả, node qua state | ~2,070 test, ~5–6 phút (338s khi loop chạy song song) | Trước mỗi commit chạm `src/`; chạy nền |
| **Targeted Unit** | `uv run pytest tests/unit/<file>.py` | File test của phần vừa sửa | vài giây – 1 phút | Mỗi vòng TDD |
| **Slow Unit** | `tests/unit -m "slow"` | Vòng đời `AutonomousRunService` nhiều iteration | ~18 test | Trước khi push thay đổi run loop |
| **Acceptance** | `tests/acceptance/` | Workflow graph, restart từ checkpoint, submit idempotency | — | Khi đổi graph/checkpoint |
| **Integration** | `tests/integration/` | PostgreSQL + QuotaGuard, luồng datafield/LLM | — | Khi đổi persistence (cần service ngoài) |
| **Live Contract** | `tests/contract/` (`-m "live"`) | Gọi mạng thật tới WorldQuant Brain | Không giới hạn | Chỉ chạy thủ công có chủ đích |

---

## 4. Checklist Tự Kiểm tra Trước khi Hoàn tất Test (Test Quality Checklist)

Trước khi đánh dấu một task kiểm thử hoàn tất:
- [ ] Không có hàm test nào rỗng hoặc không chứa câu lệnh `assert` / `pytest.raises`.
- [ ] Không có assertion nào dựa trên chuỗi regex HTML tĩnh của giao diện đã deprecated.
- [ ] Không gọi trực tiếp hàm private bắt đầu bằng dấu gạch dưới (`_*`).
- [ ] Không tự ý khởi tạo `SqliteSaver` mà không kèm `PickleCheckpointSerializer`.
- [ ] Đã xóa bỏ các file test của các module bị bãi bỏ hoàn toàn bởi ADR mới nhất.
- [ ] Test đồng thời (nếu có) dùng `Barrier`/`join` có timeout.
- [ ] `uv run pytest tests/unit -m "not slow" -q -p no:cacheprovider` pass (chạy nền, đọc log), `uv run mypy src/brain_research main.py` và `uv run ruff check src tests main.py` sạch.
