# Quyết định Kiến trúc 40: Cải Tiến Toàn Diện Tầng Hypothesis, Phá Vỡ Điểm Nghẽn Theme và Tối Ưu Hóa Đa Nguồn Nghiên Cứu

**Trạng thái:** APPROVED  
**Ngày quyết định:** 2026-09-08  
**Mục tiêu:** Nâng cấp toàn diện hệ thống tạo giả thuyết (Hypothesis Layer) trong autonomous research loop: Khắc phục triệt để lỗi nghẽn xoay tua theme (Theme Stagnation Bug); hỗ trợ cơ chế sinh và quản lý Pool/Queue giả thuyết; nâng cao độ bền vững đa nguồn (arXiv, FRED, SEC, Catalog); và đưa LLM reasoning vào pha Pivot thay thế template tĩnh.  
**Tác giả:** AI Quant Architecture Lead & Core Agent Team  

---

## 1. Bối cảnh & Kết Quả Thực Nghiệm (Probe Findings)

Qua đợt probe hệ thống thực tế với LLM thật (`gemini-3.7-flash-high` qua `OpenAICompatibleClient`), phát hiện các điểm nghẽn nghiêm trọng sau:

1. **Lỗi Nghẽn Theme (Theme Stagnation Bug)**:
   - Tại `src/brain_research/graph/autonomous.py`, các giả thuyết mới được tạo với `tags=["llm_formulated_hypothesis", "initial_hypothesis"]`.
   - Khi gọi `bandit = ThemeBanditEngine()` và `recent_theme_tags = [h.tags[0] for h in current.hypotheses if h.tags]`, giá trị `h.tags[0]` luôn là chuỗi `"llm_formulated_hypothesis"`. Chuỗi này không thuộc `InvestmentThemeEnum`, dẫn đến việc hàm chuẩn hóa `normalize_theme()` bỏ qua, danh sách cấm `forbidden` luôn rỗng.
   - Đồng thời, instance `ThemeBanditEngine` mới được tạo lại ở mỗi vòng lặp không có lịch sử trials (tất cả trial = 0). Do đó, thuật toán UCB1 luôn luôn chọn phần tử đầu tiên mặc định: **`InvestmentThemeEnum.ANALYST_CONSENSUS`**.
   - Kết quả: 100% giả thuyết sinh ra bị kéo về Analyst Estimates / Earnings Drift dù dữ liệu đầu vào là SEC Filings hay FRED Macro Data.

2. **Cơ Chế Đơn Lẻ Tuần Tự Thiếu Hàng Đợi (Single-Hypothesis Bottleneck)**:
   - Hệ thống chỉ sinh duy nhất 1 giả thuyết cho mỗi turn, không có `hypothesis_queue` để lưu trữ các ý tưởng trực giao song song.
   - Khi một giả thuyết thất bại, hệ thống mất công sinh lại từ đầu hoặc chuyển sang template thô.

3. **Cơ Chế Pivot Thô Sơ Thiếu LLM Reasoning**:
   - Khi hypothesis bị bác bỏ (`is_pivot = True`), hệ thống gọi `ResearchPlanner.formulate_hypothesis_from_opportunity()` sử dụng template ghép chuỗi tĩnh (`f"{opportunity.title}: {opportunity.economic_rationale}"`) thay vì tận dụng LLM để phân tích nguyên nhân falsification định lượng (Sharpe < 1.25, Turnover > 0.70).

4. **Điểm Yếu Kết Nối Nguồn Học Thuật (Source Fetch Fragility)**:
   - Endpoint `export.arxiv.org` thường xuyên trả về `Rate exceeded` (HTTP 429) hoặc timeout. Khi arXiv lỗi, nếu không có cơ chế chuyển vùng sang FRED hoặc SEC XBRL, hệ thống sẽ rơi vào fallback nhân tạo tổng hợp (`synthetic fallback`).

---

## 2. Quyết định Kiến trúc Chốt

1. **Chuẩn Hóa Tagging và Bền Vững Hóa Theme Bandit**:
   - Gắn tag chuẩn chứa tên theme vào mọi giả thuyết: `tags=[active_theme.value, "llm_formulated_hypothesis"]`.
   - Tìm kiếm theme tag an toàn trên toàn bộ mảng `tags` của từng hypothesis, không chỉ lấy `tags[0]`.
   - Lưu trữ và phục hồi trạng thái trial/success của `ThemeBanditEngine` trong `ResearchMemory` để thuật toán UCB1 xoay tua chính xác qua cả 8 theme: `ANALYST_CONSENSUS`, `SHORT_INTEREST`, `INSTITUTIONAL_FLOW`, `FOOTNOTES_CONSERVATISM`, `MARKET_MICROSTRUCTURE`, `ESG_ALTERNATIVE`, `FUNDAMENTAL_QUALITY`, `PRICE_VOLUME_REVERSION`.

2. **Hàng Đợi Giả Thuyết Đa Dạng (Hypothesis Pool & Queue)**:
   - Bổ sung `hypothesis_queue` trong state hoặc memory.
   - Hỗ trợ cơ chế sinh một cụm (batch) các giả thuyết trực giao hoặc nạp các cơ hội từ các theme chưa được khai phá vào hàng đợi, giúp luồng nghiên cứu luôn có sẵn các hướng đi thay thế.

3. **LLM-Driven Hypothesis Pivot & Falsification Reflection**:
   - Khi chuyển hướng nghiên cứu (`is_pivot = True`), thay vì ghép chuỗi template tĩnh, truyền phản hồi chẩn đoán thất bại (`rejection_reason`, `observed_sharpe`, `observed_turnover`, v.v.) vào prompt LLM để sinh giả thuyết phản biện trực giao (Contrarian / Orthogonal Pivot Hypothesis) khắc phục trực diện nguyên nhân bị loại.

4. **Multi-Source Resilient Ingestion & Fallback Hierarchy**:
   - Khi arXiv bị lỗi rate limit hoặc timeout, hệ thống tự động fallback sang nguồn vĩ mô FRED và nguồn BCTC SEC EDGAR XBRL trước khi dùng synthetic fallback, đảm bảo bằng chứng kinh tế thực nghiệm luôn hiện diện trong packet.

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **Khử hoàn toàn Theme Stagnation**: Kiểm tra qua nhiều vòng lặp liên tiếp, `active_theme` phải luân chuyển qua các theme khác nhau (`short_interest`, `market_microstructure`, `footnotes_conservatism`, v.v.), không còn hiện tượng kẹt 100% tại `analyst_consensus`.
2. **LLM Pivot Reasoning**: Khi hypothesis bị reject, giả thuyết kế tiếp được sinh bởi LLM có nội dung phản biện chỉ rõ cơ chế khắc phục thất bại của giả thuyết trước.
3. **Resilient Multi-Source**: Có test chứng minh hệ thống xử lý êm dịu khi arXiv trả về 429 và tự động kích hoạt nguồn dữ liệu thay thế.
4. **Bảo Toàn Contract**: Tất cả giả thuyết sinh ra đều thỏa mãn hợp đồng `HypothesisFormulation`, có trạng thái `ACTIVE`, đầy đủ tiêu chí `falsification_criteria`, `target_categories`, và `target_field_keywords`.
5. **100% Test Suite & Type Check Pass**: Toàn bộ unit test và mypy pass không lỗi.
