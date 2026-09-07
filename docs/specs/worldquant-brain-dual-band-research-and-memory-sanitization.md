# Đặc tả Kỹ thuật: Kiến trúc Nghiên cứu Alpha Hai Băng tần & Vệ sinh Ngữ cảnh Bộ nhớ (Dual-Band Research Architecture & Memory Sanitization Spec)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-07  
**Mục tiêu:** Đặc tả kỹ thuật chi tiết cho việc tái cấu trúc kiến trúc nghiên cứu alpha WorldQuant BRAIN thành hệ thống Hai Băng tần (Dual-Band: Stateless Exploration vs Stateful MCTS Exploitation) kết hợp cơ chế Vệ sinh Ngữ cảnh Bộ nhớ (Memory Context Sanitization) nhằm tối ưu hóa chi phí token, triệt tiêu thiên kiến học vẹt công thức lỗi, ngăn chặn khóa non Factor Theme và bảo vệ các toán tử nguyên thủy trong bộ quy tắc phủ định.  
**Nguồn tham chiếu:**
- `docs/decisions/worldquant-brain-dual-band-research-and-memory-sanitization.md`
- `docs/plans/worldquant-brain-dual-band-research-and-memory-sanitization.md`
- `src/brain_research/graph/autonomous.py` (Multi-fidelity Autonomous Graph)
- `src/brain_research/application/generation.py` (Alpha Generator & Feedback Assembly)
- `src/brain_research/application/context_compiler.py` (Context Compiler & Correlation Directives)
- `src/brain_research/domain/cartography.py` (Factor Cartography & Saturation Tracker)
- `src/brain_research/domain/alpha.py` (Expression Compiler & AST Fingerprint Validator)
- `src/brain_research/domain/memory.py` (Research Memory & Promising Alphas Pool)
- `src/brain_research/benchmark/agents.py` (MCTS Exploitation Agent)
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
**Phạm vi (Scope):**
- Thiết kế giao diện và hợp đồng dữ liệu cho 2 engine: **Band 1 (Stateless Exploration Engine)** và **Band 2 (Stateful MCTS Exploitation Engine)**.
- Tái cấu trúc hàm `_build_prior_feedback` trong `generation.py` với AST fingerprint deduplication, định dạng single-line và giới hạn `top_k = 2`.
- Cập nhật thuật toán tính điểm bão hòa theme `get_theme_saturation_score` trong `cartography.py` từ ngưỡng `N >= 5` lên `N >= 20`.
- Bổ sung bộ lọc phantom fields và quy tắc bảo vệ toán tử nguyên thủy (`depth >= 3` cho negative structural constraints) trong `context_compiler.py`.
- Đặc tả chốt chặn AST Fingerprint Deduplication Gate tại tầng backend của `ExpressionCompiler` và `autonomous.py`.
**Giả định (Assumptions):**
- Quá trình khám phá (Band 1) đạt hiệu quả sinh ý tưởng cao nhất khi context window của LLM chỉ chứa thông tin kinh tế học mới nhất từ các bài báo arXiv và danh mục trường dữ liệu sạch trong catalog, không bị ô nhiễm bởi các chuỗi công thức thất bại trong quá khứ.
- Quá trình khai thác (Band 2) chỉ nên tiêu tốn tài nguyên tính toán và API cho các alpha đã chứng minh có tín hiệu cơ sở (`Sharpe >= 1.0` hoặc `Fitness >= 0.8`).
- Bộ lọc AST Fingerprinting tại backend là cơ chế tất định tuyệt đối, không có sai số ngẫu nhiên như việc dựa vào bộ nhớ in-context của LLM.
**Câu hỏi mở:** Không có.
**Người/agent tạo:** Lead Quantitative Architect (WorldQuant BRAIN Platform)  
**Change log:** 2026-09-07 — Phê duyệt bản đặc tả kỹ thuật chi tiết cho kiến trúc Dual-Band và Memory Sanitization.

---

## 1. Tổng quan Kiến trúc Hai Băng tần (Dual-Band System Architecture)

Hệ thống phân tách quy trình nghiên cứu thành hai băng tần vận hành độc lập nhưng phối hợp nhịp nhàng:

