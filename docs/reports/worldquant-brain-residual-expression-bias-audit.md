# Báo cáo Audit — Residual Bias trong Sinh Expression Alpha

**Trạng thái:** COMPLETED — AUDIT BASELINE  
**Ngày cập nhật:** 2026-09-04  
**Mục tiêu:** Ghi nhận các nguồn bias còn tồn tại sau các commit debiased gần đây, phân biệt bias trực tiếp vào LLM với bias trong fallback, remediation, mutation và selection.  
**Nguồn tham chiếu:** Git history tại thời điểm audit; src/brain_research/application/generation.py; src/brain_research/application/planner.py; src/brain_research/agents/alpha_agent.py; src/brain_research/application/exploration.py; src/brain_research/domain/transformations.py; các unit test debiasing.  
**Assumption:** Catalog runtime là nguồn sự thật cho validity; expression-neutral nghĩa là không có operator/field family nào được ưu tiên nếu không có evidence hoặc input explicit.  
**Câu hỏi mở:** Mức exploration/exploitation tối ưu theo regime chưa được xác định bằng production evidence.  
**Người/agent tạo:** Codex  
**Change log:** 2026-09-04 — lập baseline audit từ các commit 0c85c74, e3f8a5a, a09dd64 và các commit liên quan.

## 1. Kết luận điều hành

**FACT:** Các commit gần đây đã loại bỏ nhiều formula prior cụ thể trong correlation, decorrelation và implicit remediation.

**FACT:** Hệ thống vẫn chưa expression-neutral. Các bias còn lại có thể khiến LLM hoặc pipeline hội tụ về rank, ts_zscore, ts_rank, ts_decay_linear, group normalization, volatility normalization, volume weighting và fixed windows.

**FACT:** Focused debias regression tests hiện pass, nhưng chưa đo phân phối expression/operator và chưa có adversarial custom-catalog coverage.

## 2. Findings đã xác minh

| ID | Mức độ | Khu vực | Bằng chứng | Hậu quả |
|---|---|---|---|---|
| B-01 | HIGH | Prompt metadata | generation.py:740-756 serialize recommended_operators | Recommendation trở thành direct LLM prior |
| B-02 | HIGH | Prompt language | generation.py:1454-1460 liệt kê archetype cố định | LLM bị hướng vào factor families định danh sẵn |
| B-03 | HIGH | Field prompt selection | generation.py:679-737 dùng category order, quotas, topic/core fallback | Category đầu có cơ hội xuất hiện cao hơn |
| B-04 | HIGH | Generator fallback | generation.py:431-546 có generator order và fixed parameters | limit=1 gần như quyết định candidate đầu tiên |
| B-05 | HIGH | Planner remediation | planner.py:819-880 chỉ xoay quanh volatility, z-score, rank | Low performance hội tụ vào named families |
| B-06 | HIGH | Alpha remediation | alpha_agent.py:490-716 có fixed pools, fields, windows | Failure path inject volume/returns/group/smoothing |
| B-07 | HIGH | Diagnostics | exploration.py:33-50 fallback unknown thành close/rank | Sai novelty, coverage và selection |
| B-08 | HIGH | Selection | exploration.py:421 gọi similarity với catalog=None | Custom catalog bị đánh giá sai |
| B-09 | MEDIUM/HIGH | Mutation | transformation substitution graph cố định | Hậu xử lý làm lệch operator distribution |
| B-10 | HIGH | Direction remediation | negative Sharpe auto-inversion | Tự động ưu tiên mutation multiply(expr,-1) thiếu evidence |

## 3. Phạm vi xử lý

### In scope
- Loại bỏ hướng dẫn và metadata có tính recommendation khỏi prompt.
- Làm fallback/remediation dựa trên catalog và input explicit, không dựa trên thứ tự named family.
- Trả trạng thái unknown thay vì fabricated close/rank.
- Truyền active catalog vào novelty/similarity.
- Giảm hardcoded mutation preference và thêm tests đo neutrality.

### Out of scope
- Thay đổi policy kinh tế hoặc ngưỡng evaluation nếu chưa có decision riêng.
- Thay đổi WorldQuant API contract.
- Tối ưu production exploration/exploitation ratio khi chưa có benchmark evidence.

## 4. Acceptance criteria tổng quát

1. Prompt không coi recommended_operators là recommendation để model làm theo.
2. Prompt không liệt kê fixed semantic archetype như danh sách bắt buộc.
3. Unknown expression không bị gán field/operator giả.
4. Candidate selection dùng active catalog khi tính structural similarity.
5. Fallback/remediation chỉ dùng operator/field/parameter được catalog hoặc input explicit cho phép.
6. Có test adversarial custom catalog và test kiểm tra không còn fixed token priors trong prompt.
7. Không làm suy yếu static validation; invalid expression vẫn fail closed.

## 5. Rủi ro và rollback

- Rủi ro: validation pass rate giảm khi bỏ fallback mạnh. Theo dõi bằng test và benchmark; không tự thêm lại named fallback.
- Rủi ro: prompt ngắn hơn nhưng LLM output kém ổn định. Rollback theo commit của từng agent, giữ contract explicit-only.
- Stop condition: nếu thay đổi làm fail safety gate, compiler hoặc test contract hiện hữu, dừng scope đó và báo cáo.
