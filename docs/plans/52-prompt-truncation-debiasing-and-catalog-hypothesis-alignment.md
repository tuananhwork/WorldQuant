# Kế hoạch Triển khai: Khắc Phục Lỗi Cắt Cụt Prompt, Khử Thiên Kiến Biểu Thức Mẫu và Đồng Bộ Ngữ Nghĩa Giữa Giả Thuyết & Danh Mục Trường

**Mã kế hoạch:** PLAN-52  
**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-09  
**Mục tiêu:** Thực thi các quyết định kỹ thuật tại `docs/decisions/52-prompt-truncation-debiasing-and-catalog-hypothesis-alignment.md` nhằm loại bỏ hoàn toàn các lỗi cắt cụt chuỗi, biểu thức mẫu bias, mâu thuẫn archetype, lệch pha giả thuyết và vi phạm schema reflection.  
**Nguồn tham chiếu:**
- `docs/decisions/52-prompt-truncation-debiasing-and-catalog-hypothesis-alignment.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
**Assumption:**
- Mọi thay đổi tuân thủ nghiêm ngặt nguyên tắc Test-Driven Development (TDD): Viết test trước (Red), sửa code (Green), dọn dẹp tối ưu (Refactor).
- Không phá vỡ bất kỳ interface hay hợp đồng API hiện hữu nào của WorldQuant BRAIN.

---

## 1. Phạm vi Thay đổi (Scope of Work)

| Thành phần / Tệp tin | Thay đổi chính |
| :--- | :--- |
| `src/brain_research/application/context_compiler.py` | - Bổ sung hàm `truncate_at_sentence_boundary` bảo đảm cắt chuỗi có nghĩa.<br>- Áp dụng vào `compress_research_evidence` thay cho `mechanism[:300]` và `empirical_text[:350]`.<br>- Tái cấu trúc `compress_correlation_feedback`: khử bỏ tên toán tử cụ thể (`ts_decay_linear`) và ký tự lồng ghép `*(*(*(...)))`. |
| `src/brain_research/graph/autonomous.py` | - Áp dụng `truncate_at_sentence_boundary` cho danh sách giả thuyết cũ (`hyp_list_str`).<br>- Cập nhật luồng nhận và bảo toàn `hypothesis` từ `GeneratedAlphaBatch` vào Candidate và State.<br>- Bảo đảm trường `next_actions` luôn có mặt trong kết quả phản chiếu `SynthesisReflection`. |
| `src/brain_research/application/generation.py` | - Xóa bỏ biểu thức mẫu `add(field, 0.001)` và `subtract(1, price-expression)` trong System Prompt.<br>- Xóa bỏ danh sách cứng "5 Orthogonal Structural Archetypes", chuyển thành định hướng generic thống nhất.<br>- Cập nhật metadata compatibility score khi trường dữ liệu bị thiếu nghiêm trọng. |
| `src/brain_research/benchmark/diagnosis.py` | - Loại trừ trường `cap` (market capitalization) và các trường quy mô tổng tài sản lớn khỏi việc bị gán nhãn "unconstrained denominator" gây lỗi chia cho 0 trong TOP500/TOP3000. |
| `tests/unit/test_prompt_rules_and_context_compiler.py` | - Viết bộ kiểm thử unit toàn diện cho `truncate_at_sentence_boundary`, kiểm tra sạch thiên kiến prompt, kiểm tra bảo tồn hypothesis và schema reflection. |

---

## 2. Kế hoạch Các Bước Triển khai (Execution Steps)

### Bước 1: Viết Unit Tests (Red Phase)
- Tạo mới tệp kiểm thử `tests/unit/test_prompt_rules_and_context_compiler.py`:
  - Test cắt chuỗi tôn trọng ranh giới câu (không để rớt từ cụt như `", in"` hay `"hor"`).
  - Test kiểm tra Prompt không chứa bất kỳ sample expressions nào (`add(field, 0.001)`, `ts_decay_linear(...)`, `*(*(*(...)))`).
  - Test kiểm tra Prompt không chứa danh sách cứng 5 archetypes.
  - Test kiểm tra `SynthesisReflection` output schema đầy đủ trường `next_actions`.
  - Chạy test và xác nhận Red (fails như mong đợi).

### Bước 2: Triển khai Code Sửa Lỗi (Green Phase)
- Cập nhật `context_compiler.py`: Thêm `truncate_at_sentence_boundary`, sửa `compress_research_evidence` và `compress_correlation_feedback`.
- Cập nhật `generation.py`: Khử formula mẫu và 5 archetypes trong System Prompt.
- Cập nhật `autonomous.py`: Sửa cắt chuỗi giả thuyết cũ, đồng bộ hypothesis trả về từ generator, bảo đảm `next_actions` trong reflection.
- Cập nhật `diagnosis.py`: Loại bỏ nhầm lẫn về mẫu số vốn hóa `cap`.
- Chạy test và xác nhận Green (100% tests pass).

### Bước 3: Độc lập Kiểm toán (Independent Audit Phase)
- Khởi chạy một quy trình kiểm toán độc lập đối chiếu diff thay đổi với các tiêu chí trong `LLM_PROMPT_RULES.md`.
- Chạy `ruff check` và `mypy` toàn diện.

### Bước 4: Kiểm chứng và Báo cáo (Evidence Phase)
- Chạy toàn bộ test suite liên quan.
- Thu thập evidence (lệnh, mã thoát, kết quả test) và gửi thông điệp bàn giao cho parent agent.