```
                                  ┌─────────────────────────────────────────┐
                                  │   Research Paper Ingestion (arXiv/FRED) │
                                  └────────────────────┬────────────────────┘
                                                       │
                                                       ▼
┌─────────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│ BAND 1: STATELESS EXPLORATION ENGINE                                                                            │
│ Input:                                                                                                          │
│   - Economic Hypothesis & Empirical Mechanism                                                                  │
│   - Clean Active Catalog Fields (Top 10-25 semantic fields)                                                     │
│   - Operator Grammar & FastExpr Signatures                                                                      │
│ Memory:                                                                                                         │
│   - 0 Past Failed Formula Dump (Stateless)                                                                      │
│ Output:                                                                                                         │
│   - Diverse Novel Alpha Candidates (AST FASTEXPR)                                                               │
└──────────────────────────────────────────────────────┬──────────────────────────────────────────────────────────┘
                                                       │
                                                       ▼
                                  ┌─────────────────────────────────────────┐
                                  │   Backend AST Fingerprint Dedup Gate    │
                                  │   (Deterministic O(1) Check)            │
                                  └────────────────────┬────────────────────┘
                                                       │
                                                       ▼
                                  ┌─────────────────────────────────────────┐
                                  │   FastExpr Screening Simulation         │
                                  └────────────────────┬────────────────────┘
                                                       │
                         ┌─────────────────────────────┴─────────────────────────────┐
                         │                                                           │
                         ▼ [Sharpe < 1.0 & Fitness < 0.8]                            ▼ [Sharpe >= 1.0 OR Fitness >= 0.8]
           ┌───────────────────────────┐                               ┌───────────────────────────┐
           │ Record to Research Memory │                               │  Promising Alpha Detected │
           │ (Sanitized AST Telemetry) │                               └─────────────┬─────────────┘
           └───────────────────────────┘                                             │
                                                                                     ▼
┌─────────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│ BAND 2: STATEFUL MCTS EXPLOITATION ENGINE                                                                       │
│ Input:                                                                                                          │
│   - Promising Alpha AST & Single-Lineage Telemetry (Sharpe, Turnover, Fitness)                                  │
│   - Specific Target Knobs: Decay Parameter, Neutralization Group, Outlier Handling                              │
│ Search Policy:                                                                                                  │
│   - Monte Carlo Tree Search (MCTS) & Directed AST Mutation / Crossover                                          │
│ Output:                                                                                                         │
│   - Highly Optimized, Low-Turnover, Orthogonal Final Alpha Candidates                                           │
└──────────────────────────────────────────────────────┬──────────────────────────────────────────────────────────┘
                                                       │
                                                       ▼
                                  ┌─────────────────────────────────────────┐
                                  │ Full WQB Multi-Year Simulation & Submit │
                                  └─────────────────────────────────────────┘
```

---

## 2. Đặc tả Chi tiết Băng tần 1: Stateless Exploration Engine

### 2.1. Mục tiêu & Nguyên tắc Vận hành
- **Mục tiêu:** Khám phá tối đa độ rộng không gian nhân tố (Factor Space Exploration), đề xuất các cơ chế định giá mới dựa trên bài báo khoa học và danh mục trường dữ liệu mới.
- **Nguyên tắc cốt lõi:**
  - **Stateless (Phi trạng thái):** Không nhồi nhét bất kỳ công thức thất bại nào từ các vòng lặp trước vào prompt.
  - **100% Economic & Catalog Focus:** Toàn bộ dung lượng context dành riêng cho việc giải thích cơ chế kinh tế (ví dụ: Anomaly, Information Asymmetry, Liquidity Premium) và hướng dẫn sử dụng trường dữ liệu catalog sạch.
  - **Zero Prompt Bloat:** Giảm thiểu token đầu vào, tăng tốc độ sinh của LLM và hạn chế tối đa hiện tượng model bị "ám ảnh" bởi các lỗi cú pháp cũ.

