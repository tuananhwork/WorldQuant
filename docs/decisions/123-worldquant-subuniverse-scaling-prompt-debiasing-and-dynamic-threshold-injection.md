# ADR 123: Chuẩn Hóa Prompt Theo Nguyên Tắc Sub-Universe Scaling WorldQuant BRAIN, Khử Thiên Kiến Magic Numbers và Kích Hoạt Ngoại Lệ Nâng Cấp +10% Sharpe

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-27  
**Mục tiêu:** Loại bỏ toàn bộ các vi phạm quy chuẩn `LLM_PROMPT_RULES.md` (các số cứng magic numbers, chỉ định toán tử/tham số cưỡng bức) trong hệ thống prompt; tích hợp công thức toán học và nguyên lý phân bổ vốn Sub-Universe Scaling chính thức từ WorldQuant BRAIN vào Context; và hỗ trợ cơ chế ngoại lệ nâng cấp +10% Sharpe cho các Alpha có tương quan tự thân (Self-Correlation) cao.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `data/tutorials/pages/how-pass-sub-universe-test.json`
- `data/tutorials/pages/alpha-submission.json`
- `data/tutorials/pages/intermediate-pack-part-1.json`
- `docs/decisions/122-pure-llm-diagnostic-guided-alpha-optimizer-and-anti-deadlock-promotion.md`
**Phạm vi tác động:**
- `src/brain_research/application/context_compiler.py`
- `src/brain_research/application/generation.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/application/dynamic_diagnostic.py`
- `src/brain_research/application/evaluator.py`
- `src/brain_research/adapters/direct_api.py`
- `tests/unit/test_subuniverse_scaling_and_prompt_debiasing.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua quá trình kiểm toán toàn diện hệ thống LLM Prompt Input theo `LLM_PROMPT_RULES.md` và đối chiếu với kho tài nguyên chính thức WorldQuant BRAIN (`data/`), hệ thống phát hiện 3 vấn đề cốt lõi:

1. **Vi phạm Quy tắc Khử Magic Numbers & Chỉ định Toán tử Mẫu (Rule 2 & Rule 4)**:
   - Trong `context_compiler.py`: Vẫn còn chuỗi hardcode số chết `<0.30` turnover, `5 to 20 days` và chỉ định đích danh toán tử `ts_decay_linear`, `group_neutralize`.
   - Trong `alpha_agent.py`: Các prompt của Strategist, Modeler và Refiner bị hardcode số chết `|Returns| >= 0.07`, `Fitness >= 1.0` (thay vì đọc từ `EvaluationPolicy`), và chuỗi `HIGH_SHARPE_FITNESS_BOTTLENECK` hardcode hàng loạt mức margin và lookback cụ thể.
   - Trong `dynamic_diagnostic.py`: `actionable_prescription` chứa chỉ định cứng `scale ts_decay_linear by 1.75x up to 30 days`.

2. **Thiếu Khung Toán Học Chính Thức Về Sub-Universe Robustness**:
   - WorldQuant BRAIN chính thức kiểm thử độ bền vững tín hiệu trên Sub-Universe thanh khoản cao hơn (ví dụ: kiểm tra TOP1000 khi submit trên TOP3000) theo công thức chính thức:
     $$\text{SubUniverse Sharpe} \ge 0.75 \times \sqrt{\frac{\text{SubUniverse Size}}{\text{AlphaUniverse Size}}} \times \text{Alpha Sharpe}$$
   - WorldQuant khuyến cáo rõ ràng: Tuyệt đối tránh các hệ số quy mô âm như `rank(-assets)` hay `1 - rank(cap)` vì sẽ làm lệch trọng số sang cổ phiếu kém thanh khoản (illiquid micro-caps), gây sụp đổ Sharpe trên Sub-Universe. Context toán học `ABSTRACT_MATH_PRIMITIVES` hiện tại chưa truyền tải nguyên lý cấu trúc này tới LLM.

3. **Thiếu Cơ Chế Ngoại Lệ Nâng Cấp Tương Quan +10% Sharpe**:
   - Theo tài liệu chính thức `alpha-submission.json`, khi một Alpha có PnL Correlation $\ge 0.70$ với Alpha đã nộp trước đó, sàn WorldQuant **vẫn cho phép nộp** nếu $\text{Sharpe}_{\text{new}} \ge 1.10 \times \text{Sharpe}_{\text{correlated}}$.
   - Hệ thống tiền kiểm cục bộ (`LocalCorrelationProxy`) hiện đang áp dụng quy tắc chặn cứng (hard cutoff) ở 0.68/0.70 mà chưa hỗ trợ ngoại lệ nâng cấp này.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Khử triệt để Magic Numbers và Chỉ định Cưỡng bức trong Prompts
- Refactor toàn bộ các prompt trong `context_compiler.py`, `alpha_agent.py`, `dynamic_diagnostic.py`:
  - Thay thế số chết `0.07`, `1.0`, `<0.30`, `5-20 days` bằng các biến tiêm động từ `EvaluationPolicy` đang hoạt động (`policy.min_fitness`, `policy.min_sharpe`, `policy.max_turnover`).
  - Xóa bỏ các lệnh chỉ định tên toán tử cụ thể (`ts_decay_linear`, `group_neutralize`), chuyển thành chỉ dẫn trừu tượng về sự đánh đổi định lượng (Quantitative Trade-offs: temporal smoothing, cross-sectional group centering, conviction filtering).

### 2.2. Bổ sung Nguyên Lý Sub-Universe Scaling vào `ABSTRACT_MATH_PRIMITIVES`
- Thêm Nguyên lý số 10 vào `ABSTRACT_MATH_PRIMITIVES` trong `generation.py`:
  > *"10. Sub-Universe Robustness & Anti-Size Bias: WorldQuant BRAIN evaluates signal robustness on liquid sub-universes (e.g. TOP1000 within TOP3000) using the hurdle subuniverse_sharpe >= 0.75 * sqrt(subuniverse_size / alpha_universe_size) * alpha_sharpe. Avoid size-inverting multipliers like rank(-assets) or 1 - rank(cap) that disproportionately shift capital to illiquid micro-caps, and utilize group neutralization to ensure structural profitability transfers cleanly to liquid large-cap subsets."*

### 2.3. Hỗ trợ Ngoại lệ Nâng cấp +10% Sharpe trong `LocalCorrelationProxy`
- Mở rộng `LocalCorrelationProxy` để theo dõi `os_sharpes: dict[str, float]`.
- Trong `check_candidate_correlation(..., candidate_sharpe=...)`:
  Nếu $\text{max\_corr} > \text{threshold}$, kiểm tra xem $\text{candidate\_sharpe} \ge 1.10 \times \text{os\_sharpes}[\text{corr\_id}]$. Nếu thỏa mãn, xác nhận đạt điều kiện nâng cấp (Upgrade Exception Accepted) và cho phép đi tiếp vào phễu Submission.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Độ tuân thủ quy tắc**: 100% Prompts tuân thủ triệt để `docs/dev_rules/LLM_PROMPT_RULES.md`.
- **Hiệu quả sinh Alpha**: LLM không bị gò bó vào các khuôn mẫu toán tử hẹp, tự do sáng tạo các cấu trúc toán học mới đồng thời hiểu rõ cơ chế phân bổ vốn để tránh lỗi `LOW_SUB_UNIVERSE_SHARPE` và `CONCENTRATED_WEIGHT`.
- **Tối ưu hóa nộp sàn**: Không còn loại bỏ oan các phiên bản Alpha nâng cấp có Sharpe vượt trội $\ge +10\%$ so với bản cũ.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. `tests/unit/test_subuniverse_scaling_and_prompt_debiasing.py` bao phủ toàn bộ:
   - Prompt compilation không chứa magic numbers hardcoded (`0.07`, `5 to 20 days`, `<0.30`).
   - `ABSTRACT_MATH_PRIMITIVES` chứa nguyên lý Sub-Universe Scaling chính thức.
   - `dynamic_diagnostic.py` sinh phản hồi định lượng phi cưỡng bức.
   - `LocalCorrelationProxy` chấp thuận Alpha có tương quan $\ge 0.70$ khi $\text{Sharpe}_{\text{new}} \ge 1.10 \times \text{Sharpe}_{\text{old}}$.
2. Linter `uv run ruff check src tests main.py` vượt qua không lỗi.
3. Test suite `uv run pytest tests/unit -m "not slow" -q` đạt 100% pass.
