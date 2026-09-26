# Quyết định Kiến trúc 115: Tinh Gọn Kiến Trúc Prompt LLM, Bổ Sung Ngữ Nghĩa Toán Học Trừu Tượng và Đa Dạng Hóa Khám Phá Trực Giao (LLM Prompt Architecture Refinement, Abstract Mathematical Primitives, and Orthogonal Intra-Batch Exploration)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-26  
**Tác giả / Agent:** Lead Quantitative Architect & LLM Reasoning Specialist  
**Mục tiêu:** Tinh giản và loại bỏ toàn bộ văn bản phòng thủ trùng lặp trong prompt LLM, trang bị các nguyên lý toán học lượng tử trừu tượng (Scale Invariance, Time-Series Rate of Change, Persistence, Regime Conditioning) mà không vi phạm quy tắc cấm mớm bài (`LLM_PROMPT_RULES.md`), và nâng cấp cơ chế phản hồi chẩn đoán khách quan giúp LLM tự do khai phá các không gian alpha đạt Sharpe $\ge 1.25$ và Fitness $\ge 1.00$.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/113-eliminate-rank-injection-dynamic-optimizer-and-llm-reprompting.md`
- `docs/decisions/114-dynamic-catalog-aware-intent-resolution-and-mutation-inheritance.md`

**Phạm vi tác động:**
- `src/brain_research/application/generation.py`
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `src/brain_research/application/analysis.py`
- `src/brain_research/application/context_compiler.py`
- `tests/unit/test_prompt_architecture.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua đợt kiểm toán độc lập trace `de7e0638c31a2a55d6549bbefaf83cea` và `a458c1e248287cda5b400a633ab8f503`, hệ thống bộc lộ 3 vấn đề cốt lõi tại tầng LLM Prompt & Reasoning:

1. **Bẫy phòng thủ quá mức và trùng lặp văn bản (Defensive Prompt Bloat):**
   Trong `generation.py`, các khối cảnh báo cấm đoán ("Never do X", "Guard against Y", "Always do Z") bị lặp lại 3–4 lần, chiếm tới 60% không gian context. Điều này làm cạn kiệt ngân sách chú ý (attention budget) của mô hình, khiến LLM rơi vào trạng thái *over-constrained*, chỉ dám sinh các biểu thức an toàn, rập khuôn.
2. **Hội chứng "Nồi lẩu thập cẩm" (Monolithic Multi-Factor Cramming):**
   Prompt hiện tại chưa làm rõ nguyên tắc tinh gọn tín hiệu (Compact Signal Kernel), khiến LLM cố tình nhồi nhét 4–5 trường khác nhau vào một biểu thức duy nhất (AST depth $\ge 19$), dẫn đến việc tín hiệu bị pha loãng, dính lỗi `CONCENTRATED_WEIGHT` và trượt Sharpe ở mức 0.85 - 1.02. Trong khi đó, biến thể tinh gọn 1–2 trường từ Optimizer (`pwRGq2jq`) lại đạt Sharpe **1.13** và Fitness **1.00**.
3. **Thiếu các nguyên lý toán học trừu tượng (Missing Abstract Mathematical Primitives):**
   Prompt không được "mớm bài" công thức cụ thể theo `LLM_PROMPT_RULES.md`, nhưng lại thiếu các hướng dẫn trừu tượng về đặc tính chuỗi thời gian (như chuyển đổi dữ liệu kế toán tĩnh thành tốc độ biến thiên, hoặc chuẩn hóa phân phối theo quy mô và phương sai), khiến LLM sử dụng các trường `ts_backfill` thô gây co cụm trọng số.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Tinh Gọn System Prompt & Loại Bỏ Văn Bản Trùng Lặp
- Loại bỏ toàn bộ các đoạn lặp lại về Safe Denominator Protection, Continuous Transformations và Weight Concentration Guard.
- Giữ lại một cấu trúc System Prompt tinh gọn, mạch lạc, bằng 100% tiếng Anh kỹ thuật định lượng chuẩn.

