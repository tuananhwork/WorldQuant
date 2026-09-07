# Đặc tả kỹ thuật — Vòng lặp Phản hồi Chẩn đoán Động cho Lỗi Mô phỏng In-Sample trên WorldQuant BRAIN (Dynamic Diagnostic Reflection Loop)

**Trạng thái:** APPROVED
**Ngày cập nhật:** 2026-09-08
**Mục tiêu:** Thiết kế và chuẩn hóa kiến trúc "Dynamic Diagnostic Reflection Loop" (Hướng A) nhằm tự động chẩn đoán sâu sắc, khách quan các thất bại mô phỏng In-Sample (IS) trên WorldQuant BRAIN (WQB), xóa bỏ định kiến khuôn mẫu biểu thức (unbiased reflection), cung cấp chỉ dẫn định lượng (Diagnostic Cues) theo các nhóm toán tử (Operator Families), và đồng bộ hóa luồng dữ liệu phản hồi xuyên suốt các node LangGraph và Context Compiler cho các chu kỳ nghiên cứu tiếp theo.
**Tài liệu tham chiếu:**
- `src/brain_research/domain/models.py`
- `src/brain_research/domain/evaluation.py`
- `src/brain_research/graph/autonomous.py`
- `src/brain_research/application/analysis.py`
- `src/brain_research/application/generation.py`
- `src/brain_research/application/context_compiler.py`
- `docs/specs/worldquant-brain-prompt-debiasing-and-english-standardization.md`
- `docs/specs/worldquant-brain-two-branch-trap-and-turnover-remediation.md`
- `docs/specs/worldquant-brain-diagnostic-attribution-spec.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`

**Giả định (Assumptions):**
- Hệ sinh thái WorldQuant BRAIN API trả về đầy đủ các trường dữ liệu mô phỏng In-Sample: chuỗi PnL, ma trận chỉ số tổng hợp (`sharpe`, `turnover`, `fitness`, `returns`, `margin`, `drawdown`, `longCount`, `shortCount`), và mảng kiểm tra điều kiện ràng buộc `checks` (bao gồm `CONCENTRATED_WEIGHT`, `SUB_UNIVERSE_SHARPE`, `TURNOVER`, `SELF_CORRELATION`).
- Tín hiệu Alpha được biểu diễn dưới dạng FASTEXPR AST hợp lệ được định nghĩa trong `OperatorCatalog`.
- Mô hình ngôn ngữ lớn (LLM) đạt hiệu suất tư duy định lượng cao nhất khi được cung cấp các chỉ dẫn chẩn đoán (Diagnostic Cues) khách quan kèm các nhóm toán tử khả thi (Operator Families) thay vì bị ép buộc tuân theo một khuôn mẫu (template) biểu thức cố định.

**Câu hỏi mở (Open Questions):**
- Khi một ứng viên đồng thời vi phạm nhiều tiêu chí (ví dụ: vừa `CONCENTRATED_WEIGHT` vừa `HIGH_TURNOVER` và `LOW_SHARPE`), thứ tự ưu tiên gỡ lỗi của Diagnostic Engine nên đặt trọng số rủi ro (Risk/Concentration) lên trước hay đặt năng lực sinh lời (Sharpe/Fitness) lên trước?
- Đối với lỗi `LOW_SUB_UNIVERSE_SHARPE`, việc chuyển đổi universe hoặc tinh chỉnh tham số cài đặt mô phỏng có nên được xem xét kết hợp với tái cấu trúc toán tử trong biểu thức hay không?

**Người/agent tạo:** Quant Architecture Subagent (DeepSeek Harness)
**Lịch sử thay đổi (Change Log):**
- 2026-09-08: Khởi tạo tài liệu đặc tả kỹ thuật hoàn chỉnh cho Hướng A: Dynamic Diagnostic Reflection Loop cho hệ thống WorldQuant BRAIN.

---

## 1. Bối cảnh Thực tế & Phân tích Nguyên nhân Gốc rễ các Lỗi In-Sample trên WorldQuant BRAIN

Trong quy trình nghiên cứu Alpha tự động trên WorldQuant BRAIN (WQB), các ứng viên sau khi vượt qua khâu kiểm tra cú pháp AST (Static AST Validation) và khử trùng lặp (Deduplication) sẽ được đưa vào mô phỏng In-Sample (thường kéo dài từ 4 đến 8 năm trên universe xác định như `TOP3000`, `USA`, `delay=1`). Đa số các ứng viên không vượt qua bài kiểm tra In-Sample do vi phạm một hoặc nhiều tiêu chí khắt khe của WorldQuant.

Hệ thống phản hồi cũ tồn tại nhược điểm lớn: đưa ra các khuyến nghị dập khuôn (ví dụ: luôn gợi ý `ts_decay_linear` khi turnover cao, hoặc ép bọc `group_neutralize`), dẫn đến hiện tượng "Bẫy khuôn đúc 2 nhánh" (Two-Branch Canonical Trap) và gây ra tương quan chéo nghiêm trọng (`SELF_CORRELATION > 0.80`).

Dưới đây là bảng phân tích định lượng thực tế 5 nhóm lỗi In-Sample trọng yếu trên WQB:

