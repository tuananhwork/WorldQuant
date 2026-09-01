# Đặc Tả Kỹ Thuật: Module Khép Kín Tự Học Giải Quyết Tương Quan (Self-Correlation Feedback & Decorrelation Spec)

**Plan tham chiếu:** [`docs/plans/worldquant-brain-self-improving-alpha-decorrelation.md`](../plans/worldquant-brain-self-improving-alpha-decorrelation.md)  
**Trạng thái:** DRAFT / PROPOSED  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-08-31  
**Tác giả:** DeepSeek Harness / Codex  
**Change log:** 2026-08-31 — Khởi tạo đặc tả kỹ thuật cho data contract, AST mutator và correlation proxy.

---

## 1. Phạm Vi & Hợp Đồng Dữ Liệu (Scope & Data Contracts)

### 1.1. Data Model: `CorrelationFeedback`
Nằm trong `src/brain_research/domain/models.py`

```python
from dataclasses import dataclass, field
from typing import List, Optional, Dict

@dataclass(frozen=True)
class CorrelationRecord:
    target_alpha_id: str
    correlation: float
    sharpe: Optional[float] = None
    fitness: Optional[float] = None

@dataclass(frozen=True)
class CorrelationFeedback:
    alpha_id: str
    failed_check: str  # 'SELF_CORRELATION'
    max_correlation: float
    correlated_records: List[CorrelationRecord]
    detected_toxic_denominators: List[str] = field(default_factory=list) # e.g. ['cap']
    detected_toxic_operators: List[str] = field(default_factory=list)    # e.g. ['multiply']
```

---

## 2. Giao Diện & Interface Contracts

### 2.1. Interface `CorrelationFeedbackParser`
Nằm trong `src/brain_research/application/evaluator.py` hoặc `src/brain_research/adapters/direct_api.py`

```python
class CorrelationFeedbackParser:
    @staticmethod
    def parse_submit_response(alpha_id: str, status_code: int, response_json: dict) -> Optional[CorrelationFeedback]:
        """
        Parse JSON response từ API /alphas/{id}/submit khi gặp HTTP 403 Forbidden.
        Trích xuất thông tin selfCorrelated.records và phân tích cú pháp biểu thức của alpha_id
        để phát hiện mẫu số độc hại (e.g., 'cap').
        """
        pass
```

### 2.2. Interface `ASTDecorrelator`
Nằm trong `src/brain_research/agents/alpha_agent.py`

```python
class ASTDecorrelator:
    @staticmethod
    def decorrelate_expression(
        expression: str, 
        toxic_denominators: List[str] = ['cap'],
        target_denominators: List[str] = ['equity', 'assets', 'liabilities'],
    ) -> List[str]:
        """
        Sinh danh sách các biểu thức biến thể đã được gỡ tương quan:
        1. Thay thế divide(X, cap) -> divide(X, equity), divide(X, assets), divide(X, liabilities)
        2. Chuyển multiply(rank(A), rank(B)) -> add(group_rank(A, industry), group_rank(B, industry))
        3. Biến đổi các tham số cửa sổ thời gian (ts_std_dev 20 -> 15/25, ts_decay_linear 5 -> 7/8)
        """
        pass
```

### 2.3. Interface `LocalCorrelationProxy`
Nằm trong `src/brain_research/application/evaluator.py`

```python
class LocalCorrelationProxy:
    def __init__(self, os_alpha_pnl_history: Dict[str, List[float]]):
        self.os_pnl = os_alpha_pnl_history

    def compute_max_correlation(self, candidate_pnl: List[float]) -> float:
        """
        Tính tương quan Pearson tối đa giữa candidate_pnl và tất cả các chuỗi PnL OS có sẵn.
        Nửa trên threshold (>0.68) sẽ bị coi là trượt SELF_CORRELATION cục bộ.
        """
        pass
```

---

## 3. Quy Trình Kiểm Thử & Verification

### Acceptance Criteria
1. `test_parse_submit_403_correlation_response`: Đảm bảo trích xuất chính xác `P07K2WdL` với correlation 0.743 từ fixture JSON 403.
2. `test_ast_decorrelator_swaps_denominator`: Cho đầu vào `divide(operating_income, cap)`, trả về 3 biến thể mới với mẫu số `equity`, `assets`, `liabilities`.
3. `test_local_correlation_proxy_filters_high_corr`: Cho chuỗi PnL có tương quan 0.85 với OS alpha, kiểm tra hàm `compute_max_correlation` trả về đúng 0.85.
4. Tất cả các lệnh sau chạy thành công mà không có lỗi:
   - `uv run pytest tests/unit/test_self_correlation_decorrelation.py -q`
   - `uv run mypy src/brain_research`
   - `uv run ruff check src tests main.py`