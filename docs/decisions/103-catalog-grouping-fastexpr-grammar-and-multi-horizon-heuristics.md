# Quyết định Kiến trúc số 103: Bổ sung Danh mục Grouping Fields, Chuẩn hóa Ngữ pháp FASTEXPR và Trực giác Đa Khung Thời gian cho Pure LLM

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-24  
**Tác giả:** Lead Quant Architect & Engineering Agent  
**Phạm vi tác động:** `domain/alpha.py`, `agents/alpha_agent.py`, `application/generation.py`, `application/manager.py`, `graph/nodes/hypothesis_nodes.py`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua phân tích chuyên sâu toàn bộ dấu vết viễn trắc (trace audit) `worldquant:autonomous_run: 245fb2d9340dc0fb3be40a9d5a696852` (Run ID: `run-4555491a-fd61-40e3-911a-c896f2e98f81`, commit `77ede84`, chạy 43 phút với 14 iterations và 38 lượt mô phỏng, 100% bị từ chối), hệ thống đã bộc lộ 5 điểm nghẽn nghiêm trọng cản trở hiệu quả nghiên cứu Alpha tự trị:

1. **Bẫy gom nhóm vô hiệu (`exchange`) & Thiếu hụt Ngữ cảnh `grouping_fields`**:
   - Ở Iteration 1, template nghiên cứu tự động chèn từ khóa `exchange`. Alpha Generator ngộ nhận đây là biến gom nhóm và tạo ra Candidate 4: `group_neutralize(..., exchange)`.
   - Trong vũ trường `USA TOP3000`, chỉ có 2-3 sàn giao dịch (`NYSE`, `NASDAQ`, `AMEX`). Trung lập hóa theo `exchange` gom hơn 1,500 cổ phiếu vào một rổ, hoàn toàn không triệt tiêu được rủi ro ngành, khiến Candidate 4 (Sharpe 0.68, PnL $1,463,563) bị đánh trượt do vi phạm `CONCENTRATED_WEIGHT` (trọng số cổ phiếu tối đa đạt 0.1656 so với trần chính sách 0.10).
   - Trầm trọng hơn: Ngữ cảnh gửi cho Modeler (`available_catalog_context`) chỉ có `thematic_fields` và danh sách toán tử, **hoàn toàn không có danh mục các trường gom nhóm hợp lệ (`grouping_fields`)**. Không biết trường nào khả dụng, Modeler buộc phải tiếp tục sao chép `exchange` từ công thức cha qua các vòng 2, 3, 4 hoặc tự chế `bucket(cap, 10)` làm lỗi compiler.
2. **Cơn bão Sửa cú pháp Lãng phí 27% Tài nguyên LLM (19/71 calls)**:
   - Modeler liên tục vi phạm ngữ pháp FASTEXPR cơ bản: viết phép chia không chặn (`divide(adv20, cap)`), viết toán tử infix lồng ngoặc (`* (rank(...) - 0.5)`), hoặc truyền hàm số làm đối số nhóm. Hệ thống phải kích hoạt `SyntaxRepairResponse` tới 19 lần, làm phân tán sự tập trung của LLM vào bản chất kinh tế.
3. **Hiện tượng Lệch đuôi Phân phối khi Nhân các Rank (`Multiplication Weight Skew`)**:
   - Khi kết hợp 2 tín hiệu (như `rank(A) * rank(B)` hoặc `ts_zscore(A) * rank(B)`), phân phối tích số bị kéo đuôi nhọn cực đoan. Cổ phiếu lọt vào top 1% của cả 2 biến số sẽ có giá trị vọt lên rất cao, dẫn tới vi phạm `CONCENTRATED_WEIGHT`. Thiếu một chẩn đoán định lượng khách quan giải thích cơ chế phân phối này cho LLM.
4. **Bế tắc Trần Sharpe 0.50 của Dữ liệu Cơ bản Thuần túy (Thiếu Xúc tác Động lượng)**:
   - Candidate 31 dùng dữ liệu báo cáo tài chính (`operating_profit / assets`) đạt PnL **+$2,311,896**, Turnover cực tốt **2.13%**, hoàn toàn không bị lỗi tập trung trọng số, nhưng Sharpe bị chặn ở mức 0.50 vì báo cáo tài chính quý ra 4 lần/năm, thiếu xung lực động lượng hàng ngày.
5. **Nhiễm bẩn Từ khóa Hệ thống (`exchange`) trong Chủ đề Nghiên cứu**:
   - Trong `DYNAMIC_THEME_TEMPLATES`, mục `Sovereign Spread & Currency Regime Spillover Dynamics` chứa từ khóa rác `exchange`, khiến LLM ngộ nhận đây là biến dự báo tài chính.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

Triển khai đồng bộ 5 giải pháp kiến trúc bảo đảm **100% tuân thủ tôn chỉ Pure LLM** (không can thiệp sửa chuỗi/AST trong Python) và tuân thủ tuyệt đối `docs/dev_rules/LLM_PROMPT_RULES.md`:

