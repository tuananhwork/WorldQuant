# Quyết định Kiến trúc 84: Hợp nhất Toàn bộ Chỉ số và Ngưỡng Định lượng vào Một Cấu hình Duy nhất (Unified Central Configuration)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-23  
**Tác giả / Agent:** System Architecture & Infrastructure Governance Auditor  
**Mục tiêu:** Xóa bỏ triệt để toàn bộ các số ma thuật (Magic Numbers), các ngưỡng đánh giá, chính sách kiểm soát rủi ro, phân tầng turnover/margin, giới hạn circuit breaker và quy tắc compaction phân tán trong codebase; gom toàn bộ về một nguồn chân lý duy nhất (Single Source of Truth - SSOT) tại `src/brain_research/config.py` (`Settings`), cho phép cấu hình linh hoạt qua biến môi trường hoặc file `.env`.  
**Nguồn tham chiếu:**
- `docs/decisions/79-automated-ast-polarity-inversion-and-negative-alpha-utilization.md`
- `docs/decisions/80-dynamic-decay-calibration-and-fitness-optimization.md`
- `docs/decisions/81-llm-prompt-debiasing-and-catalog-metadata-enrichment.md`
- `docs/decisions/82-langfuse-tracing-hierarchy-and-noise-remediation.md`
- `docs/decisions/83-relaxed-multi-tier-turnover-and-margin-pairing-policy.md`
- `src/brain_research/config.py`
- `src/brain_research/domain/evaluation.py`
- `src/brain_research/domain/promotion.py`
- `src/brain_research/application/dynamic_diagnostic.py`
- `src/brain_research/application/analysis.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/graph/nodes/decision_promotion.py`
**Phạm vi tác động:** `src/brain_research/config.py`, `src/brain_research/domain/`, `src/brain_research/application/`, `src/brain_research/agents/`, `src/brain_research/graph/nodes/`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua các đợt phát triển và nâng cấp hệ thống, nhiều chỉ số định lượng và ngưỡng kiểm soát đã bị phân tán rải rác dưới dạng các số cứng (hardcoded literal numbers) trong nhiều module khác nhau:
1. **Ngưỡng Đánh giá & Rủi ro:** Các giá trị Sharpe ($1.25, 1.0, 0.8$), Fitness ($0.70, 1.0$), Turnover ($0.70, 0.01$), Drawdown ($0.25$), Margin ($0.0006, 0.00045, 0.0004$), Sub-Universe Sharpe ($0.74, 0.37, 0.90$), Tương quan ($0.70, 0.50$), Số lượng cổ phiếu ($300, 50, 1000$) nằm rải rác trong `domain/evaluation.py`, `domain/promotion.py`, `application/analysis.py`.
2. **Khung Turnover Đa tầng & Ghép đôi Margin:** Các mốc $0.30, 0.40, 0.10, 0.05$ và ngưỡng margin ghép đôi ($6.0	ext{ bps}, 4.5	ext{ bps}, 4.0	ext{ bps}$) bị lặp lại ở cả `dynamic_diagnostic.py`, `analysis.py`, và `alpha_agent.py`.
3. **Ngưỡng Nhận diện Nhận thức (Cognitive Telemetry):** Các mốc phân loại Alpha đỉnh cao ($PnL > \$1	ext{M}, \$500	ext{k}, \$200	ext{k}$), số thế hệ tinh chỉnh ($6, 4$), và ngưỡng Sharpe âm sâu ($-0.80, -1.00$) bị hardcode trong `decision_nodes.py` và `alpha_agent.py`.
4. **Cơ chế Circuit Breaker & Thu gọn Ngữ cảnh:** Giới hạn nhảy thất bại liên tiếp ($3$), số lần rollback đỉnh ($3$), số lượng thí nghiệm thu gọn ($8, 5, 3$) chưa được quản lý tập trung.

