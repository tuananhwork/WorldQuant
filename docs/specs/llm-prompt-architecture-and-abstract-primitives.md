# Đặc tả Kỹ thuật: Tinh Gọn Kiến Trúc Prompt LLM và Bổ Sung Ngữ Nghĩa Toán Học Trừu Tượng (ADR-115)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-26  
**Tác giả / Agent:** Lead Quantitative Architect & LLM Reasoning Specialist  
**Mục tiêu:** Đặc tả chi tiết các thay đổi trong System Prompt, User Prompt, Objective Diagnostic Feedback và Phân bổ Đa dạng Khám phá Trực giao cho các LLM Nodes (`generation.py`, `hypothesis_nodes.py`, `analysis.py`).  
**Nguồn tham chiếu:**
- `docs/decisions/115-llm-prompt-architecture-refinement-and-abstract-mathematical-primitives.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

---

## 1. Chi Tiết Tái Cấu Trúc System Prompt (`src/brain_research/application/generation.py`)

### 1.1. Loại Bỏ Bloat Văn Bản & Khắc Phục Typo
- Loại bỏ toàn bộ sự lặp lại của Safe Denominator, Weight Concentration Guard và Continuous Transformations.
- Sửa lỗi typo text duplication `"combining all availableavailable, construct each candidate..."`.

### 1.2. Chuẩn Hóa Cấu Trúc System Prompt Sang 4 Khối Cốt Lõi (100% Pure Standard English)
1. **Role & Output Contract:** Định nghĩa vai trò Quantitative Alpha Researcher sinh JSON schema `GeneratedAlphaBatch` (`hypothesis`, `expressions`).
2. **Abstract Mathematical Primitives (4 Trụ cột Toán học Trừu tượng):**
   - *Scale Invariance & Unit Homogeneity*: Chuyển đổi mọi đại lượng đo lường tuyệt đối về dạng vô hướng (thông qua tỷ số quy mô, xếp hạng chéo, hoặc độ lệch chuẩn).
   - *Dynamic Rate of Change vs Static Levels*: Chuyển đổi dữ liệu báo cáo tài chính bậc thang sang tốc độ biến thiên hoặc độ lệch lịch sử thay vì giá trị thô.
   - *Signal Persistence & Temporal Filtering*: Lọc mượt tín hiệu tương thích với chu kỳ nắm giữ để kiểm soát vòng quay và tối ưu Fitness.
   - *Regime & Anomaly Conditioning*: Lọc điều kiện theo thanh khoản hoặc biên độ dao động để nâng cao tỷ lệ tín hiệu trên nhiễu.
3. **AST Syntax & Catalog Integrity:** Ràng buộc cú pháp FASTEXPR (arity bounds, protected division, categorical group fields, positive lookbacks).
4. **Orthogonal Intra-Batch Exploration:** Hướng dẫn sinh $N$ ứng viên theo các góc nhìn toán học trực giao (Divergence, Rate of Change, Statistical Moments, Conditional Triggers).

---

## 2. Nâng Cấp Phản Hồi Chẩn Đoán Khách Quan (`src/brain_research/application/analysis.py` & `generation.py`)

- Cung cấp phản hồi chẩn đoán định lượng khách quan (Quantitative Evidence & Trade-Off Analysis) khi mô phỏng thất bại mà không mớm bất kỳ công thức sửa lỗi cụ thể nào.
- Chỉ rõ bản chất sai lệch (ví dụ: chuỗi bậc thang tĩnh gây co cụm, vòng quay cao so với biên lợi nhuận) để LLM tự quyết định giải pháp cấu trúc.

---

## 3. Tiêu Chí Chấp Nhận (Acceptance Criteria)

- [x] 100% prompt thuần tiếng Anh kỹ thuật, không chứa Unicode tiếng Việt.
- [x] Không chứa bất kỳ sample alpha formula nào trong prompt.
- [x] System prompt tinh gọn, không lặp văn bản.
- [x] Test suite `tests/unit/test_prompt_architecture.py` pass 100%.
