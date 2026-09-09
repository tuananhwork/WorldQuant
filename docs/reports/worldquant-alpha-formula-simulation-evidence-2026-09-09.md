# Báo cáo bằng chứng Alpha Formula và Simulation Metrics — 2026-09-09

**Trạng thái:** Hoàn thành — không triển khai code  
**Ngày cập nhật:** 2026-09-09  
**Mục tiêu:** Ghi nhận công thức alpha, metrics simulation, ngưỡng evaluation và đề xuất contract để ngăn zero-activity, thiếu holdout và lặp feature motif thất bại.  
**Nguồn tham chiếu:** Langfuse trace ae637859b22be8f71e83dd4700261dc7 tại http://localhost:3000/project/worldquant-project/traces?peek=ae637859b22be8f71e83dd4700261dc7&timestamp=2026-09-09T10%3A04%3A58.776Z; repository /home/anhcbt2/Workspace/WorldQuant. Span IDs và dòng code được trích dẫn bên dưới.  
**Assumptions:** Đây là bằng chứng runtime local/simulation; không phải bằng chứng submitted thật. Null/thiếu metric không được nội suy.  
**Câu hỏi mở:** Cần xác minh nguyên nhân zero activity của trade_when và provenance train/test từ payload external.  
**Tác giả/agent:** Delegated analysis agent (DeepSeek Harness).  
**Change log:** 2026-09-09 — Tạo báo cáo trace và acceptance criteria.

## 1. Phạm vi và kết luận

Trace root worldquant:autonomous_run, timestamp 2026-09-09T10:04:58.776Z, có 116 observations và 13 experiments (research_decision span 437bcad31d155a2f, consecutive_jump_failures=3). Không candidate nào pass; không có submission thành công.

FACT: Kết quả active tốt nhất đạt Sharpe 0.21, Fitness 0.08; refined candidate đạt 0.21/0.06. Nhiều simulation SUCCEEDED nhưng Sharpe=0, Fitness=null, Turnover=0. Không được coi đây là alpha có chất lượng.

## 2. Công thức và metrics chính xác

| Candidate; spans | Formula | Metrics: pnl / returns / drawdown / margin / turnover / Sharpe / Fitness | Rejection |
|---|---|---|---|
| candidate-11de3610-04b9-48cd-9921--1-3de35c; evaluate 6a022c2dd4fab662; simulate a2c49f0bdd66c794 | group_neutralize(multiply(rank(analyst_revision_rank_derivative),ts_av_diff(earnings_per_share_max_guidance,60)),subindustry) | 983493 / .0199 / .1871 / .000565 / .0703 / .21 / .08 | threshold fitness/sharpe/test.*, LOW_FITNESS, LOW_SHARPE, CONCENTRATED_WEIGHT |
| candidate-11de3610-04b9-48cd-9921--2-5a8e23; evaluate c5c5a890398f0811; simulate 117aac3d72187899 | group_neutralize(multiply(analyst_revision_rank_derivative,ts_zscore(beta_last_60_days_spy,60)),subindustry) | -2004140 / -.0405 / .2407 / -.000429 / .1888 / -.45 / -.21 | threshold fitness/sharpe/test.*, LOW_FITNESS, LOW_SHARPE, LOW_SUB_UNIVERSE_SHARPE, CONCENTRATED_WEIGHT |
| cand-plan-b507d986; evaluate aa95ee5c53ec17b0; simulate be76bd55b6943eff | group_scale(group_neutralize(multiply(rank(analyst_revision_rank_derivative),ts_av_diff(earnings_per_share_max_guidance,60)),subindustry),pv13_rha2_min20_3000_513_sector) | -15433 / -.0003 / .1051 / -.000009 / .0709 / -.01 / 0 | threshold fitness/sharpe/test.*, LOW_FITNESS, LOW_SHARPE |
| cand-jump-da765f26; evaluate 46bc37f071faecd1; simulate 07e4c3c58145fb83 | multiply(group_scale(group_neutralize(multiply(rank(analyst_revision_rank_derivative),ts_av_diff(earnings_per_share_max_guidance,60)),subindustry),pv13_rha2_min20_3000_513_sector),days_from_last_change(accrued_liabilities_total)) | 108386 / .0022 / .079 / .000082 / .0536 / .06 / .01 | threshold fitness/sharpe/test.*, LOW_FITNESS, LOW_SHARPE, LOW_SUB_UNIVERSE_SHARPE |
| cand-plan-e9672201; evaluate ac228c0f36877838; simulate 392cfd6e0ad83d4a | group_zscore(multiply(group_scale(group_neutralize(multiply(rank(analyst_revision_rank_derivative),ts_av_diff(earnings_per_share_max_guidance,60)),subindustry),pv13_rha2_min20_3000_513_sector),days_from_last_change(accrued_liabilities_total)),pv13_h_min2_focused_pureplay_3000_sector) | 449701 / .0091 / .0912 / .000328 / .0554 / .21 / .06 | threshold fitness/sharpe/test.*, LOW_FITNESS, LOW_SHARPE, LOW_SUB_UNIVERSE_SHARPE |
| cand-plan-e9672201-mut-1-1; evaluate 5018d17e8755ab81; simulate 48b1a666d3121926 | and(multiply(group_scale(group_neutralize(multiply(rank(analyst_revision_rank_derivative),ts_av_diff(earnings_per_share_max_guidance,60)),subindustry),pv13_rha2_min20_3000_513_sector),days_from_last_change(accrued_liabilities_total)),pv13_h_min2_focused_pureplay_3000_sector) | -730314 / -.0148 / .2198 / -.000365 / .0809 / -.28 / -.10 | threshold fitness/sharpe/test.*, LOW_FITNESS, LOW_SHARPE, LOW_SUB_UNIVERSE_SHARPE |

