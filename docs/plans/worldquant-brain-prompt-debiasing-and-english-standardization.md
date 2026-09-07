# Kế hoạch Triển khai: Prompt Debiasing & English Standardization

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-07  
**Mục tiêu:** Kế hoạch hành động chi tiết theo từng pha để chuẩn hóa 100% tiếng Anh cho ngữ cảnh LLM, triệt tiêu toàn bộ thiên kiến (positive/negative bias), tiêm động chính sách đánh giá (Dynamic Policy Injection), và thay thế 89 trường tĩnh bằng tuyển chọn động từ catalog.  
**Nguồn tham chiếu:**
- `docs/specs/worldquant-brain-prompt-debiasing-and-english-standardization.md`
- `docs/decisions/worldquant-brain-prompt-debiasing-and-english-standardization.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
**Assumption:**
- Quá trình chuẩn hóa prompt không làm phá vỡ các hợp đồng Pydantic `GeneratedAlphaBatch`, `GenerationResult`, hay `SynthesisReflection`.
- Toàn bộ test suite hiện hành vượt qua mà không cần làm yếu các assertion.
**Câu hỏi mở:**
- Liệu có cần cập nhật các mock test cases đang kiểm tra chuỗi tiếng Việt cũ hay không.
**Người/agent tạo:** Agent 2 (Prompt Auditor & Implementation Planner)  
**Change log:** 2026-09-07 — Lập kế hoạch hành động chi tiết 4 pha thực thi và kiểm thử.

---

## 1. Cấu trúc Các Pha Thực Hiện (Phases)

```
┌────────────────────────────────────────────────────────────────────────┐
│ Pha 1: Chuẩn hóa 100% Tiếng Anh & Khử Bilingual Mixing                 │
│ - generation.py: Viết lại _build_prior_feedback sang tiếng Anh thuần   │
│ - Triệt tiêu hoàn toàn code-switching tại các dòng 1186-1242 & 1352-1408│
└────────────────────────────────────┬───────────────────────────────────┘
                                     │
                                     ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Pha 2: Khử Positive & Negative Bias trong Prompt & Dọn dẹp Redundancy │
│ - context_compiler.py: Đổi MANDATE thành GUIDANCE                      │
│ - generation.py: Xóa cấm close-open, cấm lặp operator > 2 lần          │
│ - generation.py: Sửa cảnh báo Cartography Theme saturation (n>=5)      │
│ - generation.py: Xóa câu trùng lặp 241 ký tự tại dòng 1642 & 1648      │
└────────────────────────────────────┬───────────────────────────────────┘
                                     │
                                     ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Pha 3: Dynamic Policy Injection & Dynamic Catalog Selection            │
│ - Tiêm EvaluationPolicy vào _build_prior_feedback                      │
│ - Thay thế magic constants (0.70, 0.01, 1.25, 1.0) bằng policy fields  │
│ - Xóa bỏ 89 CORE_PROMPT_FIELDS và chuyển sang retrieve_semantic_fields │
└────────────────────────────────────┬───────────────────────────────────┘
                                     │
                                     ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Pha 4: Kiểm thử, Nghiệm thu & Bàn giao                                │
│ - Viết Unit Tests kiểm tra Prompt English-only, Zero Bias, Zero Magic  │
│ - Chạy toàn bộ pytest, ruff, mypy                                      │
│ - Cập nhật timeline docs/decisions/README.md                           │
└────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Chi tiết Từng Pha Thực Hiện

### Pha 1: Chuẩn hóa 100% Tiếng Anh & Khử Bilingual Mixing
- **File tác động:** `src/brain_research/application/generation.py`
- **Nội dung công việc:**
  1. Rà soát và thay thế toàn bộ 8 dòng tiếng Việt trong `_build_prior_feedback` (cả 2 nhánh: memory items và fallback experiments).
  2. Viết lại thông điệp `Remediation Directive` bằng tiếng Anh kỹ thuật:
     - High Turnover: *"Formulate catalog-valid variations that improve execution stability via regime conditioning, structural persistence, or long-window aggregation."*
     - Low Turnover: *"Reactivate signal dynamics by evaluating shorter lookback windows or removing excessive lag operators."*
     - Concentrated Weight: *"Incorporate catalog-valid group neutralization or cross-sectional dispersion operators to balance portfolio exposure."*
     - Low Sharpe: *"Explore structurally distinct economic hypotheses and alternative operator formulations."*
- **Tiêu chí nghiệm thu pha:**
  - Không còn chuỗi ký tự tiếng Việt nào trong file `generation.py` tại các hàm sinh prompt.

### Pha 2: Khử Positive/Negative Bias & Dọn dẹp Redundancy
- **File tác động:**
  - `src/brain_research/application/context_compiler.py`
  - `src/brain_research/application/generation.py`
