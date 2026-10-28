# Quy Chuẩn Comment & Tổ Chức Graph Code Cho AI Agent & Developer (Code Comment & Graph Code Rules)

**Mã tài liệu:** `docs/dev_rules/CODE_COMMENT_AND_GRAPH_RULES.md`  
**Hiệu lực:** Áp dụng từ 2026-10-13; cập nhật 2026-10-28 (bảng tag đối soát với tag thực tế trong `src/`, bỏ ví dụ fallback/hằng số trái ADR-212 và `LLM_PROMPT_RULES.md`).  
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

Không viết comment tự do vô định hình như `# fix bug`, `# change here`, `# adr-196`.
Comment giải thích chốt chặn, chính sách hoặc bất biến dùng một trong ba họ tag. Phần sau dấu `:` là chủ đề viết HOA, tự do nhưng phải tái sử dụng chủ đề đã có khi cùng nghĩa (grep trước khi đặt tên mới):

| Họ tag | Khi nào dùng | Ví dụ có thật trong `src/` |
| :--- | :--- | :--- |
| `[GUARD:<TOPIC>]` | Chốt chặn chặn/loại bỏ một nhánh không an toàn | `[GUARD:FAIL_CLOSED]`, `[GUARD:PURE_LLM]`, `[GUARD:DENOMINATOR]` (chỉ chẩn đoán, không sửa AST), `[GUARD:PROMOTE_TARGET]`, `[GUARD:OPTIMIZER_ROUTE]` |
| `[POLICY:<TOPIC>]` | Quy tắc định tuyến/chính sách có chủ đích | `[POLICY:ROUTING]`, `[POLICY:HYPOTHESIS_BREADTH]`, `[POLICY:BATCH_PRIMARY]` |
| `[INVARIANT:<TOPIC>]` | Bất biến dữ liệu/state phải giữ | `[INVARIANT:ASYNC_CHECK]`, `[INVARIANT:SEMANTIC_ALIGNMENT]` |

- Cấm tag mô tả fallback rule-based (ví dụ `[FALLBACK:OFFLINE]` cho crossover khi thiếu LLM): hệ thống fail-closed theo ADR-212, nên không được có nhánh đó để gắn tag.
- Comment không được chứa hằng số chính sách hay công thức mẫu (`ts_decay_linear(15-22)`, `Fitness >= 1.00`): ngưỡng sống trong `EvaluationPolicy`/`Settings`.

### Khai thác nhanh khi điều tra lỗi
```bash
grep -rnoE "\[(GUARD|POLICY|INVARIANT):[A-Z_]+\]" src/brain_research | sort | uniq -c   # danh mục tag
grep -rn "\[GUARD:FAIL_CLOSED\]" src/brain_research/                                   # một chủ đề
```

---

## 5. Quy Chuẩn Khi Viết Code Mới, Sửa Lỗi (Fix) Hoặc Tái Cấu Trúc (Refactor)

Bất kỳ AI Agent hoặc kỹ sư nào chạm vào file code:
1. **Ưu tiên logic đúng & Type-safe:** Đảm bảo type hints chính xác, không dùng các hàm/thuộc tính tưởng tượng (`get` trên BaseModel, truy cập field trên `None`).
2. **Comment Phải Mang Tag:** Mọi logic rẽ nhánh phức tạp hoặc chốt chặn an toàn nên có Tag neo chuẩn (`[GUARD:...]`, `[POLICY:...]`, `[INVARIANT:...]`).
3. **Không Thêm Dead Comment:** Xoá sạch code comment-out (`# some_old_code()`). Nếu muốn tham chiếu lịch sử, hãy dẫn link tới commit hoặc ADR cụ thể.
4. **Tránh Boilerplate hình thức:** Không tự ý chèn sơ đồ ASCII dài dòng khi sửa bug cục bộ.

---

## 6. Checklist Tự Động Kiểm Duyệt (Self-Audit Checklist)

- [ ] Logic và type hints có vượt qua `mypy` và `ruff` không?
- [ ] Các chốt chặn an toàn có được gắn thẻ chuẩn `[GUARD:...]` hoặc `[POLICY:...]` khi cần tra cứu không?
- [ ] Code có comment rác, comment-out hoặc comment vô nghĩa không?