| Mã lỗi vi phạm | Biểu hiện định lượng thực tế | Nguyên nhân gốc rễ (Root Causes) |
| :--- | :--- | :--- |
| **CONCENTRATED_WEIGHT** | maxWeight > 10% (Thực tế có ngày vọt 30% - 50%) | - Ngoại lai đột biến (Extreme Outliers) trong phân phối dữ liệu<br>- Chia cho mẫu số tiệm cận 0 (`y -> 0`)<br>- Thiếu chuẩn hóa phân vị cross-sectional |
| **LOW_SUB_UNIVERSE_SHARPE** | sub_universe_sharpe < 0.37 (ví dụ: chỉ đạt 0.05 vs mục tiêu) | - Alpha chỉ khai thác penny/micro-caps kém thanh khoản<br>- Tín hiệu suy thoái trên nhóm vốn hóa lớn (TOP1000/TOP500)<br>- Lệch rủi ro ngành chưa được trung hòa |
| **LOW_SHARPE** | is_sharpe < 1.25 (Thực tế: 0.30 - 0.90) | - Tỷ lệ tín hiệu/nhiễu (SNR) quá thấp<br>- Bị chi phối bởi biến động Beta thị trường chung<br>- Thiếu toán tử trích xuất xu hướng/lực tương đối |
| **LOW_FITNESS** | fitness < 1.0 (fitness = Sharpe * sqrt(|returns| / Turnover)) | - Tương quan giữa lợi nhuận và turnover kém<br>- Turnover quá lớn so với margin lợi nhuận mỏng (< 5 bps) |
| **LOW_TURNOVER / HIGH_TURNOVER** | Turnover < 0.01 (Đóng băng) hoặc Turnover > 0.70 (Quá mức) | - Cửa sổ lookback quá dài (d > 250) gây đóng băng vị thế<br>- Tín hiệu đảo chiều liên tục mỗi ngày do thiếu bộ lọc làm mịn |

### 1.1. Lỗi CONCENTRATED_WEIGHT (Tập trung Tỷ trọng Quá mức)
- **Tiêu chuẩn WQB**: Không có bất kỳ cổ phiếu nào trong danh mục có tỷ trọng tuyệt đối vượt quá ngưỡng cho phép (thường là 10%, tức `|weight_i| <= 0.10`) tại bất kỳ ngày giao dịch nào trong suốt kỳ mô phỏng In-Sample.
- **Biểu hiện thực tế**: Báo cáo kiểm tra `checks` trả về:
```json
{
  "name": "CONCENTRATED_WEIGHT",
  "result": "FAIL",
  "details": "Weight limit violated on 2021-04-12: max_weight = 0.4852 (threshold: 0.10)"
}
```
- **Nguyên nhân gốc rễ**:
  1. *Ngoại lai chưa xử lý*: Các trường dữ liệu cơ bản (fundamental) hoặc khối lượng (volume) đột biến trong mùa công bố báo cáo tài chính hoặc các sự kiện đặc biệt (earnings surprise, split, squeeze).
  2. *Mẫu số mất ổn định*: Biểu thức dạng `divide(x, y)` hoặc `x / y` trong đó `y` có giá trị tiệm cận 0 tại một vài cổ phiếu cá biệt, khiến giá trị alpha vọt lên hàng nghìn lần so với phần còn lại của universe.
  3. *Thiếu toán tử giới hạn biên độ*: Biểu thức không sử dụng bất kỳ cơ chế nén khoảng phân vị, cắt tỉa ngoại lai (truncation), xếp hạng (ranking) hoặc co giãn (scaling).

### 1.2. Lỗi LOW_SUB_UNIVERSE_SHARPE (Hiệu quả kém trên tập con thanh khoản)
- **Tiêu chuẩn WQB**: Khi mô phỏng trên `TOP3000`, hệ thống tự động kiểm tra Sharpe trên các tập con có tính thanh khoản cao hơn (`TOP1000`, `TOP500`). Ngưỡng tối thiểu thường là `sub_universe_sharpe >= 0.37` hoặc không được sụt giảm quá 70% so với Sharpe toàn universe.
- **Biểu hiện thực tế**: Sharpe tổng thể đạt 1.35, nhưng sub-universe Sharpe chỉ đạt 0.05.
- **Nguyên nhân gốc rễ**:
  1. *Ảo tưởng thanh khoản penny-stocks*: Tín hiệu chỉ phát huy tác dụng ở nhóm cổ phiếu vốn hóa siêu nhỏ (small-cap/penny), nơi có spread lớn và khối lượng giao dịch thấp, nhưng hoàn toàn mất tính dự báo khi áp dụng vào rổ cổ phiếu vốn hóa lớn (large-cap).
  2. *Thiếu trung hòa rủi ro vĩ mô/ngành*: Tín hiệu đánh cược ngầm vào một nhóm ngành đầu cơ biến động mạnh (speculative beta), dẫn đến việc rổ large-cap không mang lại alpha thặng dư.

### 1.3. Lỗi LOW_SHARPE (Sharpe In-Sample thấp)
- **Tiêu chuẩn WQB**: Tỷ số Sharpe hàng năm hóa (`Annualized Sharpe Ratio`) In-Sample phải đạt tối thiểu `1.25` (chuẩn an toàn hệ thống thường yêu cầu `>= 1.50`).
- **Biểu hiện thực tế**: Ứng viên đạt `sharpe = 0.45` đến `0.95`.
- **Nguyên nhân gốc rễ**:
  1. *Nhiễu thị trường (Market Noise)*: Dữ liệu đầu vào quá thô sơ, chịu tác động trực tiếp của biến động thị trường chung mà không được lọc qua các toán tử tương quan hay phân rã chuỗi thời gian.
  2. *Tín hiệu kinh tế yếu*: Ý tưởng đầu tư thiếu động lực kinh tế bền vững hoặc độ trễ phản ánh thông tin (`delay=1`) làm mất tính kịp thời của dữ liệu giá đơn thuần.

### 1.4. Lỗi LOW_FITNESS (Hệ số Thích nghi Thấp)
- **Tiêu chuẩn WQB**: `Fitness = Sharpe * sqrt(|Annualized Returns| / Turnover) >= 1.0`.
- **Biểu hiện thực tế**: `sharpe = 1.30` nhưng `turnover = 0.65` và `returns = 0.08`, dẫn đến `fitness = 1.30 * sqrt(0.08 / 0.65) = 0.456 < 1.0`.
- **Nguyên nhân gốc rễ**:
  1. *Tỷ lệ Chi phí/Lợi nhuận kém*: Để sinh ra một đơn vị lợi nhuận, chiến lược phải đảo danh mục quá nhiều lần, làm xói mòn hiệu quả kinh tế thực tế.
  2. *Biên độ lợi nhuận mỏng (Thin Margin)*: `margin` của chiến lược quá thấp (dưới 5 bps), khiến cho dù Sharpe đạt ngưỡng tối thiểu thì hệ số Fitness vẫn bị phạt nặng.

