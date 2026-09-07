# Quyết định Kiến trúc: Chuyển dịch từ Paper Formula Scraping sang Economic Hypothesis & Mechanism Ingestion

- **Trạng thái**: APPROVED
- **Ngày quyết định**: 2026-09-07
- **Người đề xuất**: Agent 1 (Audit & Probe Lead)
- **Khu vực tác động**:
  - `src/brain_research/config.py`
  - `src/brain_research/domain/models.py`
  - `src/brain_research/domain/research.py`
  - `src/brain_research/application/research.py`
  - `src/brain_research/application/thematic_research.py`
  - `src/brain_research/application/context_compiler.py`
  - `src/brain_research/agents/research_agent.py`
- **Tài liệu tham chiếu**:
  - `docs/specs/worldquant-brain-lean-research-and-hypothesis-pipeline.md`
  - `docs/plans/worldquant-brain-lean-research-and-hypothesis-pipeline.md`
  - `docs/decisions/README.md`

---

## 1. Ngữ cảnh & Động lực (Context & Problem Statement)

Trong kiến trúc ban đầu của hệ thống WorldQuant BRAIN Alpha Research:
- Hệ thống cố gắng cào dữ liệu từ nhiều nguồn học thuật và trang tin (arXiv, SSRN, NBER, SEC, FRED, World Bank, OECD, Quantpedia).
- Tầng Research được thiết kế với tham vọng bóc tách các "công thức toán học" (`formula_patterns`) trực tiếp từ bài báo khoa học thông qua regex tìm các tiền tố toán tử của BRAIN như `ts_`, `group_`, `rank`.
- Tại tầng nạp dữ liệu, hệ thống tải dữ liệu thô và giải mã UTF-8 tùy tiện đối với mọi loại nội dung phản hồi, đồng thời áp đặt giới hạn timeout cứng ngắc `min(3.0, ...)`.

### Kết quả Kiểm chứng Thực tế (Audit & Probe Facts):
1. **Bất khả thi trong việc cào công thức toán học từ Paper:**
   - Các bài báo học thuật tài chính định lượng (Quantitative Finance) sử dụng ký hiệu giải tích liên tục (ví dụ: $r_{i,t} - \beta F_t$, phân vị decile sorting, ma trận hiệp phương sai, mô hình GARCH), hoàn toàn không sử dụng ngôn ngữ DSL rời rạc vector hóa của WorldQuant BRAIN (FASTEXPR).
   - Không một tác giả học thuật nào viết hàm FastExpr như `ts_decay_linear` hay `group_rank` vào trong abstract bài báo. Kết quả probe thực tế trên toàn bộ 7 `FactorTheme` cho thấy `formula_patterns` trích xuất từ arXiv 100% luôn là **RỖNG (`[]`)**.
   - Khi gặp file nhị phân PDF, hệ thống giải mã nhị phân thành UTF-8 lỗi, trích xuất ra **hàng chục chuỗi byte rác** (vd: `i(D\\x7f\\\\RvP$-0)`) nhồi vào prompt của LLM.
2. **Nghẽn mạng do Timeout ngặt nghèo (3.0s):**
   - Phép đo thực tế cho thấy arXiv API cần 2.5s - 4.0s để phản hồi. Việc ép timeout tối đa 3.0s khiến các truy vấn thường xuyên bị hủy ngang với lỗi `Read operation timed out`.
3. **Các nguồn học thuật bên ngoài là Placeholder không khả thi:**
   - SSRN áp dụng Cloudflare/WAF chặn 403 Forbidden mọi HTTP request.
   - NBER, World Bank, OECD chỉ trả về mã HTML trang chủ giao diện.
   - SEC EDGAR chỉ hardcode 2 công ty Apple và Microsoft với duy nhất 1 số liệu doanh thu.
4. **Mất sạch nội dung khoa học khi vào LLM Prompt:**
   - Hàm `compress_research_evidence` cắt cứng văn bản thực nghiệm ở mức 300-350 ký tự. Kết quả là tiêu đề bài báo bị đứt đoạn giữa chừng, nội dung tóm tắt nghiên cứu bị xóa sạch, thậm chí trong chế độ mặc định, LLM nhận được... văn bản hướng dẫn tìm kiếm và bản quyền của website arXiv.

