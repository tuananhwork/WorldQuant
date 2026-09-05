# Kế hoạch triển khai — Nâng cấp Kiến trúc Chọn Trường Động, Lọc Trực Giao và Độ Bền Vận Hành

**Trạng thái:** IN_PROGRESS  
**Ngày cập nhật:** 2026-09-05  
**Mục tiêu:** Kế hoạch hành động tổng thể phối hợp 3 subagents triển khai đồng thời 3 giải pháp kỹ thuật: (1) Dynamic Field Selection, (2) Orthogonal Portfolio Selection không hardcode prompt, và (3) Đóng băng Level GOLD & Runtime Resilience.  
**Nguồn tham chiếu:** Các đặc tả kỹ thuật tương ứng trong `docs/specs/`; Báo cáo audit; Quyết định kiến trúc `docs/decisions/worldquant-brain-platform-scope-and-orthogonal-architecture.md`.  
**Assumption:** Ba subagents thực hiện độc lập trên 3 phạm vi mô-đun riêng biệt, không xung đột file:
- Agent 1: `src/brain_research/application/generation.py`
- Agent 2: `src/brain_research/application/exploration.py`, `evaluator.py`, `autonomous.py`
- Agent 3: `src/brain_research/config.py`, `adapters/direct_api.py`, `benchmark/memory.py`  
**Người/agent tạo:** DeepSeek Harness Supervisor  
**Change log:** 2026-09-05 — Khởi tạo kế hoạch thực thi 3 subagents.

---

## 1. Phân chia Phạm vi & Phân công Subagents

### Giai đoạn 1: Triển khai Độc lập (Parallel Subagent Execution)

| Subagent ID | Chủ đề | Tài liệu Đặc tả | Tệp tin Tác động | Mục tiêu Cốt lõi |
|---|---|---|---|---|
| `fd0bcf94-442b` | **Dynamic Field Selection** | `docs/specs/worldquant-brain-dynamic-field-selection.md` | `generation.py`, `test_dynamic_field_selection.py` | Xóa bỏ `TOPIC_CLUSTERS` tĩnh và regex thô sơ; nạp metadata trực tiếp từ active catalog; lấy mẫu phân tầng đồng đều giữa các category. |
| `d7505905-3b23` | **Orthogonal Portfolio Selection** | `docs/specs/worldquant-brain-orthogonal-portfolio-selection.md` | `exploration.py`, `evaluator.py`, `autonomous.py`, `test_orthogonal_selection.py` | Thiết lập lọc trực giao cấu trúc (AST/Token Jaccard distance) và lọc tương quan PnL tại chỗ (`LocalCorrelationProxy` $ho < 0.68$) mà không dùng câu cấm tiêu cực trong prompt. |
| `6a0e7469-4505` | **Scope Freeze & Runtime Resilience** | `docs/specs/worldquant-brain-platform-scope-and-runtime-resilience.md` | `config.py`, `direct_api.py`, `memory.py`, `test_platform_resilience.py` | Đóng băng scope cấp phép Level GOLD (USA Equity); xử lý tự động chờ `Retry-After` khi gặp 429; nâng trễ Step 2 Submit lên 45-60s; lưu `selfCorrelated.records` vào `known_correlations`. |

---

## 2. Giai đoạn 2: Tích hợp và Thẩm định Toàn diện (Integration Verification)
Sau khi cả 3 subagents hoàn thành:
1. Chạy lint và syntax check:
   `uv run ruff check src tests main.py`
2. Chạy toàn bộ fast unit test suite:
   `uv run pytest tests/unit -m "not slow" -q`
3. Chạy git diff check kiểm tra formatting và conflict:
   `git diff --check`
