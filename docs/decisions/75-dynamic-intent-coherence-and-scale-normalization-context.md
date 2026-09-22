# Quyết định Kiến trúc 75: Đồng Nhất Ý Định Giả Thuyết và Chuẩn Hóa Quy Mô Trong Ngữ Cảnh Sinh Alpha

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-22  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Loại bỏ bẫy ép buộc ghép các ý định đối nghịch bản chất (như cơ bản tần suất thấp và mạng xã hội tần suất cao), bảo đảm luôn cung cấp các trường chuẩn hóa quy mô cốt lõi (price, cap, volume, volatility) trong ngữ cảnh prompt của LLM, và ngăn ngừa các trường thưa thớt gây bùng nổ mẫu số và lỗi đơn vị.  
**Nguồn tham chiếu:**
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `src/brain_research/graph/nodes/hypothesis_formulation.py`
- `src/brain_research/application/pipeline_contracts.py`
- `src/brain_research/application/context_compiler.py`
- `src/brain_research/application/generation.py`
- `docs/decisions/README.md`
**Phạm vi tác động:** `agents/`, `graph/nodes/`, `application/`, `domain/`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua phân tích vết thực thi trace `58a8e9c43842f455b3a6d8371ff42dca` (`run-50f4bf60-d315-404b-a93d-fb99d351e977`), chất lượng của các alpha ban đầu bị suy giảm (Sharpe âm hoặc cận 0) do 3 hạn chế trong tầng điều phối ngữ cảnh và ràng buộc intent:

1. **Ép buộc Ghép Ý định Không Tương thích (`Forced Incompatible Intent Pairing`)**:
   - `HypothesisCard.required_intents` gộp tất cả các ý định phát hiện từ nhiều danh mục (`Analyst` + `News/Social`), dẫn đến `["analyst_estimates", "sentiment_score"]`.
   - `ExpressionFeasibilityGate` áp đặt điều kiện cứng bắt buộc 100% candidate phải chứa đủ toàn bộ các ý định này trong cùng một công thức.
   - Hậu quả: LLM bị ép buộc phải nhân/tính tương quan giữa chuỗi báo cáo phân tích theo tháng/quý (bậc thang) với chuỗi nhiễu mạng xã hội hàng ngày (`sales_estimate_average` x `reverse(snt_buzz_bfl)`), phá hủy tỷ lệ Tín hiệu/Nhiễu (SNR) và dẫn đến Sharpe từ $-0.75$ đến $-0.10$.

2. **Thiếu hụt Trường Chuẩn hóa Quy mô & Thanh khoản trong Prompt (`Missing Scale & Normalization Fields`)**:
   - Bộ chọn trường `retrieve_semantic_fields` chỉ tìm các trường khớp từ khóa ngữ nghĩa của giả thuyết, bỏ sót các trường chuẩn hóa mẫu số kinh tế kinh điển (`cap`, `close`, `adv20`, `volume`, `returns`).
   - Hậu quả: LLM tính các hiệu số tuyệt đối chưa qua chuẩn hóa tỷ lệ (`ts_delta(sales_estimate_average, 22)`), khiến sự thay đổi danh nghĩa của cổ phiếu siêu lớn lấn át hoàn toàn các cổ phiếu vừa và nhỏ trong xếp hạng chéo `TOP3000`.

3. **Nhiễm bẩn Trường Thưa thớt và Cảnh báo Đơn vị (`Sparse Fields & Unit Mismatch`)**:
   - Các trường có độ phủ thấp (như `adj_net_income_stddev` - độ lệch chuẩn dự báo của nhà phân tích, thường là 0 hoặc NaN đối với mã ít phân tích theo dõi) bị đưa vào mẫu số (`divide(..., max(abs(adj_net_income_stddev), 0.0001))`).
   - Hậu quả: Gây bùng nổ tỷ trọng cục bộ (`CONCENTRATED_WEIGHT` 44.3%) và cảnh báo `UNITS: Incompatible unit` do so sánh đại lượng tiền tệ với số vô hướng $0.0001$.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Phân cấp Ý định Cốt lõi và Ý định Tùy chọn (Primary vs Optional Proxy Intents)**:
   - Trong `HypothesisCard` và `HypothesisFormulation`, tách biệt rõ:
     - `required_intents`: Chỉ chứa 1–2 ý định trọng tâm nhất của giả thuyết (Primary Economic Mechanism).
     - `allowed_proxy_intents`: Chứa các ý định tương thích mở rộng hoặc bộ lọc điều kiện (Secondary/Conditioning Intents).
   - `ExpressionFeasibilityGate` xác nhận tính hợp lệ khi candidate bao phủ ít nhất ý định cốt lõi và các proxy được cấp phép, không ép buộc tích hợp các ý định xung đột bản chất tần suất.

2. **Bảo đảm Cung cấp Trường Chuẩn hóa Cơ sở (Guaranteed Baseline Scaling Context)**:
   - Trong `retrieve_semantic_fields` và `_select_prompt_fields`, luôn đảm bảo các trường chuẩn hóa cốt lõi (`close`, `cap`, `adv20`, `volume`, `returns`) có mặt trong danh sách trường gợi ý (`selected_prompt_fields`).
   - Bổ sung hướng dẫn kinh tế định lượng thuần tiếng Anh chuẩn trong system prompt: hướng dẫn chuẩn hóa các chỉ tiêu kế toán/dự báo theo thị giá, vốn hóa hoặc biến động lợi suất để bảo toàn tính so sánh chéo.

3. **Lọc Ưu tiên Trường Dữ liệu Đủ Độ phủ (Coverage & Robust Denominator Guidance)**:
   - Ưu tiên các trường có độ phủ cao (`coverage >= 0.80`), giảm trọng số các trường thưa thớt dễ gây NaN.
   - Hướng dẫn LLM sử dụng các toán tử chuẩn hóa không thứ nguyên (`ts_zscore`, `group_zscore`, `rank`, hoặc `ts_std_dev(returns, 20)`) thay vì đưa trực tiếp các trường tiền tệ thô vào mẫu số với hằng số nhỏ.

---

## 3. Tác động Hệ thống & Tiêu chí Nghiệm thu (Acceptance Criteria)

1. **Intent Feasibility Test**:
   - Biểu thức tập trung vào ý định cốt lõi (ví dụ `analyst_estimates`) vượt qua `ExpressionFeasibilityGate` mà không bị từ chối oan uổng vì thiếu `sentiment_score`.
2. **Context Scaling Test**:
   - `retrieve_semantic_fields` luôn bảo toàn các trường chuẩn hóa kinh tế cơ sở khi được yêu cầu.
3. **Chất lượng Kiểm thử & Chuẩn hóa**:
   - `uv run pytest tests/unit -m "not slow" -q` đạt 100% pass.
   - `uv run ruff check src tests main.py` sạch 0 lỗi.
   - `uv run mypy src/brain_research main.py` vượt qua.
