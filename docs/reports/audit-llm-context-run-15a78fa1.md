# Báo Cáo Kiểm Toán Context & LLM Nodes — Run 15a78fa1

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-25  
**Mục tiêu:** Kiểm toán chi tiết 5 LLM nodes trong đợt chạy Run 2 (`run-15a78fa1-8393-4b7c-90da-02bc1c16b74f`), đối chiếu luồng ngữ cảnh Research → Hypothesis Planning → Alpha Generation → Reflection & Remediation, kiểm tra tính toàn vẹn của thông tin, độ phong phú của dữ liệu catalog và tuân thủ tuyệt đối quy tắc `docs/dev_rules/LLM_PROMPT_RULES.md`.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `data/brain-research.db` (bảng `research_packets`, `research_hypotheses`, `candidates`, `evaluations`)
- `src/brain_research/application/research_synthesis.py`
- `src/brain_research/application/hypothesis_planning.py`
- `src/brain_research/application/generation.py`
- `src/brain_research/application/analysis.py`
**Assumption:**
- LLM nodes hoạt động trên mô hình `gemini-3.7-flash-high` qua `cli-proxy-api`.
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Auditor 2 (LLM Context Specialist)  
**Change log:** 2026-09-25 — Khởi tạo báo cáo kiểm toán context và LLM nodes cho Run 15a78fa1.

---

## 1. Đánh giá Chuỗi Ngữ Cảnh Qua 4 Tầng LLM

### 1. Tầng 1: Pure LLM Research Synthesis (`research_synthesis.py`)
- **Hoạt động thực tế:** Đã sinh thành công 20 Research Packets độc lập với các chủ đề đa dạng:
  - `Accrual-Decomposed Core Operating Profitability and Analyst Dispersion Asymmetry`
  - `Order-Flow Imbalance and Option Skew Interaction`
  - `Capital Expenditure Surprises and Short-Term Refinancing Vulnerability`
  - `Intangible Capital Accumulation and Cross-Sectional Momentum Drift`
- **Đánh giá Ngữ cảnh:**
  - Không bị trùng lặp ngữ nghĩa nhờ `SemanticResearchDeduplicator` (ngưỡng tương đồng cosine < 0.78).
  - Xuất phát từ trực giác kinh tế vi mô và cơ chế bất cân xứng thông tin chuẩn mực.

### 2. Tầng 2: Hypothesis Planning (`hypothesis_nodes.py`, `hypothesis_formulation.py`)
- **Hoạt động thực tế:** Chuyển hóa từng packet thành `CanonicalHypothesisCard` với danh sách `field_intents` và `falsification_criteria`.
- **Đánh giá Ngữ cảnh:**
  - Ngữ nghĩa từ luận điểm nghiên cứu được bảo toàn nguyên vẹn khi chuyển sang cấu trúc kế hoạch kiểm chứng.
  - Tuy nhiên, một số `target_field_keywords` đưa ra quá rộng, dẫn đến việc vector retrieval trả về các trường tổng quát thay vì các trường đặc thù có tính dự báo cao.

### 3. Tầng 3: Alpha Generation (`generation.py`, `context_compiler.py`)
- **Hoạt động thực tế:** Sinh ra 70 biểu thức alpha ứng viên.
- **Đánh giá Ngữ cảnh:**
  - Ngữ pháp FASTEXPR hoàn toàn hợp lệ, 100% vượt qua AST Static Validator.
  - **Điểm nghẽn:** Các biểu thức sinh ra có xu hướng kết hợp nhiều toán tử `add(rank(...), rank(...))` liên tiếp nhưng thiếu bước scaling hoặc rank tổng thể ở lớp ngoài cùng, gây ra lỗi `CONCENTRATED_WEIGHT` khi mô phỏng.

### 4. Tầng 4: Reflection, Remediation & Quantitative Feedback (`analysis.py`, `remediation.py`)
- **Hoạt động thực tế:** Khi alpha bị từ chối với lỗi Sharpe thấp hoặc phân bổ tập trung, hệ thống đã sinh ra chẩn đoán định lượng chính xác:
  `Candidate evaluation identified portfolio weight concentration (CONCENTRATED_WEIGHT)... Actionable prescription: Apply mathematical polarity inversion or broad cross-sectional distribution bounding`.
- **Đánh giá Ngữ cảnh:**
  - Thông điệp phản hồi hoàn toàn định lượng, không áp đặt công thức mẫu, tuân thủ đúng quy tắc LLM Prompt Rules.

---

## 2. Chi tiết Các Phát hiện Kiểm toán (Findings)

### Finding 1: Context Rộng Khiến Vector Retrieval Bị Loãng Sang Các Trường Kém Thanh Khoản
- **Evidence:**
  - Trong `generation.py`: Khi prompt yêu cầu sinh alpha cho chủ đề Refinancing/Debt, vector retrieval nạp các trường như `anl4_fs_guidances_advanced_af_nd_capex_value` có độ phủ (coverage) trung bình chỉ ~0.45.
  - Khi một trường có độ phủ thấp được đưa vào biểu thức mà không có `ts_backfill` dài hoặc `group_rank` an toàn, số lượng cổ phiếu có tín hiệu bị giảm sút nghiêm trọng, gián tiếp gây ra `CONCENTRATED_WEIGHT`.
- **Issue:** Tiêu chí lọc trường dữ liệu cần ưu tiên các trường có độ bao phủ cao (Coverage >= 0.70) hoặc tự động áp dụng `ts_backfill` thích hợp.
- **Root Cause:** Vector retrieval chỉ xếp hạng theo khoảng cách cosine của text description mà chưa gắn trọng số ưu tiên cho độ bao phủ dữ liệu (`date_coverage`, `universe_coverage`).
- **Impact:** Biểu thức bị thiếu hụt dữ liệu trên một số mã cổ phiếu, làm hẹp universe đầu tư thực tế.
- **Recommended Fix:** Trong `vector_store.py` và `context_compiler.py`: Kết hợp điểm tương đồng ngữ nghĩa với hệ số phạt độ bao phủ (coverage penalty) để ưu tiên các trường có coverage >= 0.70.

---

### Finding 2: Tuân Thủ Chuẩn Ngôn Ngữ và Khử Thiên Kiến Mẫu (100% Purity Verified)
- **Evidence:**
  - Toàn bộ system prompts, user prompts, context compiler templates, diagnostic cues trong Run 2 đều sử dụng 100% Pure Standard English.
  - Không có bất kỳ ví dụ công thức mẫu nào xuất hiện trong prompt.
  - Toàn bộ biểu thức được sinh ra hoàn toàn do mô hình tự suy luận từ catalog trường dữ liệu và ngữ pháp FASTEXPR trừu tượng.
- **Issue:** Không có vi phạm.
- **Root Cause:** Thiết kế prompt đã tuân thủ nghiêm ngặt `docs/dev_rules/LLM_PROMPT_RULES.md`.
- **Impact:** Đảm bảo tính mở, sáng tạo tối đa cho mô hình.

---

## 3. Kết luận và Khuyến nghị Triển khai
1. Nâng cao chất lượng trường dữ liệu retrieved bằng cách lọc ưu tiên các trường có `coverage >= 0.70`.
2. Cung cấp hướng dẫn kiến trúc tín hiệu chuẩn (Normalized Multi-factor Composition) trong prompt trừu tượng để biểu thức luôn có phân phối trọng số đồng đều.
