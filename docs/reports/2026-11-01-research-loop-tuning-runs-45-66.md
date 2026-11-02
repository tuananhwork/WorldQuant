# Báo cáo: tinh chỉnh research loop qua run45–run66 (2026-10-29 → 2026-11-01)

Báo cáo này tổng hợp các thay đổi đã triển khai, số liệu đo được trước và sau mỗi thay đổi, các thí nghiệm cho kết quả âm đã gỡ bỏ, và những việc còn bỏ ngỏ. Mọi số liệu lấy từ `data/brain-research.db` (bảng `simulations`, `evaluations`, `candidates`, `experiments`, `audit_events`) và từ log của từng run (`.local/runNN.log`). Không có alpha nào được submit: submit thật vẫn tắt (`WQB_AUTONOMOUS_SUBMIT_ENABLED=false`).

Quy ước dùng trong báo cáo:

- **Pass-grade**: Sharpe ≥ 1.25 và Fitness ≥ 1.0.
- **Qua evaluation**: qua ngưỡng và mọi check của platform, kể cả self-correlation.
- **Nguồn** của một simulation:
  - `initial`: candidate sinh ban đầu.
  - `refine`: con của LLM refinement.
  - `opt`: biến thể optimizer.
  - `inv`: bản đảo dấu.

## 1. Thông lượng và độ ổn định

| Thay đổi | Bằng chứng | Kết quả đo được |
|---|---|---|
| Giữ slot simulate thêm 300 s sau khi timeout local (`WQB_TIMEOUT_SLOT_HOLD_SECONDS`); chạy 3 lane thay vì 2 | run45: 20 lần `CONCENTRATED_SIMULATION_LIMIT_EXCEEDED` và 6 lần HTTP 429 vì slot được trả lại trong khi platform vẫn đang simulate | Tốc độ từ 47.1 lên 54–60 simulation mỗi giờ; lỗi giới hạn slot và 429 về 0 ở mọi run sau đó |
| Refinement dùng `gemini-3-flash` (`LLM_TASK_MODELS`) | Replay 12 request thật: model chính cần median 67 s và bị gateway ngắt kết nối; model nhanh trả lời median 3 s, mọi biểu thức đều hợp lệ | Mỗi lần gọi refinement từ 78 s xuống 2 s; số lần ngắt kết nối từ 15 xuống 0–6 mỗi run; tỷ lệ chấp nhận khoảng 95% |

## 2. Lỗi đã sửa

| Lỗi | Phát hiện | Sửa |
|---|---|---|
| Refinement chấp nhận biểu thức dùng field nằm trong danh sách loại trừ của giả thuyết; bộ kiểm tra trước simulation chặn cả lô 3 lần liên tiếp với thông báo `REQUIRED_INTENT_COVERAGE` gây hiểu nhầm | run50, phát lại trên checkpoint | Loại con dùng field trong `excluded_field_names`. Bản đầu lọc cả field bị cách ly và field nghi gây lỗi, làm tỷ lệ chấp nhận tụt xuống 43% (run51); đã thu hẹp lại đúng phạm vi bộ kiểm tra chặn |
| Biến thể optimizer thắng cuộc không qua bước kiểm tra self-correlation | run59: `E56aRL2P` được harvest dù self-correlation trên platform là 0.729 > 0.70 | `promotion_optimize` gọi `gate_self_correlation` cho biến thể thắng trước robustness |
| `main.py harvested` liệt kê một alpha hai lần khi kết quả simulation được phát lại từ cache | `KPJqmx0N` (run55), `352ae74c-opt-s1v1` (run58) | Chỉ giữ dòng mới nhất cho mỗi `alpha_id` |
| Robustness dừng hẳn sau lần timeout đầu tiên, nên alpha chỉ có kết quả `NOT_TESTED` | run60: `zq3JvKOd` (self-correlation 0.36) không qua được promotion | Bỏ qua cấu hình bị timeout và chạy tiếp; chỉ dừng sau 2 lần timeout |
| LLM trả JSON sai tên trường cho `DataCartographyContract` (`target_concept`, `mapped_fields`, `economic_rationale`, kèm metadata thừa) | run58, run60: mỗi lần tốn thêm một lượt gọi LLM | Ánh xạ các tên trường thay thế về đúng tên và bỏ các khoá không có trong schema |
| Chẩn đoán Fitness ở bước evaluation luôn đổ lỗi cho turnover cao | 122/209 alpha mạnh trượt Fitness có turnover ≤ 0.125, tức chỉ lợi nhuận mới tăng được Fitness | Chẩn đoán ghi rõ ràng buộc là `RETURNS` hay `TURNOVER`, kèm mức cần đạt |

## 3. Logic chọn datafield

