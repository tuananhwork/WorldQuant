# Quyết định Kiến trúc (Decision 33): Kiến trúc Nghiên cứu Alpha Hai Băng tần (Dual-Band Alpha Research Architecture) & Vệ sinh Ngữ cảnh Bộ nhớ (Memory Context Sanitization)

- **Trạng thái:** APPROVED  
- **Ngày cập nhật:** 2026-09-07  
- **Người đề xuất:** Lead Quantitative Architect (WorldQuant BRAIN Platform)  
- **Mục tiêu:** Tái cấu trúc phân tách hoàn toàn pipeline nghiên cứu alpha thành hai băng tần vận hành độc lập (Band 1: Stateless Exploration vs Band 2: Stateful MCTS Exploitation), đồng thời chuẩn hóa vệ sinh ngữ cảnh bộ nhớ (Memory Context Sanitization) nhằm triệt tiêu hiện tượng ô nhiễm prompt (prompt bloat), khóa nhầm theme (false positive lockout), cấm nhầm toán tử nguyên thủy (primitive building block bans), và loại trừ các trường dữ liệu ma (phantom fields) khỏi phản hồi tương quan.
- **Khu vực tác động:**
  - `src/brain_research/graph/autonomous.py` (Autonomous Research Graph Router & Orchestration)
  - `src/brain_research/application/generation.py` (`_build_prior_feedback`, Prompt Assembly)
  - `src/brain_research/application/context_compiler.py` (`_build_correlation_feedback`, Negative Constraints)
  - `src/brain_research/domain/cartography.py` (Factor Theme Saturation Threshold & Tracking)
  - `src/brain_research/domain/memory.py` (Research Memory & Promising Alphas Lineage)
  - `src/brain_research/domain/alpha.py` (AST Fingerprint Deduplication Gate)
  - `src/brain_research/benchmark/agents.py` (MCTS Exploitation Engine)
- **Nguồn tham chiếu:**
  - `docs/specs/worldquant-brain-dual-band-research-and-memory-sanitization.md`
  - `docs/plans/worldquant-brain-dual-band-research-and-memory-sanitization.md`
  - `docs/decisions/worldquant-brain-prompt-context-compiler-refactor.md`
  - `docs/decisions/worldquant-brain-crossover-debiasing-and-theme-round-robin.md`
  - `docs/decisions/worldquant-brain-comprehensive-alpha-debiasing-and-deep-ast-sanitizer.md`
  - `docs/dev_rules/AI_DOCUMENT_RULES.md`
- **Phạm vi (Scope):**
  - Tách biệt hai luồng thực thi: **Band 1 (Stateless Exploration Engine)** cho nghiên cứu giả thuyết mới không mang gánh nặng thất bại quá khứ; và **Band 2 (Stateful MCTS Exploitation Engine)** chỉ kích hoạt khi alpha đạt ngưỡng chất lượng cao (`Sharpe >= 1.0` hoặc `Fitness >= 0.8`).
  - Tối ưu hóa bộ nhớ ngắn hạn trong prompt: nén `_build_prior_feedback` giảm hơn 80% token, tăng ngưỡng bão hòa theme tại `cartography.py` từ `N >= 5` lên `N >= 20`.
  - Làm sạch quy tắc phủ định: lọc bỏ phantom fields không có trong active catalog, giới hạn ràng buộc cấu trúc âm ở cây AST có độ sâu `depth >= 3` (không cấm toán tử đơn như `ts_decay_linear`).
  - Chuyển giao toàn bộ việc chống trùng lặp (deduplication) sang bộ lọc tất định (AST Fingerprint Gate) ở backend thay vì nhồi nhét bộ nhớ vào LLM context.
