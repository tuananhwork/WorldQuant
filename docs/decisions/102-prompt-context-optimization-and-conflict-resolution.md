# Quyết định Kiến trúc số 102: Tối ưu Ngữ cảnh Prompt LLM và Xử lý Mâu thuẫn Hệ thống

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-24  
**Tác giả:** Lead Quant Architect & Engineering Agent  
**Phạm vi tác động:** `analysis.py`, `config.py`, `alpha_agent.py`, `manager.py`, `decision_nodes.py`, `transformations.py`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua kiểm toán dấu vết viễn trắc (trace audit) `worldquant:autonomous_run: 3ae8830d0f8f5a4a2591fd093da9677b` (Run ID: `run-3bae5861-a85d-4534-b6ed-7a521c544cca`), hệ thống nghiên cứu Alpha tự trị thực thi 9 iteration với 41 lượt mô phỏng nhưng không có ứng viên nào đạt chuẩn (100% thất bại), chủ yếu do các bế tắc trong suy luận và mâu thuẫn hệ thống trong context prompt của các LLM nodes:

1. **Phân loại nhầm Mẫu số Độc hại (`analysis.py`)**: Điều kiện kiểm tra `d in norm` khiến biểu thức gốc (root expression `group_neutralize(...)`) bị nhận định sai là một mẫu số không bị ràng buộc tiệm cận 0 (`UNSTABLE_DENOMINATOR`). Prompt gửi tới LLM phân tích thực nghiệm khẳng định sai lệch rằng `group_neutralize` là nguyên nhân gây drawdown, làm méo mó khả năng suy luận kinh tế.
2. **Bẫy Hồi quy Cực bộ (Peak Rollback Deadlock)**: Cấu hình trần rollback quá hào phóng (`circuit_breaker_rollback_ceiling_moderate = 5` khi PnL > $1,000,000) khiến Strategist node (`SynthesisReflectionDecision`) liên tục chọn rollback về cùng 1 ứng viên đã fail `CONCENTRATED_WEIGHT` (`candidatepk-refine-9c63c5cf`) qua 3 iteration liên tiếp (iteration 7, 8, 9), tiêu tốn vô ích hàng chục lượt mô phỏng.
3. **Cơn bão Sửa lỗi Cú pháp Phù phiếm (`alpha_agent.py`)**: Khi một biểu thức gặp lỗi cú pháp FASTEXPR (như unit mismatch ở `densify` hoặc arity mismatch), quy trình triệu hồi lại toàn bộ schema phức tạp `AlphaRefinementResponse` (yêu cầu viết phân tích kinh tế và 4 ứng viên mới), sau đó chỉ lấy đúng 1 ứng viên đầu tiên và vứt bỏ phần còn lại. Khi 4 ứng viên cùng bị lỗi cú pháp, hệ thống kích hoạt 5 lượt gọi LLM liên tiếp trong 48 giây, lãng phí hơn 10,000 tokens.
4. **Mâu thuẫn Danh mục Categories trong Hợp đồng Phân bổ (`manager.py`)**: `DYNAMIC_THEME_TEMPLATES` chứa các category không tồn tại trên WorldQuant Brain (`Macro Market`, `Cross Asset`, `Volatility`, `Derivatives`) và các keywords không có trường thực tế (`sovereign_spread`, `currency_regime`, `reallocation`,...), đối nghịch với chỉ thị hệ thống cấm đề xuất category ngoài catalog.
5. **Trùng lặp Rác trong Bảng Kiểm tra Lỗi (`decision_nodes.py`)**: Prompt của Strategist chứa danh sách `failed_checks_and_cues` bị lặp lại 3 lần cho cùng một lỗi (`LOW_SHARPE`, `THRESHOLD_FAILED:SHARPE`, `WQ_CHECK_FAILED:LOW_SHARPE`) kèm câu chẩn đoán sáo rỗng vô nghĩa, làm phình to context prompt ~1,500 ký tự mỗi iteration.
6. **Lỗi Regex Epsilon Mẫu số Quá Cứng Nhắc (`transformations.py`)**: `is_denominator_stabilized` kiểm tra hằng số bảo vệ mẫu số bằng cách so khớp chuỗi tĩnh trong danh sách hẹp `['0.0001', '0.001', '0.01', '0.1', '1e-4', '1e-3', '1e-2']`. Khi LLM dùng các giá trị hợp lệ toán học khác như `0.05`, `0.02`, `1.0`, `0.005`, hàm trả về `False` và báo lỗi oan `UNCONSTRAINED_DIVIDE`, ép LLM sửa lại công thức vô lý.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

Triển khai đồng bộ 6 giải pháp nhằm tối ưu hóa chi phí token, loại bỏ mâu thuẫn hệ thống và bảo vệ tính suy luận khách quan:

1. **Khắc phục 1 (Chính xác hóa Nhận diện Mẫu số trong `analysis.py`)**:
   - Loại bỏ điều kiện chuỗi con `d in norm`; chỉ coi một thành phần là mẫu số nếu nó khớp chính xác với vế mẫu số của phép chia (`norm == d` hoặc `norm.strip() == d.strip()`).
