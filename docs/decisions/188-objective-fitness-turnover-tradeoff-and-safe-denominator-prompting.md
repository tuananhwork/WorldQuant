# Quyết định Kiến trúc 188: Chuẩn Hóa Ngữ Cảnh Chẩn Đoán Đánh Đổi Fitness - Turnover và Hướng Dẫn Mẫu Số An Toàn Động (Objective Fitness-Turnover Tradeoff & Dynamic Safe Denominator Prompting)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Khắc phục triệt để hai điểm mù ngữ cảnh phát hiện qua kiểm toán Trace `28fbe5a9327f72eaa26153712e003780` (nơi LLM liên tục đạt Sharpe 1.70–1.76 và Return 13% nhưng không vượt được ngưỡng Pass IS do Turnover kẹt ở mức 56–59%, và ở Vòng 1 bị rớt cả 4 biểu thức do chia cho `cap` trần): (1) Nâng cấp chẩn đoán định lượng khách quan cho lỗi `LOW_FITNESS` trong `domain/alpha.py`: cung cấp công thức tính Fitness của sàn WorldQuant Brain và phân tích đánh đổi toán học giữa Turnover và Fitness, tuyệt đối tiêm động chỉ số thực tế từ scorecard của ứng viên hiện tại, không hardcode hằng số tĩnh hay metrics của lượt chạy trước gây thiên kiến (bias); (2) Bổ sung chỉ dẫn đại số trừu tượng về mẫu số an toàn trong phần hướng dẫn cú pháp FASTEXPR của `AlphaGenerator`, giúp LLM tự giác bọc hàm chặn cận dưới khi tính toán tỷ lệ tài chính mà không đưa ra công thức mẫu.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/174-runtime-environment-transparency-and-quantitative-telemetry.md`
- `docs/decisions/184-direction-polarity-parity-and-anti-multiplicative-rank-collapse.md`
- `docs/decisions/187-eliminate-rigid-factor-theme-rotation-and-enforce-pure-data-driven-exploration.md`
- Forensic trace audit `28fbe5a9327f72eaa26153712e003780` / Run `run-ed3a187f-482a-4d70-a997-b4ff67dc2f32`
**Phạm vi tác động:**
- `src/brain_research/domain/alpha.py`
- `src/brain_research/application/generation/generator.py`
- `tests/unit/test_fitness_diagnostic_cue_adr188.py`

---

## 1. Bối cảnh & Điểm Mù Ngữ Cảnh Kiểm Toán Thực Nghiệm (Forensic Findings)

### 1.1. Hiện tượng kiểm toán từ Trace `28fbe5a9`
Trong 5 vòng tinh chỉnh liên tiếp của trace `28fbe5a9`:
- LLM đã sinh ra hàng loạt biểu thức xuất sắc đạt:
  - **Sharpe Ratio**: `1.70` đến `1.76` (vượt xa ngưỡng sàn 1.25).
  - **Annualized Return**: `12.02%` đến `13.16%`.
- Nhưng chỉ số **Fitness** liên tục bị kẹt ở mức `0.77 – 0.85` (ngưỡng yêu cầu: `1.00`).
- Nguyên nhân toán học: Biểu thức sử dụng làm mượt quá ngắn (`ts_decay_linear(..., 3)`), khiến **Turnover bị neo ở mức 56% – 59%**.
- Khi kiểm tra User Prompt gửi vào LLM Modeler:
  ```json
  {
    "check_name": "LOW_FITNESS",
    "observed_value": 0.77,
    "required_threshold": 1.0,
    "severity": "CRITICAL",
    "economic_diagnostic": "Metric FITNESS breached policy bounds (observed: 0.77, required: 1.0)."
  }
  ```
  LLM Modeler chỉ nhận được thông báo chung chung vô nghĩa, không hề hiểu được rằng **Turnover 59% chính là mẫu số đang đè bẹp Fitness**. Kết quả là Modeler cứ đi thử nghiệm thay đổi số mũ (`0.70`, `0.75`, `0.65`) mà vẫn giữ nguyên cửa sổ decay 3 ngày!