| Thay đổi | Bằng chứng | Kết quả |
|---|---|---|
| Field News kiểu matrix không còn bị coi là field sự kiện (ADR-133, bổ sung 2026-10-30) | 996 field News chưa từng được dùng trong 51 run; 146 field matrix bị gắn `is_event` chỉ vì tên nhóm. Simulate live 3 field: khoảng 1,480 mã mỗi phía, dùng bình thường | 68 field News đủ độ phủ được chọn. Đã sửa cả catalog snapshot lẫn payload trong kho vector |
| Field bị nghi sau một lần thất bại chỉ còn là gợi ý mềm (`[POLICY:SOFT_CULPRITS]`), không loại cứng nữa | run52: mỗi giả thuyết mất 1–2 field lõi chỉ sau vài thí nghiệm; có lúc `top3000` cũng bị coi là field | Danh sách loại trừ cứng chỉ còn dành cho field không dùng được |
| Prompt nghiên cứu ghi số field trong catalog và số field đã khai thác cho từng nhóm dữ liệu | 400 giả thuyết chỉ dùng 4/7 nhóm | run54: 6/11 giả thuyết dùng News, 34/67 simulation có field News; về sau ra 2 alpha News qua evaluation (`e752doRp`, `E56aRL2P`) |

## 4. Optimizer và các phép biến đổi cố định theo check (ADR-219)

| Biến đổi | Check nhắm tới | Bằng chứng live |
|---|---|---|
| Đảo dấu (đã có từ trước) | Sharpe ≤ −0.8 × min | Sinh ra `Vkxq05J8`, `KPJqmx0N`, `N1Nnjq18` |
| Nghiêng thanh khoản: `power(rank(cap), 2)`, `rank(adv20)` | `LOW_SUB_UNIVERSE_SHARPE` | 89 bản nghiêng: 46 qua sub-universe, 7 qua mọi check |
| Backfill ngày thiếu dữ liệu: `ts_backfill(expr, 5)` | `CONCENTRATED_WEIGHT` | 64/75 lần trượt có ghi ngày rơi vào đúng ngày 2022-01-25. Thử thủ công: `00544f34` từ 1.97 xuống 1.90 và qua mọi check (`gJemzZYg`). run66: 2/2 biến thể backfill gỡ được check |
| Thêm một bậc decay +10 vào repair ladder | Chỉ trượt Fitness, turnover > 0.125 | Thử live: 2/3 alpha tăng Fitness khoảng 0.12. Rất hiếm khi được kích hoạt |

Đánh giá chung: 37/82 simulation mạnh (26 họ alpha) bị chặn chỉ vì `CONCENTRATED_WEIGHT` và/hoặc `LOW_SUB_UNIVERSE_SHARPE`. Hai phép biến đổi mới nhắm đúng vào hai check này.

## 5. Phân bổ ngân sách giữa các nguồn

Số liệu run53–60, khoảng 1,500 simulation:

| Nguồn | Phần ngân sách | Tỷ lệ \|Sharpe\| ≥ 1 | Tỷ lệ pass-grade |
|---|---|---|---|
| initial | 47% | 5.3% | 0.3% |
| refine | 38% | 9.3% | 0.5% |
| opt | 14% | 41.7% | 14.4% |
| inv | 1% | 100% | 6.2% |

**Luật chuyển giả thuyết khi alpha cha yếu** (`RESEARCH_MIN_REFINE_PARENT_ABS_SHARPE=0.5`):

- **Bản đầu (run61–64)** chuyển ngay từ lô đầu tiên. Con refinement có alpha cha \|Sharpe\| < 0.5 giảm từ 41% xuống 0%, nhưng tỷ lệ ra alpha qua evaluation giảm từ khoảng 0.41 xuống khoảng 0.08 mỗi giờ (1 alpha trong khoảng 13 giờ; xác suất xảy ra do ngẫu nhiên khoảng 3%).
- **Nguyên nhân:** 5/20 alpha qua evaluation đi lên từ gốc yếu qua đúng một lần refine (ví dụ 0.08 → 1.09 thành `d5WqPO6w`, −0.25 → 1.11 thành `88RAvV27`). Phân tích lúc đầu chỉ xét con trực tiếp nên bỏ sót con đường này.
- **Bản hiện tại (từ run65):** giả thuyết yếu được refine một vòng rồi mới chuyển. Nếu giả thuyết có candidate trên ngưỡng thì refine candidate mạnh nhất đó, kèm nạp lại đúng simulation và evaluation của nó. Mới có khoảng 5,5 giờ số liệu (1 alpha qua), chưa đủ để kết luận.

## 6. Thí nghiệm âm đã gỡ bỏ

| Thí nghiệm | Kết quả | Ghi chú |
|---|---|---|
| D: sinh seed gọn 1–2 field (run47 tắt, run48 bật) | Median \|Sharpe\| 0.52 → 0.34; pass-grade 6/67 → 2/85 | Đã revert, ghi trong `docs/ops/worldquant-brain-runtime.md` |
| Ghi chú cấu trúc cho refinement khi alpha cha nghẽn vì lợi nhuận (run62 tắt, run63 bật) | Fitness của con tăng 5% (19 con) so với khoảng 34% (88 con); pass-grade 0 so với 17% | Đã revert và ghi tài liệu |
| Đổi settings để tăng Fitness (decay 0/2/4/20, MARKET, TOP1000/TOP500) | Fitness chỉ xê dịch khoảng ±0.1; universe nhỏ hơn làm mất tín hiệu | Không đổi code. Lợi nhuận thấp là bản chất của tín hiệu |

