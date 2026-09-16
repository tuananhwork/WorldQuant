# Quyết định kiến trúc — Tích hợp SubUniverseStabilizer và Khắc phục Lỗi Concentrated Weight trong Tự động hóa Nghiên cứu Alpha

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-16  
**Mục tiêu:** Tích hợp bộ ổn định SubUniverseStabilizer và rank-stabilization vào luồng quyết định LangGraph (`decision_nodes.py`, `evaluation_nodes.py`), khắc phục triệt để lỗi `AttributeError: 'tuple' object has no attribute 'lower'`, đồng thời nâng cao hiệu quả đột biến biến đổi phân bổ trọng số danh mục để bảo toàn các Alpha có Sharpe cao (> 1.25 đến 11.89) bị từ chối bởi kiểm tra `CONCENTRATED_WEIGHT` và `LOW_SUB_UNIVERSE_SHARPE`.  
**Nguồn tham chiếu:**
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/graph/nodes/evaluation_nodes.py`
- `src/brain_research/domain/transformations.py`
- `src/brain_research/agents/evaluation_agent.py`

**Assumption:**
- Các candidate đạt Sharpe cao (trên 1.25) chứa tín hiệu tài chính có giá trị nhưng bị dồn trọng số vào một số mã cổ phiếu do thiếu toán tử chuẩn hóa cross-sectional hoặc rank neutralization.
- Việc áp dụng tự động các phép biến đổi ổn định hóa (`SubUniverseStabilizer`) sẽ chuyển các công thức gần đạt (Near-pass) thành các Alpha hợp lệ hoàn toàn mà không làm thất thoát tín hiệu Sharpe thô.

**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Codex / Prime Agent  
**Change log:** 2026-09-16 — Khởi tạo quyết định kiến trúc khắc phục bottleneck concentrated weight và kích hoạt tự động rank stabilization.

---

## 1. Bối cảnh & Vấn đề Thực tế

Phân tích 907 simulations và các quan sát Langfuse Trace gần đây cho thấy:
1. **Lỗi Runtime ngắt luồng**: Trong `expression_nodes.py`, truy cập trực tiếp `.lower()` trên tuple `auth_cands` làm bắn ra lỗi `AttributeError: 'tuple' object has no attribute 'lower'`, khiến các lượt chạy bị ngắt đột ngột với `status: ERROR`.
2. **Loại bỏ Alpha Sharpe cao do lỗi tập trung trọng số (`CONCENTRATED_WEIGHT`)**: Hơn 30 candidate đạt chỉ số Sharpe cực cao từ 1.25 đến 11.89 (ví dụ: `Sharpe 11.89`, `Sharpe 6.77`, `Sharpe 4.97`) nhưng 100% bị đánh trượt do lỗi kiểm tra danh mục `CONCENTRATED_WEIGHT` và `LOW_SUB_UNIVERSE_SHARPE`.
3. **Mô-đun SubUniverseStabilizer chưa được đấu nối tự động**: Mặc dù `SubUniverseStabilizer` và `remediate_stabilization_candidate` đã được xây dựng trong `domain/transformations.py` và `agents/evaluation_agent.py`, luồng LangGraph (`src/brain_research/graph/nodes/`) chưa kết nối tự động để ổn định hóa các công thức tiệm cận đạt, dẫn đến giả thuyết bị từ bỏ (`ABANDON`) sớm.

---

## 2. Quyết định Kiến trúc

1. **Sửa lỗi Tuple AttributeError trong `expression_nodes.py`**:
   - Trích xuất tên trường chính xác từ tuple `(CatalogField, MappingKind, float, str)` trước khi gọi `.lower()`.

2. **Tích hợp Tự động Rank Stabilization & SubUniverseStabilizer**:
   - Trong `decision_nodes.py` và `evaluation_nodes.py`, khi candidate không vượt qua kiểm tra do `CONCENTRATED_WEIGHT` hoặc `LOW_SUB_UNIVERSE_SHARPE` nhưng sở hữu Sharpe >= 1.0 hoặc PnL khả quan, hệ thống không `ABANDON` mà tự động kích hoạt `SubUniverseStabilizer` để tạo ra các biến thể chuẩn hóa ngành/subindustry (`group_rank`, `group_neutralize`, `winsorize`, `scale`).

3. **Cải tiến Diagnostic Feedback Chuẩn hóa (100% Technical English, Zero Hardcoding)**:
   - Trong `build_evaluation_reflection_feedback` và prompt assembly, chẩn đoán lỗi `CONCENTRATED_WEIGHT` sẽ báo định lượng `weight_concentration > 0.20` và gợi ý sử dụng toán tử chuẩn hóa phân bổ cross-sectional mà không hardcode công thức mẫu (tuân thủ `LLM_PROMPT_RULES.md`).

---

## 3. Hệ quả và Rủi ro

- **Hệ quả tích cực**: Tăng tỉ lệ chuyển đổi từ Candidate Near-Pass (Sharpe > 1.25) thành Alpha đạt chuẩn gửi (Pass All Gates), loại bỏ tình trạng kẹt luồng chạy do `tuple` error.
- **Biện pháp giảm thiểu rủi ro**: Giữ nguyên tính bất biến của state trong LangGraph (dùng model_copy / immutable update), chạy đầy đủ ruff, mypy và pytest suite để đảm bảo không gãy contract cũ.