- **Giả định (Assumptions):**
  - Khám phá giả thuyết mới (Exploration) đạt hiệu quả cao nhất khi LLM tập trung 100% vào cơ chế kinh tế vi mô/vĩ mô và các trường dữ liệu sạch trong catalog, không bị phân tâm bởi các công thức thất bại trước đó.
  - Tối ưu hóa cục bộ (Exploitation/MCTS) chỉ phát huy tác dụng khi xuất phát từ một biểu thức có tín hiệu thực sự (`Sharpe >= 1.0` hoặc `Fitness >= 0.8`), mang theo ngữ cảnh phả hệ (lineage telemetry) cục bộ.
  - Việc deduplication dựa trên AST Fingerprinting ở backend hoàn toàn tất định và có độ chính xác 100%, không cần LLM phải tự ghi nhớ danh sách biểu thức đã thử.
- **Hợp đồng & Giao diện (Contracts):**
  - **Band 1 Exploration Contract:** Prompt đầu vào chỉ chứa: (1) Economic Hypothesis & Empirical Mechanism, (2) Clean Catalog Data Fields, (3) Operator Grammar. Zero past failed expressions.
  - **Band 2 Exploitation Contract:** Nhận `promising_alpha` duy nhất kèm telemetry (Sharpe, Turnover, Fitness, Sub-theme, Mutation targets: decay parameter, group neutralization level, outlier handling).
  - **Memory Sanitization Contract:** `_build_prior_feedback` tối đa 2 items (thay vì 5), định dạng single-line thu gọn; `is_theme_saturated` chỉ trả về `True` khi `count >= 20` và `ratio >= 0.40`.
- **Tiêu chí chấp thuận (Acceptance Criteria):**
  - **AC-1:** Band 1 không chứa bất kỳ raw failed formula nào trong prompt; token overhead giảm >= 80% tại khối prior feedback.
  - **AC-2:** Band 2 chỉ kích hoạt khi ứng viên đạt `Sharpe >= 1.0` hoặc `Fitness >= 0.8`, chuyển giao chính xác phả hệ đơn tuyến (single lineage).
  - **AC-3:** Theme không bị khóa non (no premature lockout) khi số lượng thử nghiệm dưới 20 (`N < 20`).
  - **AC-4:** Không có trường phantom nào xuất hiện trong prompt feedback; các toán tử nguyên thủy (`ts_decay_linear`, `rank`, `ts_mean`, `zscore`) không bao giờ bị cấm trong negative constraints.
  - **AC-5:** 100% biểu thức trùng lặp AST fingerprint bị chặn ngay tại backend gate trước khi gọi mô phỏng, ghi nhận vào audit telemetry.
- **Rủi ro & Giảm thiểu (Risks & Mitigations):**
  - *Rủi ro:* Band 1 lặp lại ý tưởng đã thử nếu không có bộ nhớ trong prompt.  
    *Giảm thiểu:* Backend AST Fingerprint Gate lập tức chặn biểu thức trùng ở mức chi phí token = 0 và thời gian < 1ms, buộc generator sinh lại hoặc lấy hypothesis tiếp theo.
  - *Rủi ro:* Ngưỡng `N >= 20` có thể làm tập trung quá nhiều thử nghiệm vào một theme yếu.  
    *Giảm thiểu:* Thuật toán Pareto Selection kết hợp Sharpe/Fitness decay tự động giảm điểm ưu tiên của theme nếu tỷ lệ thất bại liên tục tăng.
- **Điều kiện Hoàn tác & Dừng (Rollback & Stop Conditions):**
  - Hoàn tác cấu hình về single-loop nếu phát hiện Band 2 kích hoạt sai ngưỡng (`Sharpe < 1.0` lọt vào MCTS queue).
  - Kích hoạt Soft Pause nếu tỷ lệ AST Fingerprint Rejection vượt quá 50% liên tiếp trong 10 iterations (dấu hiệu hypothesis generator bị kẹt không gian mẫu).
- **Câu hỏi mở:** Có nên mở rộng Band 2 để hỗ trợ multi-parent genetic crossover giữa các alpha thuộc cùng sub-theme hay không? (Sẽ xem xét tại Decision tiếp theo sau khi đo lường hiệu quả single-lineage MCTS).
- **Change log:** 2026-09-07 — Ban hành quyết định kiến trúc Decision 33 phê duyệt Dual-Band Research Architecture và Memory Context Sanitization.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong quá trình vận hành nghiên cứu alpha tự trị quy mô lớn trên nền tảng WorldQuant BRAIN, việc trộn lẫn giữa **Khám phá (Exploration)** và **Khai thác (Exploitation)** trong cùng một luồng tạo prompt đơn nhất đã bộc lộ 4 điểm nghẽn nghiêm trọng:

