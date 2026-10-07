# Quyết định Kiến trúc 177: Bộ Nhớ Bão Hòa Nhân Tố Xuyên Vòng Lặp và Phản Hồi Ngõ Cụt Thực Nghiệm (Cross-Iteration Factor Saturation & Exhaustion Memory)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Giải quyết triệt để Nguyên nhân 3 (Ngữ cảnh bị cô lập / Zero-Memory Horizon Isolation): Triệt tiêu hoàn toàn hiện tượng LLM bị "mất trí nhớ cục bộ", liên tục xào xáo lại các biến thể nhỏ của cùng một cụm trường/cụm nhân tố đã thất bại (ví dụ: lặp đi lặp lại cụm `volume / adv20` trừ `parkinson_volatility` qua nhiều thế hệ mà không biết cụm này đã bão hòa); xây dựng cơ chế thống kê và phản hồi khách quan về các cụm nhân tố đã cạn kiệt (Exhausted Factor Clusters) và trường dữ liệu bão hòa (Saturated Datafields) vào prompt của LLM theo chuẩn 100% Pure LLM.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/174-runtime-environment-transparency-and-quantitative-telemetry.md`
- `docs/decisions/175-eliminate-legacy-field-truncation-and-enforce-vfr-primacy.md`
- `docs/decisions/176-restore-pure-llm-formula-sovereignty-and-debias-generation-prompt.md`
- Forensic trace audit `f9de9e0bd8284130f798ad5f4f3cd91e` (58/58 biểu thức bị loại)
**Phạm vi tác động:**
- `src/brain_research/application/generation/feedback.py`
- `src/brain_research/application/generation/generator.py`
- `src/brain_research/domain/cartography.py`
- `src/brain_research/domain/memory.py`
- `tests/unit/test_exhaustion_memory_adr177.py`

---

## 1. Bối cảnh & Vấn đề Thực Tế (Context & Problem Statement)

### 1.1. Bằng chứng kiểm toán từ Trace `f9de9e0bd8284130f798ad5f4f3cd91e`
Khi kiểm toán 58/58 biểu thức thất bại trong Trace `f9de9e0b`, hiện tượng lặp lại ngõ cụt diễn ra nghiêm trọng:
- **Chu kỳ 1 (Batch 2)**:
  - Sinh: `subtract(rank(divide(volume, max(adv20, 1.0))), rank(parkinson_volatility_10))` $ightarrow$ Sharpe = `0.11`
  - Sinh: `subtract(ts_rank(divide(volume, max(adv20, 1.0)), 10), ts_rank(parkinson_volatility_10, 10))` $ightarrow$ Sharpe = `-0.69`
  - Sinh: `subtract(zscore(divide(volume, max(adv20, 1.0))), zscore(parkinson_volatility_10))` $ightarrow$ Sharpe = `0.20`
- **Chu kỳ 4 (Batch 4)**:
  - Sinh: `subtract(subtract(rank(volume), rank(adv20)), ts_rank(historical_volatility_10, 20))` $ightarrow$ Sharpe = `-0.70`
  - Sinh: `subtract(subtract(rank(volume), rank(adv20)), rank(historical_volatility_10))` $ightarrow$ Sharpe = `-0.02`
- **Chu kỳ 5 (Batch 5)**:
  - Lại tiếp tục sinh: `subtract(ts_rank(divide(volume, max(adv20, 1)), 10), ts_rank(parkinson_volatility_10, 10))` $ightarrow$ Sharpe = `-0.69`
  - Lại tiếp tục sinh: `subtract(zscore(divide(volume, max(adv20, 1))), zscore(parkinson_volatility_10))` $ightarrow$ Sharpe = `0.20`

### 1.2. Điểm gãy cốt lõi: Ngữ cảnh phản hồi bị cắt cụt (Memory Truncation Bottleneck)
Trong `feedback.py` (`_build_prior_feedback`):
```python
if prior_experiments:
    for exp in reversed(prior_experiments):
        if len(formatted_lines) >= 2:
            break
        # Chỉ format tối đa 2 biểu thức gần nhất!
        # Biểu thức bị mặt nạ hóa thành "(Prior signal in this theme)"
```
1. **Trần cứng 2 items**: Hệ thống chỉ hiển thị duy nhất 2 lượt chạy gần nhất. Mọi lịch sử thất bại của 10-20 lượt trước đó bị biến mất hoàn toàn khỏi tầm nhìn của LLM.
2. **Mặt nạ hóa xóa sạch dấu vết trường**: Câu phản hồi ghi `"(Prior signal in this theme)"` mà không hề cho biết tín hiệu đó dùng trường nào (`volume`, `adv20`, hay `parkinson_volatility`).
3. **LLM không có bản đồ bão hòa nhân tố (Exhaustion Map)**: LLM không hề biết rằng cặp `volume / adv20` kết hợp với `parkinson_volatility` đã được thử nghiệm 8 lần với các biến thể `rank`, `ts_rank`, `zscore`, `ts_delta` và đều cho Sharpe âm hoặc thấp ($le 0.20$). Do đó, ở mỗi lượt mới, LLM tiếp tục "xào xáo" lại cùng một cụm trường bế tắc này.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

