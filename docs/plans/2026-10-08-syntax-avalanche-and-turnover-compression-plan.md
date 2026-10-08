# Kế Hoạch Triển Khai: Chống Bão Cú Pháp Lồng Group Operators và Tối Ưu Nén Turnover Cho Fitness (ADR-203)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-08  
**Mục tiêu:** Kế hoạch thực hiện TDD theo chuẩn Dev Rules cho ADR-203.  

---

## Các Bước Triển Khai

1. **Bước 1: Viết Unit Test TDD (Red Phase)**
   - Viết `tests/unit/test_syntax_avalanche_and_turnover_compression_adr203.py`.
2. **Bước 2: Triển khai AST Auto-Patch Làm Phẳng Group Operators (`stabilizers.py`)**
   - Viết hàm `auto_flatten_nested_group_ranks(expression: str) -> str`.
   - Nếu `compute_group_operator_depth(expr) > 2`, tự động thay thế các `group_rank(inner, grp)` ở tầng sâu bằng `rank(inner)`.
   - Tích hợp hàm này vào `AlphaModeler` trước khi gọi preflight validator để triệt tiêu việc gọi `SyntaxRepairResponse`.
3. **Bước 3: Bổ sung Quy Tắc Cú Pháp & Chu Kỳ BCTC trong Prompts (`modeler.py`, `refinement/prompts.py`)**
   - Cấm lồng `group_rank` depth $> 2$.
   - Chỉ dẫn chu kỳ kế toán quý (`quarterly fundamental cadence`).
4. **Bước 4: Chỉ Dẫn Nén Turnover Nâng Vọt Fitness (`optimizer.py` & `modeler.py`)**
   - Thêm chỉ dẫn `TURNOVER COMPRESSION FOR FITNESS ACCELERATION`.
5. **Bước 5: Kiểm Thử Toàn Diện & Chạy Lại 1 Loop 10 Iterations**