### 1.5. Lỗi LOW_TURNOVER (< 0.01) và HIGH_TURNOVER (> 0.70)
- **Tiêu chuẩn WQB**: `0.01 <= turnover <= 0.70` (tương đương 1% đến 70% danh mục đảo hàng ngày).
- **Nguyên nhân gốc rễ**:
  - `LOW_TURNOVER (< 0.01)`: Sử dụng cửa sổ chuỗi thời gian quá lớn (ví dụ: `ts_mean(x, 250)`), làm tín hiệu bị trễ và gần như bất động, vi phạm tính thanh khoản danh mục.
  - `HIGH_TURNOVER (> 0.70)`: Tín hiệu đổi dấu liên tục mỗi ngày do sử dụng các toán tử vi phân bước ngắn (`ts_delta(close, 1)`) hoặc phép so sánh nhị phân mà không có cơ chế giữ trạng thái hoặc làm mịn trọng số.

---

## 2. Cơ chế Chẩn đoán Định lượng Không Thiên kiến (Unbiased Quantitative Diagnosis)

### 2.1. Triết lý Thiết kế: Cung cấp "Chỉ dẫn Chẩn đoán" thay vì "Ép khuôn Biểu thức"

Hạn chế chí mạng của các hệ thống tự động thế hệ trước là việc áp đặt trực tiếp một cú pháp cố định vào lời nhắc LLM (ví dụ: *"Hãy bọc biểu thức bằng `group_neutralize(ts_decay_linear(..., 10), subindustry)`"*). Điều này biến LLM thành một công cụ sao chép máy móc, triệt tiêu khả năng khám phá không gian toán học, dẫn tới hội tụ cục bộ (premature convergence) và tương quan chéo danh mục vượt trần.

Cơ chế **Unbiased Quantitative Diagnostic Reflection Loop** hoạt động theo 3 nguyên tắc nền tảng:
1. **Dựa trên Số liệu Quan sát Cụ thể (Evidence-Based Quantitative Cues)**: Trích xuất chính xác các số liệu định lượng vi phạm (`maxWeight`, `subUniverseSharpe`, `longCount`, `shortCount`, `turnover`, `margin`, `drawdown`, ngày vi phạm cụ thể).
2. **Không Mẫu hóa Cú pháp (Zero-Template Mandate)**: Tuyệt đối không cung cấp cấu trúc AST mẫu (AST canonical templates) dạng bao bọc (wrapping templates).
3. **Đề xuất Nhóm Toán tử Khả thi (Operator Families with Economic Rationale)**: Đưa ra tối thiểu 2-3 nhóm toán tử toán học/tài chính tương đương, giải thích cơ chế định lượng của từng nhóm và để LLM tự quyết định cấu trúc biểu thức phù hợp với giả thuyết kinh tế ban đầu.

### 2.2. Ma trận Chỉ dẫn Chẩn đoán (Diagnostic Cues) và Nhóm Toán tử Gợi ý (Operator Families)

Bảng phân tích dưới đây quy định bản đồ định tuyến từ triệu chứng định lượng đến các nhóm toán tử tương ứng:

| Triệu chứng Định lượng | Diagnostic Cues (Chỉ dẫn định lượng) | Nhóm toán tử khả thi (Operator Families) & Cơ chế |
| :--- | :--- | :--- |
| **CONCENTRATED_WEIGHT** | `max_weight > 0.10`<br>Biểu thức có thể chứa division hoặc biến thô có phân phối béo (fat-tailed distribution) | **[1] Cross-Sectional Ranking / Quantile:**<br>`rank(x)`, `quantile(x, bins=10)`<br>**[2] Outlier Truncation / Winsorization:**<br>`winsorize(x, std=3)`, `scale(x)`, `clip(x, -3, 3)`<br>**[3] Denominator Safeguard:**<br>`x / (abs(y) + 0.01)`, `sign(y) * max(abs(y), 0.001)` |
| **LOW_SUB_UNIVERSE_SHARPE** | `sub_universe_sharpe < 0.37`<br>Tín hiệu suy giảm mạnh ở nhóm large-cap; nghi ngờ thiên lệch quy mô (size bias) hoặc penny-caps | **[1] Group Neutralization / Relative Value:**<br>`group_neutralize(x, sector/industry/subindustry)`<br>**[2] Cross-Sectional Standard Scaling:**<br>`group_zscore(x, industry)`, `group_rank(x, subindustry)`<br>**[3] Liquidity / Size Demotion:**<br>`x * rank(volume)`, `x * rank(cap)` |
| **LOW_SHARPE** | `is_sharpe < 1.25`<br>Tỷ số tín hiệu/nhiễu yếu; tín hiệu thô chịu ảnh hưởng của trôi dạt (drift) chưa được tách lọc | **[1] Signal Extraction & Momentum:**<br>`ts_momentum(x, d)`, `ts_delta(x, d)`, `ts_corr(x, y, d)`<br>**[2] Dual-Factor Orthogonal Interaction:**<br>`rank(Quality_Factor) - rank(Risk_Factor)`<br>**[3] Volatility Adjustment:**<br>`x / ts_std_dev(returns, d)` |
| **LOW_FITNESS** | `fitness < 1.0`<br>Tỷ lệ return/turnover quá thấp; margin giao dịch mỏng | **[1] High-Conviction Filtering:**<br>`trade_when(condition, alpha, exit_condition)`<br>**[2] Turnover Dampening without Drift Loss:**<br>`ts_decay_linear(x, d)`, `ts_decay_exp_window(x, d)`<br>**[3] Interaction Strengthening:**<br>`multiply(rank(Driver_1), rank(Driver_2))` |
| **HIGH_TURNOVER** | `turnover > 0.70`<br>Tín hiệu thay đổi bậc nhất mỗi ngày | **[1] Temporal Smoothing:**<br>`ts_decay_linear(x, d)`, `ts_mean(x, d)`<br>**[2] State Persistence / Hysteresis:**<br>`trade_when(rank(x) > 0.8, x, rank(x) < 0.2)`<br>**[3] Low-Pass Moving Average Filtering:**<br>`ts_weighted_delay(x, k)` |
| **LOW_TURNOVER** | `turnover < 0.01`<br>Vị thế bất động; cửa sổ trượt quá dài hoặc lọc quá mức | **[1] Lookback Window Shortening:**<br>Giảm tham số d từ 60-250 xuống 5-20 ngày<br>**[2] Differential Dynamic Operators:**<br>`ts_delta(x, d)`, `ts_pct_change(x, d)`<br>**[3] Decouple Over-decay:**<br>Loại bỏ bọc decay nhiều lớp lặp lại |