1. **Ô nhiễm Ngữ cảnh & Lãng phí Token (Memory Bloat & Token Inefficiency):**
   - Hàm `_build_prior_feedback` trước đây nạp tới 5 thử nghiệm thất bại gần nhất cùng toàn bộ thông điệp lỗi dài dòng. Việc này tiêu tốn hơn 1.500–2.500 tokens vô ích cho mỗi LLM turn.
   - Thay vì kích thích sự sáng tạo, việc nhồi nhét các công thức thất bại biến LLM thành một "bộ lọc sửa lỗi vụn vặt" (tập trung vào vá lỗi vi mô của công thức cũ thay vì tìm kiếm cơ chế kinh tế mới).

2. **Khóa Theme Non do Ngưỡng Bão hòa Quá Thấp (Premature Theme Saturation Lockout):**
   - Trong `cartography.py`, ngưỡng bão hòa theme được cấu hình ở mức `N >= 5` hoặc `count / total >= 0.40`.
   - Khi hệ thống mới chạy 5–10 iterations đầu tiên, một theme nghiên cứu tiềm năng (ví dụ: `VOLUME_LIQUIDITY` hay `FUNDAMENTAL_VALUATION`) bị đánh dấu bão hòa quá sớm, khóa chặt toàn bộ việc khám phá sâu trong khi không gian nhân tố của theme đó mới chỉ được khai thác bề mặt.

3. **Cấm Đoán Cực đoan & Lỗi Trường Dữ liệu Ma (Primitive Bans & Phantom Fields):**
   - Module `context_compiler.py` và feedback tương quan khi trích xuất negative structural patterns đôi khi tạo ra các câu cấm như: `"DO NOT generate expressions matching: ts_decay_linear(...)"`. Điều này làm tê liệt khả năng làm mượt dữ liệu của LLM, vì `ts_decay_linear` là một building block nguyên thủy cơ bản.
   - Thêm vào đó, một số trường dữ liệu không còn tồn tại trong catalog đang kích hoạt (phantom fields từ các bản ghi lịch sử cũ) vẫn bị đưa vào prompt, khiến LLM hoang mang và sinh biểu thức chứa trường không hợp lệ.

4. **Trách nhiệm Chống Trùng lặp Đặt Sai Vị trí (Misplaced Deduplication Responsibility):**
   - Hệ thống cố gắng dùng LLM In-Context Memory để "nhớ" không sinh lại công thức cũ. Đây là điểm yếu cố hữu của LLM (chú ý phân tán, context window suy giảm độ chính xác).
   - Chống trùng lặp là bài toán cấu trúc tất định, cần được đảm bảo 100% bởi bộ lọc AST Fingerprint tại backend.

---

## 2. Các Phương án Cân nhắc & Đánh đổi (Tradeoffs & Alternatives)

### Vấn đề 1: Phân tách Luồng Nghiên cứu
- **Phương án A (Duy trì Unified Single-Loop, chỉ rút ngắn prompt):** Giữ nguyên một vòng lặp duy nhất nhưng cắt giảm số lượng ký tự của prompt.
  - *Đánh đổi:* Đơn giản nhưng không giải quyết được xung đột mục tiêu: Exploration cần không gian tự do tối đa để sáng tạo cơ chế kinh tế mới, trong khi Exploitation cần dữ liệu đo lường chi tiết để tinh chỉnh tham số và cấu trúc.
- **Phương án B (Dual-Band Research Architecture - Được chọn):**
  - **Band 1 (Stateless Exploration):** 100% phi trạng thái đối với các thất bại cũ, tập trung vào bài báo khoa học, giả thuyết kinh tế và danh mục trường dữ liệu sạch.
  - **Band 2 (Stateful MCTS Exploitation):** Kích hoạt có điều kiện khi phát hiện Alpha tiềm năng (`Sharpe >= 1.0` hoặc `Fitness >= 0.8`), truyền đầy đủ telemetry đơn tuyến và mục tiêu biến dị (mutation targets).
  - *Ưu điểm:* Tối ưu hóa tuyệt đối mục tiêu của từng giai đoạn; giảm chi phí token cho Band 1 và tối đa hóa xác suất biến dị thành công cho Band 2.