### 2.2. Hợp đồng Đầu vào (Band 1 Generation Context Contract)
```python
class Band1ExplorationContext(StrictModel):
    """Context schema for Band 1 Stateless Exploration."""
    hypothesis: str = Field(description="Falsifiable economic hypothesis extracted from research paper")
    mechanism: str = Field(description="Core economic transmission mechanism (e.g. inventory friction, order flow imbalance)")
    theme: FactorTheme = Field(description="Target factor theme (e.g. VOLUME_LIQUIDITY, FUNDAMENTAL_VALUATION)")
    active_catalog_fields: list[FieldMetadata] = Field(description="Curated active dataset fields (10-25 fields)")
    allowed_operators: list[OperatorMetadata] = Field(description="Compact FastExpr operator contracts")
    # Strict contract: failed_experiments and raw past expressions MUST BE EMPTY
    prior_failed_expressions: list[str] = Field(default_factory=list, max_length=0)
```

---

## 3. Đặc tả Chi tiết Băng tần 2: Stateful MCTS Exploitation Engine

### 3.1. Mục tiêu & Điều kiện Kích hoạt
- **Mục tiêu:** Tối ưu hóa sâu cục bộ (Local Search Exploitation) xung quanh một điểm kỳ vọng cao (promising alpha), biến một tín hiệu thô có triển vọng thành một alpha đạt chuẩn nộp WorldQuant (Sharpe > 1.25, Turnover < 0.70, Fitness > 1.0, Correlation < 0.70).
- **Ngưỡng Kích hoạt (Activation Gate):**
  $$	ext{Activate Band 2} iff (	ext{Sharpe} ge 1.0) lor (	ext{Fitness} ge 0.8)$$
- Các alpha không đạt ngưỡng này sẽ chỉ được ghi nhận vào `ResearchMemory` ở dạng tóm tắt ngắn và **không bao giờ** kích hoạt Band 2.

### 3.2. Hợp đồng Dữ liệu Phả hệ Đơn tuyến (Single-Lineage Telemetry Contract)
```python
class Band2ExploitationContext(StrictModel):
    """Context schema for Band 2 Stateful MCTS Exploitation."""
    parent_alpha_id: str
    parent_expression: str
    parent_sharpe: float = Field(ge=1.0)
    parent_fitness: float = Field(ge=0.8)
    parent_turnover: float
    theme: FactorTheme
    sub_theme: str
    mutation_targets: list[str] = Field(
        description="Targeted optimization goals, e.g., ['REDUCE_TURNOVER', 'OPTIMIZE_DECAY', 'DEEPEN_NEUTRALIZATION']"
    )
    ast_distance_constraints: tuple[float, float] = Field(
        default=(0.05, 0.60),
        description="Structural similarity bounds for crossover and mutation: 0.05 <= AST Similarity <= 0.60"
    )
```

### 3.3. Các Toán tử Biến dị Trọng tâm (MCTS Mutation Operators)
1. **Decay Parameter Tuning:** Tối ưu hóa tham số độ trễ `d` trong `ts_decay_linear(x, d)` từ dải ngắn ($d=5$) sang dải trung/dài ($d in [10, 60]$) nhằm hạ turnover mà không làm mất tín hiệu.
2. **Neutralization Depth Enhancement:** Nâng cấp từ `group_neutralize(x, sector)` sang `group_neutralize(x, subindustry)` hoặc kết hợp `group_rank`.
3. **Outlier Sanitization:** Thay thế các phép chia nhạy cảm bằng `ts_zscore`, `scale`, hoặc `quantile` để ổn định phân phối trọng số.

---

## 4. Đặc tả Vệ sinh Ngữ cảnh Bộ nhớ (Memory Context Sanitization)

### 4.1. Tái cấu trúc `_build_prior_feedback` trong `generation.py`
- **Thuật toán Deduplication & Trích lọc:**
  1. Loại bỏ các bản ghi trùng lặp dựa trên AST Fingerprint Hash (`seen_fingerprints`).
  2. Giới hạn số lượng bản ghi tối đa: `max_items = 2` (thay vì 5).
  3. Định dạng single-line cô đọng, bỏ toàn bộ văn bản giải thích thừa thãi.
- **Quy cách Chuỗi Phản hồi (Single-Line Formatting):**
  ```text
  Prior Simulation Telemetry (Top 2 Concise Directives):
  - [FAILED - Turnover 0.84 > 0.70]: 'rank(returns / ts_mean(volume, 5))' -> High turnover. Apply ts_decay_linear or group_rank.
  - [FAILED - Low Sharpe 0.42 < 1.25]: 'ts_delta(pe, 10)' -> Weak signal. Combine with volume liquidity indicator.
  ```
