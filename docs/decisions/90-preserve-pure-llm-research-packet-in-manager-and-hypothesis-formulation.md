# Quyết định Kiến trúc 90: Bảo toàn Gói Nghiên cứu Thuần LLM trong Cấp phát Quản lý và Khôi phục Luồng Sinh Giả thuyết Đa Tác tử

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-23  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Khắc phục triệt để hiện tượng đứt gãy ngữ nghĩa và ghi đè mâu thuẫn giữa `research_agent`, `research_manager` và `hypothesis_agent`: bảo toàn gói nghiên cứu thuần LLM (`SYNTHETIC_LLM_DEDUPLICATED`), tích hợp thông tin đề tài của gói nghiên cứu vào cấp phát của `ResearchManager.allocate()`, và khôi phục lệnh gọi LLM sinh giả thuyết định lượng `ResearchHypothesisBatch` trong `hypothesis_agent`.  
**Nguồn tham chiếu:**
- `docs/decisions/63-pure-llm-semantic-dedup-research-engine.md`
- `docs/decisions/31-llm-driven-hypothesis-and-falsifiable-contract.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `src/brain_research/graph/nodes/research_nodes.py`
- `src/brain_research/application/manager.py`
**Phạm vi tác động:**
- `src/brain_research/application/manager.py`
- `src/brain_research/graph/nodes/research_nodes.py`
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `tests/unit/test_pure_llm_research_packet_preservation.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

1. **Hiện tượng quan sát được trên Trace Langfuse:**
   - Trong trace thực thi tự động (`worldquant:autonomous_run`), `research_agent` mất ~9.67s gọi `llm:LLMResearchIdea` sinh ra ý tưởng dị biệt thị trường chất lượng cao và đóng gói thành `ResearchPacket` mang chất lượng chứng cứ `SYNTHETIC_LLM_DEDUPLICATED`.
   - Ngay sau đó, `research_manager` (0.07s) và `hypothesis_agent` (chỉ mất 0.80s và **hoàn toàn không có span LLM con**) đã triệt tiêu hoàn toàn ý tưởng này.
   - Tại `planner_agent` và `expression_agent` (32.36s), prompt gửi cho `llm:GeneratedAlphaBatch` bị biến thành "Frankenstein Context": câu giả thuyết nói về Mean Reversion nhưng danh sách dẫn chứng (`claims`) lại nói về Order Flow Momentum.

2. **Nguyên nhân cốt lõi trong Codebase:**
   - `ResearchManager.allocate()` không nhận `packet: ResearchPacket | None`. Ở vòng lặp khởi tạo khi danh sách giả thuyết rỗng, nó tự động chọn một template cơ hội tĩnh từ từ điển `DYNAMIC_THEME_TEMPLATES` (ví dụ: *"Multi-Horizon Trend Exhaustion & Contrarian Reversal"*).
   - Tại `src/brain_research/graph/nodes/hypothesis_nodes.py` (dòng 1024–1134), khi thấy `allocation.action == ResearchAction.EXPLORE_NEW_HYPOTHESIS`, code di sản (từ thời cào web arXiv) tự động xây dựng `opportunity_seed_hypothesis` từ template của Manager và **ghi đè trực tiếp lên `current_packet.hypothesis` và `current_packet.mechanism`**, nhưng vẫn giữ nguyên `current_packet.claims`.
   - Biến `opportunity_seed_hypothesis` được gán giá trị khiến điều kiện `if opportunity_seed_hypothesis is None and client is not None...` ở dòng 1154 bị sai (`False`), **bỏ qua 100% bước gọi LLM sinh giả thuyết định lượng** (`complete_json(response_model=ResearchHypothesisBatch)`).
   - Cuối cùng, `hyp` bị gán cứng bằng template tĩnh (`opportunity_seed_hypothesis`), làm vô hiệu hóa toàn bộ công sức và chi phí token của `research_agent`.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Nhận Biết và Bảo Toàn `ResearchPacket` trong `ResearchManager.allocate()`
- Bổ sung tham số `packet: ResearchPacket | None = None` vào `ResearchManager.allocate()`.
- Khi cấp phát hành động `EXPLORE_NEW_HYPOTHESIS`, nếu `packet` đã tồn tại và có thông tin tiêu đề/luận điểm hoặc theme:
  - Cập nhật mục tiêu cấp phát (`alloc.objective`) phản ánh chính xác luận điểm của gói nghiên cứu: `f"Explore research opportunity in {packet.title or theme_title}"`.
  - Giữ lại thông tin gói nghiên cứu trong metadata cấp phát (`packet_id`, `packet_title`, `packet_hypothesis`).

### 2.2. Bảo Tồn Luận Điểm Nghiên Cứu và Ưu Tiên Sinh Giả Thuyết Bằng LLM trong `hypothesis_agent`
- Kiểm tra tính hợp lệ của `current_packet`: Nếu `current_packet` đã có hợp đồng phản nghiệm (`has_falsifiable_contract`) hoặc là gói nghiên cứu thuần LLM (`SYNTHETIC_LLM_DEDUPLICATED`), **tuyệt đối không ghi đè `statement`, `mechanism`, `target_categories` của `current_packet` bằng template tĩnh**.
- Khi `client is not None and hasattr(client, "complete_json")`:
  - Luôn kích hoạt khối sinh giả thuyết định lượng bằng LLM (`complete_json(response_model=ResearchHypothesisBatch)`) sử dụng `EvidenceDossier` xây dựng từ chính `current_packet`.
  - Bổ sung các giả thuyết bổ sung từ batch vào `hypothesis_queue` để phục vụ thăm dò trong các chu kỳ lặp kế tiếp.
- `opportunity_seed_hypothesis` và packet scaffolding chỉ được sử dụng làm cơ chế phòng vệ an toàn (graceful fallback) khi `client is None` (offline tests/fixtures) hoặc khi mô hình LLM từ chối/gặp lỗi.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Khôi phục tính nhất quán và liên kết đa tác tử (Multi-Agent Reasoning Continuity): Ý tưởng từ `research_agent` được dẫn truyền trực tiếp, chính xác vào `hypothesis_agent` $
ightarrow$ `planner_agent` $
ightarrow$ `expression_agent`.
  - Kích hoạt đầy đủ khả năng sáng tạo giả thuyết định lượng của LLM trong `hypothesis_agent`, mở rộng hàng đợi giả thuyết chất lượng cao vào `hypothesis_queue`.
  - Loại bỏ hoàn toàn mâu thuẫn ngữ nghĩa ("Frankenstein context") trong prompt của `expression_agent`.
- **Rủi ro & Giảm thiểu:**
  - *Rủi ro trong môi trường test offline không có LLM:* Giữ nguyên logic fallback an toàn sang `opportunity_seed_hypothesis` hoặc packet scaffolding khi `client is None` hoặc LLM call trả về `None`.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. Khi `research_agent` sinh `ResearchPacket` với tiêu đề và cơ chế kinh tế cụ thể, `hypothesis_agent` (với mock/live LLM client) phải gọi `complete_json` sinh `ResearchHypothesisBatch`.
2. Luận điểm và tiêu đề của giả thuyết sau `hypothesis_agent` phải bắt nguồn và đồng bộ với `ResearchPacket`, không bị ghi đè bởi template tĩnh của `ResearchOpportunityEngine`.
3. Khi không có LLM client (`client=None`), hệ thống fallback êm dịu, không phát sinh ngoại lệ.
4. Toàn bộ test suite liên quan (`tests/unit/test_pure_llm_research_packet_preservation.py`, `tests/unit/test_research_*.py`, `tests/unit/test_hypothesis_*.py`) pass 100%.