### Vấn đề 2: Ngưỡng Bão hòa Nhân tố trong Cartography
- **Phương án A (Giữ nguyên N >= 5 hoặc N = 10):**
  - *Nhược điểm:* Quá nhạy cảm trong các vòng lặp ban đầu, dẫn đến việc xoay tua theme liên tục mà không có theme nào được đào sâu.
- **Phương án B (Nâng ngưỡng lên N >= 20 kết hợp tỷ lệ danh mục - Được chọn):**
  - Đảm bảo mỗi theme có ít nhất 20 thực nghiệm trước khi xem xét khóa, đồng thời vẫn bảo vệ danh mục khỏi việc tập trung quá mức (khi `ratio >= 0.40` và `count >= 20`).

### Vấn đề 3: Vệ sinh Quy tắc Phủ định & Phản hồi Tương quan
- **Phương án A (Chỉ cảnh báo mềm trong Prompt):**
  - *Nhược điểm:* LLM dễ bỏ qua hoặc vẫn sinh trùng lặp.
- **Phương án B (Lọc bỏ Phantom Fields + Giới hạn Negative Constraints Depth >= 3 + AST Backend Gate - Được chọn):**
  - Chỉ đưa vào prompt các trường dữ liệu có trong active catalog.
  - Ràng buộc cấu trúc âm (negative constraints) chỉ áp dụng cho cây AST có độ phức tạp `depth >= 3`, bảo vệ tuyệt đối các toán tử đơn lẻ.
  - Toàn bộ việc deduplication được kiểm soát tất định tại backend gate.

---

## 3. Quyết định Kiến trúc Chốt (Architectural Decisions)

```
                                  ┌─────────────────────────────────────────┐
                                  │   arXiv / Research Paper Ingestion      │
                                  └────────────────────┬────────────────────┘
                                                       │
                                                       ▼
┌─────────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│ BAND 1: STATELESS EXPLORATION ENGINE                                                                            │
│ - Fresh Hypothesis & Economic Mechanisms                                                                        │
│ - Clean Active Catalog Fields (Top 10-25)                                                                       │
│ - 0 Past Failed Formulas in Prompt (Zero Memory Bloat)                                                          │
│ - Output: Novel Alpha Hypotheses & FASTEXPR Candidates                                                          │
└──────────────────────────────────────────────────────┬──────────────────────────────────────────────────────────┘
                                                       │
                                                       ▼
                                  ┌─────────────────────────────────────────┐
                                  │   Backend AST Fingerprint Dedup Gate    │ ◄─── Chặn 100% trùng lặp tất định
                                  └────────────────────┬────────────────────┘
                                                       │
                                                       ▼
                                  ┌─────────────────────────────────────────┐
                                  │   FastExpr Screening Simulation         │
                                  └────────────────────┬────────────────────┘
                                                       │
                         ┌─────────────────────────────┴─────────────────────────────┐
                         │                                                           │
                         ▼ [Sharpe < 1.0 & Fitness < 0.8]                            ▼ [Sharpe >= 1.0 OR Fitness >= 0.8]
           ┌───────────────────────────┐                               ┌───────────────────────────┐
           │ Record to Research Memory │                               │ Promising Alpha Candidate │
           │ (Sanitized AST Telemetry) │                               └─────────────┬─────────────┘
           └───────────────────────────┘                                             │
                                                                                     ▼
┌─────────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│ BAND 2: STATEFUL MCTS EXPLOITATION ENGINE                                                                       │
│ - Focused Single-Lineage Telemetry (Parent Sharpe, Turnover, Fitness)                                          │
│ - Targeted Mutation Operators (Decay Tuning, Neutralization Depth, Outlier Handling)                            │
│ - Local Parameter Search & AST Genetic Crossover (0.05 <= AST Similarity <= 0.60)                              │
│ - Output: High-Performance Orthogonal Alpha Candidates                                                          │
└──────────────────────────────────────────────────────┬──────────────────────────────────────────────────────────┘
                                                       │
                                                       ▼
                                  ┌─────────────────────────────────────────┐
                                  │ Full WQB Simulation & Submission Policy │
                                  └─────────────────────────────────────────┘
```

