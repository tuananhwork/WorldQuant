# Quyết định Kiến trúc 34: Đa dạng hóa nguồn nghiên cứu và cơ chế xoay vòng bài báo arXiv

**Trạng thái:** APPROVED
**Ngày cập nhật:** 2026-09-08
**Mục tiêu:** Phê duyệt kiến trúc xoay vòng bài báo (Paper Rotation), khử trùng lặp qua Research Memory và đa dạng hóa Hypothesis Generation trong Brain Research.
**Nguồn tham chiếu:** `docs/specs/worldquant-brain-hypothesis-diversity.md`, Traces Langfuse `llm:HypothesisFormulation`.
**Assumption:** Hệ thống cần duy trì tính ổn định của schema hypothesis trong khi tối đa hóa tính độc đáo của alpha.
**Câu hỏi mở:** Không có.
**Người/agent tạo:** Architect Subagent
**Change log:** 2026-09-08 — Quyết định kiến trúc cho Paper Rotation và Hypothesis Diversity.

---

## 1. Bối cảnh & Vấn đề

Trong quá trình vận hành và kiểm tra tracing trên Langfuse, phát hiện bước sinh hypothesis liên tục sinh ra cùng một ý tưởng về *"point-in-time operating profitability vs AI sentiment"*. Nguyên nhân gốc rễ là do chuỗi cung cấp dữ liệu đầu vào tất định:
- `ThemeSelector` chọn theme cố định cho single run.
- `thematic_research` luôn query arXiv với `start=0` và lấy `papers[0]`.
- Không có cơ chế deduplication giữa các bài báo nghiên cứu đã qua sử dụng và bài báo mới.

## 2. Các phương án cân nhắc (Tradeoffs)

1. **Phương án A: Chỉ tăng Temperature của LLM**
   - *Ưu điểm:* Đơn giản, không cần sửa code nạp dữ liệu.
   - *Nhược điểm:* Không giải quyết được nguyên nhân gốc rễ là dữ liệu bài báo đầu vào vẫn là 100% bài báo #0.
2. **Phương án B: Thay thế hoàn toàn arXiv bằng Google Search / LLM Hallucination**
   - *Ưu điểm:* Đầu vào phong phú.
   - *Nhược điểm:* Mất đi tính xác thực học thuật (provenance / cited paper metadata) theo quy chuẩn nghiêm ngặt của WorldQuant Brain.
3. **Phương án C (Được chọn): Phân trang động + Xoay vòng bài báo theo Memory + Prompt Anti-Collusion**
   - *Ưu điểm:* Vừa giữ vững tính xác thực học thuật từ arXiv, vừa loại bỏ hoàn toàn sự trùng lặp bài báo và kích thích LLM tìm kiếm các góc nhìn alpha mới.

## 3. Quyết định chốt

- Triển khai phân trang động và xoay vòng bài báo trong `ThematicResearchIngestor`.
- Tích hợp bộ lọc bài báo đã xem qua `ResearchMemory`.
- Đưa các hypothesis đã sinh trước đó vào prompt của `_hypothesis_agent` để ép LLM sinh giả thuyết trực giao (orthogonal).
