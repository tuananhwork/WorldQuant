# Quy Chuẩn Comment & Tổ Chức Graph Code Cho AI Agent & Developer (Code Comment & Graph Code Rules)

**Mã tài liệu:** `docs/dev_rules/CODE_COMMENT_AND_GRAPH_RULES.md`  
**Hiệu lực:** Bắt buộc áp dụng 100% trên toàn bộ codebase từ ngày 2026-10-13.  
**Phạm vi áp dụng:** Mọi kỹ sư và AI Agent khi **thêm mới (implement), sửa lỗi (fix), hoặc tái cấu trúc (refactor)** — tóm lại bất kỳ hành động nào chạm vào code (`src/brain_research/`) đều bắt buộc phải tuân thủ.

---

## 1. Mục Đích & Triết Lý (Purpose & Philosophy)

AI Agent khi nhận nhiệm vụ gỡ lỗi (debug trace) hoặc sửa đổi logic thường gặp khó khăn vì:
1. Không biết trạng thái `GraphState` đầu vào yêu cầu những trường nào.
2. Không biết bất biến (Invariants) nào bắt buộc phải duy trì, dẫn đến việc sửa chỗ này làm gãy chỗ khác.
3. Thiếu các thẻ neo (Forensic Anchors) để dùng công cụ tìm kiếm (`grep`/`ripgrep`) định vị nhanh nguyên nhân gốc rễ (Root Cause).

Do đó, toàn bộ code từ nay về sau phải trở thành **"Agent-Navigable Codebase"** (Codebase tự định hướng cho Agent) thông qua 3 trụ cột bắt buộc dưới đây.

---

## 2. Trụ Cột 1: Module-Level Flow Map (Sơ Đồ Luồng Đầu File)

Mọi file graph node trong `src/brain_research/graph/nodes/` hoặc application service trong `src/brain_research/application/` **bắt buộc** phải mở đầu bằng docstring chứa một sơ đồ ASCII trực quan (Flow-First) mô tả:
- Luồng dữ liệu vào (Input state/entity).
- Các nhánh điều kiện rẽ nhánh chính (Decision branches).
- Điểm đến tiếp theo (Target node / Next state).

### Mẫu chuẩn (Canonical Template):
```python
"""
Module Flow Map:
  [Input State / Candidate]
            │
            ▼
     [Preflight Guard] ───FAIL───► [Blocked State / Error Event]
            │
           PASS
            ▼
  [Deep Application Service]
            │
     ┌──────┴──────┐
     ▼             ▼
  [Outcome A]   [Outcome B]
     │             │
     ▼             ▼
  (Next Node)   (Alternative)
"""
```

---

## 3. Trụ Cột 2: Node Contract Header 5 Trường (Bắt Buộc Cho Mọi Graph Node)

Mọi hàm node trong `graph/nodes/` **bắt buộc** phải có docstring định dạng chuẩn 5 trường:

```python
@typed_node
def node(current: GraphStateModel) -> dict[str, Any]:
    """
    [ROLE]: <Mô tả súc tích 1 câu về vai trò điều phối/kinh tế lượng của node>
    [INPUTS]:
      - current.<field_1>: <Kiểu dữ liệu & trạng thái kỳ vọng>
      - current.<field_2>: <Mô tả dữ liệu cần thiết>
    [DEEP DELEGATE]:
      - <Đường dẫn đầy đủ tới Application Service thực hiện logic, ví dụ: brain_research.application.decision_service.StrategicDecisionService>
    [INVARIANTS]:
      - <Điều kiện bất biến 1: Không bao giờ vi phạm điều gì>
      - <Điều kiện bất biến 2: Biểu thức phải qua cổng ExpressionStabilizer>
    [EVENTS]:
      - <Danh sách Audit Events node có thể phát sinh: EVENT_A, EVENT_B>
    """
    return service.execute(current)
```

### Các nguyên tắc cấm kỵ tại Node Header:
- Cấm để docstring trống hoặc chỉ có 1 dòng sơ sài như `"""Node function."""`.
- Cấm giấu các trường state mà node sử dụng; mọi trường đọc/ghi chính phải được liệt kê trong `[INPUTS]` và `[INVARIANTS]`.

---

## 4. Trụ Cột 3: Hệ Thống Thẻ Neo Kiểm Toán (Forensic Tagging Taxonomy)

