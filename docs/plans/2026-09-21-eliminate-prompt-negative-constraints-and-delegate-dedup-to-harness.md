# Kế Hoạch Triển Khai: Loại Bỏ Ràng Buộc Tiêu Cực Khỏi Prompt và Giao Toàn Quyền Chống Trùng Lặp Cho Python Harness (Plan 71)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-22  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Kế hoạch hành động để dọn dẹp mã nguồn trong `alpha_agent.py` và `generation.py`, cập nhật test suite và xác thực toàn cục.  
**Nguồn tham chiếu:**
- `docs/decisions/71-eliminate-prompt-negative-constraints-and-delegate-dedup-to-harness.md`
- `docs/specs/71-eliminate-prompt-negative-constraints-and-delegate-dedup-to-harness-spec.md`
**Phạm vi tác động:**
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/application/generation.py`
- `docs/decisions/README.md`
- `tests/unit/`

---

## 1. Phân Kỳ Triển Khai (Implementation Phases)

### Phase 1: Dọn Dẹp Prompt Builder Trong `alpha_agent.py` & `generation.py`
1. **Nhiệm vụ 1.1**: Xóa bỏ khối `neg_lines` nhồi nhét fingerprints trong `src/brain_research/agents/alpha_agent.py`.
2. **Nhiệm vụ 1.2**: Xóa bỏ khối `neg_directives` nhồi nhét motifs trong `src/brain_research/application/generation.py`.

### Phase 2: Kiểm Thử Đơn Vị & Hồi Quy
1. **Nhiệm vụ 2.1**: Chạy `uv run ruff check src tests main.py`.
2. **Nhiệm vụ 2.2**: Chạy `uv run pytest tests/unit -m "not slow" -q -o addopts=''`.

---

## 2. Tiêu Chí Nghiệm Thu (Done Criteria)

- [ ] ADR 71 được đăng ký vào `docs/decisions/README.md`.
- [ ] Không còn bất kỳ đoạn mã nhồi nhét Negative Formula Constraints nào trong prompt.
- [ ] 100% unit tests vượt qua với 0 lỗi linter.
