# Quyết định Kiến trúc 39: Khử Thiên Kiến Raw String, Phân Tầng Danh Mục Trường Dữ Liệu và Động Hóa Giả Thuyết Alpha

**Trạng thái:** APPROVED  
**Ngày quyết định:** 2026-09-08  
**Mục tiêu:** Xử lý triệt để nguyên nhân khiến hệ thống sinh các alpha trùng lặp cú pháp và giả thuyết: Cấm tuyệt đối inject raw FASTEXPR vào prompt; áp dụng Stratified Quota và Stem Deduplication cho trường dữ liệu; xóa bỏ hoàn toàn tàn dư ghép chuỗi f-string trong mutation; và động hóa tầng sinh giả thuyết cơ hội.  
**Tác giả:** AI Quant Architecture Lead & Core Agent Team  

---

## 1. Bối cảnh & Nguyên nhân Thực tế
1. **Pink Elephant Trap**: Prompt đưa raw expressions của alpha đã nộp vào lệnh `AVOID` hoặc `Parent Expression`, khiến LLM lấy nguyên cây AST làm Few-shot ngầm định.
2. **Metric Crowding & Hallucination**: BM25 lấy trường theo từ khóa thô dẫn tới lấy 18 trường mạng xã hội (0 trường cơ bản) hoặc 6 bản sao giá SPY ETF, khiến biểu thức phi giá bị lỗi AST Unit Mismatch và rơi vào fallback cố định cũ.
3. **Residual F-strings**: `alpha_agent.py:mutate_expression` vẫn chứa các dòng ghép chuỗi tĩnh `f"divide(..., add(ts_std_dev(...), 0.001))"` do thiếu lệnh return ở luồng anti-bloat.
4. **Static Hypothesis Opportunity**: `ResearchOpportunityEngine` dùng từ điển `THEME_TEMPLATES` tĩnh khiến hypothesis lặp lại từng chữ sau mỗi lần pivot.

---

## 2. Quyết định Kiến trúc Chốt
1. **Trừu tượng hóa hoàn toàn Feedback Phản hồi**:
   - Cấm inject raw formula string vào bất kỳ prompt nào. Thay thế bằng tóm tắt định lượng và trừu tượng hóa cơ chế kinh tế.
   - Thêm 5 Structural Archetypes định hướng trong System Prompt để phá vỡ thiên kiến mặc định.
2. **Phân Tầng Hạn Ngạch Danh Mục (Stratified Quotas) & Khử Trùng Lặp Gốc (Stem Deduplication)**:
   - 40% Alternative Data mục tiêu, 25% Fundamental Control, 20% Price/Volume, 15% Group Classification.
   - Giới hạn tối đa 1 biến thể cho mỗi metric stem.
3. **Khai Tử Toàn Bộ Ghép Chuỗi Tĩnh Trong Mutation**:
   - Xóa bỏ toàn bộ các khối f-string concatenation trong `alpha_agent.py`. Chuyển 100% sang `ASTGeneticEngine` hoặc LLM Reflection.
4. **Động Hóa Opportunity Engine & Đồng Bộ State Packet**:
   - Động hóa `ResearchOpportunityEngine` theo context và cartography.
   - Đảm bảo `target_categories` và `target_field_keywords` được lưu bền vững vào packet và truyền trọn vẹn sang `_expression_agent`.