---

## 3. Hợp đồng Dữ liệu & Domain Schemas (Data Models & Schemas)

Để tích hợp liền mạch vào hệ thống lõi mà không phá vỡ các hợp đồng Pydantic hiện có, các mô hình dữ liệu mới được định nghĩa trực tiếp trong `src/brain_research/domain/models.py`.

### 3.1. Các Enums: DiagnosticCategory và DiagnosticSeverity

```python
class DiagnosticCategory(StrEnum):
    """Phân loại danh mục lỗi mô phỏng định lượng In-Sample trên WorldQuant BRAIN."""
    CONCENTRATED_WEIGHT = "CONCENTRATED_WEIGHT"
    LOW_SUB_UNIVERSE_SHARPE = "LOW_SUB_UNIVERSE_SHARPE"
    LOW_SHARPE = "LOW_SHARPE"
    LOW_FITNESS = "LOW_FITNESS"
    HIGH_TURNOVER = "HIGH_TURNOVER"
    LOW_TURNOVER = "LOW_TURNOVER"
    DRAWDOWN_EXCEEDED = "DRAWDOWN_EXCEEDED"
    UNSTABLE_NUMERICS = "UNSTABLE_NUMERICS"
    CORRELATION_VIOLATION = "CORRELATION_VIOLATION"
    SIMULATION_ERROR = "SIMULATION_ERROR"
    POLICY_BREACH = "POLICY_BREACH"


class DiagnosticSeverity(StrEnum):
    """Mức độ nghiêm trọng của vi phạm định lượng."""
    FATAL = "FATAL"          # Khiến mô phỏng bị từ chối ngay lập tức (Hard Failure)
    CRITICAL = "CRITICAL"    # Chỉ số suy thoái nghiêm trọng, cần ưu tiên khắc phục
    WARNING = "WARNING"      # Cận biên vi phạm, cần lưu ý điều chỉnh
    INFO = "INFO"            # Thông tin gợi ý bổ trợ
```

### 3.2. Schema Chi tiết: DiagnosticCue và DiagnosticFeedback

```python
class OperatorFamilyRecommendation(StrictModel):
    """Gợi ý nhóm toán tử cùng nguyên lý kinh tế / định lượng tương ứng."""
    family_name: str = Field(description="Tên nhóm toán tử, ví dụ: 'Cross-Sectional Outlier Truncation'")
    candidate_operators: list[str] = Field(description="Danh sách toán tử khả dụng trong catalog, ví dụ: ['rank', 'quantile', 'winsorize']")
    mathematical_rationale: str = Field(description="Giải thích cơ chế toán học tác động lên dữ liệu")
    tradeoffs: str = Field(description="Đánh đổi định lượng khi sử dụng nhóm toán tử này (ví dụ: giảm turnover nhưng có thể làm trễ tín hiệu)")


class DiagnosticCue(StrictModel):
    """Chỉ dẫn chẩn đoán định lượng vi mô cho một khía cạnh cụ thể."""
    metric_name: str = Field(description="Tên chỉ số vi phạm: 'max_weight', 'sub_universe_sharpe', 'turnover', 'fitness', etc.")
    observed_value: float = Field(description="Giá trị thực tế ghi nhận từ mô phỏng")
    threshold_value: float = Field(description="Ngưỡng quy định trong EvaluationPolicy")
    condition_description: str = Field(description="Mô tả hiện tượng định lượng quan sát được")
    operator_family_recommendations: list[OperatorFamilyRecommendation] = Field(
        default_factory=list,
        description="Các nhóm toán tử khả thi giải quyết hiện tượng này mà không dập khuôn cú pháp"
    )


class DiagnosticFeedback(StrictModel):
    """Bản ghi phản hồi chẩn đoán động hoàn chỉnh cho một ứng viên Alpha thất bại."""
    candidate_id: str = Field(min_length=1, max_length=128)
    expression: str = Field(min_length=1, max_length=16384)
    primary_category: DiagnosticCategory = Field(description="Danh mục lỗi chính gây từ chối")
    secondary_categories: list[DiagnosticCategory] = Field(
        default_factory=list,
        description="Các danh mục lỗi phụ cùng xuất hiện"
    )
    severity: DiagnosticSeverity = Field(default=DiagnosticSeverity.FATAL)
    primary_failure_reason: str = Field(description="Mã lỗi chính xác từ WQB hoặc Policy Engine")
    diagnostic_cues: list[DiagnosticCue] = Field(
        default_factory=list,
        description="Danh sách các chỉ dẫn chẩn đoán định lượng chi tiết"
    )
    quantitative_context: dict[str, Any] = Field(
        default_factory=dict,
        description="Ngữ cảnh số liệu đầy đủ: sharpe, turnover, fitness, returns, margin, max_weight, longCount, shortCount, etc."
    )
    educational_guidance: str = Field(
        description="Chỉ dẫn lý thuyết định lượng không thiên kiến bằng tiếng Anh học thuật"
    )
    is_template_free: bool = Field(
        default=True,
        description="Cờ xác nhận phản hồi không chứa bất kỳ AST template cố định nào"
    )
    created_at: datetime = Field(default_factory=utc_now)

    def to_llm_prompt_context(self) -> str:
        """Biên soạn phản hồi thành đoạn văn bản tiếng Anh học thuật chuẩn tiêm vào Prompt."""
        lines = [
            f"[QUANTITATIVE DIAGNOSTIC REFLECTION - Candidate: {self.candidate_id}]",
            f"- Failed Expression: '{self.expression}'",
            f"- Primary Diagnosis: {self.primary_category.value} (Severity: {self.severity.value})",
            f"- Observed Metrics: Sharpe={self.quantitative_context.get('sharpe', 0.0):.2f}, "
            f"Turnover={self.quantitative_context.get('turnover', 0.0):.2f}, "
            f"Fitness={self.quantitative_context.get('fitness', 0.0):.2f}, "
            f"Margin={self.quantitative_context.get('margin', 0.0):.5f}, "
            f"MaxWeight={self.quantitative_context.get('max_weight', 0.0):.4f}",
            f"- Quantitative Cues:",
        ]
        for cue in self.diagnostic_cues:
            lines.append(
                f"  * {cue.metric_name.upper()}: Observed {cue.observed_value:.4f} vs Threshold {cue.threshold_value:.4f} -> {cue.condition_description}"
            )
            if cue.operator_family_recommendations:
                lines.append("    Feasible Operator Families to consider (Choose structurally appropriate operators; do NOT apply a fixed template):")
                for rec in cue.operator_family_recommendations:
                    lines.append(
                        f"      - {rec.family_name} ({', '.join(rec.candidate_operators)}): {rec.mathematical_rationale}. Tradeoff: {rec.tradeoffs}"
                    )
        lines.append(f"- Educational Direction: {self.educational_guidance}")
        return "
".join(lines)
```