2. **Khắc phục 2 (Hạ trần Rollback trong `config.py`)**:
   - Điều chỉnh giá trị mặc định của circuit breaker rollback ceiling:
     - `circuit_breaker_rollback_ceiling_near_pass`: từ 7 xuống 3.
     - `circuit_breaker_rollback_ceiling_moderate`: từ 5 xuống 2.
     - `circuit_breaker_rollback_ceiling_standard`: từ 4 xuống 2.
     - `circuit_breaker_rollback_ceiling_low`: từ 3 xuống 1.
3. **Khắc phục 3 (Schema Tinh gọn cho Syntax Repair trong `alpha_agent.py`)**:
   - Thiết kế schema Pydantic `SyntaxRepairResponse(BaseModel)` chỉ chứa `expression: str` và `rationale: str`.
   - Khi gặp lỗi FASTEXPR compiler syntax/arity error, gọi trực tiếp schema tinh gọn này thay vì gọi schema toàn phần `AlphaRefinementResponse`, tiết kiệm ~80% output token cho mỗi lượt sửa cú pháp.
4. **Khắc phục 4 (Chuẩn hóa Categories trong `manager.py`)**:
   - Rà soát và ánh xạ toàn bộ categories trong `DYNAMIC_THEME_TEMPLATES` về đúng 7 categories chính thức của WorldQuant Brain: `Fundamental`, `Analyst`, `News`, `Price Volume`, `Model`, `Option`, `Social Media`.
   - Cập nhật keywords cho `MACRO_CROSS_ASSET` và `VOLATILITY_RISK` thành các trường và khái niệm thực tế có trong catalog (`market`, `exchange`, `cap`, `beta`, `correlation`, `implied_volatility`, `historical_volatility`,...).
5. **Khắc phục 5 (Khử trùng lặp `failed_checks_and_cues` trong `decision_nodes.py`)**:
   - Gom cụm các mã lỗi theo gốc định danh (`SHARPE`, `FITNESS`, `CONCENTRATED_WEIGHT`, `TURNOVER`, `SUB_UNIVERSE_SHARPE`).
   - Ưu tiên giữ lại mục có giá trị đo lường số thực (`observed_value: float`), loại bỏ các mục chứa giá trị chuỗi rác (`"FAIL" / "PASS"`), không chèn các thông điệp sáo rỗng.
6. **Khắc phục 6 (Linh hoạt hóa Epsilon Mẫu số trong `transformations.py`)**:
   - Sử dụng regex/AST bóc tách tham số thứ 2 của `add(x, eps)` và `max(x, eps)`.
   - Nếu tham số thứ 2 là hằng số số học chuyển đổi được sang `float` dương (`eps >= 1e-6`), coi mẫu số là đã được bảo vệ (`is_denominator_stabilized = True`).

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Tiết kiệm 4,000 - 10,000 tokens mỗi iteration cho các LLM nodes.
  - Ngăn chặn triệt để hiện tượng deadlock lặp lại 5 lần hồi quy trên 1 ứng viên bế tắc.
  - Loại bỏ hoàn toàn chẩn đoán sai lệch `group_neutralize` là mẫu số tiếp cận 0.
  - Đảm bảo 100% hợp đồng phân bổ đề tài khớp với danh mục dữ liệu thực tế của sàn WorldQuant Brain.
  - Cho phép LLM linh hoạt chọn ngưỡng bảo vệ chia cho 0 (`0.05`, `0.02`, `1.0`,...) mà không bị compiler từ chối oan.
- **Rủi ro & Biện pháp phòng ngừa:**
  - Việc hạ trần rollback có thể khiến các ứng viên tiềm năng bị chuyển sang hypothesis mới sớm hơn. Tuy nhiên, 2-3 lần rollback là hoàn toàn đủ để khám phá các biến thể toán học chính của một ý tưởng.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

- **AC-1:** Hàm `classify_component_role` và `analyze_expression_attributions` không gán `is_denom = True` cho biểu thức cha `group_neutralize(...)`.
- **AC-2:** Giá trị cấu hình `circuit_breaker_rollback_ceiling_*` trong `Settings` phản ánh đúng các giá trị tinh giản (3, 2, 2, 1).
- **AC-3:** Quy trình sửa cú pháp trong `alpha_agent.py` sử dụng schema `SyntaxRepairResponse` tinh gọn và trả về biểu thức hợp lệ.
- **AC-4:** Tất cả các `target_categories` trong `DYNAMIC_THEME_TEMPLATES` thuộc 7 categories chuẩn của WQ Brain.
- **AC-5:** Hàm `_extract_failed_checks_and_cues` không chứa các phần tử trùng lặp và loại bỏ các mục `"FAIL" / "PASS"`.
- **AC-6:** Hàm `is_denominator_stabilized` trả về `True` cho `max(x, 0.05)`, `add(x, 1.0)`, `max(abs(x), 0.02)` và `False` cho `divide(x, 0)` hoặc `divide(x, y)`.
