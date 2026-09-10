# Thiết kế Kỹ thuật: Kích hoạt Persistent Research Cache, Rút ngắn Timeout Crawler & Đồng bộ Hóa Theme State

- **Trạng thái:** PROPOSED
- **Ngày cập nhật:** 2026-09-10
- **Mục tiêu:** Khắc phục triệt để độ trễ kéo dài (82s) khi arXiv API bị nghẽn mạng, kích hoạt SQLite Cache mặc định để tái sử dụng kết quả cào học thuật và đồng bộ hóa 100% trạng thái Theme (`FactorTheme`) xuyên suốt từ Research Ingestion tới Prompt Context Compiler.
- **Tài liệu tham chiếu:**
  - `docs/dev_rules/AI_DOCUMENT_RULES.md`
  - `docs/dev_rules/LLM_PROMPT_RULES.md`
  - `docs/dev_rules/CLAUDE.md`
  - `docs/specs/spec-research-ingestion-crawler-and-sec-upgrade.md`
  - Trace kiểm toán: `63517010c5fdda303229b9b117f5af7e`
  - `src/brain_research/application/research.py`
  - `src/brain_research/application/thematic_research.py`
  - `src/brain_research/config.py`
- **Giả định (Assumptions):**
  - Môi trường chạy cho phép đọc/ghi cache tại đường dẫn mặc định `.local/artifacts/research_cache.sqlite`.
  - Các truy vấn arXiv định kỳ có thể được lưu trữ với TTL 24 giờ mà không lo ngại bài báo bị thay đổi nội dung.
  - Mỗi request gọi tới arXiv API nếu không phản hồi trong 8.0 giây cần được retry tối đa 3 lần với backoff ngắn (0.5s -> 1.0s -> 2.0s) để tổng thời gian chờ tối đa không vượt quá 25 giây.
- **Câu hỏi mở (Open Questions):**
  - Không có.
- **Tác giả / Subagent:** Subagent 2 (Research Engine Audit & Ingestion Architecture Specialist)
- **Lịch sử thay đổi (Changelog):**
  - 2026-09-10: Khởi tạo tài liệu đặc tả kỹ thuật kích hoạt Persistent Cache, tối ưu Timeout Crawler và đồng bộ hóa Theme State.

---

## 1. Bằng chứng Thực tế (Verified Facts từ Trace `63517010c5fdda303229b9b117f5af7e`)

1. **Độ trễ Timeout khi Cold-Start (Fact 1):**
   - Tại Iteration 1 (Span `64d90387637dee53`), nguồn arXiv bị timeout do phía máy chủ arXiv phản hồi chậm, dẫn đến quá trình fetch bị treo tới **82.1 giây** trước khi trả về `null`.
2. **Hiệu quả của Phân loại `EvidenceQuality.DEGRADED` (Fact 2):**
   - Sau khi rớt nguồn arXiv tại Iteration 1, gói nghiên cứu `ResearchPacket` đã được phân loại chuẩn xác là `DEGRADED` kèm thông báo lỗi cụ thể (không còn bị nâng hạng sai thành `AUTHORITATIVE` như trước).
3. **Thành công của Mở rộng Truy vấn Kế toán Chéo (Fact 3):**
   - Ở Iterations 2, 3 và 4, các truy vấn arXiv mở rộng (`accruals anomaly`, `operating leverage`, `free cash flow`, `volatility/skewness`) đều fetch thành công và phân loại đúng `CITED`.
4. **Bất đồng bộ Ngữ cảnh Theme trong Prompt (Fact 4):**
   - Dù gói nghiên cứu tại Iteration 3 phân tích về biến động/đa quy mô (`q-fin.RM`), User Prompt trong một số bước trung gian vẫn còn giữ nguyên scaffold `ANALYST_CONSENSUS` do thiếu cơ chế đồng bộ cứng `theme` từ `ResearchPacket` vào `context_compiler` và `HypothesisAgent`.

---

## 2. Phân định Facts, Assumptions, Proposals, Decisions