## 7. Bài học về quy trình

1. Đo ngay sau mỗi thay đổi, trên đúng kênh bị ảnh hưởng. Hai lần sửa quá tay (bộ chặn field loại trừ, bậc decay) đều được phát hiện nhờ đo lại.
2. Với luật cắt ngân sách, phải đo theo cả chuỗi refine → optimizer → evaluation, không chỉ con trực tiếp.
3. Kiểm tra định kỳ từng cửa kiểm tra (gate) trong pipeline. Lỗi optimizer bỏ qua self-correlation và lỗi chặn nhầm nhóm News đều nằm im lâu vì không ai đo.
4. Mọi thay đổi chưa chắc chắn đều đưa vào dưới dạng công tắc và chạy A/B. Hai thí nghiệm âm được gỡ sạch, không để lại code chết.

## 8. Alpha qua evaluation (chưa submit)

| Alpha | Sharpe | Fitness | Self-correlation | Ghi chú |
|---|---|---|---|---|
| `N1Nnjq18` | 1.91 | 1.61 | 0.55 | Đảo dấu, rồi optimizer; dữ liệu Option + Model |
| `Vkx2oqMV` | 1.67 | 1.14 | 0.47 | Fundamental + Option |
| `0mYd2oWK` | 1.67 | 1.29 | 0.45 | Analyst + Fundamental |
| `e752doRp` | 1.43 | 1.02 | 0.47 | Dữ liệu News |
| `zq3JvKOd` | 1.39 | 1.02 | 0.36 | Robustness `NOT_TESTED` |
| `npvzw3o8` | 1.72 | 1.38 | 0.66 | Họ `352ae74c`; chỉ nên chọn một trong `npvzw3o8`, `mLoze70K`, `A1VaqERY` |
| `gJemzZYg` | 1.90 | 1.48 | 0.41 | Tạo thủ công khi thử backfill, không nằm trong danh sách harvested |

Không nên duyệt, vì self-correlation > 0.70 nên platform sẽ từ chối: `E56aRL2P` (0.729), `P0od8gGq` (0.715), `JjeqvPVe` (0.712).

## 9. Việc còn bỏ ngỏ

- Đo tiếp tỷ lệ ra alpha đạt mỗi giờ với luật chuyển giả thuyết hiện tại, so với mức khoảng 0.41 của run55–60. Nếu vẫn thấp thì hạ ngưỡng xuống 0.3 hoặc tắt luật.
- Theo dõi hiệu quả của backfill khi chạy thật: tỷ lệ alpha bị chặn ở `CONCENTRATED_WEIGHT` được cứu.
- `LOW_SUB_UNIVERSE_SHARPE` âm (21% các ca trượt) cho thấy tín hiệu chỉ có ở mã kém thanh khoản. Bản nghiêng thanh khoản không cứu được những ca này; cần cách tiếp cận khác nếu muốn khai thác.
- Vòng lặp hiếm gặp: một gói nghiên cứu sinh lại cùng một giả thuyết 4–5 lần trong một chu kỳ harvest (run47 lane0). Chờ thêm bằng chứng.

## 10. Bổ sung 2026-11-02: alpha mạnh không vào optimizer

Optimizer cho khoảng 2% alpha qua evaluation mỗi simulation (bước 1: 6/344, bước 2: 4/180), so với khoảng 0.5% của refine và 0.3% của seed ban đầu. Số bước không phải điểm nghẽn: 84/133 họ optimizer dừng ở bước 1 vì không còn cải thiện. Điểm nghẽn là số candidate được đưa vào optimizer.

Từ 2026-10-29 có 22 candidate Sharpe ≥ 1.25 trượt evaluation mà không được optimize (46 được optimize). Ba nguyên nhân:

- **Đã sửa:** 7 ca là bản LLM refine từ output của optimizer. Mọi id optimizer trong lineage đều chặn đường near-pass. Giờ bản refine vượt Sharpe của mọi tổ tiên đã optimize được optimize lại (`graph/decision/support.py`). Toàn bộ dữ liệu: 10/50 bản như vậy vượt cha, 8 bản đạt \|Sharpe\| ≥ 1.25.
- **Chưa sửa:** khoảng 8 ca là anh em trong cùng batch. Chỉ candidate tốt nhất của batch đi tiếp; candidate near-pass còn lại bị bỏ. Muốn sửa phải đưa chúng vào backlog đã evaluate và khôi phục giống backlog đã pass, mà không đi qua `static_validate` (dedupe sẽ loại). Cần chạy thật để kiểm chứng.
- **Chưa rõ:** khoảng 5 ca near-pass được strategist chọn refine bằng LLM, có thể do motif breaker. Chờ thêm bằng chứng.

Chưa nên nâng ngưỡng near-pass: họ có cha Sharpe 1.0–1.1 cho khoảng 0.6% mỗi simulation (1/30 họ), ngang refine, nên chuyển ngân sách đi không có lợi.
