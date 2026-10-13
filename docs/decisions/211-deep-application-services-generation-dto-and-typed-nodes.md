# 211. Tái Cấu Trúc Deep Application Services, GenerationRequest DTO & Phổ Quát Hoá Typed Nodes

**Ngày:** 2026-10-13  
**Trạng thái:** Accepted  
**Tác giả:** WorldQuant Alpha Research Core Architecture Team  

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Sau khi thiết lập Deep Module `ExpressionStabilizer` và `RefinementService` trong ADR-210, hệ thống tiếp tục bộc lộ 3 nút thắt kiến trúc lớn làm giảm tính ổn định và khả năng bảo trì:
1. **Parameter Sprawl tại `AlphaGenerator.generate`:**
   - Hàm `generate()` trong `generator.py` nhận hơn 25 keyword arguments rời rạc kèm `**kwargs`.
   - Mỗi lần gọi tại `_expression_agent` tốn hơn 40 dòng code chuẩn bị và gán tham số, dễ sai sót về kiểu và không bảo vệ được tính bất biến (Invariants).
2. **Fat Node & Vi Phạm "The Deletion Test" tại `decision_nodes.py`:**
   - File `decision_nodes.py` phình to lên đến 2,118 dòng code, chứa toàn bộ thuật toán phản tư chiến lược, xử lý phân bổ lô ứng viên (Batch Disposition), ngắt mạch đình trệ (Stagnation Circuit Breaker), và lai ghép di truyền (Genetic Crossover Fallback).
   - Nghiệp vụ cốt lõi bị trói chặt vào `GraphState` TypedDict của LangGraph, khiến không thể chạy kiểm thử độc lập offline hoặc benchmark disposition mà không khởi tạo toàn bộ đồ thị.
3. **Plumbing Boilerplate Rải Rác Trên 22 Graph Nodes:**
   - Hầu hết các nodes đều thực hiện thủ công `current = GraphStateModel.from_state(state)`, sau đó merge `output = _with_event(current, ...)` và cập nhật dictionary.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1 Giai đoạn 1: Thu Gọn `generator.py` bằng `GenerationRequest` DTO
- Thiết lập model bất biến `GenerationRequest(StrictContractModel)` trong `src/brain_research/application/generation/schemas.py` hoặc `src/brain_research/llm_contracts/generation/schemas.py`:
  - Gom toàn bộ 25 tham số (mode, parent_candidate, constraints, cartography, memory, policy, simulation settings, v.v.) vào 1 DTO kiểu tĩnh nghiêm ngặt.
  - Cập nhật `AlphaGenerator.generate(request: GenerationRequest)` với backward-compatibility wrapper cho các legacy call-sites nếu có.

### 2.2 Giai đoạn 2: Chiết Xuất `StrategicDecisionService` từ `decision_nodes.py`
- Tạo module nghiệp vụ sâu `src/brain_research/application/decision_service.py` đóng gói toàn bộ:
  - Phản chiếu và phân tích quyết định của LLM Strategist.
  - Xử lý phân bổ hàng loạt (`batch_dispositions`).
  - Xử lý phục hồi đỉnh PnL (`peak_candidate_rollback`).
  - Crossover Fallback từ lịch sử thí nghiệm và bộ nhớ nghiên cứu.
  - Exploration Jump khi phát hiện đình trệ (Stagnation).
- Thu gọn `_decision_agent` trong `decision_nodes.py` xuống dưới 50 dòng, đóng vai trò là một adapter mỏng kết nối giữa LangGraph và `StrategicDecisionService`.

### 2.3 Giai đoạn 3: Phổ Quát Hoá `typed_node` Trên Các Nodes Trọng Yếu
- Áp dụng decorator `typed_node` từ `graph/nodes/common.py` cho các nodes điều phối (`expression_nodes`, `decision_nodes`, `hypothesis_nodes`).
- Chuẩn hóa I/O đồ thị trạng thái: mọi node nhận `GraphStateModel` và trả về `dict[str, Any] | GraphStateModel`, loại bỏ hoàn toàn việc trích xuất và gán dictionary thủ công.

---

## 3. Tiêu chí Nghiệm thu & Lợi ích (Acceptance Criteria & Benefits)

- **Leverage:** Callers gọi `generator.generate(request)` và `decision_service.decide(context)` với chữ ký hàm ngắn gọn, kiểu tĩnh 100%.
- **Locality:** Thay đổi thuật toán quyết định hoặc tham số sinh biểu thức chỉ tác động vào đúng service tương ứng, không làm ảnh hưởng các graph nodes.
- **The Deletion Test Passed:** Có thể chạy unit test độc lập cho `StrategicDecisionService` và `AlphaGenerator` với các mock payload mà không cần runtime LangGraph.
- **Test Coverage:** Toàn bộ test suites mới và hiện có đều pass 100%, ruff check sạch và mypy type-checked.