- **Verified Facts:**
  - Cờ `research_cache_enabled` trong `Settings` đang mặc định là `False`, khiến mỗi lượt chạy cold-start đều phải gửi HTTP request trực tiếp ra ngoài internet.
  - `source_timeout_seconds` mặc định đang là 30.0s, khi gặp lỗi kết nối với 3 lần retry có thể kéo dài hơn 80 giây.
- **Assumptions:**
  - Bật persistent cache mặc định giúp giảm 95%+ thời gian fetch cho các query lặp lại giữa các lần chạy autonomous loop.
  - Cắt timeout mỗi lần fetch xuống 8.0s giúp fail-fast trong vòng 20s khi mạng bị nghẽn hoàn toàn.
- **Proposals:**
  - Chuyển `research_cache_enabled` thành `True` mặc định.
  - Cấu hình timeout riêng cho academic crawler: 8.0s mỗi attempt, backoff 0.5s (tối đa 3 attempts = 24s + 1.5s = ~25.5s trần tuyệt đối).
  - Bổ sung trường `theme: FactorTheme | None` vào `ResearchPacket` và đảm bảo `HypothesisAgent` luôn trích xuất theme trực tiếp từ `ResearchPacket` thay vì fallback về default.
- **Decisions:**
  - Tiến hành cập nhật đồng bộ `config.py`, `research.py`, `thematic_research.py` và `research_agent.py`.

---

## 3. Phạm vi (Scope)

### Trong phạm vi (In-Scope):
1. **Bật Persistent SQLite Cache mặc định**:
   - `Settings.research_cache_enabled = True`.
   - Tự động tạo thư mục và database `.local/artifacts/research_cache.sqlite` khi khởi chạy `SourceCollector`.
2. **Tối ưu Timeout & Retry Backoff**:
   - Cập nhật `source_timeout_seconds` mặc định thành 8.0s (hoặc cấu hình được).
   - Thiết lập backoff factor là 0.5s (0.5s -> 1.0s -> 2.0s) cho 3 lần retry.
3. **Đồng bộ hóa Triệt để Theme State**:
   - Lưu trữ `theme` trong `ResearchPacket`.
   - Đảm bảo khi sinh prompt cho giả thuyết, theme, rationale và target categories luôn đồng nhất 100% với chủ đề của bài báo/gói nghiên cứu.

### Ngoài phạm vi (Out-of-Scope):
- Không sửa đổi grammar toán tử FASTEXPR hay cơ chế AST static validation.

---

## 4. Tiêu chí Nghiệm thu (Acceptance Criteria)

1. **AC-1 (Default Cache Enabled)**: Khởi tạo `SourceCollector` không truyền tham số `enable_cache` thì cache vẫn được kích hoạt mặc định (`enable_cache == True`).
2. **AC-2 (Fast Timeout / Fail-fast)**: Khi endpoint bên ngoài bị treo không phản hồi, tổng thời gian fetch và retry của `SourceCollector` dừng lại an toàn trong vòng dưới 30 giây (khoảng 24–26s thay vì 82s).
3. **AC-3 (Theme Propagation)**: `ResearchPacket` chứa trường `theme` phản ánh chính xác `FactorTheme` đã chọn; `HypothesisAgent` và `context_compiler` nhận đúng theme này.
4. **AC-4 (Test Suite Pass 100%)**: Toàn bộ unit test và acceptance test pass 100%, `ruff check` và `mypy` sạch hoàn toàn.

---

## 5. Rủi ro & Kế hoạch Rollback

- **Rủi ro:** Khi SQLite cache bị khóa (file lock) do nhiều tiến trình truy cập đồng thời.
- **Biện pháp:** `SourceCollector` thiết lập `sqlite3.connect(..., timeout=10.0)` và bắt ngoại lệ `sqlite3.Error` để fallback sang direct fetch an toàn mà không làm sập tiến trình.
- **Kế hoạch Rollback:** Đặt biến môi trường `RESEARCH_CACHE_ENABLED=false` nếu phát sinh sự cố I/O.