### 3.3. Tích hợp vào EvaluationDecision và CandidateExperiment

Trong `EvaluationDecision`, bổ sung trường:
```python
diagnostic_feedback: DiagnosticFeedback | None = None
```
Điều này đảm bảo mọi quyết định đánh giá thất bại đều mang theo dữ liệu chẩn đoán nguyên vẹn, phục vụ cho việc lưu trữ, phân tích dòng thời gian thực nghiệm và truyền qua các node LangGraph.

---

## 4. Phân tích Kiến trúc & Thiết kế Luồng Dữ liệu trong LangGraph

### 4.1. Sơ đồ Luồng Thực thi Tổng thể (LangGraph Pipeline Integration)

Quá trình chẩn đoán động được tích hợp trực tiếp vào chu trình phản hồi giữa các node `evaluate`, `analyze`, `research_decision`, và `expression_agent`:

```
[ browser_simulate ]
         |
         v
+-------------------+       Extract checks: CONCENTRATED_WEIGHT, SUB_UNIVERSE_SHARPE, TURNOVER
|    evaluate       | ----> Extract metrics: sharpe, turnover, fitness, margin, longCount, shortCount
+-------------------+       Build DiagnosticFeedback (Unbiased Cues & Operator Families)
         |
         v
+-------------------+       Aggregate historical experiment failures under current hypothesis
|     analyze       | ----> Detect recurring patterns (e.g. repeated CONCENTRATED_WEIGHT)
+-------------------+       Synthesize Dynamic Diagnostic Reflection Context
         |
         v
+-------------------+       Branch Decision:
| research_decision | ----> If Fatal/Persistent -> PIVOT_HYPOTHESIS or RESTRUCTURE_OPERATOR
+-------------------+       If Remediable -> CONTINUE_HYPOTHESIS with DiagnosticFeedback in Queue
         |
         v (iteration n + 1)
+-------------------+       ContextCompiler injects DiagnosticFeedback into Prior Feedback Context
| expression_agent  | ----> LLM receives Unbiased Cues & Operator Families -> Generates Fresh Alpha
+-------------------+
```

### 4.2. Trách nhiệm chi tiết của các Node trong `src/brain_research/graph/autonomous.py`

#### A. Node `evaluate` (`_evaluate`):
- **Nhiệm vụ**:
  1. Trích xuất toàn bộ kết quả mô phỏng từ `SimulationResult.metrics` và `SimulationResult.checks`.
  2. Phát hiện các vi phạm định lượng cụ thể:
     - Nếu `checks` chứa fail `CONCENTRATED_WEIGHT`: Lấy `max_weight` vi phạm, kiểm tra ngày vi phạm, ghi nhận `DiagnosticCategory.CONCENTRATED_WEIGHT`.
     - Nếu `checks` chứa fail `SUB_UNIVERSE_SHARPE` hoặc `risk_summary.low_sub_universe_sharpe`: Ghi nhận `DiagnosticCategory.LOW_SUB_UNIVERSE_SHARPE`.
     - Nếu `metrics["turnover"] > policy.max_turnover`: Ghi nhận `DiagnosticCategory.HIGH_TURNOVER`.
     - Nếu `metrics["turnover"] < policy.min_turnover`: Ghi nhận `DiagnosticCategory.LOW_TURNOVER`.
     - Nếu `metrics["sharpe"] < policy.min_sharpe`: Ghi nhận `DiagnosticCategory.LOW_SHARPE`.
     - Nếu `metrics["fitness"] < policy.min_fitness`: Ghi nhận `DiagnosticCategory.LOW_FITNESS`.
  3. Khởi tạo đối tượng `DiagnosticFeedback` đa chiều với các `DiagnosticCue` và danh sách `OperatorFamilyRecommendation` độc lập.
  4. Đính kèm `DiagnosticFeedback` vào `EvaluationDecision` và phát sinh sự kiện `AuditEvent` với type `"DIAGNOSTIC_FEEDBACK_GENERATED"`.

#### B. Node `analyze` (`_analyze_node`):
- **Nhiệm vụ**:
  1. Không chỉ phân tích một thí nghiệm đơn lẻ, node `analyze` tổng hợp toàn bộ lịch sử `CandidateExperiment` trong hypothesis hiện tại.
  2. Xác định xem lỗi này là lần đầu xuất hiện hay là **lỗi lặp có hệ thống** (systemic recurring failure):
     - Ví dụ: Nếu 3 lần thử liên tiếp đều bị `CONCENTRATED_WEIGHT`, chẩn đoán rằng trường dữ liệu cơ sở có thể có phân phối quá cực đoan hoặc công thức chứa phép chia nguy hiểm.
  3. Tổng hợp `DiagnosticFeedback` thành báo cáo chẩn đoán phản ánh tích lũy (`Synthesized Diagnostic Reflection`), chuẩn bị dữ liệu cho quyết định nghiên cứu tiếp theo.