Tuân thủ nghiêm ngặt **`LLM_PROMPT_RULES.md`**:
- **100% Standard Technical English**.
- **Zero Sample Alpha / Không gợi ý công thức mẫu**.
- **Không chỉ định toán tử hay giải pháp cưỡng bức** (không bảo "cấm dùng toán tử X", "phải dùng toán tử Y").
- **Cung cấp bản đồ thống kê thực nghiệm khách quan (Objective Empirical Exhaustion Map)** để LLM tự nhận diện ngõ cụt và tự chủ động chuyển hướng sang các trường/nhân tố khác chưa được khai thác.

### 2.1. Thiết kế Bộ Nhớ Bão Hòa Nhân Tố (Exhausted Factor Clusters Tracker)
Trong `cartography.py` và `feedback.py`:
Thống kê động các cặp/bộ trường dữ liệu (`field tuples`) đã được thử nghiệm trong run hiện tại và các run gần nhất:
- Gom nhóm theo cặp trường cốt lõi (ví dụ: `('volume', 'adv20', 'parkinson_volatility_10')`).
- Tính toán số lượt thử nghiệm (`trials`) và điểm Sharpe cao nhất đạt được (`best_sharpe`).
- Nếu một cụm trường đã thử nghiệm $ge 3$ lần mà `best_sharpe < 0.40`, cụm trường đó được phân loại là **Saturated / Low-Information Synergy**.

### 2.2. Định dạng Khách quan vào Generation Prompt (Objective Exhaustion Section)
Trong `feedback.py` (`_build_cartography_feedback` hoặc khối mới `_build_exhausted_factors_feedback`):
Truyền thông tin thống kê khách quan vào prompt:
```text
EMPIRICAL FIELD-PAIR EXPLORATION & SATURATION MAP:
- Saturated Field Combinations (Tested >= 3 iterations with persistent sub-threshold Sharpe < 0.40):
  * [volume, adv20, parkinson_volatility_10]: 6 attempts (Best Sharpe: 0.20, Status: SATURATED)
  * [volume, adv20, historical_volatility_10]: 4 attempts (Best Sharpe: 0.12, Status: SATURATED)
- High-Performance Anchor Combinations (Observed Sharpe >= 1.00):
  * [volume, sharesout, parkinson_volatility_10]: 3 attempts (Best Sharpe: 1.10, Return: 6.74%, Margin: 6.27 bps)
- Unexplored / Under-Explored Mapped Fields:
  * [implied_volatility_mean_skew_20, put_call_oi_ratio, amihud_illiquidity]
```

### 2.3. Hiển thị Rõ Danh Sách Trường Của Tín Hiệu Thất Bại Gần Nhất
Thay vì mặt nạ hóa hoàn toàn thành `"(Prior signal in this theme)"`, hiển thị rõ ràng danh sách trường dữ liệu tham gia mà không tiết lộ công thức:
```text
- [FAILED - Low Sharpe (Sharpe: 0.20, Return: 2.1%, Margin: 1.8 bps)]: (Prior signal using fields: [volume, adv20, parkinson_volatility_10]) -> Diagnostic: Observed Sharpe is below active policy threshold; assess whether this field interaction has reached information saturation.
```

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

### Tích cực:
1. **Triệt tiêu hiện tượng xào xáo ngõ cụt**: LLM nhìn thấy rõ ràng cụm `[volume, adv20, parkinson_volatility]` đã thử 6 lần và chỉ đạt Sharpe 0.20 $ightarrow$ LLM sẽ tự động bỏ qua cụm này và tìm kiếm các trường khác trong danh mục được cấp.
2. **Kích hoạt tính hội tụ quanh mỏ vàng**: LLM nhìn thấy cụm `[volume, sharesout, parkinson_volatility]` đạt Sharpe 1.10 $ightarrow$ LLM sẽ tự hiểu đây là vùng có tín hiệu mạnh để tập trung phát triển.
3. **100% tuân thủ Pure LLM**: Hoàn toàn là số liệu thống kê thực nghiệm khách quan, không mớm bài, không chèn công thức mẫu, không can thiệp code Python vào biểu thức.

### Rủi ro & Biện pháp kiểm soát:
- **Token budget**: Giới hạn hiển thị tối đa 3 cụm bão hòa và 1 cụm anchor xuất sắc nhất để không làm phình prompt (ngân sách $le 150$ tokens).

---

## 4. Kế hoạch Kiểm chứng & Tiêu chí Nghiệm thu (Verification & Acceptance Criteria)

1. **Test TDD (`tests/unit/test_exhaustion_memory_adr177.py`)**:
   - Kiểm chứng hàm phân tích cụm trường bão hòa hoạt động chính xác từ danh sách `prior_experiments`.
   - Kiểm chứng prompt tạo ra chứa đúng khối `EMPIRICAL FIELD-PAIR EXPLORATION & SATURATION MAP`.
   - Kiểm chứng 100% tuân thủ `lint_prompt_compliance` (không chứa sample alpha, không chứa tiếng Việt).
2. **Trace Verification**:
   - Kiểm chứng trên trace thực tế: LLM không còn lặp lại các biến thể của cụm trường đã bão hòa khi nhận được bản đồ này.
