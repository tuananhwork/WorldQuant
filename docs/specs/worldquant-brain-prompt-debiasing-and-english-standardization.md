# Đặc tả kỹ thuật: Prompt Debiasing & English Standardization

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-07  
**Mục tiêu:** Đặc tả chi tiết kỹ thuật việc loại bỏ thiên kiến (debiasing), chuẩn hóa 100% tiếng Anh cho ngữ cảnh LLM, tiêm động chính sách đánh giá (Dynamic Policy Injection), và chuyển đổi hoàn toàn sang lựa chọn trường dữ liệu theo danh mục động (Dynamic Catalog Selection).  
**Nguồn tham chiếu:**
- `src/brain_research/application/generation.py`
- `src/brain_research/application/context_compiler.py`
- `src/brain_research/application/analysis.py`
- `docs/decisions/worldquant-brain-prompt-context-compiler-refactor.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
**Assumption:**
- Mô hình LLM phục vụ sinh Alpha (`gemini-3.8-flash-high` hoặc tương đương) đạt năng lực tuân thủ chỉ dẫn (instruction-following) cao nhất khi toàn bộ prompt và ngữ cảnh phản hồi là tiếng Anh học thuật định lượng thuần nhất.
- Bộ lọc Static AST Validator và Evaluation Policy là các chốt chặn khách quan đáng tin cậy hơn việc dùng các câu cấm đoán cảm tính trong Prompt.
**Câu hỏi mở:**
- Tốc độ suy luận và độ dài token của context khi chuyển đổi hoàn toàn sang dynamic semantic retrieval có giảm thiểu đáng kể so với việc chèn danh sách tĩnh hay không.
**Người/agent tạo:** Agent 2 (Prompt Auditor & Specifier)  
**Change log:** 2026-09-07 — Khởi tạo đặc tả kỹ thuật loại bỏ bilingual mixing, bias, magic constants và hardcoded fields trong hệ thống prompt.

---

## 1. Phạm vi và Mục tiêu kỹ thuật

Tài liệu này đặc tả giao diện, hợp đồng dữ liệu, và logic biến đổi ngữ cảnh cho toàn bộ các thành phần tạo prompt gửi tới LLM trong hệ thống nghiên cứu WorldQuant BRAIN, bao gồm:
1. **Chuẩn hóa 100% tiếng Anh (English-Only Context):** Xóa bỏ hoàn toàn hiện tượng trộn lẫn 2 ngôn ngữ (Bilingual Mixing / Code-Switching) trong các khối `_build_prior_feedback` tại `generation.py` (dòng 1186–1242 và 1352–1408).
2. **Khử Positive Bias:** Loại bỏ mệnh lệnh cưỡng bức kết hợp dữ liệu thay thế (Mandate Alternative Data) tại `context_compiler.py` và định kiến áp đặt phương pháp "làm mượt chuỗi thời gian" khi giải quyết Turnover cao.
3. **Khử Negative Bias:** Bãi bỏ các câu cấm cảm tính trong prompt (cấm `close-open`, cấm lặp toán tử > 2 lần); sửa đổi điều kiện cảnh báo bão hòa Theme từ `count >= 2` lên `count >= 5` có kiểm chứng thống kê.
4. **Thay thế Magic Constants bằng Dynamic Policy Injection:** Truyền thực thể `EvaluationPolicy` hiện hành vào quá trình tạo feedback, thay thế toàn bộ hằng số chết (`0.70`, `0.01`, `1.25`, `1.0`) bằng các thuộc tính động (`policy.max_turnover`, `policy.min_sharpe`, `policy.min_fitness`).
5. **Chuyển dịch sang Dynamic Catalog Selection:** Loại bỏ 89 trường tĩnh trong `CORE_PROMPT_FIELDS`, thay thế bằng cơ chế lọc ngữ nghĩa động kết hợp phân tầng (BM25 Semantic Retrieval + Group Classification + Stratified Category Sampling).

---

## 2. Chi tiết Đặc tả Kỹ thuật

### 2.1. Chuẩn hóa Ngôn ngữ: 100% English-Only LLM Interface

#### Hiện trạng có lỗi (Bilingual Mixing):
Tại `src/brain_research/application/generation.py`, các dòng phản hồi tiếng Việt nằm xen kẽ trực tiếp trong ngữ cảnh tiếng Anh:
```python
# CŨ (LỖI):
lines.append(f"  => Biểu thức '{expr}' đạt Sharpe={sharpe:.2f} nhưng bị vi phạm Turnover={turnover:.2f} (High Turnover > 0.70). Hãy đề xuất các phương án catalog-valid làm giảm turnover (làm mượt chuỗi thời gian).")
lines.append(f"  => Biểu thức '{expr}' đạt Sharpe={sharpe:.2f} nhưng bị vi phạm Turnover={turnover:.2f} (Low Turnover < 0.01). Tín hiệu bị đóng băng hoặc làm mượt quá mức. Hãy rút ngắn cửa sổ trễ hoặc loại bỏ các toán tử làm chậm tín hiệu.")
lines.append(f"  => Biểu thức '{expr}' bị vi phạm CONCENTRATED_WEIGHT. Hãy đề xuất các phương án catalog-valid làm giảm concentration và kiểm chứng độc lập qua simulation.")
lines.append(f"  => Biểu thức '{expr}' có Sharpe={sharpe:.2f} < 1.25. Hãy đề xuất các giả thiết độc lập và biểu thức hợp lệ khác biệt về cấu trúc.")
```

#### Đặc tả chuẩn hóa (English-Only):
Toàn bộ các dòng trên được chuẩn hóa sang tiếng Anh định lượng kỹ thuật, phân tách rõ ràng giữa phân tích lỗi và bài học cải tiến (actionable takeaway):
```python
# MỚI (CHUẨN HÓA 100% TIẾNG ANH):
# Case High Turnover:
lines.append(
    f"  => Remediation Directive: Expression '{expr}' achieved Sharpe={sharpe:.2f} but failed Turnover constraint ({turnover:.2f} > {max_turnover:.2f}). "
    "Formulate catalog-valid variations that improve execution stability via regime conditioning, structural persistence, or long-window aggregation."
)
# Case Low Turnover:
lines.append(
    f"  => Remediation Directive: Expression '{expr}' achieved Sharpe={sharpe:.2f} but turnover is stagnant ({turnover:.2f} <= {min_turnover:.2f}). "
    "Reactivate signal dynamics by evaluating shorter lookback windows or removing excessive lag operators."
)
# Case Concentrated Weight:
lines.append(
    f"  => Remediation Directive: Expression '{expr}' failed CONCENTRATED_WEIGHT limits. "
    "Incorporate catalog-valid group neutralization or cross-sectional dispersion operators to balance portfolio exposure."
)
# Case Low Sharpe:
lines.append(
    f"  => Remediation Directive: Expression '{expr}' yielded sub-threshold Sharpe ({sharpe:.2f} < {min_sharpe:.2f}). "
    "Explore structurally distinct economic hypotheses and alternative operator formulations."
)
```

---

### 2.2. Khử Positive & Negative Bias trong Prompt

#### A. Bỏ Mệnh lệnh cưỡng bức Alternative Data (Mandate)
- **Vị trí:** `src/brain_research/application/context_compiler.py`, hàm `build_dynamic_exploration_guidance`.
- **Hiện trạng:**
  ```python
  # CŨ:
  return (
      f"CROSS-DATASET & EXPLORATION MANDATE: Combine at least one alternative dataset field "
      f"(e.g. {', '.join(target_alts)}) with a core economic driver ({core_desc}). ..."
  )
  ```
- **Đặc tả mới:**
  Chuyển từ **MANDATE (ép buộc)** sang **OPPORTUNITY (gợi mở)**, hỗ trợ cả Alpha đơn danh mục (single-domain) lẫn Alpha đa danh mục (cross-domain):
  ```python
  # MỚI:
  return (
      f"CROSS-DATASET & EXPLORATION GUIDANCE: Diverse candidate signals may explore both deep single-domain "
      f"formulations ({core_desc}) and orthogonal cross-dataset combinations (e.g. {', '.join(target_alts)}) "
      f"leveraging catalog-resolved statistical operators, conditional filters, and moment estimators."
  )
  ```

#### B. Bỏ cấm cảm tính `close-open` và cấm lặp operator
- **Vị trí:** `src/brain_research/application/generation.py`, dòng 1638–1640.
- **Hiện trạng:**
  ```python
  # CŨ:
  "- DO NOT use close-open as the SOLE primary signal.