#### C. Node `research_decision` (`_research_decision`):
- **Nhiệm vụ**:
  1. Đọc `EvaluationDecision` và `DiagnosticFeedback`.
  2. Nếu đánh giá vượt qua (`passed=True`), chuyển tiếp sang `ROBUSTNESS_TEST` hoặc `PROMOTE`.
  3. Nếu đánh giá thất bại (`passed=False`):
     - Đánh giá mức độ khắc phục được của lỗi:
       - Nếu lỗi là `CONCENTRATED_WEIGHT` hoặc `HIGH_TURNOVER`: Có tính khắc phục cao (High Remediability) thông qua việc tái cấu trúc toán tử -> Ra quyết định `CONTINUE_HYPOTHESIS` hoặc `REFINE_EXPRESSION`.
       - Nếu lỗi là `LOW_SHARPE` nghiêm trọng liên tục (< 0.2 trên 3 thử nghiệm) hoặc `LOW_SUB_UNIVERSE_SHARPE` không cải thiện: Tín hiệu không có alpha thực chất -> Ra quyết định `PIVOT_HYPOTHESIS` hoặc `EXPLORE_NEW_THEME`.
  4. Đóng gói `DiagnosticFeedback` vào hàng đợi trạng thái để truyền vào chu kỳ sinh tiếp theo.

---

## 5. Tích hợp Context Compiler & Prompt Generation (Khử Thiên kiến Ngữ cảnh)

### 5.1. Nâng cấp `src/brain_research/application/context_compiler.py`

Context Compiler có nhiệm vụ biên dịch toàn bộ lịch sử thất bại thành một khối phản hồi ngắn gọn, súc tích, hoàn toàn bằng tiếng Anh học thuật:

1. **Khử hoàn toàn các chuỗi chỉ đạo cứng (Hardcoded Fix Directives)**:
   - *Trước đây*: `"Fix: Remediation Directive: Apply ts_decay_linear or group_rank to reduce churn."`
   - *Hiện nay*: Sử dụng phương thức `DiagnosticFeedback.to_llm_prompt_context()` hoặc định dạng cấu trúc không mẫu hóa:
```text
- [FAILED - High Turnover (0.82 > 0.70) (Sharpe: 1.35, Fitness: 0.42)]: 'rank(ts_delta(close, 1))' ->
  Diagnosis: Rapid daily sign inversion with zero state persistence.
  Operator Families to Explore:
  * Temporal Smoothing: ts_decay_linear(x, d), ts_mean(x, d) (lookback 5-15)
  * Hysteresis / Regime Conditioning: trade_when(entry_condition, signal, exit_condition)
  * Volatility Dampening: x / ts_std_dev(x, d)
  (Do NOT enforce a rigid wrapper; adapt according to your economic rationale).
```

2. **Khử thiên kiến ngôn ngữ (100% English Academic Quant Context)**:
   - Tuyệt đối không lẫn tiếng Việt hoặc ngôn từ cảm tính trong các chỉ dẫn gửi sang LLM. Toàn bộ thuật ngữ toán học, tài chính tuân thủ danh mục chuẩn của WorldQuant.

### 5.2. Nâng cấp `src/brain_research/application/generation.py` (`_format_compact_experiment_feedback`)

Cập nhật logic định dạng phản hồi thí nghiệm quá khứ trong `generation.py`:
- Kiểm tra xem thực thể `CandidateExperiment.evaluation` có chứa `diagnostic_feedback` hay không.
- Nếu có, trích xuất `primary_category`, `diagnostic_cues`, và `candidate_operator_families`.
- Định dạng dòng phản hồi cô đọng theo cấu trúc:
  `[FAILED - <Category> (<Key Metrics>)]: '<Expr>' -> Cues: <Diagnostic Cues> | Consider Operator Families: <Families>`

Ví dụ thực tế cho 5 nhóm lỗi:
1. **CONCENTRATED_WEIGHT**:
   `[FAILED - Concentrated Weight (MaxWeight: 0.45 > 0.10)]: 'x / y' -> Cues: Extreme leverage on single instrument due to unconstrained ratio. Consider Operator Families: Quantile/Rank normalization, Outlier truncation (winsorize/clip), or Denominator safeguarding max(abs(y), eps).`
2. **LOW_SUB_UNIVERSE_SHARPE**:
   `[FAILED - Low Sub-Universe Sharpe (SubSharpe: 0.08 vs Target: 0.37)]: 'rank(micro_cap_drift)' -> Cues: Alpha vanishes in liquid universe (TOP500/1000). Consider Operator Families: Sector/Industry group neutralization (group_neutralize), liquidity-weighted scaling, or large-cap relative factor strength.`
3. **LOW_SHARPE**:
   `[FAILED - Low Sharpe (0.62 < 1.25)]: 'ts_delta(volume, 5)' -> Cues: Unfiltered market noise with weak persistence. Consider Operator Families: Multi-factor orthogonal interaction, trend persistence (ts_momentum/ts_regression), or volatility normalization.`
4. **LOW_FITNESS**:
   `[FAILED - Low Fitness (0.68 < 1.00) (Sharpe: 1.30, Turnover: 0.62, Margin: 0.0004)]: 'rank(sales/assets)' -> Cues: Turnover is disproportionately high relative to razor-thin profit margin. Consider Operator Families: Conditional trade execution (trade_when), intermediate decay lookback, or high-conviction quantile slicing.`
5. **LOW_TURNOVER / HIGH_TURNOVER**:
   `[FAILED - Low Turnover (0.004 < 0.01)]: 'ts_mean(rank(close), 250)' -> Cues: Portfolio is virtually frozen due to excessively broad lookback window. Consider Operator Families: Shortening lookback window (d: 5-20), differential operators (ts_delta, ts_pct_change), or removing redundant multi-layer smoothing.`

---

## 6. Tiêu chí Chấp nhận (Acceptance Criteria)

Tài liệu đặc tả này quy định các tiêu chí nghiệm thu khắt khe (Acceptance Criteria - AC) cho việc triển khai Hướng A:

| Mã AC | Tiêu chí Kiểm tra | Kết quả Mong đợi | Phương pháp Xác minh |
| :--- | :--- | :--- | :--- |
| **AC-01** | **Domain Model Contracts** | `DiagnosticFeedback`, `DiagnosticCategory`, `DiagnosticSeverity`, `DiagnosticCue` được định nghĩa đầy đủ trong `domain/models.py` kế thừa `StrictModel`, hỗ trợ đầy đủ serialization / deserialization JSON. | Unit tests trong `tests/unit/test_diagnostic_feedback_models.py` |
| **AC-02** | **Zero-Template Mandate** | Prompt phản hồi được sinh ra từ `DiagnosticFeedback` và Context Compiler không chứa bất kỳ AST template cố định nào (ví dụ không chứa chuỗi "group_neutralize(ts_decay_linear(" hay "apply group_neutralize"). | Regex audit test trong `tests/unit/test_unbiased_diagnostic_prompt.py` |
| **AC-03** | **WQB 5-Error Coverage** | Bộ máy chẩn đoán nhận diện chính xác và phân loại không nhầm lẫn 5 nhóm lỗi WQB: `CONCENTRATED_WEIGHT`, `LOW_SUB_UNIVERSE_SHARPE`, `LOW_SHARPE`, `LOW_FITNESS`, `LOW_TURNOVER` / `HIGH_TURNOVER`. | Fixture-based tests với dữ liệu mô phỏng thực tế WQB |
| **AC-04** | **Operator Family Diversity** | Mọi gợi ý chẩn đoán đều đưa ra tối thiểu 2 nhóm toán tử độc lập kèm cơ chế định lượng và đánh đổi (tradeoffs), không bao giờ chỉ đưa ra một giải pháp độc tôn. | Assertion `len(cue.operator_family_recommendations) >= 2` |
| **AC-05** | **LangGraph State Integrity** | Khi chạy qua node `evaluate`, `EvaluationDecision` chứa `diagnostic_feedback`. Node `analyze` và `research_decision` tiếp nhận và chuyển tiếp `diagnostic_feedback` vào state mà không gây đột biến in-place. | Kiểm tra StateGraph chạy giả lập end-to-end |
| **AC-06** | **English-Only Prompt Quality** | Toàn bộ nội dung của khối chẩn đoán phản hồi được xuất ra bằng tiếng Anh học thuật 100%, không pha trộn ngôn ngữ, không chứa hằng số chết (magic constants). | String inspection & lint tests |

---

## 7. Kế hoạch Kiểm thử Đơn vị & Tích hợp (Test Plan)

Để đảm bảo tuân thủ nghiêm ngặt quy tắc Test-Driven Development (TDD) của dự án, kế hoạch kiểm thử được phân rã thành 4 tầng thử nghiệm cụ thể:

### 7.1. Tầng 1: Unit Tests cho Domain Models (`tests/unit/test_diagnostic_feedback_models.py`)
- **Mục tiêu**: Kiểm tra tính hợp lệ của schema dữ liệu Pydantic.
- **Các ca kiểm thử**:
  1. `test_diagnostic_feedback_instantiation_valid()`: Khởi tạo thành công `DiagnosticFeedback` với đầy đủ trường, kiểm tra các giá trị mặc định (`severity=FATAL`, `is_template_free=True`).
  2. `test_diagnostic_feedback_serialization_roundtrip()`: Đảm bảo chuyển đổi qua lại giữa `model_dump(mode='json')` và `model_validate()` bảo toàn 100% dữ liệu số và enum.
  3. `test_to_llm_prompt_context_formatting()`: Kiểm tra đầu ra định dạng văn bản cho LLM của `to_llm_prompt_context()` chứa đầy đủ chỉ số định lượng và các nhóm toán tử gợi ý.

### 7.2. Tầng 2: Unit Tests cho Unbiased Diagnostic Engine (`tests/unit/test_dynamic_diagnostic_engine.py`)
- **Mục tiêu**: Kiểm tra tính chính xác của việc phát hiện lỗi và sinh chỉ dẫn định lượng từ kết quả mô phỏng.
- **Các ca kiểm thử**:
  1. `test_diagnose_concentrated_weight_outlier()`: Đầu vào có `checks` chứa vi phạm `CONCENTRATED_WEIGHT` (`max_weight = 0.42`), biểu thức không có chia -> Sinh chẩn đoán `CONCENTRATED_WEIGHT`, gợi ý nhóm toán tử `Quantile/Rank` và `Winsorization/Truncation`.
  2. `test_diagnose_concentrated_weight_division()`: Đầu vào có `checks` vi phạm `CONCENTRATED_WEIGHT`, biểu thức chứa phép chia `/` -> Sinh chẩn đoán `CONCENTRATED_WEIGHT`, bổ sung nhóm gợi ý `Denominator Safeguard`.
  3. `test_diagnose_low_sub_universe_sharpe()`: Đầu vào có `sub_universe_sharpe = 0.05` trong khi `sharpe = 1.40` -> Sinh chẩn đoán `LOW_SUB_UNIVERSE_SHARPE`, gợi ý `Group Neutralization` và `Liquidity/Size Demotion`.
  4. `test_diagnose_high_turnover()`: Đầu vào có `turnover = 0.85` -> Sinh chẩn đoán `HIGH_TURNOVER`, gợi ý `Temporal Smoothing` và `State Persistence (trade_when)`.
  5. `test_diagnose_low_turnover()`: Đầu vào có `turnover = 0.003` -> Sinh chẩn đoán `LOW_TURNOVER`, gợi ý `Lookback Shortening` và `Differential Operators`.
  6. `test_diagnose_low_fitness()`: Đầu vào có `fitness = 0.55`, `sharpe = 1.30`, `turnover = 0.60` -> Sinh chẩn đoán `LOW_FITNESS`, giải thích tương quan kém giữa return và turnover.

