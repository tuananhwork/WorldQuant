# ADR-158: Cải Tổ Kiến Trúc Toàn Diện - Pure LLM End-to-End, Semantic Field Ontology và Phân Tầng Tần Số Dữ Liệu

**Trạng thái:** APPROVED  
**Ngày quyết định:** 2026-10-02  
**Tác giả:** Lead Architect & Quantitative Research Automation Engineer  
**Phạm vi tác động:** `src/brain_research/agents/alpha/modeler.py`, `src/brain_research/application/generation/`, `src/brain_research/application/context_compiler.py`, `src/brain_research/application/optimizer.py`, `src/brain_research/graph/nodes/decision_promotion.py`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Kiểm toán chuyên sâu trên phiên chạy tự hành lớn trong Trace `b496d88a0b3a7ebf5f48382e9d54b806` (hơn 115 phút chạy liên tục, 382 observations, 91 alphas mô phỏng thực tế trên WorldQuant Brain) đã làm sáng tỏ 4 mâu thuẫn và điểm nghẽn kiến trúc mang tính hệ thống:

1. **Vi phạm LLM Prompt Rules & Hardcoded Mớm Mẫu (Formula Priming)**:
   - Các prompt trong `modeler.py` và `generator.py` vẫn chứa nhiều chuỗi ví dụ công thức mẫu (`e.g. multiply(0.7, ...)`, `if_else(returns > 0, ...)`, `rank(A) + rank(B)`, `max(abs(denom), epsilon)`).
   - Điều này vi phạm nghiêm trọng quy chuẩn `docs/dev_rules/LLM_PROMPT_RULES.md` ("Zero Sample Alpha Hardcoding / No Prompt Priming"), làm nghèo nàn không gian khám phá của LLM.
2. **Sửa Rule-based Chắp vá (Overfitting) vs Thiếu Phân tầng Dữ liệu Tổng quát**:
   - Việc chặn cục bộ chuỗi tên trường `"1080"` (ADR-152) hoàn toàn thất bại vì trường kỳ hạn 3 năm vẫn lọt vào prompt qua ngả `allocation_contract.candidate_fields`.
   - Hệ thống thiếu cơ chế phân tầng dữ liệu theo tần số (Frequency) và độ phủ vũ trụ (Universe Coverage), khiến các trường kế toán quý (BCTC) và quyền chọn 3 năm bị nạp bừa bãi vào đề tài thanh khoản ngắn hạn trong ngày.
3. **Vi phạm Nguyên tắc Pure LLM của Post-IS Optimizer (Ép khuôn cơ học)**:
   - Bộ `PostISAlphaOptimizer` hiện tại dùng 100% mã Python cơ học để ghép chuỗi bọc vỏ (`min/max 2.5`, `ts_decay_linear`, `group_neutralize`).
   - Mặc dù ép được Sharpe số học lên 1.61 - 1.67, mã Python không có tư duy kinh tế lượng: không sửa được cảnh báo `UNITS` ở mẫu số `max(adv20, 100)` và bất lực trước lỗi `LOW_SUB_UNIVERSE_SHARPE` do trường quyền chọn bị thưa thớt ở nhóm vốn hóa nhỏ.
4. **Đứt gãy Tính Đồng nhất Toàn chuỗi (Research ➔ Hypothesis ➔ Fields ➔ Expression)**:
   - Research Agent và Hypothesis Agent sinh ý tưởng thanh khoản vi mô 15 ngày rất chuẩn xác (`effective_spread`, `turnover`, `volume_shock`).
   - Nhưng bộ Field Intent Mapper ngây thơ thất bại trong việc ánh xạ sang catalog, coi toàn bộ 8 khái niệm là `unresolved`, rồi fallback nhồi nhét quyền chọn 3 năm (`implied_volatility_mean_skew_1080`, `forward_price_1080`) và 8 trường kế toán quý.
   - LLM Expression Agent bị ép dùng các trường này, buộc phải sinh ra công thức chắp vá "Frankenstein" (nhân tỷ lệ khối lượng với skew quyền chọn 3 năm).

---

## 2. Quyết định Kiến trúc Cải tổ (Architectural Decision)

Quyết định cải tổ toàn diện hệ thống theo 4 trụ cột, không lưu luyến logic cũ hay các bản vá rule-based lặt vặt:

### 2.1. Thanh lọc Triệt để 100% Prompts (Zero Sample Priming & Pure Grammar)
- Loại bỏ hoàn toàn tất cả các chuỗi ví dụ công thức, số ma thuật, và gợi ý toán tử cụ thể trong `src/brain_research/agents/alpha/modeler.py`, `src/brain_research/application/generation/generator.py`, và `taxonomy.py`.
- Chỉ cung cấp cú pháp ngữ pháp trừu tượng (FASTEXPR grammar BNF) và danh mục chữ ký toán tử động (`BrainCatalog.operators`), để LLM tự do phát huy tối đa tư duy toán học thuần túy.