### 1.2. Hiện tượng tại Vòng 1: Cổng Chặn Chia Trần Trụi (`UNCONSTRAINED_DIVIDE`)
Trong prompt sinh biểu thức ban đầu:
- Hệ thống ghi: *"Normalize dollar accounting signals by Scale Normalizers (cap, enterprise_value, assets, sales)"*.
- LLM làm theo và viết `divide(..., cap)`.
- Cổng an toàn AST phát hiện `cap` không được bảo vệ cận dưới, kích hoạt lỗi `UNCONSTRAINED_DIVIDE` và đánh rớt toàn bộ 4 biểu thức của vòng 1.

---

## 2. Quyết định Kiến trúc: Chuẩn Hóa Context Tuyệt Đối Tuân Thủ Prompt Rules

Nhằm tuân thủ tuyệt đối quy định trong **`docs/dev_rules/LLM_PROMPT_RULES.md`**:
- **Không Hardcode Metrics Cũ Gây Bias**: Mọi con số trong chẩn đoán phải được đọc động 100% từ đối tượng `scorecard` của chính ứng viên đang được đánh giá ở vòng hiện tại (không lưu giữ con số của vòng trước).
- **Zero Sample Alphas**: Không đưa ra biểu thức mẫu cụ thể.
- **Không Chỉ Định Cưỡng Bức (No Prescriptive Remediation)**: Chỉ giải thích công thức nền tảng và mối quan hệ đánh đổi toán học khách quan để LLM tự quyết định.

### 2.1. Cung Cấp Cơ Chế Đánh Đổi Toán Học Cho `LOW_FITNESS` (`domain/alpha.py`)
Trong hàm `format_failed_checks_with_economic_cues()`, khi kiểm tra lỗi liên quan đến Fitness:
- Đọc động giá trị `observed_turnover` từ `scorecard` hiện tại.
- Nếu `scorecard` có ghi nhận Turnover cao, cung cấp phân tích đánh đổi:
```text
Fitness Mechanism Trade-Off: Observed Fitness ({obs_str}) failed required threshold ({lim_str}). WorldQuant Brain computes Fitness = Sharpe * sqrt(|Annualized_Returns| / max(Turnover, 0.125)). When Sharpe and returns are strong, high position churn (observed Turnover: {obs_turnover_str}) acts as a mathematical penalty on the Fitness denominator. Calibrating temporal smoothing lookback horizons or filtering transient single-bar fluctuations will compress turnover toward optimal holding bounds without degrading return conviction, directly elevating Fitness above threshold.
```

### 2.2. Làm Rõ Chỉ Dẫn Mẫu Số An Toàn Động (`generator.py`)
Cập nhật câu hướng dẫn Scale Normalizers trong phần ràng buộc an toàn của System Prompt:
```text
MANDATORY SAFE DENOMINATOR PROTECTION: Every division ratio must explicitly bound its denominator away from zero using dynamic scale metrics or protective lower bounds (e.g. bounding raw normalizers with max(denom, positive_constant) or add(abs(denom), positive_constant)). Bare unconstrained denominators violate preflight execution rules.
```

---

## 3. Tác Động Hệ Thống & Tiêu Chí Nghiệm Thu (Acceptance Criteria)

- [ ] Khi ứng viên gặp lỗi `LOW_FITNESS`, đoạn chẩn đoán `economic_diagnostic` giải thích rõ ràng công thức toán học và mối quan hệ với Turnover mà không đưa ra lệnh ép buộc cụ thể hay sample alpha.
- [ ] Toàn bộ số liệu chẩn đoán được tiêm động từ `scorecard` của ứng viên hiện tại, không mang theo số liệu tĩnh gây bias.
- [ ] Hướng dẫn mẫu số an toàn được tích hợp chuẩn xác vào System Prompt của `AlphaGenerator`.
- [ ] Unit tests độc lập `tests/unit/test_fitness_diagnostic_cue_adr188.py` đạt PASSED 100%.
- [ ] Linter `ruff` đạt 0 lỗi, 0 cảnh báo.
