# Đặc Tả Kỹ Thuật: Tối Đa Hóa Toàn Diện Ngân Sách Nghiên Cứu và Dỡ Bỏ Mọi Rào Chắn Giới Hạn Cứng (Spec 72)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-22  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Đặc tả chi tiết các thay đổi trong file cấu hình `.env`, lớp cấu hình `Settings` (`config.py`), domain model `ResearchBudget` (`manager.py`), `ResearchGoal` (`models.py`), và hàm tạo trạng thái `initial_state` (`state.py`).  
**Nguồn tham chiếu:**
- `docs/decisions/72-comprehensive-budget-maximization-and-cap-unbounding.md`
- `src/brain_research/config.py`
- `src/brain_research/domain/manager.py`
- `src/brain_research/graph/state.py`

---

## 1. Chi Tiết Các Giá Trị Nâng Cấp

### 1.1 Cấu Hình Trong `.env`
```bash
WQB_DAILY_SIMULATION_LIMIT=2000
WQB_DAILY_SUBMISSION_LIMIT=50
WQB_MAX_CONCURRENT_SIMULATIONS=10
RESEARCH_MAX_ITERATIONS=100
RESEARCH_MAX_COST=500
RESEARCH_MAX_TOKENS=10000000
RESEARCH_MAX_DURATION_SECONDS=604800
```

### 1.2 Cấu Hình Mặc Định Trong `Settings` (`src/brain_research/config.py`)
```python
wqb_daily_simulation_limit: int = Field(default=2000, ge=0, le=10_000)
wqb_daily_submission_limit: int = Field(default=50, ge=0, le=1_000)
wqb_max_concurrent_simulations: int = Field(default=10, ge=1, le=50)
max_concurrent_simulations: int = Field(default=10, ge=1, le=50)
research_max_iterations: int = Field(default=100, ge=1, le=10_000)
research_max_cost: float = Field(default=500.0, ge=0, le=100_000)
research_max_tokens: int = Field(default=10_000_000, ge=0, le=50_000_000)
research_max_duration_seconds: int = Field(default=604_800, ge=1, le=2_592_000)
```

### 1.3 Cấu Hình Mặc Định Trong `domain/manager.py` & `models.py`
```python
class ResearchBudget(StrictModel):
    max_total_experiments: int = Field(default=200, ge=1, le=10_000)
    max_hypotheses: int = Field(default=20, ge=1, le=100)
    per_hypothesis_budget: int = Field(default=25, ge=1, le=100)

class ResearchGoal(StrictModel):
    max_hypotheses: int = Field(default=20, ge=1, le=100)
    max_experiments_per_hypothesis: int = Field(default=25, ge=1, le=100)
```

### 1.4 Khởi Tạo Trong `initial_state()` (`src/brain_research/graph/state.py`)
```python
research_budget=ResearchBudget(
    max_total_experiments=200,
    experiments_consumed=0,
    max_hypotheses=20,
    per_hypothesis_budget=25,
)
```

---

## 2. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **AC-1**: `.env` và `config.py` phản ánh đầy đủ các giá trị ngân sách tối đa mới.
2. **AC-2**: `ResearchBudget` và `ResearchGoal` khởi tạo với `max_total_experiments = 200` và `per_hypothesis_budget = 25`.
3. **AC-3**: Toàn bộ unit tests vượt qua 100% không có lỗi hồi quy.
