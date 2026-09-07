# Quyết định Kiến trúc: Chuyển dịch từ Template Tĩnh sang Sinh Giả thiết Bằng LLM & Hợp đồng Bác bỏ Định lượng

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-07  
**Mục tiêu:** Quyết định thay thế hoàn toàn cơ chế ghép chuỗi giả thuyết tĩnh (Hardcoded Template) bằng quy trình suy luận giả thuyết kinh tế tài chính có cấu trúc dựa trên mô hình ngôn ngữ lớn (LLM-Driven Hypothesis Formulation) và tự động thiết lập Hợp đồng Bác bỏ Định lượng (Falsifiable Contract) để kích hoạt trạng thái `ACTIVE` cho toàn bộ chu trình nghiên cứu.  
**Nguồn tham chiếu:**
- Báo cáo kiểm toán Langfuse qua nhiều lượt chạy thực tế: `audit-trace-probe-01`, `run-audit-hyp-01`, `run-audit-hyp-03`, `run-audit-hyp-04`.
- Đặc tả kỹ thuật: `docs/specs/worldquant-brain-llm-driven-hypothesis-and-falsifiable-contract.md`.
- Quy chuẩn tài liệu kiến trúc: `docs/dev_rules/AI_DOCUMENT_RULES.md`.  
**Assumption:**
- Proxy LLM cục bộ (`gemini-3.8-flash-high` qua port 8317) hỗ trợ tốt định dạng JSON schema cho structured outputs.
- Nghiên cứu định lượng đòi hỏi giả thuyết phải có cơ chế kinh tế rõ ràng và tiêu chí bác bỏ (falsification) trước khi tiến hành tối ưu hóa tham số hoặc tìm kiếm công thức.  
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Agent 3 (Langfuse Audit & Observability Specialist)  
**Change log:** 2026-09-07 — Ban hành quyết định kiến trúc chuyển đổi cơ chế sinh giả thuyết và hợp đồng bác bỏ.

---

## 1. Bối cảnh & Vấn đề Thực tế (Evidence-Based Problem)

Qua đợt kiểm toán hệ thống trên hàng loạt chu trình thực tế kết nối với giao diện giám sát Langfuse, chúng tôi phát hiện một nghịch lý kiến trúc cốt lõi:

1. **Nghịch lý Dữ liệu Nghiên cứu**:
   - Tầng thu thập (`research_agent`) hoạt động xuất sắc: Kết nối và cào dữ liệu thực 100% từ arXiv (3 bài báo mới nhất tháng 9/2026), FRED (chuỗi vĩ mô `T10Y2Y`), và SEC EDGAR (báo cáo tài chính Microsoft).
   - Tuy nhiên, toàn bộ kho tàng tri thức học thuật này **bị vứt bỏ hoàn toàn** tại bước thiết lập giả thuyết.
2. **Hardcoded Template String & Static Hash ID**:
   - Tại `service.py` (dòng 520–526), giả thuyết ban đầu được tạo bằng câu lệnh format chuỗi cơ bản:
     `f"Find a bounded cross-sectional signal exploiting {template['title'].lower()} without look-ahead."`
   - Đối với theme `QUALITY_PROFITABILITY` (mặc định tại iteration-1), chuỗi luôn là:
     *"Find a bounded cross-sectional signal exploiting high-quality capital efficiency & profitability spread without look-ahead."*
   - Tại `autonomous.py` (dòng 406–407), định danh giả thuyết được băm trực tiếp từ chuỗi tĩnh này, dẫn đến việc ID luôn bị cố định là **`hyp-dd5f88dff921`** trên tất cả các lượt chạy.
   - LLM hoàn toàn **không bao giờ được triệu triệu hồi** để đọc bài báo và sinh giả thuyết.
3. **Kẹt trạng thái `EXPLORATION_ONLY`**:
   - `service.py` không truyền đối tượng `contract` vào `build_packet`, khiến `falsification_criteria` luôn là mảng rỗng `[]`.
   - Thuộc tính `has_falsifiable_contract` luôn trả về `False`, khiến `hypothesis_agent` khóa cứng trạng thái giả thuyết ở mức `EXPLORATION_ONLY` thay vì `ACTIVE`.

---

## 2. Các Phương án Cân nhắc & Đánh đổi (Tradeoffs)

### Phương án A: Giữ nguyên Template Tĩnh, Chỉ Bổ sung Falsification Criteria Bằng Template
- *Ưu điểm*: Cực kỳ nhanh, không tốn thêm token LLM, thời gian xử lý microsecond.
- *Nhược điểm*: Mất đi bản chất của một hệ thống AI Autonomous Research. Dù cào bao nhiêu bài báo học thuật mới thì giả thuyết muôn đời vẫn chỉ là một câu mẫu tĩnh, không thể sinh ra các ý tưởng alpha đột phá ngoài danh mục định sẵn.