**Hậu quả:** Khi cần điều chỉnh chiến lược (ví dụ chuyển từ thị trường Mỹ sang thị trường Châu Âu, hoặc đổi khẩu vị rủi ro), lập trình viên phải tìm và sửa đổi thủ công ở hàng chục tệp khác nhau, dễ gây bất đồng bộ logic (desynchronization).

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Thiết lập `src/brain_research/config.py` làm Single Source of Truth (SSOT)**:
   - Mở rộng lớp `Settings` (sử dụng `pydantic-settings`) để quản lý toàn bộ các tham số định lượng có phân nhóm rõ ràng:
     - **Nhóm 1: Core Policy & Gate Thresholds** (`evaluation_min_sharpe`, `evaluation_min_fitness`, `evaluation_max_turnover`, `evaluation_min_turnover`, `evaluation_max_correlation`, `evaluation_max_drawdown`, `evaluation_min_margin`, `evaluation_min_sub_universe_sharpe`, `evaluation_min_stock_count`, `evaluation_max_concentration`, `screening_min_sharpe`, `screening_max_turnover`).
     - **Nhóm 2: Multi-Tier Turnover & Margin Pairing** (`turnover_tier1_max`, `turnover_tier2_max`, `turnover_tier3_max`, `turnover_tier3_extended`, `margin_tier1_min`, `margin_tier2_min`, `margin_tier3_min`, `churn_threshold_sharpe_tier3`).
     - **Nhóm 3: Cognitive & Diagnostic Telemetry** (`inverse_predictability_sharpe_threshold`, `elite_alpha_pnl_threshold`, `promising_alpha_pnl_threshold`, `viable_alpha_pnl_threshold`, `elite_alpha_max_generations`, `standard_max_generations`).
     - **Nhóm 4: Circuit Breaker & Retry Limits** (`max_consecutive_jump_failures`, `max_peak_rollback_attempts`, `max_dedup_failures`).
     - **Nhóm 5: Context Compaction Bounds** (`compaction_top_sharpe_count`, `compaction_recent_distinct_count`, `compaction_max_formatted_experiments`, `compaction_max_memory_hypotheses`, `compaction_max_memory_findings`).
     - **Nhóm 6: Optimization & Execution Settings Tuning** (`optimized_truncation`, `optimized_decay`, `optimizer_max_steps`, `optimizer_min_improvement`).
     - **Nhóm 7: LLM Model Pricing Matrix** (`pricing_gemini_prompt_per_1m`, `pricing_gemini_completion_per_1m`, `pricing_gpt_prompt_per_1m`, v.v.).

2. **Refactor Toàn bộ Mã Nguồn để Đọc từ Config Trung Tâm**:
   - Tất cả các hàm và class trong `domain/`, `application/`, `agents/`, `graph/nodes/` đều đọc ngưỡng từ `Settings` (qua tham số truyền vào hoặc `load_settings()`), tuyệt đối không để số ma thuật trôi nổi.

3. **Hỗ trợ Override Toàn diện qua Môi trường**:
   - Mọi tham số đều có thể ghi đè linh hoạt qua biến môi trường (e.g. `EVALUATION_MIN_SHARPE=1.50`, `TURNOVER_TIER3_MAX=0.35`) mà không cần sửa code.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - 100% các ngưỡng số học được tập trung hóa tại 1 tệp duy nhất.
  - Tối ưu hóa khả năng bảo trì, thử nghiệm A/B test và chuyển đổi cấu hình theo thị trường.
  - Đảm bảo tính nhất quán tuyệt đối giữa các module chẩn đoán, đánh giá và tinh chỉnh.
- **Rủi ro & Biện pháp kiểm soát:**
  - *Rủi ro hiệu năng khi gọi `load_settings()`:* `load_settings()` được tối ưu hóa và truyền phụ thuộc qua `GraphState` / `Settings` dependency injection.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **AC-1:** Toàn bộ các ngưỡng định lượng (Sharpe, Fitness, Turnover, Margin, PnL, Circuit Breakers, Compaction) đều được định nghĩa tại `src/brain_research/config.py`.
2. **AC-2:** Các module `domain/evaluation.py`, `domain/promotion.py`, `application/dynamic_diagnostic.py`, `application/analysis.py`, `agents/alpha_agent.py`, `graph/nodes/` không còn hardcode số phân tán.
3. **AC-3:** Có unit test xác thực khả năng ghi đè cấu hình qua `Settings` và xác nhận tất cả module hoạt động chuẩn xác theo config.
4. **AC-4:** Toàn bộ bộ test suite đạt 100% pass rate và ruff check 0 lỗi.