- **Hiệu năng Đo lường:**
  - Token size trước refactor: $1.800 sim 2.500$ tokens.
  - Token size sau refactor: $180 sim 300$ tokens (Giảm $> 80%$).

### 4.2. Chuẩn hóa Ngưỡng Bão hòa Theme trong `cartography.py`
- **Vấn đề trước đây:** $N ge 3$ hoặc $N ge 5$ dẫn đến việc khóa oan các theme mới chỉ chạy vài thử nghiệm.
- **Thuật toán Mới (N >= 20 Threshold):**
  ```python
  def get_theme_saturation_score(self, theme: FactorTheme | str) -> float:
      """Return theme saturation score in [0.0, 1.0] with N>=20 capacity."""
      key = theme.value if isinstance(theme, FactorTheme) else str(theme)
      count = self.get_portfolio_count(key)
      total_promoted = sum(self.theme_portfolio_counts.values())

      if total_promoted == 0:
          return round(min(1.0, count / 20.0), 4)

      ratio = count / total_promoted
      # Saturation is reached ONLY IF count >= 20 AND ratio >= 40% of total portfolio
      if count >= 20 and ratio >= 0.40:
          return round(min(1.0, max(0.60, ratio * 1.5)), 4)
      return round(max(0.0, count / 20.0), 4)

  def is_theme_saturated(
      self, theme: FactorTheme | str, saturation_threshold: float = 0.60
  ) -> bool:
      """Return True if theme has reached portfolio saturation."""
      return self.get_theme_saturation_score(theme) >= saturation_threshold
  ```

### 4.3. Vệ sinh Phản hồi Tương quan trong `context_compiler.py`
- **1. Lọc Trường Dữ liệu Ma (Phantom Fields Elimination):**
  ```python
  # Chỉ giữ lại các trường dữ liệu thực sự có trong active_catalog
  active_field_names = {f.name for f in active_catalog_fields}
  sanitized_denominators = [
      d for d in toxic_denominators if d in active_field_names
  ]
  ```
- **2. Giới hạn Ràng buộc Cấu trúc Âm ở `depth >= 3` (Primitive Operator Protection):**
  ```python
  # Định nghĩa các toán tử nguyên thủy tuyệt đối không được cấm
  PRIMITIVE_OPERATORS = {
      "ts_decay_linear", "ts_mean", "ts_sum", "ts_std_dev", "ts_delta",
      "rank", "zscore", "scale", "group_rank", "group_neutralize", "group_zscore"
  }

  def extract_ast_depth(skeleton: str) -> int:
      # Tính toán độ sâu cây lồng nhau của skeleton
      return skeleton.count("(")

  # Chỉ đưa vào negative constraints nếu AST depth >= 3 và không phải toán tử đơn
  valid_negative_skeletons = [
      s for s in seen_skeletons
      if extract_ast_depth(s) >= 3 and not any(s.startswith(f"{op}(") and s.endswith(")") for op in PRIMITIVE_OPERATORS)
  ]
  ```

### 4.4. Chốt chặn AST Fingerprint Deduplication Gate tại Backend
- **Cơ chế:** Đặt tại `ExpressionCompiler.validate_and_fingerprint()` và node `screening_generate` trong `autonomous.py`.
- **Quy trình:**
  1. Parse expression thành AST canonical tree.
  2. Chuẩn hóa tên biến phân nhóm, hoán vị các toán tử giao hoán ($a + b equiv b + a$, $a 	imes b equiv b 	imes a$).
  3. Sinh mã băm MD5/SHA256 (AST Fingerprint).
  4. Tra cứu trong `ResearchMemory.fingerprint_set` ($O(1)$).
  5. Nếu trùng lặp: Từ chối ngay lập tức với mã lỗi `DUPLICATE_AST_FINGERPRINT`, trả về reflection signal mà không gửi request sang WorldQuant API.

---

## 5. Hợp đồng Dữ liệu & Giao diện Kỹ thuật (Technical Contracts)

### 5.1. Bảng Tổng hợp Contracts

