# Kế Hoạch & Instruction Prompt: Mở Rộng Phạm Vi Khai Thác Trường Dữ Liệu WorldQuant Brain Catalog (Dataset Field Coverage Expansion)

**PRD/Spec tham chiếu:** [`docs/prds/worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md), [`docs/specs/worldquant-brain-alpha-data-model.md`](../specs/worldquant-brain-alpha-data-model.md)  
**Trạng thái:** READY_FOR_IMPLEMENTATION  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-08-27  
**Mục tiêu:** Mở rộng phạm vi khai thác dữ liệu trong `BrainCatalog` từ 10-12 trường tài chính cơ bản hiện tại sang các tập dữ liệu thay thế (Alternative Data, Analyst Estimates `est_*`, ESG, News/Sentiment, Financial Ratios `fnd_*`), nhằm giảm suy thoái Alpha (Alpha Decay), tăng số lượng tín hiệu độc lập ($N_{eff}$ cao) và khắc phục lỗi tự tương quan nền tảng.  
**Assumptions:** Các trường dữ liệu thay thế và ước tính nhà phân tích ít bị khai thác bởi cộng đồng Quants, sinh ra tín hiệu có độ tương quan thấp với danh mục Alpha hiện hữu trên platform WorldQuant BRAIN.  
**Câu hỏi mở:** Cần quy định bộ toán tử mặc định riêng cho từng nhóm trường dữ liệu (vd: Analyst Estimates dùng `group_rank`, ESG dùng `ts_zscore`) hay cho phép LLM tự do kết hợp?  
**Tác giả:** AI Assistant  
**Change log:** 2026-08-27 — Khởi tạo Prompt chi tiết hướng dẫn agent mở rộng Dataset Field Coverage.

---

## 📌 Prompt Dành Cho Agent Lập Trình (Copy nguyên văn phần dưới đây cho Agent tiếp theo)

```markdown
Bạn là một Agent lập trình Python chuyên nghiệp. Hãy nâng cấp hệ thống để mở rộng phạm vi khai thác các trường dữ liệu WorldQuant BRAIN Catalog theo các chi tiết dưới đây:

### 1. Phạm vi & Tệp Cần Thay Đổi
- `src/brain_research/domain/catalog_data.py` (Định nghĩa nhóm dữ liệu mới & Đăng ký danh mục trường dữ liệu mở rộng)
- `src/brain_research/application/generation.py` (Tối ưu hóa thuật toán Catalog Subsetting & Dataset Sampling Policy)
- `src/brain_research/agents/alpha_agent.py` (Cập nhật System Prompt & Giao thức chọn trường cho Alpha Agent)
- `tests/unit/test_dataset_field_coverage.py` (Tạo mới unit test kiểm tra coverage)

### 2. Yêu cầu Chi tiết

1. **Nâng cấp Catalog Registry với Phân nhóm Dữ liệu Mới (`domain/catalog_data.py`):**
   - Mở rộng Enum / Category model `DatasetCategory`:
     - `FUNDAMENTAL_BASIC` (sales, equity, capex, assets, inventory, liabilities, cashflow_op, net_income, working_capital, ebitda)
     - `ANALYST_ESTIMATES` (est_eps, est_sales, est_ebitda, est_net_income, est_recommendation)
     - `FINANCIAL_RATIOS` (fnd_pe, fnd_pb, fnd_roe, fnd_roa, fnd_debt_to_equity, fnd_current_ratio)
     - `ESG_SUSTAINABILITY` (esg_score, esg_environmental, esg_social, esg_governance)
     - `NEWS_SENTIMENT` (sent_buzz, sent_sentiment_score, news_volume)
     - `MICROSTRUCTURE_SHORT` (short_interest, borrow_fee, turnover_ratio, illiquidity)
   - Đăng ký đầy đủ thuộc tính metadata cho từng trường: `field_name`, `category`, `data_type`, `description`, `recommended_operators` (vd: `group_rank`, `ts_zscore`, `ts_decay_linear`).

2. **Cập nhật Thuật toán Subsetting & Sampling trong Generation Service (`application/generation.py`):**
   - Thêm cấu hình `dataset_sampling_weights`:
     - Giảm tỷ lệ lấy mẫu nhóm `FUNDAMENTAL_BASIC` xuống còn $30%$.
     - Tăng tỷ lệ ưu tiên cho nhóm `ANALYST_ESTIMATES` ($25%$), `FINANCIAL_RATIOS` ($20%$), `ESG_SUSTAINABILITY` ($10%$), `NEWS_SENTIMENT` ($10%$), `MICROSTRUCTURE_SHORT` ($5%$).
   - Xây dựng cơ chế **Cross-Dataset Pairing Engine**: Ép bộ sinh biểu thức phải kết hợp ít nhất 1 trường thuộc nhóm Alternative/Estimates/Ratios với 1 trường kỹ thuật hoặc căn bản.

3. **Cập nhật Prompting & Constraint Checking trong Alpha Agent (`agents/alpha_agent.py`):**
   - Điều chỉnh System Prompt của Alpha Agent để giải thích ý nghĩa kinh tế (Trading Hypothesis) của các trường dữ liệu thay thế và ước tính nhà phân tích.
   - Thêm bước kiểm tra tĩnh (Static Check) để đảm bảo ít nhất $70%$ candidate sinh ra trong mỗi lô (batch) sử dụng các trường dữ liệu mở rộng ngoài nhóm 10-12 trường cơ bản cũ.

4. **Bổ sung Unit Tests (`tests/unit/test_dataset_field_coverage.py`):**
   - Test 1: Kiểm tra `BrainCatalog` nhận diện chính xác 100% danh mục trường dữ liệu mới thuộc đầy đủ 6 nhóm `DatasetCategory`.
   - Test 2: Chạy thử nghiệm sinh 50 biểu thức Alpha -> Kiểm tra tỷ lệ phủ trường dữ liệu (Field Coverage Ratio) đạt trên $80%$ trên tổng danh mục trường mở rộng.
   - Test 3: Đảm bảo các biểu thức sử dụng trường mới như `est_eps` hoặc `fnd_pe` vượt qua AST validator và không sinh ra toán tử không tương thích.

### 3. Lệnh Kiểm Trả Độc Lập Sau Khi Hoàn Thành (Verification Commands)
Chạy chính xác các lệnh sau từ thư mục gốc repository:
```bash
uv run pytest tests/unit/test_dataset_field_coverage.py -q
uv run pytest -q
uv run mypy src/brain_research
uv run ruff check src tests main.py
```
```