### 3.1. Phân định Băng tần Kép (Dual-Band Specification)
1. **Band 1 (Stateless Exploration Engine):**
   - Vận hành hoàn toàn phi trạng thái đối với các biểu thức thất bại trong quá khứ.
   - Ngữ cảnh nạp vào LLM bao gồm: Giả thuyết kinh tế học (Economic Hypothesis), dẫn chứng thực nghiệm (Empirical Mechanism), danh mục trường dữ liệu sạch (Catalog Fields được chọn lọc động), và hợp đồng toán tử (Operator Signatures).
   - Tuyệt đối không nhồi nhét danh sách các công thức thất bại, giải phóng 100% năng lực suy luận của mô hình cho việc khám phá cấu trúc mới.

2. **Band 2 (Stateful MCTS Exploitation Engine):**
   - Chỉ kích hoạt khi một alpha candidate vượt qua bộ lọc chất lượng sơ cấp: `Sharpe >= 1.0` hoặc `Fitness >= 0.8`.
   - Nhận ngữ cảnh phả hệ tập trung (Single-Lineage Telemetry): Chỉ số Sharpe/Turnover/Fitness của biểu thức mẹ, mục tiêu tối ưu cụ thể (giảm turnover, tăng độ mượt chuỗi thời gian, trung hòa ngành sâu hơn).
   - Áp dụng các toán tử biến dị định hướng (MCTS Mutation & Genetic AST Crossover) với ngưỡng khoảng cách cấu trúc `0.05 <= AST Similarity <= 0.60`.

### 3.2. Vệ sinh Ngữ cảnh Bộ nhớ (Memory Context Sanitization)
1. **Tối ưu hóa `_build_prior_feedback`:**
   - Giới hạn số lượng phản hồi tối đa `top_k = 2` (thay vì 5).
   - Chuyển sang định dạng single-line súc tích:
     `- [FAILED - Turnover 0.82 > 0.70]: 'rank(close / ts_mean(close, 20))' -> High turnover. Suggest time-series smoothing or group ranking.`
   - Khử toàn bộ các đoạn giải thích văn xuôi dài dòng và văn bản song ngữ, cắt giảm token overhead từ ~1.800 tokens xuống < 300 tokens (>80% token reduction).

2. **Chuẩn hóa Ngưỡng Bão hòa trong `cartography.py`:**
   - Nâng ngưỡng bão hòa tuyệt đối của một Factor Theme từ `count >= 3` (hoặc `N >= 5`) lên `count >= 20`.
   - Công thức tính điểm bão hòa `get_theme_saturation_score`:
     ```python
     if total_promoted == 0:
         return round(min(1.0, count / 20.0), 4)
     ratio = count / total_promoted
     if count >= 20 and ratio >= 0.40:
         return round(min(1.0, max(0.60, ratio * 1.5)), 4)
     return round(max(0.0, count / 20.0), 4)
     ```
   - Triệt tiêu hiện tượng báo động giả (false positive lockout), cho phép vòng lặp tự trị khai phá triệt để từng nhóm nhân tố.

3. **Lọc Ràng buộc Âm & Khử Trường Dữ liệu Ma trong `context_compiler.py`:**
   - Lọc bỏ 100% các trường dữ liệu xuất hiện trong bộ nhớ tương quan nhưng không tồn tại trong `active_catalog_fields`.
   - Quy tắc phủ định cấu trúc (Negative Structural Constraints) chỉ áp dụng cho các cây AST phức hợp có độ sâu `depth >= 3`.
   - Nghiêm cấm đưa các toán tử nguyên thủy đơn lẻ (`ts_decay_linear(...)`, `rank(...)`, `ts_mean(...)`, `zscore(...)`, `scale(...)`, `group_rank(...)`, `group_neutralize(...)`) vào danh sách cấm.

