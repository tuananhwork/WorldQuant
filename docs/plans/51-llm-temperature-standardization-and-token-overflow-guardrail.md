# Kế hoạch Triển khai 51: Chuẩn Hóa Dải Temperature [0.0, 2.0] và Rào Chắn Token Overflow Guardrail

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-09  
**Mục tiêu:** Hiện thực hóa Quyết định 51: Mở rộng trần validation temperature lên 2.0, nâng default temperature cho complete_json lên 1.0 (chuẩn Google), bổ sung max_tokens guardrail cho reflection, và kiểm thử toàn diện.  
**Nguồn tham chiếu:**
- `docs/decisions/51-llm-temperature-standardization-and-token-overflow-guardrail.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
**Assumption:**
- Các thay đổi hoàn toàn backward-compatible với API provider và hệ thống test hiện có.
**Người/agent tạo:** Architect Agent & Claude Code  

---

## 1. Phạm vi Thay đổi (Scope of Work)

1. `src/brain_research/config.py`:
   - `llm_generation_temperature: float = Field(default=0.7, ge=0.0, le=2.0)`
2. `src/brain_research/graph/state.py`:
   - `dynamic_temperature: float = Field(default=0.6, ge=0.0, le=2.0)`
3. `src/brain_research/agents/alpha_agent.py`:
   - Cập nhật clamp: `max(0.0, min(float(temperature), 2.0))`
4. `src/brain_research/application/generation.py`:
   - Cập nhật clamp trong `AlphaGenerator.__init__` và `generate_expressions`: `max(0.0, min(float(temperature), 2.0))`
5. `src/brain_research/application/llm.py`:
   - `complete_json`: `temperature: float = 1.0`, thêm `max_tokens: int | None = None` (truyền vào payload nếu not None).
6. `src/brain_research/application/analysis.py`:
   - Khi gọi `complete_json` cho `SynthesisReflection`, truyền `temperature=1.0, max_tokens=2048`.
7. `.env`:
   - Cập nhật `LLM_MODEL_NAME=gemini-3.7-flash-high`.
8. `docs/decisions/README.md`:
   - Bổ sung dòng Quyết định 51.
9. `tests/unit/test_temperature_and_reflection_guardrail.py`:
   - Viết unit tests kiểm tra:
     - Config & State model validate temperature lên đến 2.0, reject > 2.0 hoặc < 0.0.
     - Generator clamp cho phép temperature lên đến 2.0.
     - `complete_json` nhận default `temperature=1.0` và gửi `max_tokens` khi được chỉ định.
     - `_reflect_with_generator` truyền `temperature=1.0` và `max_tokens=2048`.

---

## 2. Tiêu chí Chấp thuận (Acceptance Criteria)

- **AC-1**: `RuntimeConfig` và `AutonomousRunState` chấp nhận `temperature = 2.0` và reject `temperature = 2.1` hoặc `-0.1`.
- **AC-2**: `complete_json` có default `temperature = 1.0` và chuyển tiếp `max_tokens` vào body request.
- **AC-3**: `FindingSynthesizer` truyền `temperature = 1.0` và `max_tokens = 2048` khi gọi LLM cho `SynthesisReflection`.
- **AC-4**: 100% test suite vượt qua (`uv run pytest tests/unit -m "not slow" -q`), ruff và mypy không có lỗi.