Tuyệt đối **không** viết comment tự do, vô định hình như `# fix bug`, `# change here`, hay `# adr-196`.  
Mọi dòng comment giải thích logic điều kiện, chốt chặn, hoặc nhánh rẽ bắt buộc phải mang một trong các **Forensic Tags** chuẩn dưới đây:

| Forensic Tag | Khi nào sử dụng? | Ví dụ thực tế |
| :--- | :--- | :--- |
| `[GUARD:CONCENTRATION]` | Chốt chặn tỷ trọng / danh mục / rủi ro | `# [GUARD:CONCENTRATION] Ép rank() cho quotient divide(...) chống sập trọng số` |
| `[GUARD:DENOMINATOR]` | Bảo vệ mẫu số không chia cho 0 | `# [GUARD:DENOMINATOR] Bọc add(abs(denom), 0.001) bảo đảm an toàn toán học` |
| `[GUARD:AST_DEPTH]` | Giới hạn độ sâu cú pháp biểu thức | `# [GUARD:AST_DEPTH] Giới hạn group operator depth <= 2 theo ADR-203` |
| `[POLICY:FITNESS]` | Chỉ dẫn toán học tối ưu Fitness/Sharpe | `# [POLICY:FITNESS] Nén turnover bằng ts_decay_linear(15-22) đưa Fitness >= 1.00` |
| `[POLICY:HORIZON]` | Quy chuẩn chân trời đầu tư & chu kỳ | `# [POLICY:HORIZON] Ngăn chặn lag ngắn hạn trên dữ liệu kế toán theo quý` |
| `[FALLBACK:OFFLINE]` | Nhánh rẽ khi thiếu LLM hoặc mạng lỗi | `# [FALLBACK:OFFLINE] Kích hoạt Genetic Crossover khi LLM client không khả dụng` |
| `[INVARIANT:PURITY]` | Đảm bảo tính bất biến của dữ liệu/state | `# [INVARIANT:PURITY] State trả về phải là immutable, không mutate payload gốc` |
| `[CIRCUIT_BREAKER]` | Ngắt mạch chống lặp vô hạn / bão syntax | `# [CIRCUIT_BREAKER] Dừng sau 2 lần thử cùng 1 motif signature bất thành` |

### Quy tắc khai thác nhanh cho Agent khi điều tra lỗi:
Agent khi tiếp nhận trace lỗi được lệnh sử dụng `grep` tìm kiếm trực tiếp các Tag này:
```bash
# Tìm tất cả chốt chặn kiểm soát tỷ trọng:
grep -rn "\[GUARD:CONCENTRATION\]" src/brain_research/

# Tìm tất cả chốt chặn mẫu số:
grep -rn "\[GUARD:DENOMINATOR\]" src/brain_research/

# Tìm tất cả chính sách tối ưu Fitness:
grep -rn "\[POLICY:FITNESS\]" src/brain_research/
```

---

## 5. Quy Chuẩn Khi Viết Code Mới, Sửa Lỗi (Fix) Hoặc Tái Cấu Trúc (Refactor)

Bất kỳ AI Agent hoặc kỹ sư nào chạm vào file code:
1. **Kiểm tra File Header:** Nếu file thiếu Sơ đồ Luồng (Flow Map), bắt buộc phải bổ sung ở đầu file.
2. **Kiểm tra Node Docstring:** Nếu node thiếu `Node Contract Header 5 Trường`, bắt buộc phải bổ sung đầy đủ trước khi kết thúc turn.
3. **Comment Phải Mang Tag:** Mọi logic rẽ nhánh phức tạp phải có Tag neo chuẩn (`[GUARD:...]`, `[POLICY:...]`, `[FALLBACK:...]`).
4. **Không Thêm Dead Comment:** Xoá sạch code comment-out (`# some_old_code()`). Nếu muốn tham chiếu lịch sử, hãy dẫn link tới commit hoặc ADR cụ thể.

---

## 6. Checklist Tự Động Kiểm Duyệt (Self-Audit Checklist)

- [ ] File node/module có Sơ đồ Luồng ASCII ở đầu file không?
- [ ] Hàm node có đủ 5 trường: `[ROLE]`, `[INPUTS]`, `[DEEP DELEGATE]`, `[INVARIANTS]`, `[EVENTS]` không?
- [ ] Các chốt chặn an toàn có được gắn thẻ chuẩn `[GUARD:...]` hoặc `[POLICY:...]` không?
- [ ] Code có comment rác, comment-out hoặc comment vô nghĩa không?