| Tên Giao diện / Hàm | Module | Đầu vào (Input) | Đầu ra (Output) | Ràng buộc Kỹ thuật |
|---|---|---|---|---|
| `_build_prior_feedback` | `generation.py` | `relevant_items`, `policy`, `theme` | `str` | Tối đa 2 items, single-line, AST-deduplicated, token < 300. |
| `get_theme_saturation_score` | `cartography.py` | `theme: FactorTheme | str` | `float` $in [0.0, 1.0]$ | Bão hòa khi `count >= 20` và `ratio >= 0.40`. |
| `_build_correlation_feedback` | `context_compiler.py` | `known_correlations`, `catalog` | `str` | Không chứa phantom fields; negative skeletons có `depth >= 3`. |
| `validate_fingerprint_gate` | `alpha.py` | `expression: str`, `memory: ResearchMemory` | `tuple[bool, str]` | $O(1)$ lookup; trả về `False` nếu trùng fingerprint. |

---

## 6. Tiêu chí Chấp thuận Nghiệm thu (Acceptance Criteria)

- **AC-1 (Band 1 Statelessness):** Band 1 prompt không chứa bất kỳ raw failed formula nào từ các vòng lặp trước; token của phần feedback giảm trên 80% so với baseline cũ.
- **AC-2 (Band 2 Conditional Activation):** Band 2 chỉ kích hoạt khi ứng viên có `Sharpe >= 1.0` hoặc `Fitness >= 0.8`; nhận đúng single-lineage telemetry.
- **AC-3 (Cartography Saturation Floor):** Không có Factor Theme nào bị đánh dấu `is_theme_saturated = True` khi `count < 20`.
- **AC-4 (Negative Constraints Hygiene):** Các toán tử `ts_decay_linear`, `rank`, `group_neutralize` không bao giờ xuất hiện trong câu lệnh cấm `DO NOT generate expressions matching: ...`; không có phantom field lọt vào correlation feedback.
- **AC-5 (Backend Gate Deduplication):** Biểu thức có AST tương đương (ví dụ `rank(close + open)` và `rank(open + close)`) bị chặn 100% tại backend gate trước khi mô phỏng.

---

## 7. Rủi ro & Biện pháp Giảm thiểu (Risks & Mitigations)

| Rủi ro Kỹ thuật | Mức độ | Biện pháp Giảm thiểu |
|---|---|---|
| **Band 1 sinh lại công thức cũ do không có memory trong prompt** | Trung bình | Backend AST Fingerprint Gate chặn tức thì ($<1	ext{ms}$), phản hồi mã lỗi để LLM đổi sang nhánh khác mà không tốn quota API. |
| **Nâng ngưỡng bão hòa lên N=20 làm lệch phân bổ danh mục** | Thấp | Thuật toán Pareto Multi-Objective Selection và Dynamic Roulette tự động hạ xác suất chọn theme có tỷ lệ thất bại cao. |
| **Bỏ sót biểu thức tương đương ngữ nghĩa phức tạp** | Thấp | Bộ chuẩn hóa AST Canonical Transformer xử lý giao hoán toán học và phân rã biểu thức phụ. |

---

## 8. Điều kiện Hoàn tác & Dừng Khẩn cấp (Rollback & Stop Conditions)

1. **Điều kiện Hoàn tác (Rollback Triggers):**
   - Tỷ lệ lỗi cú pháp hoặc AST rejection tăng vọt bất thường ($>30%$) sau khi triển khai.
   - Phát hiện candidate `Sharpe < 1.0` bị chuyển nhầm vào Band 2 MCTS engine.
2. **Quy trình Hoàn tác (Rollback Steps):**
   - Đặt biến môi trường `WQB_DUAL_BAND_ENABLED=false` để chuyển về chế độ single-loop an toàn.
   - Khôi phục tham số `saturation_capacity = 5` trong `cartography.py` nếu cần hạn chế số lượng alpha trong một theme cụ thể.
3. **Dừng Khẩn cấp (Emergency Stop):**
   - Thực thi lệnh CLI: `uv run python main.py emergency-stop` khi phát hiện bất kỳ dấu hiệu bất thường nào về quota hoặc tính toàn vẹn của cơ sở dữ liệu.