1. **Trụ cột 1 (Tiêm động Danh mục Phân nhóm `grouping_fields`)**:
   - Thêm thuộc tính `grouping_fields` vào `BrainCatalog` (`domain/alpha.py`) tự động trích xuất các trường có `data_type == "group"`, `category == "CLASSIFICATION"`, hoặc tên chứa `subindustry`, `industry`, `sector`.
   - Tiêm động mảng `grouping_fields` vào `available_catalog_context` trong toàn bộ các node tạo/tinh chỉnh alpha (`alpha_agent.py`, `generation.py`).
   - Cung cấp chỉ dẫn ngữ nghĩa phân nhóm tổng quát (tránh các nhóm quá rộng như `exchange` để ngăn chặn `CONCENTRATED_WEIGHT`).
2. **Trụ cột 2 (Chuẩn hóa Ngữ pháp FASTEXPR & Cú pháp Mẫu số an toàn trong System Prompt)**:
   - Bổ sung quy chuẩn ngữ pháp FASTEXPR vào System Prompt của Modeler (`alpha_agent.py`) và Generator (`generation.py`):
     - Ưu tiên toán tử hàm chuẩn (`multiply(a, b)`, `subtract(a, b)`, `add(a, b)`).
     - Ràng buộc mẫu số an toàn: Mọi phép chia `divide(num, denom)` phải bọc `denom` trong `max(abs(denom), 0.001)` hoặc `add(abs(denom), 0.001)`.
     - Ràng buộc đối số nhóm: Đối số thứ hai của toán tử `group_*` phải là một định danh trường từ `grouping_fields`.
3. **Trụ cột 3 (Chẩn đoán Định lượng Lệch đuôi Phân phối `CONCENTRATED_WEIGHT`)**:
   - Trong `_extract_failed_checks_and_cues` (`domain/alpha.py`), khi gặp lỗi `CONCENTRATED_WEIGHT`, cung cấp phân tích định lượng khách quan:
     - Phân tích cơ chế kéo đuôi của phép nhân đa nhân tố.
     - Khuyến nghị làm phẳng phân phối thông qua các phép biến đổi cross-sectional uniformization (`rank`, `quantile`, `group_rank`, `group_scale`) trước khi đưa vào danh mục.
4. **Trụ cột 4 (Trực giác Kinh tế học Đa Khung Thời gian Multi-Horizon Signal Dynamics)**:
   - Trong `SYNTHESIS_REFLECTION_SYSTEM_PROMPT` (`alpha_agent.py`) và `HYPOTHESIS_SYSTEM_PROMPT` (`hypothesis_nodes.py`):
     - Cung cấp nguyên lý kinh tế học: Tín hiệu cơ bản dài hạn (fundamental quality) có độ bền cao nhưng tần suất cập nhật thấp. Cần kết hợp với xúc tác ngắn hạn (analyst revisions, price momentum, order flow) để tối ưu hóa thời điểm phân bổ vốn hàng ngày và nâng cao Sharpe ratio.
5. **Trụ cột 5 (Làm sạch Từ khóa Chủ đề trong `manager.py`)**:
   - Loại bỏ từ khóa `exchange` khỏi `DYNAMIC_THEME_TEMPLATES`, thay bằng các từ khóa kinh tế định lượng: `volatility`, `dispersion`, `momentum`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Bảo toàn Tính Thuần khiết 100% Pure LLM**: Không có bất kỳ code Python nào can thiệp sửa chuỗi hay biến đổi AST. LLM là thực thể duy nhất tư duy toán học và sáng tạo công thức.
- **Tuân thủ Tuyệt đối Quy tắc Prompt**: 100% tiếng Anh kỹ thuật định lượng, không hardcode bất kỳ công thức mẫu nào, tiêm động metadata catalog và chẩn đoán định lượng khách quan.
- **Tiết kiệm Tài nguyên**: Triệt tiêu ~27% lượt gọi sửa lỗi cú pháp, giúp toàn bộ chu trình lặp tập trung vào tối ưu hóa bản chất kinh tế của tín hiệu.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

- **AC-1:** `BrainCatalog.grouping_fields` trích xuất đầy đủ và chính xác danh sách các trường nhóm (`subindustry`, `industry`, `sector`...) từ catalog.
- **AC-2:** `available_catalog_context` trong `refine_candidate_with_llm`, `refine_with_strategic_directive`, và `_build_reflection_prompt` có chứa khóa `"grouping_fields"`.
- **AC-3:** System Prompt của Alpha Modeler và Alpha Generator chứa các quy chuẩn ngữ pháp FASTEXPR (functional formulation, safe denominator bound, grouping field arity).
- **AC-4:** `_extract_failed_checks_and_cues` khi gặp lỗi `CONCENTRATED_WEIGHT` cung cấp phân tích định lượng khách quan về hiện tượng kéo đuôi phân phối.
- **AC-5:** `DYNAMIC_THEME_TEMPLATES` trong `manager.py` không còn chứa từ khóa `exchange`.
- **AC-6:** 100% kiểm thử trong `tests/unit/test_catalog_grouping_and_grammar_guidance.py` vượt qua và toàn bộ test suite hiện có không bị hồi quy.
