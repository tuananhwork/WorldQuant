# Quyết định 37: Kiến Trúc Nâng Cao Hiệu Quả Sinh Alpha Không Thiên Lệch (Unbiased Alpha Quality & Diversification Architecture)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-08  
**Tác giả:** WorldQuant Brain Alpha Engineering Lead  
**Tham chiếu:**
- Phân tích thực nghiệm kiểm tra IS Checks trên WorldQuant Brain API (Alpha `Grdk5aA0` và 49 mô phỏng thực tế).
- Quyết định 36: `docs/decisions/36-hierarchical-vector-hybrid-data-field-retrieval.md` (Phễu lọc phân cấp và truy xuất lai ghép Vector + BM25).
- Đặc tả Hướng A: `docs/specs/worldquant-brain-dynamic-diagnostic-reflection.md` (Dynamic Diagnostic Reflection Loop).
- Đặc tả Hướng B: `docs/specs/worldquant-brain-simulation-guardrails-and-coverage-gate.md` (Simulation Guardrails & Coverage Gate).
- Đặc tả Hướng C: `docs/specs/worldquant-brain-hypothesis-and-theme-diversification.md` (Hypothesis & Theme Diversification).

---

## 1. Bối cảnh & Vấn đề Thực tiễn (Context & Motivation)

### 1.1. Hiện trạng Kiểm tra In-Sample (IS Checks) trên WorldQuant BRAIN
Qua thực nghiệm mô phỏng trên tài khoản sàn và phân tích 49 ứng viên trong cơ sở dữ liệu hệ thống, kết quả kiểm tra IS checks chia thành hai thái cực:
1. **Các tiêu chí thường xuyên PASS:**
   - `LOW_TURNOVER` (Turnover >= 1%)
   - `HIGH_TURNOVER` (Turnover <= 70%)
   - `MATCHES_COMPETITION` (Region USA, Delay 1, Universe TOP3000)
2. **Bốn nguyên nhân thất bại chủ yếu (FAIL):**
   - **`CONCENTRATED_WEIGHT`**: Tỷ trọng danh mục bị dồn vào 1 cổ phiếu vượt trần 10% (ví dụ: 50% vào ngày 03/11/2023). Nguyên nhân do trường dữ liệu thưa (`longCount/shortCount` chỉ có 3–9 cổ phiếu), phép chia cho số gần 0 sinh ngoại lai cực đại, hoặc thiếu chuẩn hóa phân phối.
   - **`LOW_SHARPE`**: Sharpe < 1.25 do biểu thức đơn nhân tố thô, chưa khử nhiễu hoặc chưa trung hòa beta ngành.
   - **`LOW_FITNESS`**: Fitness < 1.0 do tỷ số $\text{Sharpe} \times \sqrt{\text{Returns}/\text{Turnover}}$ bị suy giảm khi turnover cao mà returns biên không tương xứng.
   - **`LOW_SUB_UNIVERSE_SHARPE`**: Sharpe trên tiểu vũ trụ thanh khoản cao < 0.37 (thực tế rớt xuống 0.05), chứng minh tín hiệu chỉ ăn theo biến động giá cổ phiếu penny/micro-cap vốn hóa nhỏ, không có giá trị trên cổ phiếu vốn hóa lớn.
3. **Hiện tượng `1 PENDING: Self-correlation check`**:
   - Khi Alpha vượt qua 7 tiêu chí trên, WQB đưa vào hàng đợi kiểm tra tương quan với các Alpha đã nộp trước đó. Do 28 alpha đã submit trong hệ thống đều tập trung vào các trường kế toán cơ bản (`sales`, `equity`, `capex`, `volume`), nguy cơ bị từ chối do tương quan cao (> 0.70) là rất lớn.