"
  "- DO NOT nest identical ranking or scaling operators more than 2 times.
"
  ```
- **Đặc tả mới:**
  Xóa bỏ 2 dòng cấm cảm tính trên. Việc kiểm soát chất lượng tín hiệu và chống bão hòa toán tử được ủy quyền hoàn toàn cho:
  1. `ASTNormalizer` và `sanitize_ast_root_wrappers` (loại bỏ nesting trùng lặp vô nghĩa ở tầng AST).
  2. `ExpressionCompiler` (Static AST Type & Unit Gate).
  3. Correlation Matrix & Turnover Thresholds tại Evaluation Gate.

#### C. Điều chỉnh cơ chế cảnh báo bão hòa Theme tại Cartography
- **Vị trí:** `src/brain_research/application/generation.py`, dòng 1052–1058.
- **Hiện trạng:** `if fail_rate >= 0.60 and count >= 2:` -> cảnh báo `AVOID over-using`.
- **Đặc tả mới:**
  Nâng ngưỡng mẫu tối thiểu từ 2 lên 5 thử nghiệm và chỉ cảnh báo khi tỷ lệ thất bại mang ý nghĩa thống kê cao:
  ```python
  # MỚI:
  if fail_rate >= 0.80 and count >= 5:
      high_fail_themes.append(str(theme))
  if high_fail_themes:
      lines.append(
          f"- Saturated Themes (Observed high failure rate across >= 5 iterations): "
          f"{', '.join(high_fail_themes)}. Consider testing orthogonal economic mechanisms rather than simple parameter tweaks."
      )
  ```

#### D. Xóa bỏ câu trùng lặp trong System Prompt
- **Vị trí:** `src/brain_research/application/generation.py`, dòng 1642 và 1648.
- **Hiện trạng:** Câu *"Ensure signal persistence and turnover align with the economic horizon. Rely on structural persistence, regime triggers, long-window statistics, or simulation-level portfolio decay rather than forcing redundant time-series smoothing."* bị lặp lại 2 lần.
- **Đặc tả mới:** Giữ lại duy nhất 1 lần tại mục `DYNAMIC SAFETY AND HYGIENE CONSTRAINTS`, loại bỏ câu trùng lặp tại mục `EXPLORATION AND DIVERSITY GUIDANCE`.

---

### 2.3. Hợp đồng dữ liệu: Dynamic Policy Injection

#### Chữ ký hàm cập nhật:
Cập nhật chữ ký của các hàm sinh feedback để nhận đối tượng `policy: EvaluationPolicy | None`:
```python
def _build_prior_feedback(
    prior_experiments: list[CandidateExperiment] | list[Any] | None = None,
    *,
    policy: EvaluationPolicy | None = None,
    relevant_items: list[RelevantMemoryItem] | None = None,
    current_hypothesis: str | None = None,
    target_fields: list[str] | None = None,
    theme: str | None = None,
    memory: Any | None = None,
    catalog_version: str | None = None,
    settings: dict[str, str] | None = None,
    regime: str | None = None,
) -> str:
```

#### Ánh xạ ngưỡng động (Dynamic Threshold Resolution):
```python
max_turnover = getattr(policy, "max_turnover", 0.70) if policy else 0.70
min_turnover = getattr(policy, "min_turnover", 0.01) if policy else 0.01
min_sharpe = getattr(policy, "min_sharpe", 1.25) if policy else 1.25
min_fitness = getattr(policy, "min_fitness", 1.00) if policy else 1.00
```
Mọi so sánh điều kiện `if/elif` và chuỗi thông báo lỗi trong feedback bắt buộc sử dụng các biến động này thay cho hằng số viết cứng.

---

### 2.4. Chuyển dịch sang Dynamic Catalog Selection (Thay thế 89 `CORE_PROMPT_FIELDS`)

#### Khai tử `CORE_PROMPT_FIELDS`:
- Xóa bỏ danh sách tĩnh 89 trường `CORE_PROMPT_FIELDS` trong `generation.py`.
- Xóa bỏ các nhánh tham chiếu tĩnh trong `_legacy_select_prompt_fields`.

#### Thuật toán Dynamic Field Selection chuẩn hóa:
Tất cả các lời gọi chọn trường vào prompt (`_select_prompt_fields`) ủy quyền duy nhất cho `retrieve_semantic_fields` tại `context_compiler.py`:
1. **Tier 1 - Classification / Group Fields (1–2 trường):**
   Trích xuất tự động các trường có `is_group=True` hoặc `category='CLASSIFICATION'` hoặc `data_type='group'` có trong `catalog` thực tế (ưu tiên theo phân cấp thị trường: subindustry > industry > sector > country > exchange).
2. **Tier 2 - Semantic BM25 Relevance (8–15 trường):**
   Tính điểm tương quan văn bản (BM25 token overlap + IDF weighting) giữa giả thuyết nghiên cứu (`packet.hypothesis`, `packet.mechanism`) với mô tả và tên trường trong catalog.
3. **Tier 3 - Dynamic Category Stratification (3–8 trường):**
   Lấy mẫu ngẫu nhiên có kiểm soát từ các category thực tế có trong catalog active (không dựa trên danh sách category hardcode) để đảm bảo độ bao phủ không gian dữ liệu đa dạng.
4. **Ràng buộc an toàn:** Tổng số trường đưa vào prompt luôn nằm trong khoảng an toàn từ 10 đến 25 trường, loại bỏ hoàn toàn các trường không có metadata xác thực (`unknown`).

---

## 3. Tiêu chí nghiệm thu (Acceptance Criteria)

1. **AC-1 (Zero Vietnamese in LLM Payloads):** Không còn bất kỳ ký tự tiếng Việt nào trong toàn bộ chuỗi string của `system_prompt` và `user_prompt` khi log hoặc inspect prompt hash.
2. **AC-2 (Zero Magic Metric Constants in Prompts):** Khi cấu hình `EvaluationPolicy(min_sharpe=1.80, max_turnover=0.40)`, toàn bộ thông điệp trong `_build_prior_feedback` phải hiển thị chính xác các ngưỡng `1.80` và `0.40`.
3. **AC-3 (Non-Mandatory Exploration):** Prompt không còn chứa từ khóa mang tính cưỡng bức `MANDATE` yêu cầu phải có Alternative Data; cho phép sinh biểu thức hợp lệ từ pure fundamental hoặc pure price-volume.
4. **AC-4 (No Static Field Hallucinations):** Toàn bộ trường trong prompt lấy 100% từ `compiler.catalog.fields` active, không chứa trường ảo từ danh sách tĩnh legacy.
5. **AC-5 (Prompt Deduplication):** System prompt không còn câu bị lặp kép dòng 1642 và 1648.
