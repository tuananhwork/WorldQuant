# Quyết định Kiến trúc 171: Phân Tách Mô Tả Dữ Liệu Đơn Nguyên Tử (Atomic Variable Descriptions) Và Bộ Tách Truy Vấn Đa Khái Niệm Động (Dynamic Query Atomizer)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-06  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** 
1. Loại bỏ hiện tượng nhúng vector bị loãng tâm (Embedding Centroid Drift) khi LLM gộp nhiều khái niệm vào 1 chuỗi `target_data_descriptions` dài, khiến Qdrant match chệch sang các trường phụ (như Cổ tức/EBITDA) thay vì trường cốt lõi của bài toán (như Dòng tiền HĐKD `cashflow_op`).
2. Thiết lập chỉ thị trừu tượng `ATOMIC VARIABLE DESCRIPTIONS` trong prompt sinh giả thuyết và bộ tách câu ghép `_atomize_data_descriptions` trong Python.

**Nguồn tham chiếu:** ADR-165, ADR-170; Trace thực nghiệm `56c5bfc4ec521dee05de1e668a591a1f`; `src/brain_research/graph/nodes/hypothesis_nodes.py`; `src/brain_research/application/context_compiler.py`.  
**Phạm vi tác động:** `hypothesis_nodes.py`, `context_compiler.py`, `tests/unit/`.

---

## 1. Quyết định Kiến trúc (Architectural Decision)

1. **Chỉ thị Nguyên tử Hóa trong Prompt**: Bắt buộc mỗi phần tử `target_data_descriptions` chỉ mô tả 1 biến số duy nhất.
2. **Bộ Tách Câu Ghép Động (`_atomize_data_descriptions`)**: Tự động phân tách chuỗi ghép chứa liên từ thành các truy vấn đơn trước khi đưa vào Qdrant search.
