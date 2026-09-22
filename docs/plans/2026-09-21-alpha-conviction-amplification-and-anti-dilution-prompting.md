# Kế Hoạch Triển Khai: Chiến Lược Prompting Khuếch Đại Lực Đẩy Alpha và Chống Thoái Hóa Tín Hiệu (Plan 69)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-21  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Lộ trình triển khai nâng cấp prompt trong `alpha_agent.py`, kiểm thử đơn vị, và chạy vòng lặp nghiên cứu tự hành để nghiệm thu thực tế.  
**Nguồn tham chiếu:**
- `docs/decisions/69-alpha-conviction-amplification-and-anti-dilution-prompting.md`
- `docs/specs/69-alpha-conviction-amplification-and-anti-dilution-prompting-spec.md`
**Phạm vi tác động:**
- `src/brain_research/agents/alpha_agent.py`
- `tests/unit/test_alpha_refiner_llm.py`
- `docs/decisions/README.md`

---

## 1. Phân Kỳ Triển Khai (Implementation Phases)

### Phase 1: Cập Nhật Prompt Trong `alpha_agent.py`
1. **Nhiệm vụ 1.1**: Cập nhật `_build_refinement_prompt` trong `src/brain_research/agents/alpha_agent.py` theo Spec 69.
2. **Nhiệm vụ 1.2**: Xóa bỏ các từ khóa mang tính nén phẳng phân phối, đưa vào nguyên lý Anti-Dilution và Conviction Amplification.

### Phase 2: Cập Nhật & Xác Thực Unit Tests
1. **Nhiệm vụ 2.1**: Cập nhật các test case kiểm tra prompt trong `tests/unit/test_alpha_refiner_llm.py`.
2. **Nhiệm vụ 2.2**: Chạy `uv run ruff check src tests main.py` và `uv run pytest tests/unit -m "not slow" -q`.

### Phase 3: Thực Thi Nghiên Cứu Tự Hành & Audit Trace
1. **Nhiệm vụ 3.1**: Thực thi `uv run python main.py run --loop --max-iterations 10`.
2. **Nhiệm vụ 3.2**: Truy xuất cơ sở dữ liệu và audit toàn diện trace mới để xác nhận các thế hệ sau giữ vững lực đẩy tín hiệu.