Zero-activity family: spans 1ab5bfbdcafc8e0d/e3faae7136d9c772 (lookback 10), faff20991aa423a5/4b34895c1a1d5a02 (lookback 5), f102dc885f0a9936/56af51396ff23484 (lookback 20):

trade_when(greater(ts_delta(earnings_per_share_guidance_value,10),ts_mean(ts_delta(earnings_per_share_guidance_value,60),20)),group_neutralize(multiply(zscore(fscore_bfl_profitability),zscore(beta_last_90_days_spy)),industry),60)

Các biến thể chỉ thay 10 thành 5 hoặc 20; tất cả trả Sharpe=0, Fitness=null, Turnover=0, và bị MISSING_METRIC:fitness, MISSING_METRIC:test.fitness, LOW_SHARPE, LOW_TURNOVER, CONCENTRATED_WEIGHT. Candidate lookback 60 có cùng family (spans 47c2846a41505a92/f678d6f74e7b347e). Formula nhân thêm days_from_last_change(accrued_liabilities_total) ở spans 50ca6c8164c37ee/7d0b5d7ccea5566a; nhân thêm accrued_liabilities_total_2 ở 82784474b4fa154b/fa8f2ecb90895113; vẫn zero/null.

Simulation FAILED: span 64944a333cf924c2, formula bucket(multiply(group_scale(group_neutralize(multiply(rank(analyst_revision_rank_derivative),ts_av_diff(earnings_per_share_max_guidance,60)),subindustry),pv13_rha2_min20_3000_513_sector),days_from_last_change(accrued_liabilities_total)),pv13_h_min2_focused_pureplay_3000_sector)); all metrics null.

## 3. Threshold và policy evidence

FACT: .env:50-51 đặt EVALUATION_MIN_SHARPE=1.25 và EVALUATION_MIN_FITNESS=0.70; config.py:162-163 có cùng defaults. service.py:285-300 đặt min Sharpe/Fitness và min test Sharpe/Fitness, require_metrics=[sharpe, fitness], require_metric_sets=[train], enforce_wq_checks=true.

FACT: evaluation.py:168-182 kiểm tra Sharpe/Fitness/Turnover/Drawdown/Margin; evaluation.py:201-212 kiểm tra test Sharpe/Fitness; evaluation.py:135-153 thêm WQ failures, missing metric sets/metrics. Best Sharpe .21 thiếu 1.04 so với 1.25; best Fitness .08 thiếu .62 so với .70.

