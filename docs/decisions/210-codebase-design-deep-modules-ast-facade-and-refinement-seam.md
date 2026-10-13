# 210. Tái Cấu Trúc Kiến Trúc Theo Phương Pháp Luận Codebase Design (Deep Modules, AST Facade & Refinement Seam)

**Ngày:** 2026-10-13  
**Trạng thái:** Accepted  
**Tác giả:** WorldQuant Alpha Research Core Architecture Team  

---

## 1. Bối cảnh & Điểm Nghẽn Kiến Trúc (Context)

Theo phương pháp luận **Codebase Design** (`codebase-design` skill):
- **Deep Module:** Giao diện nhỏ hẹp (`Interface`) che giấu khối lượng logic lớn (`Implementation`), mang lại đòn bẩy lớn (`Leverage`) cho caller và tính tập trung tri thức (`Locality`) cho maintainer.
- **Seam Discipline:** Một seam phân ranh giới chỉ có giá trị thực chất khi có ít nhất 2 adapters thoả mãn cùng interface.
- **The Deletion Test:** Xoá bỏ tầng orchestration hoặc một module không được làm rò rỉ độ phức tạp sang các module khác.

Qua audit kiến trúc toàn diện của `src/brain_research/`:
1. **Shallow/Leaky AST Surface:** `src/brain_research/domain/ast/__init__.py` xuất bản hơn 60 hàm rời rạc (`auto_patch_safe_denominators`, `auto_align_quantiles`, `auto_prune_ast_depth`, `sanitize_ast_root_wrappers`, v.v.). Callers phải tự quản lý thứ tự gọi các hàm này để biến đổi một biểu thức.
2. **Polymorphic Refinement Seam:** `AlphaModeler.refine_candidate_with_llm` có 16 tham số, nhận `dict | AlphaCandidate`, tự giải nén số liệu và format JSON prompt, làm rò rỉ logic thay vì tận dụng typed contract `AlphaRefinementTask`.
3. **Graph State Boilerplate Coupling:** 22 graph nodes lặp đi lặp lại boilerplate `GraphStateModel.from_state()` và `_with_event()` dictionary updating.

---

## 2. Quyết định Kỹ thuật (Decisions)

### 2.1 Xây Dựng Deep Module `ExpressionStabilizer`
- Tạo class `ExpressionStabilizer` tại `src/brain_research/domain/ast/stabilizers.py` với giao diện duy nhất:
  ```python
  @dataclass(frozen=True)
  class StabilizationResult:
      expression: str
      was_modified: bool
      modifications: tuple[str, ...]
      depth: int
      is_valid: bool

  class ExpressionStabilizer:
      def __init__(self, catalog: BrainCatalog | None = None) -> None: ...
      def stabilize(self, expression: str) -> StabilizationResult: ...
  ```
- Quy trình `stabilize()` thực hiện tự động và tuần tự:
  1. Vá lỗi mẫu số không an toàn (`auto_patch_safe_denominators`).
  2. Căn chỉnh phân vị không đồng nhất (`auto_align_heterogeneous_quantiles`).
  3. Giới hạn độ sâu group operator lồng nhau $\le 2$ (`auto_prune_ast_depth` theo ADR-203).
  4. Đảm bảo cận chống tập trung tỷ trọng (`ensure_anti_concentration_bounds`).
  5. Loại bỏ wrapper thừa và làm sạch root AST (`sanitize_ast_root_wrappers`).
- Rút gọn `domain/ast/__init__.py`, chuyển các helper chi tiết thành private để bảo toàn ranh giới mô-đun.

### 2.2 Gom Seam Refinement Vào `RefinementService`
- Tái cấu trúc `AlphaModeler` thành `RefinementService` nhận trực tiếp `RefinementInput` (kế thừa `StrictContractModel`).
- Tách bạch rõ ràng:
  - Caller chuẩn bị `RefinementInput`.
  - Service ủy quyền thực thi cho `AlphaRefinementTask.execute(client, payload)`.
  - Tự động chạy `ExpressionStabilizer.stabilize()` cho mọi candidate sinh ra.
  - Trả về `list[AlphaCandidate]` chuẩn hoá.

### 2.3 Cung Cấp Transition Helper `typed_node` Cho Graph Nodes
- Xây dựng `typed_node` wrapper tại `src/brain_research/graph/nodes/common.py` để tách biệt chuyển đổi trạng thái TypedDict khỏi business logic nghiệp vụ.

---

## 3. Hệ quả & Lợi ích (Consequences)

- **Leverage:** Callers chỉ cần gọi duy nhất `ExpressionStabilizer().stabilize(expr)` thay vì phải gọi 5-6 hàm AST độc lập.
- **Locality:** Khi các quy tắc AST mới xuất hiện (ví dụ thêm toán tử mới hoặc thay đổi ngưỡng độ sâu), chỉ cần cập nhật bên trong `ExpressionStabilizer`.
- **Testability:** Có thể kiểm thử toàn bộ tính ổn định của biểu thức toán học qua 1 interface duy nhất.
- **Zero Regression:** Đảm bảo 100% tương thích ngược cho các call-sites thông qua backward-compatibility wrappers.
