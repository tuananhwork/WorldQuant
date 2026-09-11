# Kế hoạch Thực thi: Khắc phục Đứt gãy Luồng Tư duy Đa Tác tử và Đóng Kín Vòng lặp Bộ nhớ

**Trạng thái:** DRAFT  
**Ngày cập nhật:** 2026-09-11  
**Mục tiêu:** Sửa đổi hệ thống để fix triệt để chuỗi đứt gãy rời rạc giữa các tác tử (Analyze -> Decision -> Hypothesis -> Planner -> Expression Generator). Đảm bảo hệ thống ghi nhớ thông tin thất bại, loại trừ các trường/cấu trúc độc hại qua các vòng lặp, bảo toàn giả thuyết mới khi pivot, và truyền tải đầy đủ bài học kinh nghiệm vào các lượt gọi LLM tiếp theo.  
**Nguồn tham chiếu:**  
- `docs/decisions/54-multi-agent-reasoning-continuity-and-memory-feedback.md`  
- Langfuse trace ID: `b08eec14ab0ed29b484a2b1d3336d040` (Run `run-de9e0f0e-6676-403d-b570-18b81e5a578c`)  
- `docs/dev_rules/CLAUDE.md`  
- `docs/dev_rules/AI_DOCUMENT_RULES.md`  
- `docs/dev_rules/LLM_PROMPT_RULES.md`  
**Assumption:**  
- Các tác tử trong đồ thị LangGraph (`src/brain_research/graph/autonomous.py`) chia sẻ dữ liệu thông qua `GraphState` bất biến; việc bổ sung `excluded_field_names` và các trường phản hồi vào state không làm phá vỡ các hợp đồng checkpoint SQLite/PostgreSQL hiện hữu.  
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Codex  
**Change log:** 2026-09-11 — Khởi tạo kế hoạch thực thi chi tiết.

---

## 1. Phạm vi Công việc (Scope of Work)

1. **Khắc phục vỡ giả thuyết trong `normalize_hypothesis_formulation`:**
   - File: `src/brain_research/application/hypothesis_planning.py`
   - Xử lý các trích dẫn `supporting_claim_ids` khi LLM đề xuất các mã trích dẫn mới/ngoại vi khi pivot thay vì ném `ValueError` làm sập toàn bộ giả thuyết.
2. **Đóng kín vòng lặp phản hồi phân tích và quản lý trường cấm (`excluded_field_names`):**
   - File: `src/brain_research/graph/autonomous.py` (`_analyze`)
   - Trích xuất insight trực tiếp từ `conclusion`, `evidence_summary` khi `next_actions` rỗng.
   - Tự động nhận diện các trường gây ra `CONCENTRATED_WEIGHT` hoặc Sharpe âm sâu (như unnormalized accounting fields) và nạp vào `excluded_field_names` và `diagnostic_culprits`.
   - Cập nhật `GraphState` và `GraphStateModel` (`src/brain_research/graph/state.py`) để lưu giữ `excluded_field_names`.
3. **Đồng bộ giả thuyết mới và loại bỏ ô nhiễm bài báo cũ tại Expression Agent:**
   - File: `src/brain_research/graph/autonomous.py` (`_expression_agent`)
   - Truyền `excluded_field_names` và `negative_constraints` từ state vào `alpha_agent.generate`.
   - Bảo đảm khi giả thuyết đã pivot, phần evidence nén phản ánh giả thuyết mới, không để trích dẫn bài báo cũ gây lạc đề.
4. **Chuẩn hóa Fallback Universe:**
   - File: `src/brain_research/graph/autonomous.py` (`_hypothesis_agent`)
   - Sửa fallback mặc định từ `TOP500` sang `TOP3000`.
5. **Bổ sung chỉ dẫn Scale-Normalization vào System Prompt:**
   - File: `src/brain_research/application/generation.py`
   - Thêm quy tắc chuẩn hóa quy mô vào `DYNAMIC SAFETY AND HYGIENE CONSTRAINTS` bằng tiếng Anh kỹ thuật chuẩn mực (Zero Sample Bias).