### 1.2. Bác bỏ Giải pháp Cưỡng Chế Cấu Trúc AST Cứng Nhắc (Anti-Pattern: Hardcoded Structural Enforcer)
Việc ép buộc LLM tuân theo một khuôn mẫu công thức cứng nhắc (ví dụ bắt buộc mọi biểu thức phải là `group_neutralize(ts_decay_linear(multiply(group_rank(...), group_rank(...))))`) là một sai lầm kiến trúc vì:
- **Gây hiện tượng suy thoái LLM (LLM Mode Collapse / Extreme Bias)**: LLM biến thành cỗ máy điền từ thay vì suy luận định lượng độc lập.
- **Triệt tiêu các cấu trúc Alpha mới**: Ngăn chặn hoàn toàn các dạng alpha phi tuyến (`if_else`), alpha vi cấu trúc lệnh, alpha phân kỳ chuỗi thời gian, alpha tương quan liên ngành.
- **Sai chức năng của AST Validator**: AST Validator chỉ có nhiệm vụ đảm bảo an toàn kỹ thuật (cú pháp hợp lệ, đúng arity, không rò rỉ dữ liệu tương lai), không được can thiệp vào dạng toán học của ý tưởng đầu tư.

---

## 2. Kiến Trúc Ba Trụ Cột Không Thiên Lệch (Three-Pillar Unbiased Architecture)

Để giải quyết dứt điểm các lỗi trên mà vẫn bảo toàn 100% tính sáng tạo tự do của LLM, hệ thống thiết lập 3 trụ cột độc lập:

```
                               ┌──────────────────────────────────────────────────────────┐
                               │             DECISION 37: THREE PILLARS                   │
                               └────────────────────────────┬─────────────────────────────┘
                                                            │
         ┌──────────────────────────────────────────────────┼──────────────────────────────────────────────────┐
         │                                                  │                                                  │
         ▼                                                  ▼                                                  ▼
┌─────────────────────────────────┐        ┌─────────────────────────────────┐        ┌─────────────────────────────────┐
│     TRỤ CỘT A (Phản Hồi Động)    │        │    TRỤ CỘT B (Phòng Vệ Hạ Tầng)  │        │   TRỤ CỘT C (Đa Dạng Giả Thuyết) │
│ Dynamic Diagnostic Reflection   │        │ Simulation Guardrails & Pre-Sim │        │ Hypothesis & Theme Rotation     │
├─────────────────────────────────┤        ├─────────────────────────────────┤        ├─────────────────────────────────┤
│ • Không ép mẫu biểu thức.       │        │ • Bắt buộc truncation: 0.08     │        │ • Khai thác 84 Datasets mới     │
│ • Phân tích định lượng lỗi IS:  │        │ • Pre-sim Coverage Gate >= 0.35 │        │   (Analyst, Short, Sentiment).  │
│   outlier, sparse, turnover drag│        │ • Cảnh báo chia không an toàn   │        │ • Theme Bandit Rotation.        │
│ • Cung cấp Diagnostic Cues      │        │   (unprotected denominator).    │        │ • In-Memory Decorrelation       │
│   (gợi ý họ toán tử khả thi).   │        │ • Bảo vệ quota WQB thực tế.     │        │   Pre-check vs 28 submitted.    │
└─────────────────────────────────┘        └─────────────────────────────────┘        └─────────────────────────────────┘
```

### 2.1. Trụ Cột A: Phản Hồi Chẩn Đoán Động (Dynamic Diagnostic Reflection Loop)
- **Vị trí**: Các node `evaluate` $\rightarrow$ `analyze` $\rightarrow$ `research_decision` trong LangGraph.
- **Cơ chế**:
  - Khi một mô phỏng bị từ chối bởi các bài kiểm tra của WQB, hệ thống trích xuất chỉ số định lượng cụ thể: `longCount`, `shortCount`, `turnover`, `drawdown`, ngày vi phạm tỷ trọng cực đại.
  - Xây dựng đối tượng `DiagnosticFeedback` chứa phân tích nguyên nhân gốc rễ và gợi ý các nhóm công cụ toán học (Operator Families) mở:
    + *Lỗi Concentrated Weight*: Gợi ý xử lý ngoại lai (nhóm Ranking `group_rank`, nhóm Bound/Quantile `quantile`, `winsorize`, hoặc kiểm tra mẫu số tiệm cận 0).
    + *Lỗi Low Sub-Universe Sharpe*: Gợi ý kiểm tra thiên lệch quy mô (Size bias), xem xét trung hòa nhóm ngành (`group_neutralize`, `group_zscore`).
    + *Lỗi Turnover/Fitness*: Gợi ý điều chỉnh cửa sổ thời gian hoặc làm mịn tín hiệu (`ts_decay_linear`, `ts_mean`).
  - Phản hồi này được đưa vào context của LLM ở vòng lặp tiếp theo như một quan sát khoa học, để LLM tự quyết định giải pháp toán học tốt nhất.