### Phương án B: Tích hợp LLM để Sinh Giả thuyết Động & Tự động Tạo Hợp đồng Bác bỏ (CHỌN)
- *Ưu điểm*:
  - Khai thác trọn vẹn giá trị của các bài báo arXiv và dữ liệu vĩ mô vừa thu thập.
  - LLM phân tích cơ chế kinh tế thật sự của bài báo để đề xuất phát biểu giả thuyết độc bản, sâu sắc và chuyên nghiệp.
  - Tự động sinh từ 2–4 tiêu chí định lượng bác bỏ cụ thể ($Sharpe < 1.25$, $Turnover > 0.70$, v.v.), thỏa mãn triết lý phản nghiệm (falsificationism) của Karl Popper trong nghiên cứu khoa học.
  - Nâng cấp trạng thái giả thuyết lên `ACTIVE` hợp thức và truyền cảm hứng định hướng cho `planner_agent` và `expression_agent`.
- *Nhược điểm*:
  - Tốn thêm 1 lần gọi LLM (khoảng 800–1200 prompt tokens và 250 completion tokens), tăng độ trễ thêm khoảng 2–4 giây cho bước `hypothesis_agent`.
  - Cần kiểm soát schema đầu ra bằng Pydantic để đảm bảo tính ổn định.

---

## 3. Quyết định Kiến trúc Chốt (Architectural Decisions)

1. **Xóa bỏ Ghép Chuỗi Tĩnh tại `service.py` và `autonomous.py`**:
   - Chấm dứt việc dùng `THEME_TEMPLATES['title']` làm câu phát biểu giả thuyết mặc định.
   - Chấm dứt việc băm SHA-256 từ chuỗi cố định để sinh ID `hyp-dd5f88dff921`.
2. **Thiết lập Bước LLM Hypothesis Formulation tại `hypothesis_agent`**:
   - Xây dựng prompt chuyên dụng: Đưa toàn bộ ngữ cảnh bài báo arXiv (Tiêu đề, Tóm tắt, Cơ chế trích xuất) cùng dữ liệu FRED vào prompt.
   - Yêu cầu LLM trả về đối tượng có cấu trúc `HypothesisFormulation` bao gồm: `title`, `statement`, `rationale`, `target_proxies`, `expected_direction`, `holding_horizon_days`, và `falsification_criteria`.
3. **Tự động Ràng buộc Hợp đồng Bác bỏ (`HypothesisContract`)**:
   - Khi nhận `falsification_criteria` hợp lệ từ LLM, tự động thiết lập thuộc tính `has_falsifiable_contract = True`.
   - Trạng thái của giả thuyết được xác lập là **`HypothesisStatus.ACTIVE`**, giải phóng hệ thống khỏi cái bẫy `EXPLORATION_ONLY`.
4. **Chuẩn hóa Handoff Sang Bước Sinh Alpha**:
   - Chuyển tiếp `target_proxies` và `rationale` của giả thuyết vào prompt của `expression_agent` để định hướng mô hình sinh biểu thức FASTEXPR gắn liền với giả thuyết vừa thiết lập.

---

## 4. Tác động Kiến trúc & Hệ quả (Consequences)

- **Tích cực**:
  - Chuỗi nghiên cứu đạt tính khép kín và liên tục: Bài báo khoa học $	o$ Giả thuyết kinh tế $	o$ Tiêu chí bác bỏ $	o$ Kế hoạch thử nghiệm $	o$ Biểu thức FASTEXPR.
  - Quan sát trên Langfuse phản ánh đúng tiến trình suy luận: Có span generation cho `hypothesis_agent` với token usage và latency rõ ràng, trạng thái hiển thị chuẩn `ACTIVE`.
  - Tăng đột biến tính đa dạng (Diversity) của các biểu thức alpha được sinh ra, giảm thiểu triệt để tình trạng trùng lặp (Deduplication) ngay từ đầu nguồn.
- **Đánh đổi**:
  - Tăng nhẹ ngân sách token cho một chu trình (thêm khoảng 1,500 tokens cho bước giả thuyết). Đây là mức đầu tư hoàn toàn xứng đáng cho một hệ sinh thái nghiên cứu định lượng tự động.

---

## 5. Kế hoạch Kiểm chứng & Điều kiện Dừng

- **Tiêu chí Kiểm chứng Thực tế (Live Verification)**:
  - Chạy chu trình thực tế `uv run python main.py run --run-id verify-llm-hypothesis-01`.
  - Kiểm tra trên Langfuse REST API:
    * Xuất hiện generation `llm:HypothesisFormulation` dưới `hypothesis_agent`.
    * `statement` phản ánh đúng nội dung bài báo arXiv mới cào về.
    * `hypothesis_status: "ACTIVE"`.
    * `hypothesis_id != "hyp-dd5f88dff921"`.
- **Điều kiện Dừng & Rollback (Stop/Rollback Condition)**:
  - Nếu mô hình LLM proxy gặp sự cố không thể phân giải JSON schema của `HypothesisFormulation`, cơ chế fallback sẽ kích hoạt để sử dụng `extract_economic_hypothesis` heuristic từ bài báo thay vì làm treo luồng.
