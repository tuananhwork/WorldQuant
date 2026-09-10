# Kế hoạch: FailureContext và lineage xuyên pipeline

**Trạng thái:** IMPLEMENTING
**Ngày cập nhật:** 2026-09-08
**Mục tiêu:** Bổ sung contract typed, bất biến cho chẩn đoán failure và truyền lineage qua research, hypothesis, expression, browser và evaluation mà không thay đổi logic chuyên ngành.
**Phạm vi:** Domain models và GraphState boundary; không sửa prompt generation, evaluation heuristics, browser adapter hoặc persistence chuyên biệt.
**Giả định:** Các agent chuyên trách tiếp tục sở hữu logic node; contract optional để tương thích checkpoint/caller cũ.
**Phụ thuộc:** `StrictModel`, `GraphStateModel`, các model ResearchPacket/AlphaCandidate/SimulationResult/EvaluationDecision.
**Tiêu chí nghiệm thu:** (1) FailureContext reject unknown fields và mutation; (2) lineage IDs/metrics/thresholds/deltas/quality flags/prior feedback được serialize ổn định; (3) context có thể đi qua các model và graph state; (4) focused tests và lint pass.
**Rủi ro:** Checkpoint cũ thiếu field; giảm thiểu bằng optional default. Không thêm nội dung công thức, archetype hoặc chỉ dẫn operator vào prompt.
**Rollback/stop:** Revert file model/state/test nếu focused tests hoặc compatibility tests fail.
**Change log:** 2026-09-08 — Khởi tạo phạm vi contract.