### 2.2. Trụ Cột B: Cơ Chế Phòng Vệ Kỹ Thuật (Simulation Guardrails & Coverage Gate)
- **Vị trí**: Tầng tiền kiểm tra trước khi gọi API mô phỏng (`DirectApiAdapter.simulate` & `ast_evaluator`).
- **Cơ chế**:
  - **Simulation Configuration Guardrails**: Luôn bảo đảm tham số mô phỏng an toàn: `truncation: 0.08` (chặn trần tỷ trọng mỗi cổ phiếu tối đa 8%, loại bỏ rủi ro một cổ phiếu chiếm 50% nếu danh mục đủ lớn).
  - **Pre-Simulation Field Coverage Gate**: Trước khi gửi request mô phỏng tốn quota lên WQB, phân tích các trường có trong AST:
    + Nếu trường có `coverage < 0.35` mà biểu thức không có cơ chế bù đắp dữ liệu, cảnh báo ngay tại local để tránh lãng phí thời gian và quota của tài khoản.
  - **Safe Division Static Linter**: Phát hiện các phép chia thô `divide(a, b)` có mẫu số tiềm ẩn nguy cơ bằng 0 mà chưa có bù sai số (`add(abs(b), 0.001)`), cảnh báo và hướng dẫn LLM khắc phục.

### 2.3. Trụ Cột C: Đa Dạng Hóa Giả Thuyết & Khai Thác 84 Datasets (Hypothesis Diversification)
- **Vị trí**: `_hypothesis_agent` và bộ nhớ danh mục `ResearchMemory`.
- **Cơ chế**:
  - **Theme Bandit Rotation**: Luân chuyển các đề tài nghiên cứu độc lập dựa trên 84 Datasets đã phân cấp của Decision 36:
    1. *Analyst Consensus & Target Revisions* (Dữ liệu dự báo chuyên gia)
    2. *Short Interest & Borrow Pressure* (Áp lực bán khống và chi phí mượn)
    3. *Institutional / Insider Holdings Flow* (Dòng tiền tổ chức và lãnh đạo)
    4. *Footnotes & Financial Conservatism* (Ghi chú và phân loại chi tiết)
    5. *Market Microstructure & Volatility Surface* (Cấu trúc vi mô và biến động)
  - **In-Memory Decorrelation Pre-Check**:
    + Tính toán chỉ số tương quan dự báo (Jaccard similarity trên tập trường và họ toán tử) so với 28 Alpha đã được nộp trên WQB trong bảng `submission_operations`.
    + Đảm bảo Alpha mới có tỷ lệ trùng lặp tính hiệu thấp (< 0.40), triệt tiêu hoàn toàn rủi ro bị từ chối ở bước kiểm tra `Self-correlation check pending`.

---

## 3. Kế Hoạch Triển Khai & Phân Chia Module

1. **Docs & Specs**:
   - `docs/specs/worldquant-brain-dynamic-diagnostic-reflection.md` (Hướng A)
   - `docs/specs/worldquant-brain-simulation-guardrails-and-coverage-gate.md` (Hướng B)
   - `docs/specs/worldquant-brain-hypothesis-and-theme-diversification.md` (Hướng C)
2. **Implementation**:
   - Module A: Cập nhật `src/brain_research/domain/models.py`, `autonomous.py`, `context_compiler.py`.
   - Module B: Cập nhật `src/brain_research/domain/simulation.py`, `direct_api.py`, `ast_evaluator.py`.
   - Module C: Cập nhật `src/brain_research/agents/research_agent.py`, `autonomous.py`, `research_memory.py`.
3. **Verification**:
   - Bộ kiểm thử đơn vị cho cả 3 module, đảm bảo 100% test pass và không phá vỡ bất kỳ quy ước hiện hành nào.