- **Nội dung công việc:**
  1. Tại `context_compiler.py` (`build_dynamic_exploration_guidance`): Đổi tiêu đề và nội dung từ `CROSS-DATASET & EXPLORATION MANDATE` thành `CROSS-DATASET & EXPLORATION GUIDANCE`. Bỏ câu ép buộc *"Combine at least one alternative dataset field..."*, chuyển thành định hướng mở cho cả single-domain và cross-domain.
  2. Tại `generation.py` (`system_prompt`):
     - Xóa bỏ dòng 1638: `- DO NOT use close-open as the SOLE primary signal.`
     - Xóa bỏ dòng 1639: `- DO NOT nest identical ranking or scaling operators more than 2 times.`
     - Xóa bỏ câu trùng lặp tại dòng 1648.
  3. Tại `generation.py` (`_build_cartography_feedback`):
     - Nâng điều kiện cảnh báo bão hòa Theme từ `fail_rate >= 0.60 and count >= 2` lên `fail_rate >= 0.80 and count >= 5`.
     - Điều chỉnh câu gợi ý thiên vị dòng 1065: xóa bỏ *"Prioritize orthogonal signals combining fundamental multiples, volume dynamics..."*.
- **Tiêu chí nghiệm thu pha:**
  - Prompt không còn chứa mệnh lệnh cưỡng bức, không còn câu cấm cảm tính và không còn văn bản trùng lặp.

### Pha 3: Dynamic Policy Injection & Dynamic Catalog Selection
- **File tác động:**
  - `src/brain_research/application/generation.py`
  - `src/brain_research/application/context_compiler.py`
- **Nội dung công việc:**
  1. Thêm tham số `policy: EvaluationPolicy | None = None` vào hàm `_build_prior_feedback` và phương thức `AlphaGenerator.generate`.
  2. Đọc các ngưỡng động:
     - `max_turnover = policy.max_turnover if policy else 0.70`
     - `min_turnover = policy.min_turnover if policy else 0.01`
     - `min_sharpe = policy.min_sharpe if policy else 1.25`
     - `min_fitness = policy.min_fitness if policy else 1.00`
  3. Xóa bỏ hằng số chết trong điều kiện logic và nội dung text phản hồi.
  4. Xóa bỏ hoàn toàn hằng số mảng `CORE_PROMPT_FIELDS` (89 trường).
  5. Thay thế lời gọi trong `_select_prompt_fields` để dùng 100% thuật toán dynamic selection từ `retrieve_semantic_fields`.
- **Tiêu chí nghiệm thu pha:**
  - Khi thay đổi `EvaluationPolicy(min_sharpe=2.0)`, feedback trong prompt phản ánh đúng con số `2.0`.
  - Không còn import hay tham chiếu tới `CORE_PROMPT_FIELDS`.

### Pha 4: Kiểm thử, Nghiệm thu & Bàn giao
- **File tác động:**
  - `tests/unit/test_generation.py`
  - `tests/unit/test_context_compiler.py`
  - `docs/decisions/README.md`
- **Nội dung công việc:**
  1. Thêm unit test kiểm tra tính toàn vẹn:
     - Test kiểm tra zero Vietnamese characters trong generated prompts.
     - Test kiểm tra dynamic threshold injection với policy tùy biến.
     - Test kiểm tra dynamic field selection từ catalog mà không dùng `CORE_PROMPT_FIELDS`.
  2. Chạy kiểm tra tĩnh và định dạng:
     - `uv run ruff check src tests`
     - `uv run mypy src/brain_research`
     - `uv run pytest tests/unit -m "not slow" -q`
  3. Cập nhật bảng Timeline trong `docs/decisions/README.md`.
- **Tiêu chí nghiệm thu pha:**
  - Toàn bộ suite test vượt qua 100% với exit code 0.

---

## 3. Ma trận Rủi ro & Phương án Giảm thiểu (Risk Matrix)

| Rủi ro kỹ thuật | Mức độ | Khả năng xảy ra | Biện pháp giảm thiểu | Điều kiện Rollback |
|:---|:---:|:---:|:---|:---|
| Một số unit test cũ kiểm tra chuỗi tiếng Việt hoặc `CORE_PROMPT_FIELDS` bị gãy | Trung bình | Cao | Cập nhật assertions của test để kiểm tra hợp đồng tiếng Anh mới và catalog động. | Khôi phục assertions nếu làm sai lệch nghiệp vụ. |
| Xóa cấm `close-open` làm tăng số lượng candidate bị Static AST Gate reject | Thấp | Trung bình | Static AST Gate và Deduplication Engine đã có sẵn bộ lọc NaN và Zero Variance, hoàn toàn tự xử lý an toàn. | N/A |
| Bỏ mandate Alternative data làm giảm tính đa dạng biểu thức | Thấp | Thấp | Context compiler vẫn truyền Dynamic Guidance và phân tầng Category từ catalog thật. | Tái kích hoạt mức ưu tiên nếu entropy giảm dưới 0.3. |

---

## 4. Điều kiện Dừng & Kế hoạch Rollback (Rollback / Stop Conditions)

- **Stop Condition:** Nếu trong quá trình thực thi, bất kỳ thay đổi nào làm gãy tương thích ngược của hợp đồng Pydantic `GeneratedAlphaBatch` hoặc làm fail quá 5 unit tests cốt lõi, dừng ngay lập tức để rà soát.
- **Rollback Plan:** Git checkout trả lại trạng thái trước khi sửa code bằng lệnh `git checkout src/brain_research/application/generation.py src/brain_research/application/context_compiler.py`.