### 2.2. Pure Vector-Semantic Field Retrieval (VFR) Qua Target Field Descriptions
- Xóa bỏ hoàn toàn cơ chế so khớp từ khóa chuỗi thô sơ (BM25, regex token match) và bệnh nhồi nhét hạn ngạch cứng (Stratified Quotas 20-25 fields).
- Tận dụng 100% catalog fields (4,367 trường) đã có sẵn description chuẩn trong Qdrant vector store (`data/qdrant_datafield_catalog`):
  - Yêu cầu LLM Hypothesis Agent xuất ra danh sách 3 đến 5 mô tả biến số cần tìm riêng biệt (`target_field_descriptions`), ví dụ: *"Daily stock trading volume"*, *"Average daily volume in past 20 days"*, *"30-day option implied volatility skew"*.
  - Bắn truy vấn vector search độc lập cho từng mô tả với bộ lọc payload `is_event == False`.
  - Lấy Top 1 (hoặc Top 2) hit có điểm Cosine cao nhất cho mỗi mô tả ➔ Thu về đúng 4 đến 6 trường tinh hoa nhất khớp 100% với từng biến số của giả thuyết.
  - Loại bỏ hoàn toàn tình trạng đẩy hàng loạt khái niệm kinh tế vào `unresolved_allocation_fields` rồi fallback bừa bãi.

### 2.3. Cưỡng chế Phân Tầng Tần Số & Độ Phủ Dữ Liệu (Frequency & Coverage Tiering)
- Thiết lập ranh giới cứng theo bản chất kinh tế lượng:
  - **Nhóm Intraday / Liquidity / Momentum (Horizon <= 15 ngày)**: CHỈ ĐƯỢC PHÉP cấp các trường Price/Volume hàng ngày và trường quyền chọn ngắn hạn (kỳ hạn <= 60 ngày). CẤM TUYỆT ĐỐI các trường BCTC quý hoặc trường quyền chọn kỳ hạn 3 năm (`1080`, `720`).
  - **Nhóm Fundamental Valuation / Quality (Horizon >= 30 ngày)**: Cấp các trường báo cáo tài chính quý đã qua xử lý `ts_backfill`, kết hợp với quy mô vốn hóa (`cap`).
  - **Bảo vệ Sub-Universe Sharpe**: Các trường có độ phủ thưa thớt (như Option Skew chỉ có trên Large-Cap) phải bắt buộc đi kèm biến bù trừ thanh khoản toàn thị trường (như `adv20`, `volume`) hoặc backfill trước khi sử dụng.

### 2.4. Khai tử Optimizer Ghép Chuỗi Cơ Học ➔ Chuyển Giao Cho Pure LLM Refinement
- Khai tử toàn bộ logic tự sinh biến thể bằng Python string concatenation trong `src/brain_research/application/optimizer.py`.
- Nâng cấp `AlphaRefinementResponse` thành **LLM Quantitative Optimizer**:
  - Khi một alpha đạt Sharpe cao (ví dụ >= 1.0) nhưng vướng các lỗi kiểm tra sàn Brain (`LOW_SUB_UNIVERSE_SHARPE`, `UNITS`, `CONCENTRATED_WEIGHT`), phản hồi định lượng chi tiết được chuyển trực tiếp cho LLM.
  - LLM sử dụng năng lực suy luận kinh tế lượng để tái cấu trúc nhân tử bên trong: tự chuẩn hóa đơn vị (tránh warning UNITS), tự thay thế biến thưa thớt, tự thêm toán tử làm mịn và trung hòa ngành ngay trong cấu trúc biểu thức.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực**:
  - Đảm bảo tính nhất quán và hợp lý 100% xuyên suốt toàn bộ chuỗi: Research Idea đúng ➔ Giả thuyết khớp ➔ Dữ liệu đúng tần số ➔ Biểu thức phản ánh đúng bản chất kinh tế.
  - Loại bỏ hoàn toàn các công thức chắp vá "Frankenstein" và hiện tượng Prompt Priming.
  - Khắc phục triệt để bẫy `LOW_SUB_UNIVERSE_SHARPE` và cảnh báo `UNITS`, giúp các alpha đạt Sharpe 1.6+ thực sự vượt qua cửa ải kiểm duyệt khắt khe của sàn WorldQuant Brain.
- **Rủi ro & Biện pháp kiểm soát**:
  - *Rủi ro*: Khi bỏ bộ bọc vỏ cơ học của Optimizer, LLM ban đầu có thể sinh ra alpha có turnover cao?
  - *Kiểm soát*: Nâng cao chất lượng prompt grammar và đưa yêu cầu tự cân bằng turnover/holding horizon vào hướng dẫn toán học trừu tượng cho LLM ngay từ pha sinh biểu thức ban đầu.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria)

1. Không còn bất kỳ chuỗi ví dụ công thức mẫu (`rank(...)`, `multiply(0.7, ...)`, `if_else(...)`) trong toàn bộ prompt templates của hệ thống.
2. Với đề tài `VOLUME_LIQUIDITY`, 100% các trường được cấp đều khớp với tần số ngắn hạn (không có trường BCTC quý hay quyền chọn 1080 ngày).
3. 100% các biến thể tối ưu hóa được suy luận và sinh ra bởi LLM thông qua `llm:AlphaRefinementResponse`, loại bỏ hoàn toàn cơ chế Python string concatenation.
4. Toàn bộ test suite và linter chạy sạch sẽ (`ruff check`, `mypy`, `pytest tests/unit -m "not slow"` đạt 100% pass).