4. **Chốt chặn Deduplication Tất định tại Backend Gate:**
   - Mọi biểu thức sinh ra từ Band 1 và Band 2 đều được chuẩn hóa AST (`ASTNormalizer`) và băm mã vân tay (`ASTFingerprint`).
   - Nếu fingerprint đã tồn tại trong `ResearchMemory` hoặc `SubmissionStore`, backend gate từ chối ngay lập tức (`DUPLICATE_AST_FINGERPRINT`) mà không tốn chi phí gọi API mô phỏng hay phụ thuộc vào khả năng ghi nhớ của LLM.

---

## 4. Tác động Kiến trúc & Sơ đồ Trạng thái (System Architecture Impact)

### 4.1. Ma trận Trách nhiệm Thành phần (Component Responsibility Matrix)

| Thành phần Module | Trách nhiệm Trước Refactor | Trách nhiệm Sau Refactor (Decision 33) |
|---|---|---|
| `autonomous.py` | Chạy single-loop chung cho mọi alpha, nhồi nhét feedback vào mọi prompt. | Điều phối phân luồng: Điều hướng hypothesis mới vào **Band 1**, điều hướng candidate tiềm năng (`Sharpe >= 1.0`) vào **Band 2**. |
| `generation.py` | `_build_prior_feedback` nạp 5 items dài dòng, tiêu tốn >1.800 tokens. | `_build_prior_feedback` nén tối đa 2 items single-line, <300 tokens. Band 1 bỏ qua feedback thất bại. |
| `cartography.py` | Khóa theme khi `count >= 3` hoặc `N >= 5`, gây lockout sớm. | Khóa theme khi `count >= 20` và `ratio >= 0.40`, triệt tiêu false positive. |
| `context_compiler.py` | Chứa phantom fields và có nguy cơ cấm nhầm toán tử cơ bản. | Lọc sạch phantom fields; bảo vệ toán tử nguyên thủy, chỉ cấm pattern AST `depth >= 3`. |
| `alpha.py` (Gate) | Kiểm tra cú pháp và AST cơ bản. | Đảm nhận 100% trách nhiệm Deduplication qua AST Fingerprinting trước khi mô phỏng. |

---

## 5. Kế hoạch Kiểm chứng & Nghiệm thu (Verification & Evidence)

1. **Unit Test Coverage:**
   - `tests/unit/test_dual_band_research.py`: Xác minh Band 1 không chứa failed formula dump, Band 2 chỉ nhận candidate `Sharpe >= 1.0`.
   - `tests/unit/test_memory_sanitization.py`: Xác minh `_build_prior_feedback` tối đa 2 items single-line, giảm token > 80%.
   - `tests/unit/test_cartography_saturation.py`: Xác minh ngưỡng saturation `N >= 20`.
   - `tests/unit/test_context_compiler_sanitization.py`: Xác minh không còn phantom fields và primitive operators không bị cấm.
2. **Quality Gates:**
   - `uv run pytest tests/unit -m "not slow" -q` -> 100% Passed.
   - `uv run ruff check src tests main.py` -> 0 errors.
   - `uv run mypy src/brain_research main.py` -> 0 type issues.

---

## 6. Điều kiện Hoàn tác (Rollback Plan)

Trong trường hợp phát hiện bất kỳ sự cố nào ảnh hưởng đến tính ổn định của hệ thống:
1. **Bước 1:** Khôi phục tham số `saturation_capacity` trong `cartography.py` về giá trị mặc định an toàn nếu phát hiện suy giảm đa dạng danh mục.
2. **Bước 2:** Bật cờ cấu hình dự phòng `WQB_FORCE_UNIFIED_GENERATION=true` để đưa router LangGraph về chế độ single-loop truyền thống trong khi bảo toàn các cải tiến về sanitization.
3. **Bước 3:** Chạy preflight diagnostics (`uv run python main.py doctor`) để xác nhận tính toàn vẹn của state store và adapter.
