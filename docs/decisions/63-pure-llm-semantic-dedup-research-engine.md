# Quyết định Kiến trúc 63: Động Cơ Nghiên Cứu Định Lượng Thuần LLM và Vòng Lặp Khử Trùng Lặp Ngữ Nghĩa

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-21  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Thiết kế động cơ nghiên cứu định lượng tự động thuần LLM (Pure-LLM Quantitative Research Engine) thay thế cho luồng cào bài báo ngoài (web scraping), kết hợp vòng lặp kiểm tra tương đồng ngữ nghĩa đa tầng (Dual-Band Semantic Deduplication Loop) trên Vector/DB Memory và cơ chế phản hồi trực giao (Orthogonal Negative Prompting).  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/decisions/README.md`
- `src/brain_research/domain/memory.py`
- `src/brain_research/adapters/vector_store.py`
**Phạm vi tác động:**
- `src/brain_research/agents/research_agent.py`
- `src/brain_research/application/thematic_research.py`
- `src/brain_research/application/research.py`
- `src/brain_research/domain/research.py`
- `src/brain_research/domain/memory.py`
- `src/brain_research/graph/nodes/research_nodes.py`
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `tests/unit/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

1. **Điểm yếu của luồng cào bài báo ngoài (arXiv/RSS Feeds):**
   - Phụ thuộc vào mạng Internet và API bên thứ ba, thường xuyên dính lỗi `HTTP 406 Not Acceptable`, lỗi mạng `ConnectError`, `RateLimit 429` hoặc vi phạm chính sách allowlist mạng riêng.
   - Khi tất cả nguồn fetch lỗi, luồng nghiên cứu bị dừng đột ngột với trạng thái `BLOCKED` (như đã ghi nhận ở Trace `run-gemini-03`).
   - Tốc độ chậm: Mỗi lần fetch và parse mất 30–60 giây.
   - Giới hạn sáng tạo: Phụ thuộc vào các bài báo xuất hiện ở offset tìm kiếm cố định.

2. **Cơ hội khai phá từ Frontier LLM:**
   - Các mô hình Foundation LLM hiện đại (Gemini 3.7, Claude 3.5, GPT-4o) sở hữu tri thức sâu rộng về toàn bộ lý thuyết tài chính định lượng, kinh tế lượng tài chính (Econometrics), các dị biệt thị trường (Market Anomalies), cấu trúc vi mô (Market Microstructure), hành vi nhà đầu tư và phái sinh.
   - LLM có khả năng tổng hợp các cơ chế kinh tế độc đáo và sinh dữ liệu có cấu trúc JSON tức thì (3–5 giây).

3. **Thách thức cốt lõi:**
   - Nếu để LLM tự do sinh ý tưởng nghiên cứu qua các chu kỳ lặp mà không có cơ chế kiểm soát, LLM dễ bị hội tụ về các ý tưởng quen thuộc (PEAD, Volume Reversal, Volatility Breakout).
   - Do đó, bắt buộc phải có **Vòng lặp kiểm tra tương đồng ngữ nghĩa (Semantic Deduplication Loop)** với cơ sở dữ liệu nghiên cứu quá khứ.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Luồng Hoạt Động Cốt Lõi (5-Step Pure-LLM Research Flow)
1. **LLM Synthesis Prompt:** Gửi prompt yêu cầu LLM đề xuất một luận điểm nghiên cứu bất thường thị trường (Market Anomaly Thesis) với đầy đủ cơ chế kinh tế, hướng kỳ vọng, chân trời nắm giữ và danh sách mô tả trường dữ liệu mục tiêu.
2. **Dual-Band Semantic Similarity Verification:**
   - *Dense Vector Cosine Similarity:* Trích xuất embedding vector của luận điểm và tính độ tương đồng cosin với toàn bộ các nghiên cứu đã lưu trong Database / `ResearchMemory`.
   - *Sparse Lexical Match:* So khớp từ khóa nhân tố và tên bất thường thị trường để tránh việc LLM chỉ "paraphrase" lại ý tưởng cũ.
3. **Orthogonal Negative Prompting Loop:**
   - Nếu độ tương đồng $S_{max} > S_{threshold}$ (ngưỡng 0.78): Gửi phản hồi định lượng (chứa tóm tắt 2–3 ý tưởng bị trùng) kèm chỉ thị trực giao (Orthogonal Constraint) yêu cầu LLM chuyển hướng sang cơ chế kinh tế hoàn toàn khác.
   - Cho phép lặp tối đa 3–5 lần trước khi chuyển Factor Theme.
4. **Catalog-Aware Field Mapping:** Khi ý tưởng đạt chuẩn Unique, hệ thống dùng Vector/BM25 Retriever để ánh xạ mô tả trường dữ liệu sang các trường thực tế trong WorldQuant Catalog (4,367 fields).
5. **ResearchPacket Assembly & Memory Indexing:** Đóng gói thành `ResearchPacket` hợp lệ với provenance `SYNTHETIC_LLM_DEDUPLICATED`, lập chỉ mục vào Database và đẩy vào downstream LangGraph.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Tăng độ tin cậy của pipeline lên 100% (không bao giờ sập vì lỗi mạng ngoài).
  - Giảm độ trễ bước Research từ ~45s xuống ~4s.
  - Tự động mở rộng không gian tìm kiếm alpha sang các chiều nhân tố mới lạ (options implied volatility skew, analyst dispersion, supply chain lead-lag, inventory friction, v.v.).
- **Rủi ro & Giảm thiểu:**
  - *Rủi ro sinh trường dữ liệu ảo (Hallucination):* Được chặn đứng bởi bước Catalog-Aware Field Mapping và `ExpressionFeasibilityGate`.
  - *Rủi ro vòng lặp vô tận (Infinite Loop):* Giới hạn tối đa 5 lượt lặp, tự động fallback sang Theme mới nếu không đạt ngưỡng unique.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. Sinh thành công `ResearchPacket` chuẩn JSON từ LLM độc lập mà không cần bất kỳ kết nối web/arXiv nào.
2. Bộ so khớp `SemanticMemoryIndex` phát hiện chính xác các ý tưởng trùng lặp với $S > 0.78$ và kích hoạt vòng lặp phản hồi trực giao.
3. Luồng LangGraph chạy thông suốt từ `research_agent` -> `hypothesis_agent` -> `expression_agent` -> `browser_simulate`.
4. Toàn bộ unit tests pass 100%, tuân thủ nghiêm ngặt `LLM_PROMPT_RULES.md`.
