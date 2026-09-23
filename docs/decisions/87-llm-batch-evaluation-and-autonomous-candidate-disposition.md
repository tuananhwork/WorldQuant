# Quyết định Kiến trúc 87: Đánh giá Toàn diện Cả Batch Thuần LLM (Pure-LLM Batch Evaluation) & Tự Động Phân Loại Giữ/Bỏ Ứng Viên (Autonomous Candidate Disposition)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-23  
**Tác giả / Agent:** Principal AI & Quantitative Architecture Team  
**Mục tiêu:** Xóa bỏ cơ chế chấm điểm và lựa chọn ứng viên cơ học bằng công thức rule-based (`compute_candidate_composite_score`) ở bước đánh giá batch; trao toàn quyền cho LLM Strategist xem xét bảng so sánh đa chiều của toàn bộ các ứng viên trong batch, tự động ra quyết định phân loại giữ/bỏ từng ứng viên (`PROMOTE`, `REFINE`, `DISCARD`), và tự động xếp hàng nộp cho tất cả các Alpha cùng đạt chuẩn trong batch thay vì chỉ giữ lại 1 ứng viên duy nhất.  
**Nguồn tham chiếu:**
- `docs/decisions/64-eliminate-rulebased-remediation-and-enable-full-llm-formula-decisions.md`
- `docs/decisions/76-eliminate-offline-formula-fallbacks-and-enforce-fail-closed-pure-llm.md`
- `docs/decisions/84-centralize-hardcoded-quantitative-thresholds-into-unified-config.md`
- `docs/decisions/86-accurate-simulation-check-telemetry-and-eager-promotion-routing.md`
- `src/brain_research/graph/nodes/evaluation_nodes.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/domain/models.py`
**Phạm vi tác động:** `src/brain_research/domain/`, `src/brain_research/agents/`, `src/brain_research/graph/nodes/`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong kiến trúc trước đây, khi gửi một batch gồm 3 đến 5 ứng viên Alpha đi mô phỏng song song trên WorldQuant Brain:
1. **Lọc bỏ sớm bằng công thức Rule-based cứng:**  
   Node `evaluate` sử dụng hàm `compute_candidate_composite_score` với các trọng số cơ học (0.4 Sharpe, 0.3 Fitness, 0.15 Margin, -0.2 check fail, +10.0 pass bonus) để chọn ra duy nhất 1 ứng viên thắng cuộc (`best_cand`) và **xóa sạch toàn bộ các ứng viên còn lại trong batch khỏi hàng đợi**.
2. **Mất cơ hội của các Alpha cùng đạt chuẩn:**  
   Nếu trong cùng một batch có từ 2 đến 3 Alpha đều vượt qua toàn bộ các cổng kiểm tra của WorldQuant Brain (ví dụ: Alpha A đạt Sharpe 1.55 Fitness 1.10, Alpha B đạt Sharpe 1.48 Fitness 1.25), hệ thống chỉ giữ lại đúng 1 con, các con còn lại bị hủy bỏ và không bao giờ được đưa vào luồng nộp sàn!
3. **LLM Strategist bị "mù" thông tin cả batch:**  
   Khi chuyển sang `research_decision`, LLM Strategist chỉ nhìn thấy duy nhất 1 con Alpha đã được gạn lọc bởi thuật toán rule-based. LLM không được tiếp cận bảng so sánh đa chiều của cả batch để cân nhắc sự đánh đổi (trade-offs) kinh tế giữa các họ toán tử và các tham số khác nhau.

Điều này vi phạm nguyên tắc **100% Pure LLM Cognitive Decision-Making** và làm lãng phí nghiêm trọng tài nguyên hạn ngạch mô phỏng đã bỏ ra.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Nâng cấp Hợp đồng Mô hình Dữ liệu (`domain/models.py`)
1. Định nghĩa kiểu phân loại quyết định ứng viên:
   ```python
   class CandidateDispositionType(StrEnum):
       PROMOTE = "PROMOTE"  # Đạt chuẩn tối ưu, đề xuất nộp sàn
       REFINE = "REFINE"    # Tín hiệu tiềm năng, giữ lại hàng đợi để tinh chỉnh tiếp
       DISCARD = "DISCARD"  # Tín hiệu nhiễu/kém, loại bỏ khỏi hàng đợi
   ```
2. Thêm model `CandidateBatchDisposition`:
   ```python
   class CandidateBatchDisposition(StrictModel):
       candidate_id: str
       disposition: CandidateDispositionType = CandidateDispositionType.DISCARD
       rationale: str = Field(default="", description="Lý do kinh tế và định lượng cho quyết định giữ/bỏ")
   ```
3. Cập nhật `SynthesisReflectionDecision` có thêm trường:
   ```python
   batch_dispositions: list[CandidateBatchDisposition] = Field(
       default_factory=list,
       description="Phân loại quyết định giữ/bỏ cụ thể cho từng ứng viên trong batch hiện tại"
   )
   ```