FACT: evaluation.py:390-481 yêu cầu simulation thành công, evaluation pass, WQ checks và distinct test/holdout; strict mode yêu cầu WorldQuant authoritative provenance, empirical Fitness và train/test IDs khác nhau. readiness.py:77-95 yêu cầu policy enabled, submit contract verified, evaluation, simulation evidence, robustness và decorrelation. autonomous.py:3355-3370 chặn POLICY_DISABLED/SUBMIT_CONTRACT_UNVERIFIED. Vì vậy zero submission là fail-closed policy outcome.

## 4. Phân biệt facts, assumptions, hypotheses

FACT: Revision derivative + EPS guidance không vượt Sharpe .21/Fitness .08; beta/revision đạt -.45/-.21. Group scale/zscore không sửa được chất lượng. Reflection span 62e6a6737173c2c7 ghi diagnostic culprit days_from_last_change(accrued_liabilities_total), peak Sharpe .21, best Fitness .06, 6/6 experiments contradicting.

ASSUMPTION: train/is/test/os giống nhau trong scorecard có thể là compatibility projection, không phải independent holdout.

HYPOTHESIS: greater(ts_delta(...),ts_mean(...)) quá khắt khe hoặc field không khả dụng, khiến trade_when không kích hoạt. Nested multiplication với recency/beta làm loãng cơ chế kinh tế và tăng concentration. Loop tiếp tục mutation trong cùng motif thay vì thoát motif đã thất bại.

## 5. Contract và acceptance criteria (PROPOSAL)

### 5.1 Activity preflight
- Adapter phải trả activity_status ACTIVE, NO_ACTIVITY, FAILED hoặc UNKNOWN.
- ACTIVE chỉ hợp lệ khi longCount>0, shortCount>0, bookSize>0 và turnover>0.
- NO_ACTIVITY phải lưu nguyên nhân; không đổi null thành Fitness=0 ngầm định.
- Acceptance: candidate NO_ACTIVITY bị chặn trước reflection, promotion và submission.

### 5.2 Independent train/test/holdout provenance
- Lưu train_dataset_id, test/holdout_dataset_id, time range, source URI/external simulation ID.
- IDs phải tồn tại và khác nhau; test/os phải có finite Sharpe và Fitness.
- Compatibility projection hoặc test=train phải phát MISSING_AUTHORITATIVE_DISTINCT_HOLDOUT/MISSING_TEST_HOLDOUT_METRICS và chặn submit.

### 5.3 Missing metrics
- Phân biệt missing, not_applicable, zero và finite; không silent fallback về 0.
- Required metric thiếu phải giữ reason cụ thể như MISSING_METRIC:fitness, MISSING_METRIC:test.fitness, MISSING_METRIC:test.sharpe.
- Missing metric không được coi là simulation-quality/pass/promotion-ready.

### 5.4 Concentration và turnover
- Lưu policy threshold, observed value và pass/fail độc lập cho concentration, sub-universe Sharpe và turnover.
- LOW_TURNOVER chỉ khi dưới floor; HIGH_TURNOVER chỉ khi vượt ceiling; missing/zero phải dựa trên activity_status.
- CONCENTRATED_WEIGHT phải có concentration statistic/denominator; LOW_SUB_UNIVERSE_SHARPE phải có metric sub-universe.

### 5.5 Thoát failed feature motifs
- Motif fingerprint gồm field families, operator skeleton và diagnostic culprit.
- Sau N thử nghiệm policy-configured cùng motif không cải thiện (đề xuất N=3), đánh dấu MOTIF_EXHAUSTED; không chỉ đổi lookback hoặc scale operator.
- Motif độc lập phải đổi field family hoặc economic mechanism. Acceptance phải ghi fingerprint, attempts, peak metric và exit reason. Trace hiện tại đã có 13 experiments và 3 consecutive jump failures, là evidence cần gate.

## 6. Ưu tiên và giới hạn

Ưu tiên: (1) activity/data contract, (2) independent holdout provenance, (3) signal/economic mechanism mới, (4) tách concentration/turnover diagnostics, (5) motif exhaustion. Ngoài phạm vi: sửa code, đổi policy, chạy lại simulation hoặc tuyên bố submission thật. Stop condition: provenance/activity mơ hồ thì giữ UNKNOWN/BLOCKED và fail closed.

**Trạng thái cuối:** DONE — đã tạo tài liệu, không sửa code.