---

## 2. Tiêu chuẩn Nghiệm thu (Acceptance Criteria)

- [ ] **AC1 (Hypothesis Pivot Continuity):** Khi LLM sinh `HypothesisFormulation` với trích dẫn mới/ngoại vi, `normalize_hypothesis_formulation` không ném `ValueError`, giả thuyết mới được chấp nhận và trạng thái `current_hypothesis` được cập nhật thành công (không bị fallback về bài báo cũ).
- [ ] **AC2 (Feedback Loop Closure):** Khi mô phỏng thất bại (`SynthesisReflection` sinh conclusion/tags nhưng `next_actions` rỗng), `_analyze` trích xuất được `reflection_directives` và `diagnostic_culprits` có nghĩa.
- [ ] **AC3 (Field Exclusion Propagation):** Các trường gây lỗi nghiêm trọng (như unnormalized accounting fields) được thêm vào `excluded_field_names` của state và được chuyển sang `alpha_agent.generate` để loại trừ khỏi danh sách trường được chọn ở vòng sau.
- [ ] **AC4 (Prompt Hygiene & Scale Normalization):** Prompt của Alpha Generator chứa chỉ dẫn chuẩn hóa quy mô bằng tiếng Anh, tuân thủ nghiêm ngặt `docs/dev_rules/LLM_PROMPT_RULES.md`.
- [ ] **AC5 (Hypothesis Formulation String Coercion):** Khi LLM trả về chuỗi cho `falsification_criteria`, `assumptions`, v.v., `HypothesisFormulation` tự động ép kiểu thành danh sách chuỗi, không để xảy ra `ValidationError`.
- [ ] **AC6 (Time-Series Smoothing Guard in Planner):** `ExperimentPlanner` chỉ dùng toán tử time-series hợp lệ cho việc làm mượt `window`, không bao giờ sinh cú pháp sai kiểu `group_rank(expr, 8)`.
- [ ] **AC7 (Regression & Linting Tests):** Toàn bộ test suite unit liên quan vượt qua, `ruff check` và `mypy` đạt chuẩn 100% không lỗi.

---

## 3. Các Bước Thực hiện (Implementation Steps)

### Bước 1: Sửa `normalize_hypothesis_formulation` trong `hypothesis_planning.py`
- Cho phép xử lý linh hoạt `supporting_claim_ids` khi pivot.
- Viết test kiểm chứng: `tests/unit/test_hypothesis_planning_pivot_claims.py`.

### Bước 2: Cập nhật `GraphState` & `GraphStateModel` trong `graph/state.py`
- Bổ sung `excluded_field_names: list[str] = Field(default_factory=list)`.

### Bước 3: Cập nhật `_analyze` và `_expression_agent` trong `graph/autonomous.py`
- Mở rộng trích xuất directives từ `conclusion` / `tags`.
- Cập nhật `excluded_field_names` khi phát hiện lỗi concentration / unnormalized fields.
- Truyền `excluded_field_names` và `negative_constraints` vào `alpha_agent.generate`.
- Sửa fallback universe từ `TOP500` sang `TOP3000`.

### Bước 4: Cập nhật `generation.py`
- Bổ sung chỉ dẫn Scale-Normalization trong system prompt.

### Bước 5: Cập nhật `models.py` (`HypothesisFormulation`)
- Thêm tiền xử lý ép kiểu chuỗi thành danh sách chuỗi trong `normalize_provider_shapes`.

### Bước 6: Cập nhật `planner.py` (`ExperimentPlanner`)
- Giới hạn `_get_catalog_smoothing_operators` chỉ trả về toán tử time-series, và rào chắn không dùng `group_*` với integer window.

### Bước 7: Kiểm tra và Độc lập Kiểm toán (Audit)
- Chạy unit tests, ruff, mypy, compileall.
- Chạy subagent audit độc lập kiểm tra diff và tuân thủ rule.