### 2.2. Bổ Sung 4 Trụ Cột Toán Học Định Lượng Trừu Tượng (Abstract Mathematical Primitives)
Trang bị cho LLM tư duy định lượng trừu tượng mà tuyệt đối không đưa ra bất kỳ công thức mẫu nào:
1. **Scale-Invariance & Dimensionless Normalization:** Hướng dẫn chuyển đổi mọi đại lượng đo lường tuyệt đối về dạng vô hướng (thông qua tỷ số quy mô, xếp hạng chéo hoặc độ lệch chuẩn).
2. **Time-Series Rate of Change & Historical Dislocation:** Nhận diện sự khác biệt giữa dữ liệu báo cáo tài chính hàng quý (bất động dài ngày) và dữ liệu giá hàng ngày; khuyến khích khảo sát tốc độ biến thiên hoặc độ lệch so với lịch sử thay vì dùng giá trị tĩnh.
3. **Signal Persistence & Temporal Smoothing:** Định hướng áp dụng các phép lọc thời gian phù hợp với chu kỳ nắm giữ của giả thuyết nhằm giảm thiểu vòng quay danh mục và tối ưu hóa chỉ số Fitness.
4. **Regime & Anomaly Conditioning:** Khuyến khích lọc tín hiệu theo các điều kiện thị trường đặc thù (khi có đột biến thanh khoản hoặc biên độ dao động) để gia tăng tỷ lệ tín hiệu trên nhiễu.

### 2.3. Đa Dạng Hóa Khám Phá Trực Giao Trong Cùng Một Batch (Orthogonal Intra-Batch Exploration)
Hướng dẫn LLM khi sinh batch $N$ ứng viên cho một giả thuyết hãy tiếp cận theo 4 góc nhìn toán học trực giao:
- Biến thể Tương quan / Phân kỳ (Correlation / Divergence).
- Biến thể Tốc độ thay đổi / Tăng tốc (Rate of Change / Momentum).
- Biến thể Độ lệch thống kê / Phân phối (Statistical Moments / Historical Z-Score).
- Biến thể Kích hoạt theo điều kiện (Conditional Trigger / Regime Filter).

### 2.4. Phản Hồi Chẩn Đoán Khách Quan (Objective Diagnostic Feedback)
Nâng cấp `analysis.py` và `generation.py` để khi mô phỏng thất bại, hệ thống cung cấp dữ liệu định lượng chính xác (ví dụ: mức độ co cụm của top 5 mã, tỷ lệ vòng quay hàng ngày so với biên lợi nhuận) kèm phân tích đánh đổi toán học tổng quát, để LLM tự quyết định cấu trúc điều chỉnh phù hợp.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Tối ưu hóa 100% khả năng sáng tạo của LLM mà không bị thiên vị công thức mẫu.
  - Giảm thiểu 50% kích thước context prompt rác, tăng tốc độ sinh và độ tập trung của mô hình.
  - Tuân thủ tuyệt đối 100% `LLM_PROMPT_RULES.md` và `CLAUDE.md`.
- **Rủi ro & Giảm thiểu:**
  - *Rủi ro sinh lỗi chia cho 0:* Đã có `StrictAstPreflightValidator` và `has_unconstrained_divide` bắt chặt ở tầng static gate.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Unit Test Suite (`tests/unit/test_prompt_architecture.py`):**
   - Xác thực System Prompt và User Prompt không chứa sample alphas, không chứa tiếng Việt, không trùng lặp văn bản.
   - Xác thực prompt tuân thủ đầy đủ checklist của `LLM_PROMPT_RULES.md`.
2. **Kiểm tra Hệ thống:**
   - `uv run pytest tests/unit -m "not slow" -q` pass 100%.
   - `uv run ruff check src tests main.py` sạch sẽ.
