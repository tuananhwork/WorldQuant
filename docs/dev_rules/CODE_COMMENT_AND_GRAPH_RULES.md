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

## 2. Trụ Cột 1: Sơ Đồ Luồng Module (Flow Map - Khi Cần Thiết)

Các module phức tạp mới hoặc application service trọng yếu có thể bao gồm sơ đồ luồng dữ liệu (Flow Map) trong docstring đầu file để định hướng.
- **Lưu ý:** Khi thực hiện sửa lỗi (fix bug), tối ưu hoặc sửa đổi nhỏ trong file có sẵn, **KHÔNG bắt buộc** phải vẽ lại hay thêm mới sơ đồ ASCII nếu không thay đổi luồng kiến trúc. Tránh lãng phí output token và làm loãng ngữ cảnh của mô hình.

---

## 3. Trụ Cột 2: Node Contract Header (Chuẩn Hóa Giao Tiếp Node)

Các hàm node chính trong `graph/nodes/` nên khai báo rõ ràng vai trò và các trường state đọc/ghi trong docstring để dễ kiểm soát luồng dữ liệu:
- Role và các trường state quan trọng cần truy cập.
- Application Service phụ trách xử lý logic nghiệp vụ.
- **Thực dụng:** Viết ngắn gọn, tập trung vào contract thật. Không copy-paste boilerplate rườm rà.

---

## 4. Trụ Cột 3: Hệ Thống Thẻ Neo Kiểm Toán (Forensic Tagging)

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
1. **Ưu tiên logic đúng & Type-safe:** Đảm bảo type hints chính xác, không dùng các hàm/thuộc tính tưởng tượng (`get` trên BaseModel, truy cập field trên `None`).
2. **Comment Phải Mang Tag:** Mọi logic rẽ nhánh phức tạp hoặc chốt chặn an toàn nên có Tag neo chuẩn (`[GUARD:...]`, `[POLICY:...]`, `[FALLBACK:...]`).
3. **Không Thêm Dead Comment:** Xoá sạch code comment-out (`# some_old_code()`). Nếu muốn tham chiếu lịch sử, hãy dẫn link tới commit hoặc ADR cụ thể.
4. **Tránh Boilerplate hình thức:** Không tự ý chèn sơ đồ ASCII dài dòng khi sửa bug cục bộ.

---

## 6. Checklist Tự Động Kiểm Duyệt (Self-Audit Checklist)

- [ ] Logic và type hints có vượt qua `mypy` và `ruff` không?
- [ ] Các chốt chặn an toàn có được gắn thẻ chuẩn `[GUARD:...]` hoặc `[POLICY:...]` khi cần tra cứu không?
- [ ] Code có comment rác, comment-out hoặc comment vô nghĩa không?