---

## 2. Các Phương án Cân nhắc (Trade-offs & Options)

### Phương án A: Giữ nguyên mục tiêu cào công thức từ Paper, bổ sung Full PDF Ingestion + OCR / LaTeX Transpiler
- **Mô tả**: Tích hợp các thư viện đọc PDF (`pypdf`, `pdfplumber`), mô hình OCR hoặc vision parser để đọc toàn bộ bài báo, trích xuất công thức toán học LaTeX, sau đó xây dựng bộ chuyển đổi (transpiler) từ LaTeX sang FASTEXPR.
- **Ưu điểm**: Tiếp tục hướng đi trích xuất công thức chi tiết từ tài liệu.
- **Nhược điểm & Đánh đổi**:
  - **Cực kỳ cồng kềnh và chi phí tính toán khổng lồ**: Tải hàng nghìn file PDF kích thước 2-10MB, tiêu tốn CPU/RAM và chi phí LLM vision.
  - **Vực thẳm ngữ nghĩa (Semantic & Schema Gap)**: Công thức trong paper sử dụng các biến dữ liệu hàn lâm (CRSP/Compustat) không khớp với tên gọi, thuộc tính và bảng mã của 4,367 trường dữ liệu trong catalog WorldQuant BRAIN.
  - **Alpha đã cạn kiệt (Crowded / Decayed Alpha)**: Các công thức toán tường minh đã xuất bản công khai đều đã bị các quỹ định lượng khai thác triệt để. Sao chép nguyên xi công thức thường dẫn đến kết quả simulation thất bại (Sharpe âm hoặc tương quan quá cao).

### Phương án B (CHỌN): Mô hình Tinh gọn (Lean Research) — Trích xuất Giả thuyết & Cơ chế Kinh tế (Economic Hypothesis & Mechanism Ingestion)
- **Mô tả**: Từ bỏ hoàn toàn việc cào PDF và bóc tách công thức FASTEXPR từ paper. Chỉ sử dụng API siêu dữ liệu nhẹ (arXiv Atom API qua HTTPS và FRED CSV). Trích xuất 4 thành phần kinh tế cốt lõi: Anomaly Name, Economic Mechanism, Expected Direction, và Horizon. Chuyển giao cơ chế kinh tế cho LLM và Semantic Catalog Retrieval để LLM tự do sáng tạo công thức FASTEXPR trên 4,367 trường dữ liệu thực tế của BRAIN.
- **Ưu điểm**:
  - **Tối ưu tốc độ & Độ tin cậy**: Không tải PDF, chỉ gọi API có cấu trúc (<10KB). Thời gian phản hồi nhanh, tỷ lệ thành công cao.
  - **Không rác nhị phân**: Loại bỏ 100% rác giải mã PDF và regex sai lệch.
  - **Tận dụng tối đa sức mạnh của LLM**: LLM hiểu bản chất kinh tế (Cơ chế hoạt động tại sao cổ phiếu tăng/giảm) và kết hợp với catalog trường dữ liệu thực của BRAIN để sinh ra các biểu thức alpha mới mẻ, đa dạng, không bị gò bó hay lỗi undefined field.
- **Nhược điểm & Đánh đổi**:
  - Cần nâng cấp prompt của Alpha Agent để LLM nhận diện tốt các trường giả thuyết kinh tế có cấu trúc.

---

## 3. Quyết định Kiến trúc Chốt (Architectural Decision)

Hệ thống WorldQuant BRAIN chính thức phê duyệt và áp dụng kiến trúc **Lean Research & Economic Hypothesis Pipeline**:

1. **Bãi bỏ Paper Formula Scraping:**
   - Xóa bỏ logic giải mã UTF-8 từ file nhị phân PDF và từ chối tải file có định dạng `application/pdf`.
   - Xóa bỏ regex tìm kiếm tiền tố hàm WorldQuant (`ts_`, `group_`) trên abstract bài báo khoa học. Trường `formula_patterns` được đưa về mặc định rỗng (`[]`).
