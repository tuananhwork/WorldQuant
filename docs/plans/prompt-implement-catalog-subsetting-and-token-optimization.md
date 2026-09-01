# Kế Hoạch & Instruction Prompt: Phân Nhóm Catalog & Tối Ưu Hóa Token Prompt LLM

**PRD/Spec tham chiếu:** [`docs/prds/worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md), [`docs/reports/worldquant-brain-system-evaluation-and-roadmap.md`](../reports/worldquant-brain-system-evaluation-and-roadmap.md)  
**Trạng thái:** READY_FOR_IMPLEMENTATION  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-08-27  
**Mục tiêu:** Phân nhóm danh mục 4.545+ trường dữ liệu WorldQuant thành các Sub-catalog theo chủ đề và chọn lọc động (Dynamic Field Injection) để giảm tiêu thụ token từ ~44.000 xuống < 5.000 tokens/request.  
**Assumptions:** Dữ liệu catalog fields đã được lưu vết trong local catalog registry hoặc API response; việc chọn subset không làm suy giảm tính đa dạng của biểu thức Alpha.  
**Câu hỏi mở:** Có nên dùng Semantic Search (Vector Embedding) hay Keyword-based Topic Clustering cho việc chọn field theo giả thuyết?  
**Tác giả:** AI Assistant  
**Change log:** 2026-08-27 — Khởi tạo Prompt hướng dẫn agent thực thi tối ưu hóa Catalog và Token Prompt.

---

## 📌 Prompt Dành Cho Agent Lập Trình (Copy nguyên văn phần dưới đây cho Agent tiếp theo)

```markdown
Bạn là một Agent lập trình Python chuyên nghiệp. Hãy triển khai giải pháp Phân nhóm Catalog (Catalog Subsetting) và Tối ưu Token Prompt cho hệ thống WorldQuant BRAIN Alpha Factory theo các yêu cầu chi tiết dưới đây:

### 1. Phạm vi & Tệp Cần Thay Đổi
- `src/brain_research/domain/catalog_data.py`
- `src/brain_research/application/generation.py`
- `src/brain_research/domain/alpha.py`
- `tests/unit/test_catalog_subsetting.py` (Tạo mới)

### 2. Yêu cầu Chi tiết
1. **Phân nhóm Catalog Fields thành Topic Clusters (`catalog_data.py`):**
   - Khai báo `TOPIC_CLUSTERS: dict[str, list[str]]` phân chia các fields thành 4 nhóm chính:
     - `price_volume`: `["close", "open", "high", "low", "volume", "vwap", "returns"]`
     - `fundamental_ratios`: `["assets", "liabilities", "equity", "cashflow_op", "ebitda", "sales", "capex", "retained_earnings", "working_capital"]`
     - `analyst_sentiment`: `["target_price", "eps_estimate", "recommendation_mean", "eps_revisions"]`
     - `macro_market`: `["market_cap", "sector", "industry", "subindustry", "beta"]`
   - Cung cấp hàm `get_catalog_subset(topic: str | None = None, limit: int = 50) -> list[str]` trả về danh sách fields thu nhỏ.

2. **Cấu trúc Lại Prompt Sinh Alpha (`generation.py`):**
   - Thay vì đưa toàn bộ 4.545 fields vào System/User Prompt của `AlphaGenerator`, chỉ nạp subset fields tương ứng với giả thuyết tài chính (`ResearchPacket.hypothesis` hoặc `topic`).
   - Đảm bảo tổng số token của Prompt sau khi nạp subset giữ ở mức **< 5.000 tokens** per request.

3. **Bổ sung Unit Tests (`tests/unit/test_catalog_subsetting.py`):**
   - Kiểm tra hàm `get_catalog_subset` trả về đúng danh sách fields theo topic.
   - Kiểm tra `AlphaGenerator` sinh prompt không vượt quá giới hạn token dự kiến và vẫn giữ nguyên cấu trúc JSON output.

### 3. Lệnh Kiểm Trả Độc Lập Sau Khi Hoàn Thành (Verification Commands)
Chạy chính xác các lệnh sau từ thư mục gốc repository:
```bash
uv run pytest tests/unit/test_catalog_subsetting.py -q
uv run pytest -q
uv run mypy src/brain_research
uv run ruff check src tests main.py
```
```