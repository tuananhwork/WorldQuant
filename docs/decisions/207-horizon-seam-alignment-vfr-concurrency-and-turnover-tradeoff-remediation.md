# Quyết định Kiến trúc 207: Đồng Bộ Seam Chân Trời, Khắc Phục Khóa Qdrant và Chuẩn Hóa Đánh Đổi Fitness - Turnover

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-09  
**Tác giả / Agent:** Codex / Claude  
**Mục tiêu:** Khắc phục triệt để 5 điểm gãy logic luồng từ trace audit `061df04f3237161328c4ea1c075296a7`, tháo gỡ rào cản ngăn alpha Sharpe 1.64 - 1.95 đạt Fitness >= 1.00:
1. **Horizon Seam Alignment:** Đồng bộ chân trời giữa ResearchIdea (20 ngày), Hypothesis (15-25 ngày) và Generator lookbacks, loại bỏ bẫy co chân trời xuống 5 ngày gây turnover 50%.
2. **Cartographer Schema Strictness & Fallback Sanitation:** Ép `min_length=1` trên `final_selected_fields` và `mapped_concepts`, trích xuất tự động trường từ `reasoning_summary` khi LLM chỉ viết text; khử bẫy exact match từ vựng gây map sai `equity` và `stock_options`.
3. **Qdrant Concurrency Resilience:** Thiết lập in-memory fallback khi thư mục `qdrant_datafield_catalog` bị khóa độc quyền bởi tiến trình khác, bảo đảm 100% vector search (VFR).
4. **Objective Fitness-Turnover Trade-Off Prompting:** Xóa bỏ lời nhắc gây hiểu nhầm *"focus on conviction not turnover"*; thay bằng chỉ dẫn đánh đổi toán học khách quan giải thích rõ mẫu số turnover > 25% triệt tiêu Fitness.
5. **Optimizer Global Turnover Compression:** Bổ sung chẩn đoán cho Optimizer khi candidate có Sharpe > 1.25 nhưng fail Fitness để chỉ đạo nén turnover chuỗi thời gian thay vì biến đổi vi mô cục bộ.  
**Nguồn tham chiếu:**
- `docs/plans/2026-10-09-fix-horizon-seam-vfr-concurrency-and-turnover-tradeoff.md`
- `docs/decisions/206-flow-datafield-mismatch-and-factor-interaction-remediation.md`
- `docs/decisions/205-llm-schema-streamlining-and-token-efficiency-remediation.md`
- `docs/dev_rules/LLM_SCHEMA_RULES.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
**Phạm vi tác động:**
- `src/brain_research/llm_contracts/hypothesis/`
- `src/brain_research/llm_contracts/cartography/`
- `src/brain_research/llm_contracts/strategist/`
- `src/brain_research/agents/data_cartographer/`
- `src/brain_research/agents/alpha/modeler.py`
- `src/brain_research/adapters/vector_store.py`
- `src/brain_research/application/optimizer.py`
- `src/brain_research/graph/nodes/hypothesis_nodes.py`

---

## 1. Bối Cảnh & Vấn Đề Thực Tế (Context & Problem Statement)

Kiểm toán trace thực tế `061df04f3237161328c4ea1c075296a7` trên Langfuse phát hiện các ứng viên đạt chỉ số tài chính xuất sắc (**Sharpe 1.64 - 1.95, PnL $3.95M - $4.20M, Drawdown 4.0% - 4.2%**), vượt qua 100% các tiêu chí sàn ngoại trừ duy nhất **`LOW_FITNESS` (0.75 - 0.78 < 1.00)**. Nguyên nhân không nằm ở bản chất alpha mà do 5 điểm gãy logic luồng và ngữ cảnh:
1. **Bẫy co chân trời 5 ngày:** Research Idea đề xuất chân trời 20 ngày, nhưng Hypothesis Agent tự ý bóp xuống 5 ngày, ép Generator dùng `ts_delta(..., 5)` trên toàn bộ các trường, khiến Turnover tự nhiên vọt lên 38% - 53%.
2. **Schema Cartographer cho phép mảng rỗng:** `final_selected_fields` không có `min_length=1`, khiến LLM để rỗng và kích hoạt fallback từ vựng sai lệch.
3. **Qdrant Local bị khóa file khi chạy loop:** Gây sập VFR và kích hoạt tìm kiếm từ khóa ghép thô, map nhầm `equity` (Vốn CSH BCTC) và ESOP.
4. **Prompt hiểu nhầm cơ chế Fitness:** Câu văn *"low turnover below 12.5% is floored, focus on conviction not turnover"* khiến LLM hiểu rằng không được hạ turnover khi turnover đang ở mức 52%, dẫn đến chỉ đạo nhân rank làm hỏng alpha.
5. **Optimizer thiếu khả năng nén turnover toàn cục:** Chỉ biến đổi vi mô cục bộ từng nhánh mà không kéo dài cửa sổ thời gian.

---

## 2. Quyết Định Kiến Trúc (Architectural Decision)

### 2.1. Đồng Bộ Seam Chân Trời (Horizon Seam Alignment)
1. `HypothesisInput` nhận `target_holding_horizon_days: int = 20` từ `ResearchPacket`.
2. Hướng dẫn trong prompt Hypothesis: Đối với tín hiệu đa nhân tố kết hợp dữ liệu BCTC và thị trường, chân trời kinh tế lượng phải từ 15 đến 30 ngày để phản ánh đúng chu kỳ tích lũy vốn và kiểm soát turnover.

### 2.2. Siết Chặt Schema Cartographer & Khử Bẫy Từ Vựng Fallback
1. `DataCartographyContract`: đặt `final_selected_fields: list[str] = Field(min_length=1, max_length=16)` và `mapped_concepts: list[DataCartographyConceptMapping] = Field(min_length=1, max_length=16)`.
2. Trong `_sanitize_and_verify_contract`: nếu `final_selected_fields` rỗng, tự động phân tích `reasoning_summary` để vớt các trường hợp lệ trước khi fallback.
3. Trong `search_fields_by_exact_terms`: loại trừ stopwords ("equity", "price", "return", "option", "volume", "day", "days") khi tính exact match nếu query dài hơn 2 từ.

### 2.3. Khắc Phục Khóa Qdrant (In-Memory Read Fallback)
1. Trong `get_vector_store_client`: khi bắt lỗi `RuntimeError` / `AlreadyLocked`, tự động khởi tạo Qdrant In-Memory (`QdrantClient(location=":memory:")`) và nạp vector từ catalog, bảo đảm 100% VFR.

### 2.4. Chuẩn Hóa Ngữ Cảnh Đánh Đổi Fitness - Turnover
1. Cung cấp phân tích đánh đổi khách quan: Khi Turnover > 20%, Fitness bị triệt tiêu mạnh bởi mẫu số turnover. Để đạt Fitness >= 1.00 khi Sharpe >= 1.25, bắt buộc phải kéo dài cửa sổ biến thiên (15-22 ngày) và áp dụng làm mượt để đưa turnover về vùng 10%-20%.
2. Cấm Strategist chỉ đạo nhân rank đối với tín hiệu liên tục.

### 2.5. Bổ Sung Chẩn Đoán Nén Turnover Toàn Cục Trong Optimizer
1. Khi ứng viên có Sharpe >= 1.25 nhưng fail Fitness do Turnover > 25%: Cung cấp chỉ thị chẩn đoán rõ ràng yêu cầu Modeler kéo dài cửa sổ lookback và áp dụng làm mượt để hạ turnover.

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

- [ ] `HypothesisInput` truyền nhận đầy đủ `target_holding_horizon_days`.
- [ ] `DataCartographyContract` siết `min_length=1` cho `final_selected_fields` và `mapped_concepts`.
- [ ] `get_vector_store_client` tự động chuyển sang In-Memory khi gặp lock file Qdrant.
- [ ] Prompt của Strategist và Modeler giải thích đúng cơ chế đánh đổi Fitness – Turnover mà không gây hiểu nhầm.
- [ ] Các unit tests mới pass 100%, linter ruff và compileall sạch sẽ.