### 2.2. Bảo toàn Dữ liệu Toàn bộ Batch ở Node `evaluate` (`evaluation_nodes.py`)
1. Không xóa rỗng `candidate_batch` sớm. Node `evaluate` thẩm định toàn bộ các ứng viên qua chính sách chất lượng, gắn trạng thái cho từng ứng viên (`passed: bool`, `scorecard`, `rejection_reasons`).
2. Bảo toàn danh sách `batch_evaluations` trong state để chuyển giao đầy đủ dữ liệu cho `analyze` và `research_decision`.
3. Hàm `compute_candidate_composite_score` chỉ đóng vai trò fallback kỹ thuật khi không có kết nối LLM. Trong chế độ thông thường, quyền lựa chọn ứng viên trọng tâm và định hướng thuộc về LLM Strategist.

### 2.3. Bổ sung Bảng So Sánh Cả Batch vào Prompt LLM Strategist (`alpha_agent.py`)
1. Trong `reflect_and_decide_strategy`, hệ thống thu thập toàn bộ các ứng viên vừa mô phỏng trong batch và định dạng bảng viễn trắc chi tiết:
   ```json
   "current_batch_candidates": [
       {
           "candidate_id": "candidate-pkt-1",
           "expression": "...",
           "metrics": {"sharpe": 1.69, "fitness": 1.26, "turnover": 0.063, "margin": 0.0022, "pnl": 3400000.0},
           "passed_all_gates": true,
           "rejection_reasons": []
       },
       {
           "candidate_id": "candidate-pkt-2",
           "expression": "...",
           "metrics": {"sharpe": 1.45, "fitness": 1.05, "turnover": 0.046, "margin": 0.0030, "pnl": 3433753.0},
           "passed_all_gates": true,
           "rejection_reasons": []
       }
   ]
   ```
2. System prompt chỉ thị LLM Strategist:
   * Phân tích sự đánh đổi tương quan giữa các ứng viên trong batch.
   * Cung cấp mảng `batch_dispositions` nêu rõ trạng thái (`PROMOTE`, `REFINE`, `DISCARD`) cho từng ứng viên.
   * Chọn ứng viên có chất lượng tốt nhất làm `target_candidate_id`.

### 2.4. Điều phối Hàng Đợi Nộp và Tinh Chỉnh Đa Ứng Viên (`decision_nodes.py`)
1. **Nhiều ứng viên cùng PROMOTE:**  
   Nếu LLM Strategist đánh dấu nhiều ứng viên trong batch là `PROMOTE`, ứng viên hàng đầu được đưa vào quy trình nộp ngay lập tức (`submit_preflight`), trong khi các ứng viên đạt chuẩn còn lại được đưa vào `candidate_queue` với trạng thái sẵn sàng nộp ở các vòng sau. Chấm dứt triệt để tình trạng bỏ rơi Alpha tốt.
2. **Ứng viên REFINE:**  
   Được giữ lại trong `candidate_queue` để LLM Modeler tiếp tục tối ưu hóa ở các thế hệ sau.
3. **Ứng viên DISCARD:**  
   Được loại bỏ khỏi hàng đợi để tránh lãng phí hạn ngạch mô phỏng.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Hoàn thiện 100% triết lý Pure-LLM ở khâu tuyển chọn danh mục Alpha trong batch.
  - Tận dụng tối đa 100% các Alpha đạt chuẩn được sinh ra trong cùng một mẻ mô phỏng, tăng năng suất nộp Alpha thành công lên gấp 2-3 lần.
  - Loại bỏ các số ma thuật trọng số cứng (0.4, 0.3, 0.15) khỏi tiến trình quyết định.
- **Rủi ro & Biện pháp kiểm soát:**
  - *Rủi ro tự tương quan giữa các Alpha trong cùng batch:* Khi nhiều Alpha trong batch cùng được `PROMOTE`, cơ chế `check_submission` và `known_correlations` vẫn hoạt động để đảm bảo độ tương quan $\le 0.70$ trước khi gửi lên API WQB.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **AC-1:** Model `SynthesisReflectionDecision` có trường `batch_dispositions` với các nhãn `PROMOTE`, `REFINE`, `DISCARD`.
2. **AC-2:** Prompt gửi cho LLM Strategist chứa danh sách đầy đủ toàn bộ các ứng viên trong batch với scorecard và trạng thái kiểm tra.
3. **AC-3:** Khi batch có nhiều hơn 1 Alpha đạt chuẩn, LLM có thể gán `PROMOTE` cho tất cả các Alpha đạt chuẩn và chúng đều được xếp hàng để nộp.
4. **AC-4:** Các ứng viên bị LLM gán `DISCARD` bị xóa khỏi `candidate_queue`; các ứng viên gán `REFINE` được giữ lại.
5. **AC-5:** Toàn bộ test suite đạt 100% pass rate.
