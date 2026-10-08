# Quyết định Kiến trúc 195: Phản Chiếu Sai Phân Tiến Hóa và Ma Trận Độ Nhạy Giảm Turnover Cho LLM Reflection (Differential Lineage Reflection & Evolutionary Gradient Context)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** Lead Quantitative Architect & Intelligence Specialist  
**Mục tiêu:** Khắc phục triệt để điểm nghẽn nhận thức khiến 95.5% mô phỏng bị kẹt ở dải Fitness 0.90 - 0.98; thiết lập Vòng Lặp Phản Chiếu Sai Phân Động (Differential Lineage Reflection: Delta Code <-> Delta Metrics giữa Peak Candidate và Current Candidate), bổ sung Ma Trận Độ Nhạy Mẫu Số Turnover Đảo Ngược (Inverse Turnover Sensitivity Target), và khai phóng không gian toán tử 66 operators trong BrainCatalog mà không dùng rulebase hay hardcode.  

**Nguồn tham chiếu:**  
- docs/dev_rules/LLM_PROMPT_RULES.md  
- docs/decisions/180-eliminate-double-modeler-and-preserve-refined-candidates.md  
- docs/decisions/188-objective-fitness-turnover-tradeoff-and-safe-denominator-prompting.md  
- docs/decisions/190-near-pass-optimizer-routing-and-price-volume-tail-turnover-guidance.md  
- Trace Langfuse: 3cf0b960bd2b707e3171c9649b095ec4 (152 simulations, 14 near-pass alphas stuck at 0.90-0.98)  

**Phạm vi tác động:**  
- src/brain_research/domain/alpha.py  
- src/brain_research/agents/alpha/modeler.py  
- src/brain_research/agents/alpha/strategist.py  
- tests/unit/test_differential_reflection_adr195.py  

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Kiểm toán đợt chạy 152 mô phỏng trong trace 3cf0b960bd2b707e3171c9649b095ec4 phát hiện:
1. 95.5% (42/44 experiments chính thức) thất bại do LOW_FITNESS.
2. Chất lượng Sharpe của các alpha cực kỳ cao (24 biểu thức có Sharpe >= 1.25, nhiều biểu thức đạt Sharpe 1.60 - 1.82, PnL $6M - $8M, Returns 13% - 16%).
3. Có tới 14 ứng viên bị 'giam cầm' ở dải Fitness 0.88 - 0.98 (chỉ thiếu đúng 0.02 - 0.05 là vượt qua ngưỡng 1.00 để Pass IS).
4. Nguyên nhân gốc rễ từ góc độ luồng thông tin (Workflow Information Loss):
   - Thiếu bảng đối chứng sai phân: LLM không nhìn thấy được tương quan giữa thay đổi cú pháp và thay đổi metrics (Delta Code <-> Delta Metrics). LLM không biết turn trước mình đã đổi gì làm mất 6% Returns hay làm tăng 10% Turnover.
   - Thiếu mục tiêu định lượng mẫu số đảo ngược: LLM không biết với Sharpe 1.70 và Returns 14.15%, mức Turnover trần để đạt Fitness >= 1.00 là 40.8% (chỉ cần giảm đúng 3.6% Turnover hiện tại là Pass). LLM phản ứng thái quá bằng cách tăng decay vọt từ 6 lên 12 ngày, bóp nghẹt Returns xuống 6% và phá hủy Fitness.
   - Bẫy đơn điệu toán tử: Modeler bị kẹt vào 3 toán tử duy nhất (ts_decay_linear 97.9%, rank 89%, group_zscore 79.3%), bỏ quên hoàn toàn các toán tử lọc trạng thái như trade_when, quantile, bucket.

## 2. Quyết định Kiến trúc (Architectural Decision)

### A. Ma Trận Sai Phân Dòng Dõi Động (Differential Lineage Contrast)
Tại Modeler và Strategist prompt, bổ sung đối tượng 'differential_lineage_contrast':
So sánh trực tiếp giữa Peak Historical Candidate và Current Candidate:
- delta_sharpe, delta_fitness, delta_returns, delta_turnover, delta_drawdown.
- code_mutation_summary: toán tử/cửa sổ đã được thay đổi.
- Cho phép LLM tự nhìn thấy ngay hậu quả của các bước đi trước để tự điều chỉnh hướng suy luận.

### B. Ngưỡng Trần Turnover Toán Học Đảo Ngược (Inverse Turnover Sensitivity Target)
Trong _extract_failed_checks_and_cues (src/brain_research/domain/alpha.py):
Khi candidate đạt Sharpe >= 1.25 và Returns > 0:
Tính toán động ngưỡng trần: max_allowed_turnover = Returns * (Sharpe / 1.0)^2.
Bổ sung chỉ số định lượng khách quan: 'target_turnover_ceiling_for_fitness_hurdle' và 'turnover_reduction_needed_pct' để LLM nắm được chính xác khoảng cách định lượng cần tối ưu.

### C. Khai Phóng Toàn Diện Danh Mục 66 Toán Tử (Unbounded Operator Catalog)
Loại bỏ việc cắt cụt allowed_operators trong Strategist sang danh sách hẹp. Cung cấp đầy đủ 66 operators trong BrainCatalog được phân nhóm theo năng lực lượng hóa để LLM tự do khai phá các toán tử giữ trạng thái (trade_when) và nén phân vị (quantile/bucket).

## 3. Tiêu chí Nghiệm thu & Kiểm chứng (Acceptance Criteria & Verification)

1. Unit Test TDD: Chứng minh _extract_failed_checks_and_cues tính toán chính xác target_turnover_ceiling khi Sharpe >= 1.25.
2. Unit Test TDD: Chứng minh prompt của Modeler và Strategist chứa đối tượng differential_lineage_contrast khi có lịch sử experiments.
3. Linter & Type Checker: uv run ruff check src tests main.py đạt 0 lỗi.