2. **Thu thập Giả thuyết Kinh tế Tinh gọn (Lean Hypothesis Ingestion):**
   - Tập trung vào 2 nguồn dữ liệu có cấu trúc ổn định cao:
     - **arXiv Atom API (HTTPS trực tiếp):** Trích xuất tiêu đề, tóm tắt nghiên cứu và phân loại dị thường giá.
     - **FRED Macro Series:** Trích xuất chỉ số vĩ mô và chế độ thị trường.
   - Loại bỏ các nguồn placeholder không hiệu quả (SSRN, NBER, SEC hardcode 2 mã).
3. **Chuẩn hóa Hợp đồng Giả thuyết Bàn giao (`ResearchHypothesisPayload`):**
   - Đóng gói 4 thành phần định lượng kinh tế:
     - `anomaly_name`: Tên dị thường / chủ đề.
     - `economic_mechanism`: Cơ chế kinh tế chi tiết giải thích biến động giá.
     - `expected_direction`: Chiều tác động kỳ vọng (`POSITIVE`, `NEGATIVE`).
     - `horizon`: Khung thời gian nắm giữ phù hợp.
4. **Sửa đổi Nút thắt Mạng & Cấu hình:**
   - Gỡ bỏ giới hạn `min(3.0, ...)`, sử dụng giá trị cấu hình thực tế `source_timeout_seconds = 15.0` (hoặc 30.0).
   - Đồng bộ hóa `RESEARCH_ALLOWED_HOSTS` giữa `src/brain_research/config.py` và file `.env`.
5. **Nâng cấp Context Compiler:**
   - Tái cấu trúc hàm `compress_research_evidence` để truyền tải đầy đủ 4 thành phần kinh tế vào prompt của LLM, loại bỏ hiện tượng cắt cụt tiêu đề hay rác giao diện web.

---

## 4. Tác động Kiến trúc & Hệ quả (Consequences)

### Tác động Tích cực (Positive Impacts):
- **Triệt tiêu 100% rác nhị phân và lỗi decode:** Prompt LLM luôn sạch sẽ, đạt chuẩn và tập trung vào nghiệp vụ định lượng.
- **Độ ổn định hệ thống tăng vọt:** Xóa bỏ tình trạng request arXiv bị ngắt kết nối do timeout 3.0s; loại bỏ các nguồn chết (SSRN 403).
- **Chất lượng biểu thức Alpha tăng cao:** LLM được cung cấp cơ chế kinh tế rõ ràng (WHY), giúp sinh ra các biểu thức FASTEXPR có căn cứ kinh tế vững chắc (economic rationale), tránh hiện tượng thử sai mù quáng (data mining).
- **Tiết kiệm tài nguyên:** Giảm thiểu băng thông mạng, không lưu trữ artifact PDF nặng hàng megabyte vào ổ đĩa.

### Tác động Cần quản lý (Managed Trade-offs):
- Phải cập nhật các unit test liên quan đến `_extract_formula_patterns` và `extract_thematic_evidence` để phù hợp với contract mới.
- Cần đảm bảo các prompt template trong `generation.py` hiểu rõ cấu trúc `STRUCTURED RESEARCH INSIGHT` mới.

---

## 5. Kế hoạch Kiểm chứng & Kịch bản Rollback (Verification & Rollback)

### Kiểm chứng (Verification):
1. **Kiểm tra Mạng:** Chạy probe gọi arXiv API với timeout mới 15.0s, xác nhận phản hồi HTTP 200 ổn định và trích xuất đầy đủ 4 trường kinh tế.
2. **Kiểm tra File PDF:** Thử nghiệm nạp URL `.pdf`, xác nhận hệ thống từ chối an toàn bằng exception có kiểm soát, không phát sinh pattern rác.
3. **Kiểm tra Context Compiler:** Xác nhận chuỗi prompt sinh ra chứa đầy đủ `Market Anomaly`, `Economic Mechanism`, `Direction`, `Horizon`, không còn hiện tượng cắt cụt chữ.
4. **Toàn bộ Test Suite:** Đạt 100% test pass (`pytest tests/unit -m "not slow"`).

### Kịch bản Rollback:
- Do đây là tái cấu trúc nội bộ trong tầng Research và Context Compiler không thay đổi giao diện ngoài của `ResearchPacket`, nếu phát sinh lỗi không tương thích, có thể rollback các commit liên quan và khôi phục các hàm parser cũ mà không làm gián đoạn cơ sở dữ liệu hay LangGraph checkpointer.
