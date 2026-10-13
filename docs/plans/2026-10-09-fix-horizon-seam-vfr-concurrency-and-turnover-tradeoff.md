# Kế Hoạch Triển Khai: Đồng Bộ Seam Chân Trời, Khắc Phục Khóa Qdrant và Chuẩn Hóa Đánh Đổi Fitness - Turnover (ADR-207)

**Trạng thái:** PROPOSED  
**Ngày tạo:** 2026-10-09  
**Mục tiêu:** Khắc phục triệt để 5 điểm gãy logic luồng từ kết quả kiểm toán toàn diện trace `061df04f3237161328c4ea1c075296a7`:
1. **Horizon Seam Alignment:** Đồng bộ chân trời giữa ResearchIdea (20 ngày), Hypothesis (15-25 ngày) và Generator lookbacks, loại bỏ bẫy co chân trời xuống 5 ngày gây turnover 50%.
2. **Cartographer Schema Strictness & Fallback Parser:** Ép `min_length=1` trên `final_selected_fields` và `mapped_concepts`, trích xuất tự động trường từ `reasoning_summary` khi LLM chỉ viết text; khử bẫy exact match từ vựng gây map sai `equity` và `stock_options`.
3. **Qdrant Concurrency Resilience:** Thiết lập in-memory fallback khi thư mục `qdrant_datafield_catalog` bị khóa độc quyền bởi tiến trình khác, bảo đảm 100% vector search (VFR).
4. **Objective Fitness-Turnover Trade-Off Prompting:** Xóa bỏ lời nhắc gây hiểu nhầm *"focus on conviction not turnover"*; thay bằng chỉ dẫn đánh đổi toán học khách quan giải thích rõ mẫu số turnover > 25% triệt tiêu Fitness.
5. **Optimizer Global Turnover Compression:** Bổ sung chẩn đoán cho Optimizer khi candidate có Sharpe > 1.25 nhưng fail Fitness để chỉ đạo nén turnover chuỗi thời gian thay vì biến đổi vi mô cục bộ.

---

## 1. Các Giai Đoạn Triển Khai Chi Tiết

### Giai đoạn 1: Horizon Seam Alignment (Research -> Hypothesis -> Generator)
- **Files tác động:**
  - `src/brain_research/llm_contracts/hypothesis/schemas.py`
  - `src/brain_research/llm_contracts/hypothesis/prompts.py`
  - `src/brain_research/graph/nodes/hypothesis_nodes.py`
- **Hành động:**
  1. Thêm `target_holding_horizon_days: int = 20` vào `HypothesisInput`.
  2. Cập nhật `HYPOTHESIS_SYSTEM_PROMPT` và `build_hypothesis_user_prompt`: Hướng dẫn chân trời kinh tế lượng đối với tín hiệu đa nhân tố BCTC/quyền chọn nên từ 15 đến 30 ngày để phản ánh đúng chu kỳ hấp thụ thông tin và kiểm soát turnover.
  3. Trong `hypothesis_nodes.py`: Truyền `packet.holding_horizon_days` từ ResearchIdea vào `HypothesisInput`.

### Giai đoạn 2: Cartographer Schema Strictness & Fallback Sanitation
- **Files tác động:**
  - `src/brain_research/llm_contracts/cartography/schemas.py`
  - `src/brain_research/agents/data_cartographer/agent.py`
  - `src/brain_research/agents/data_cartographer/tools.py`
- **Hành động:**
  1. Trong `DataCartographyContract`: đặt `final_selected_fields: list[str] = Field(min_length=1, max_length=16)` và `mapped_concepts: list[DataCartographyConceptMapping] = Field(min_length=1, max_length=16)`.
  2. Trong `_sanitize_and_verify_contract` (`agent.py`): nếu `contract.final_selected_fields` bị rỗng, phân tích `contract.reasoning_summary` đối chiếu `catalog.field_names` để vớt các trường hợp lệ mà LLM đã thảo luận (`returns`, `adv20`, `anl4_...`) trước khi fallback.
  3. Trong `search_fields_by_exact_terms` (`tools.py`): lọc bỏ stopwords ("equity", "price", "return", "option", "volume", "day", "days") khi tính điểm match 100 điểm nếu query chứa nhiều hơn 2 từ.

### Giai đoạn 3: Qdrant Concurrency Resilience (In-Memory Fallback Client)
- **Files tác động:**
  - `src/brain_research/adapters/vector_store.py`
- **Hành động:**
  1. Trong `get_vector_store_client`: bắt lỗi `RuntimeError` và `AlreadyLocked`. Khi gặp lỗi do tiến trình khác đang giữ lock file, khởi tạo Qdrant In-Memory (`QdrantClient(location=":memory:")`) và nạp nhanh vector từ catalog hoặc bộ nhớ đệm, bảo đảm 100% VFR không bao giờ bị rơi về lexical search.

### Giai đoạn 4: Objective Fitness-Turnover Trade-Off Directives
- **Files tác động:**
  - `src/brain_research/llm_contracts/strategist/prompts.py`
  - `src/brain_research/agents/alpha/modeler.py`
  - `src/brain_research/application/optimizer.py`
- **Hành động:**
  1. Trong `STRATEGIST_SYSTEM_PROMPT`: thay thế câu gây hiểu lầm thành phân tích đánh đổi: khi Turnover > 20%, Fitness bị chia mạnh bởi căn bậc hai của turnover. Để đạt Fitness >= 1.00 khi Sharpe >= 1.25, bắt buộc phải kéo dài cửa sổ biến thiên (15-22 ngày) và áp dụng làm mượt để đưa turnover về vùng 10%-20%.
  2. Trong `_build_refinement_prompt` (`modeler.py`): sửa chỉ dẫn `HIGH_SHARPE_FITNESS_BOTTLENECK` hướng dẫn mở rộng lookbacks và làm mượt thay vì ép nhân rank.
  3. Trong `optimizer.py`: khi candidate đạt Sharpe >= 1.25 nhưng fail Fitness do Turnover > 25%, đưa ra chỉ thị nén turnover vào Modeler.

### Giai đoạn 5: Kiểm Thử Toàn Diện (TDD)
- **Hành động:**
  1. Viết 3 test suites mới:
     - `tests/unit/test_horizon_seam_alignment.py`
     - `tests/unit/test_cartographer_schema_strictness.py`
     - `tests/unit/test_qdrant_concurrency_fallback.py`
  2. Kiểm tra hồi quy toàn bộ test suites.