### 7.3. Tầng 3: Tích hợp Node LangGraph (`tests/unit/test_graph_diagnostic_flow.py`)
- **Mục tiêu**: Kiểm tra luồng truyền nhận trạng thái `DiagnosticFeedback` giữa các node `evaluate`, `analyze`, và `research_decision`.
- **Các ca kiểm thử**:
  1. `test_evaluate_node_populates_diagnostic_feedback()`: Kiểm tra state trả về từ `_evaluate` có chứa `diagnostic_feedback` trong `EvaluationDecision` và danh sách event tương ứng.
  2. `test_analyze_node_synthesizes_feedback()`: Kiểm tra node `_analyze` tổng hợp các phản hồi từ nhiều vòng lặp trước đó vào `ResearchFinding`.
  3. `test_research_decision_routes_with_feedback()`: Kiểm tra `_research_decision` đưa ra quyết định phù hợp dựa trên `DiagnosticSeverity` và danh mục lỗi.

### 7.4. Tầng 4: Kiểm tra Prompt Khử Thiên kiến (`tests/unit/test_context_compiler_unbiased_prompt.py`)
- **Mục tiêu**: Bảo đảm context gửi tới LLM không rò rỉ bất kỳ mẫu cú pháp nào.
- **Các ca kiểm thử**:
  1. `test_prompt_contains_zero_canonical_templates()`: Quét toàn bộ prompt context được tạo ra bởi `ContextCompiler` và `AlphaGenerator._format_compact_experiment_feedback`, đảm bảo không chứa các mẫu dập khuôn (`group_neutralize(ts_decay_linear`, `wrap your expression`, etc.).
  2. `test_prompt_presents_multiple_operator_families()`: Đảm bảo mọi phản hồi thất bại đều liệt kê tối thiểu 2 nhóm toán tử để LLM lựa chọn.
  3. `test_prompt_is_100_percent_english()`: Đảm bảo không có từ ngữ tiếng Việt nào lọt vào prompt gửi cho LLM.

---

## 8. Rủi ro, Biện pháp Giảm thiểu & Kế hoạch Rollback

### 8.1. Ma trận Rủi ro & Biện pháp Giảm thiểu

| Rủi ro Kỹ thuật | Xác suất | Tác động | Biện pháp Giảm thiểu (Mitigation Strategy) |
| :--- | :--- | :--- | :--- |
| **Token Context Overflow**: Việc bổ sung chi tiết Diagnostic Cues và Operator Families làm tăng kích thước prompt gửi tới LLM, có thể làm tràn token hoặc tăng chi phí suy luận. | Trung bình | Trung bình | Áp dụng cơ chế nén ngữ cảnh định lượng (Compact Quantitative Summarization). Chỉ hiển thị tối đa 2 nhóm toán tử tiêu biểu nhất và giới hạn phần diễn giải dưới 120 tokens mỗi thí nghiệm thất bại. |
| **LLM Không Tuân thủ Gợi ý**: LLM bỏ qua các gợi ý toán tử và tiếp tục sinh các biến thể ngẫu nhiên lặp lại lỗi cũ. | Thấp | Cao | Sử dụng kỹ thuật Few-Shot Prompting hoặc cấu trúc định dạng rõ ràng `[Quantitative Cues] -> [Feasible Operator Families]` trong `generation.py`. Bổ sung chốt chặn `dedupe` và `AST distance` để loại bỏ các ứng viên không có sự biến đổi cấu trúc. |
| **Xung đột Thứ tự Ưu tiên Lỗi**: Khi ứng viên bị cả `CONCENTRATED_WEIGHT` và `LOW_SHARPE`, chẩn đoán có thể bị phân tán trọng tâm. | Trung bình | Thấp | Thiết lập thứ tự ưu tiên chẩn đoán (Diagnostic Hierarchy): 1. `CONCENTRATED_WEIGHT` (Rủi ro sống còn) -> 2. `LOW_SUB_UNIVERSE_SHARPE` (Rủi ro quy mô) -> 3. `TURNOVER` (Thanh khoản) -> 4. `SHARPE / FITNESS` (Hiệu quả sinh lời). |
| **Phá vỡ Hợp đồng Dữ liệu Cũ**: Các checkpoint cũ trong cơ sở dữ liệu SQLite/PostgreSQL không có trường `diagnostic_feedback` có thể gây lỗi deserialization. | Thấp | Cao | Thiết lập giá trị mặc định `diagnostic_feedback: DiagnosticFeedback | None = None` với `default=None` trong Pydantic models. Đảm bảo backward compatibility 100%. |

### 8.2. Kế hoạch Rollback (Kế hoạch Phục hồi)

Nếu hệ thống ghi nhận lỗi suy thoái hiệu năng, crash luồng LangGraph hoặc LLM sinh alpha kém đa dạng sau khi kích hoạt tính năng này:

1. **Rollback Cờ Tính năng (Feature Flag Deactivation)**:
   - Hệ thống được trang bị cờ cấu hình môi trường: `WQB_DYNAMIC_DIAGNOSTIC_ENABLED` (mặc định `true`).
   - Trong trường hợp khẩn cấp, thiết lập `WQB_DYNAMIC_DIAGNOSTIC_ENABLED=false` trong `.env`. Khi cờ này tắt, hệ thống tự động quay về cơ chế phản hồi tóm lược cơ bản (`_format_compact_experiment_feedback` cũ) mà không cần deploy lại mã nguồn.

2. **Rollback Mã nguồn (Code Rollback)**:
   - Tạo nhánh tính năng biệt lập: `feature/dynamic-diagnostic-reflection-loop`.
   - Toàn bộ thay đổi mã nguồn tuân thủ commit nguyên tử theo tài liệu đặc tả này. Nếu cần rollback, thực hiện revert commit tích hợp trên nhánh chính và chạy lại bộ test hồi quy:
     ```bash
     git revert <merge-commit-hash>
     uv run pytest tests/unit -m "not slow" -q
     ```

3. **Bảo toàn Dữ liệu Checkpoint**:
   - Do trường `diagnostic_feedback` là tùy chọn (`None = None`), việc rollback mã nguồn không gây xung đột cấu trúc dữ liệu với các checkpoint đã được lưu trong `.local/checkpoints.sqlite` hoặc PostgreSQL.
